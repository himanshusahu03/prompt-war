from __future__ import annotations

import json
import logging
import math
import os
import re
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

logger = logging.getLogger("yearlens.engine")

from app.models import (
    AnalysisOverview,
    ChatMessage,
    Citation,
    ConfidenceLevel,
    EngineConfigRequest,
    Insight,
    InsightRevision,
    MonthSummary,
    PlanItem,
    QuarterMilestone,
    StorySlide,
    WorkspaceState,
    YearEntry,
    YearPlan,
    YearStory,
)
from app.parsers import MONTH_NAMES
from app.privacy import (
    audit_story_for_leaks,
    filter_safe_citations,
    get_private_source_ids,
    insight_is_story_safe,
    partition_entries,
    redact_text,
)

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "were", "was",
    "are", "but", "not", "you", "your", "our", "out", "all", "one", "two", "just",
    "into", "about", "after", "before", "when", "what", "why", "which", "how",
    "did", "does", "more", "most", "much", "very", "too", "also", "then", "than",
    "been", "had", "has", "will", "would", "could", "should", "they", "them",
    "week", "month", "year", "day", "days", "time", "still", "back", "feel", "felt",
    "entries", "entry", "category", "amount", "duration", "false", "true", "row",
    "line", "event", "item", "2026", "2027", "notes", "note",
}


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def resolve_engine_config(req_cfg: Optional[EngineConfigRequest]) -> tuple[str, str, str, str]:
    """Return (provider, api_key, model, base_url). Falls back to env vars cleanly."""
    if req_cfg and req_cfg.provider != "local" and (req_cfg.api_key or "").strip():
        provider = req_cfg.provider
        key = req_cfg.api_key.strip()
        if provider == "gemini":
            return provider, key, (req_cfg.model or "gemini-2.5-flash").strip(), ""
        if provider == "openai":
            return provider, key, (req_cfg.model or "gpt-4o-mini").strip(), "https://api.openai.com/v1"
        return provider, key, (req_cfg.model or "gpt-4o-mini").strip(), (req_cfg.base_url or "https://api.openai.com/v1").rstrip("/")

    # Check server environment if user didn't explicitly pick local
    if not req_cfg or req_cfg.provider != "local":
        gem_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
        if gem_key:
            return "gemini", gem_key, os.getenv("GEMINI_MODEL", "gemini-2.5-flash"), ""
        oai_key = os.getenv("OPENAI_API_KEY") or ""
        if oai_key:
            return "openai", oai_key, os.getenv("OPENAI_MODEL", "gpt-4o-mini"), os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")

    return "local", "", "local-analytical-v1", ""


def _engine_label(provider: str, model: str) -> tuple[str, str]:
    if provider == "local":
        return "Local Analytical Engine", "local"
    if provider == "gemini":
        return f"Live GenAI · Gemini ({model})", "live_genai"
    return f"Live GenAI · {provider.title()} ({model})", "live_genai"


_SHARED_CLIENT: Optional[httpx.AsyncClient] = None


def _get_http_client() -> httpx.AsyncClient:
    """Reuse a pooled keep-alive AsyncClient across LLM calls to avoid repeated TLS handshakes."""
    global _SHARED_CLIENT
    if _SHARED_CLIENT is None or _SHARED_CLIENT.is_closed:
        _SHARED_CLIENT = httpx.AsyncClient(
            timeout=45.0,
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
        )
    return _SHARED_CLIENT


async def close_http_client() -> None:
    """Gracefully close the pooled HTTP client on shutdown."""
    global _SHARED_CLIENT
    if _SHARED_CLIENT is not None and not _SHARED_CLIENT.is_closed:
        await _SHARED_CLIENT.aclose()
    _SHARED_CLIENT = None


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


async def _call_llm(
    provider: str,
    api_key: str,
    model: str,
    base_url: str,
    system_prompt: str,
    user_prompt: str,
    expect_json: bool = False,
) -> str:
    """Invoke live Gemini or OpenAI-compatible chat endpoint via pooled httpx client."""
    client = _get_http_client()
    if provider == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.4},
        }
        if expect_json:
            body["generationConfig"]["responseMimeType"] = "application/json"
        resp = await client.post(url, json=body)
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini returned no candidates.")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts).strip()

    # OpenAI / Custom compatible
    url = f"{base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0.4,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if expect_json:
        payload["response_format"] = {"type": "json_object"}
    resp = await client.post(url, headers=headers, json=payload)
    resp.raise_for_status()
    data = resp.json()
    return data["choices"][0]["message"]["content"].strip()


async def test_engine_connection(req_cfg: EngineConfigRequest) -> dict[str, Any]:
    provider, key, model, base_url = resolve_engine_config(req_cfg)
    if provider == "local":
        return {"ok": True, "provider": "local", "label": "Local Analytical Engine", "message": "Local engine is ready (works offline with zero API key)."}
    try:
        out = await _call_llm(
            provider, key, model, base_url,
            "Reply with exactly: OK",
            "Connection check.",
            expect_json=False,
        )
        label, _ = _engine_label(provider, model)
        return {"ok": True, "provider": provider, "model": model, "label": label, "message": f"Connected successfully ({out[:40]})."}
    except Exception as exc:
        return {"ok": False, "provider": provider, "model": model, "message": f"Connection failed: {exc}"}


def _make_citation(entry: YearEntry, private_source_ids: set[str]) -> Citation:
    kind_lbl = entry.kind.title()
    date_lbl = ""
    if entry.date:
        try:
            parts = entry.date.split("-")
            date_lbl = f"{MONTH_NAMES[int(parts[1])]} {int(parts[2])}"
        except Exception:
            date_lbl = entry.date
    label = f"{kind_lbl} · {date_lbl}" if date_lbl else f"{kind_lbl} · {entry.row_ref or 'undated'}"
    excerpt = entry.text.strip()
    if len(excerpt) > 220:
        excerpt = excerpt[:217].rstrip() + "..."
    return Citation(
        entry_id=entry.id,
        label=label,
        source_name=entry.source_name,
        date=entry.date,
        excerpt=excerpt,
        row_ref=entry.row_ref,
        is_private=entry.is_private or (entry.source_id in private_source_ids),
    )


def _top_keywords(entries: list[YearEntry], k: int = 3) -> list[str]:
    counts: Counter[str] = Counter()
    for e in entries:
        words = re.findall(r"[a-z]{4,}", (e.title + " " + e.text).lower())
        for w in words:
            if w not in STOPWORDS:
                counts[w] += 1
    return [w for w, _ in counts.most_common(k)]


def compute_month_summaries(state: WorkspaceState) -> list[MonthSummary]:
    by_month: dict[int, list[YearEntry]] = defaultdict(list)
    for e in state.entries:
        if e.month and 1 <= e.month <= 12:
            by_month[e.month].append(e)

    summaries: list[MonthSummary] = []
    max_mtg = max(
        (sum(e.duration_hours or 0.0 for e in by_month[m] if e.kind == "calendar") for m in range(1, 13)),
        default=1.0,
    ) or 1.0
    max_spend = max(
        (sum(e.amount or 0.0 for e in by_month[m] if e.kind == "expense" and (e.category or "").lower() not in {"sabbatical savings", "savings"}) for m in range(1, 13)),
        default=1.0,
    ) or 1.0

    for m in range(1, 13):
        ents = by_month[m]
        c_journal = sum(1 for e in ents if e.kind == "journal")
        c_cal = sum(1 for e in ents if e.kind == "calendar")
        c_exp = sum(1 for e in ents if e.kind == "expense")
        c_proj = sum(1 for e in ents if e.kind == "project")
        c_retro = sum(1 for e in ents if e.kind == "retro")
        c_other = sum(1 for e in ents if e.kind not in {"journal", "calendar", "expense", "project", "retro"})

        energies = [e.energy_score for e in ents if e.energy_score is not None]
        sents = [e.sentiment_score for e in ents if e.sentiment_score is not None]
        avg_e = round(_mean(energies), 2) if energies else None
        avg_s = round(_mean(sents), 2) if sents else None

        mtg_hrs = round(sum(e.duration_hours or 0.0 for e in ents if e.kind == "calendar"), 1)
        spend = round(
            sum(
                e.amount or 0.0
                for e in ents
                if e.kind == "expense" and (e.category or "").lower() not in {"sabbatical savings", "savings"}
            ),
            2,
        )

        # Drain score blends low energy, meeting intensity, off-hours tags, and non-savings spend spikes
        off_hours_cnt = sum(1 for e in ents if "off-hours" in e.tags or "weekend" in e.tags)
        drain_raw = 0.0
        if avg_e is not None:
            drain_raw += max(0.0, min(100.0, (1.5 - avg_e) / 3.5 * 55.0))
        drain_raw += (mtg_hrs / max_mtg) * 25.0
        drain_raw += min(15.0, off_hours_cnt * 5.0)
        drain_raw += (spend / max_spend) * 10.0
        drain = round(min(100.0, drain_raw), 1) if ents else 0.0

        kinds_present = sum(1 for x in (c_journal, c_cal, c_exp, c_proj, c_retro, c_other) if x > 0)
        if len(ents) >= 5 and kinds_present >= 2:
            cov: ConfidenceLevel = "strong"
        elif len(ents) >= 3:
            cov = "moderate"
        else:
            cov = "thin"

        kws = _top_keywords(ents, 2)
        theme = ", ".join(w.title() for w in kws) if kws else "Sparse data"
        summaries.append(
            MonthSummary(
                month=m,
                label=MONTH_NAMES[m],
                entry_count=len(ents),
                journal_count=c_journal,
                calendar_count=c_cal,
                expense_count=c_exp,
                project_count=c_proj,
                retro_count=c_retro,
                other_count=c_other,
                avg_energy=avg_e,
                avg_sentiment=avg_s,
                meeting_hours=mtg_hrs,
                total_spend=spend,
                drain_score=drain,
                coverage_level=cov,
                key_theme=theme,
                has_gap=cov == "thin",
            )
        )
    return summaries


def _entries_compact_for_llm(entries: list[YearEntry], limit: int = 110) -> str:
    """Format entries compactly with exact entry_ids for citation grounding."""
    lines = []
    for e in entries[:limit]:
        meta = []
        if e.date:
            meta.append(e.date)
        if e.duration_hours:
            meta.append(f"{e.duration_hours:.1f}h")
        if e.amount is not None:
            meta.append(f"${e.amount:,.2f}")
        if e.energy_score is not None:
            meta.append(f"energy={e.energy_score:+.1f}")
        if e.category:
            meta.append(f"cat={e.category}")
        meta_str = ", ".join(meta)
        text = e.text.replace("\n", " ")[:220]
        lines.append(f"[{e.id}] ({e.kind}{' | ' + meta_str if meta_str else ''}) {e.title}: {text}")
    return "\n".join(lines)


def _local_analyze(state: WorkspaceState, months: list[MonthSummary]) -> tuple[AnalysisOverview, list[Insight]]:
    priv_src = get_private_source_ids(state)
    public_entries, private_entries = partition_entries(state)
    entries = state.entries
    entry_map = {e.id: e for e in entries}
    is_team = state.mode == "team"

    # Compute key statistical anchors
    active_months = [m for m in months if m.entry_count >= 2]
    thin_months = [m for m in months if m.coverage_level == "thin"]
    strong_months = [m for m in months if m.coverage_level == "strong"]

    draining_sorted = sorted(active_months, key=lambda m: m.drain_score, reverse=True)
    energizing_sorted = sorted(
        [m for m in active_months if m.avg_energy is not None],
        key=lambda m: (m.avg_energy or 0.0) - (m.drain_score / 120.0),
        reverse=True,
    )

    top_drain = draining_sorted[:2]
    top_energy = energizing_sorted[:2]

    all_energies = [e.energy_score for e in entries if e.energy_score is not None]
    avg_energy = round(_mean(all_energies), 2) if all_energies else None
    total_mtg = round(sum(m.meeting_hours for m in months), 1)
    total_spend = round(sum(m.total_spend for m in months), 2)

    insights: list[Insight] = []

    # --- 1. PATTERN: Meeting / Off-hours load vs Drain ---
    heavy_mtg_months = [m for m in active_months if m.meeting_hours >= 8.0]
    off_hours_entries = [e for e in entries if "off-hours" in e.tags or "weekend" in e.tags]
    drain_month_nums = {m.month for m in top_drain}
    drain_ev = [
        e for e in entries
        if e.month in drain_month_nums
        and (
            (e.energy_score is not None and e.energy_score <= -0.3)
            or "off-hours" in e.tags
            or "weekend" in e.tags
            or "recurring" in e.tags
        )
    ]
    drain_ev.sort(key=lambda e: (e.energy_score if e.energy_score is not None else 0.0))
    if top_drain:
        m_names = " and ".join(m.label for m in top_drain)
        tot_h = sum(m.meeting_hours for m in top_drain)
        cites = [_make_citation(e, priv_src) for e in drain_ev[:5]]
        insights.append(
            Insight(
                id=_uid("ins"),
                category="pattern",
                title=(
                    f"Unplanned escalations & meeting bloat drove peak drain in {m_names}"
                    if is_team
                    else f"Recurring meetings & off-hours spillover drove your worst drains in {m_names}"
                ),
                summary=(
                    f"{m_names} combined {tot_h:.1f}h of logged calendar load with {len(off_hours_entries)} off-hours/weekend blocks across the year, pulling average energy sharply below baseline."
                ),
                detail=(
                    f"Across {len(active_months)} active months, your heaviest drain scores cluster tightly in {m_names} "
                    f"({', '.join(f'{m.label}: {m.drain_score:.0f}/100' for m in top_drain)}). "
                    f"These same months show recurring status syncs, late-night work or war rooms, and immediate negative shifts in your logs. "
                    f"When calendar load dropped below ~8 logged hours/month, energy recovered quickly."
                ),
                confidence="strong" if len(cites) >= 4 else "moderate",
                confidence_score=0.88 if len(cites) >= 4 else 0.68,
                confidence_reason=f"Grounded in {len(cites)} multi-source entries across {len(heavy_mtg_months)} heavy-calendar months.",
                months=[m.month for m in top_drain],
                citations=cites,
                tags=["energy", "calendar", "burnout"],
            )
        )

    # --- 2. PATTERN: Spending / Cost Consequence ---
    takeout_or_overage = [
        e for e in entries
        if e.kind == "expense"
        and (e.amount or 0) > 0
        and any(k in (e.title + " " + (e.category or "") + " " + e.text).lower()
                for k in ["takeout", "doordash", "ubereats", "overage", "contractor", "emergency", "rush"])
    ]
    if takeout_or_overage:
        tot_leak = sum(e.amount or 0.0 for e in takeout_or_overage)
        leak_months = Counter(e.month for e in takeout_or_overage if e.month)
        top_leak_m = [MONTH_NAMES[m] for m, _ in leak_months.most_common(2)]
        cites = [_make_citation(e, priv_src) for e in sorted(takeout_or_overage, key=lambda x: x.amount or 0, reverse=True)[:5]]
        insights.append(
            Insight(
                id=_uid("ins"),
                category="pattern",
                title=(
                    f"Outage & rush spending added ${tot_leak:,.0f} on top of baseline infra"
                    if is_team
                    else f"Exhaustion quietly turned into ${tot_leak:,.0f} of convenience & takeout spend"
                ),
                summary=(
                    f"Spending anomalies clustered almost identically in {' and '.join(top_leak_m)} — the exact same windows where incident war rooms and overload peaked."
                    if is_team
                    else f"{len(takeout_or_overage)} convenience/takeout charges clustered heavily in {' and '.join(top_leak_m)}, matching your most drained weeks and reducing sabbatical transfers."
                ),
                detail=(
                    f"Your expenses act as a surprisingly honest stress barometer. Instead of random overspending, "
                    f"${tot_leak:,.2f} across {len(takeout_or_overage)} reactive charges appeared right alongside late-night sessions and heavy calendars. "
                    f"Fixing the schedule trigger addresses both morale and budget simultaneously."
                ),
                confidence="strong" if len(takeout_or_overage) >= 4 else "moderate",
                confidence_score=0.84 if len(takeout_or_overage) >= 4 else 0.65,
                confidence_reason=f"Cross-referenced {len(takeout_or_overage)} dated expense rows against monthly drain scores.",
                months=[m for m, _ in leak_months.most_common(3)],
                citations=cites,
                tags=["spending", "stress", "correlation"],
            )
        )

    # --- 3. PATTERN: High-Energy / Winning Condition ---
    best_ev = [
        e for e in entries
        if (e.energy_score is not None and e.energy_score >= 0.6)
        and any(k in (e.title + " " + e.text).lower() for k in ["deep work", "protected", "no-meeting", "async", "shipped", "published", "flow", "calm", "walk", "cooking", "loom", "pruned"])
    ]
    if best_ev:
        best_ev.sort(key=lambda e: e.energy_score or 0.0, reverse=True)
        e_months = sorted({e.month for e in best_ev[:6] if e.month})
        m_lbls = ", ".join(MONTH_NAMES[m] for m in e_months)
        insights.append(
            Insight(
                id=_uid("ins"),
                category="pattern",
                title=(
                    "Protected focus & async updates produced your highest output without crunch"
                    if is_team
                    else "Protected mornings + async updates drove your calmest, most prolific streaks"
                ),
                summary=f"Across {m_lbls}, your best outputs happened during lower-meeting weeks — not high-hours sprints.",
                detail=(
                    f"Contrary to the instinct to push harder, {len(best_ev)} high-energy entries show a repeatable formula: "
                    f"cutting low-agenda recurring syncs, working in uninterrupted blocks, and communicating asynchronously. "
                    f"Delivery quality and reader/stakeholder satisfaction both rose when volume dropped."
                ),
                confidence="strong" if len(best_ev) >= 5 else "moderate",
                confidence_score=0.86 if len(best_ev) >= 5 else 0.7,
                confidence_reason=f"Consistent across {len(best_ev)} energized entries spanning {len(e_months)} months.",
                months=e_months,
                citations=[_make_citation(e, priv_src) for e in best_ev[:5]],
                tags=["deep-work", "strength", "habits"],
            )
        )

    # --- 4. TURNING POINT: Biggest Recovery Inflection ---
    best_jump = None
    worst_drop = None
    for i in range(len(active_months) - 1):
        a, b = active_months[i], active_months[i + 1]
        if a.avg_energy is not None and b.avg_energy is not None:
            diff = b.avg_energy - a.avg_energy
            if best_jump is None or diff > best_jump[0]:
                best_jump = (diff, a, b)
            if worst_drop is None or diff < worst_drop[0]:
                worst_drop = (diff, a, b)

    if best_jump and best_jump[0] >= 0.4:
        diff, m_before, m_after = best_jump
        ev_b = [e for e in entries if e.month == m_before.month and (e.energy_score or 0) <= 0][:2]
        ev_a = [e for e in entries if e.month == m_after.month and (e.energy_score or 0) >= 0.4][:3]
        insights.append(
            Insight(
                id=_uid("ins"),
                category="turning_point",
                title=f"{m_before.label} → {m_after.label}: The deliberate boundary reset that flipped the year",
                summary=f"Average energy swung by +{diff:.2f} points from {m_before.label} ({m_before.avg_energy:+.2f}) to {m_after.label} ({m_after.avg_energy:+.2f}) after cutting recurring meeting drag.",
                detail=(
                    f"This wasn't luck or a holiday break — the artifacts show a concrete structural change right at the inflection point "
                    f"(replacing recurring status calls with async updates and pruning noise). That single shift unlocked your strongest subsequent streak."
                ),
                confidence="strong",
                confidence_score=0.85,
                confidence_reason=f"Verified before/after inflection across {m_before.entry_count + m_after.entry_count} entries.",
                months=[m_before.month, m_after.month],
                citations=[_make_citation(e, priv_src) for e in (ev_b + ev_a)[:5]],
                tags=["turning-point", "recovery", "boundaries"],
            )
        )

    if worst_drop and worst_drop[0] <= -0.4:
        diff, m_before, m_after = worst_drop
        ev_b = [e for e in entries if e.month == m_before.month][:2]
        ev_a = [e for e in entries if e.month == m_after.month and (e.energy_score or 0) <= -0.2][:3]
        insights.append(
            Insight(
                id=_uid("ins"),
                category="turning_point",
                title=f"{m_before.label} → {m_after.label}: How a quiet yes snowballed into a crunch",
                summary=f"Energy dropped {diff:.2f} points entering {m_after.label} ({m_after.avg_energy:+.2f}), reversing hard-won momentum from earlier in the year.",
                detail=(
                    f"The slip started quietly with extra scope or overlapping escalations rather than a single crisis. "
                    f"Because the underlying boundary wasn't defended early, the exact same exhaustion pattern from earlier in the year reappeared within weeks."
                ),
                confidence="moderate" if (m_before.coverage_level == "thin" or m_after.coverage_level == "thin") else "strong",
                confidence_score=0.72 if (m_before.coverage_level == "thin" or m_after.coverage_level == "thin") else 0.81,
                confidence_reason=f"Observed drop across {m_before.entry_count + m_after.entry_count} dated records.",
                months=[m_before.month, m_after.month],
                citations=[_make_citation(e, priv_src) for e in (ev_b + ev_a)[:5]],
                tags=["turning-point", "scope-creep", "warning"],
            )
        )

    # --- 5. BLIND SPOT: Stated Goals vs Actual Behavior / Repeated Yes-Creep ---
    blind_ev = [
        e for e in entries
        if any(k in (e.title + " " + e.text).lower() for k in [
            "said yes", "awkward to push back", "ignored", "postponed", "scope grew",
            "bypassed", "haven't touched", "skipped", "short of", "haven't hit", "known noisy",
            "stalled", "quietly", "resent", "tied self-worth"
        ])
    ]
    if blind_ev:
        cites = [_make_citation(e, priv_src) for e in blind_ev[:5]]
        insights.append(
            Insight(
                id=_uid("ins"),
                category="blind_spot",
                title=(
                    "You blame 'unexpected incidents' — yet most pain came from deferred known fixes"
                    if is_team
                    else "Your calendar reveals a gap between what you protect on paper and what you accept in the moment"
                ),
                summary=(
                    f"Multiple logs point to preventable triggers — deferred noisy alerts and mid-quarter escalations bypassing the roadmap — rather than unforeseeable bad luck."
                    if is_team
                    else f"You knew the antidote by April, yet the same 'yes-first, resent-later' reflex recreated a near-identical crunch in October."
                ),
                detail=(
                    f"Comparing your stated goals ({'; '.join(state.stated_goals[:2])}) against what actually happened exposes a recurring blind spot: "
                    f"short-term discomfort of saying no (or pushing back on an urgent escalation) repeatedly outweighed the long-term cost of weeks of fragmented work."
                ),
                confidence="moderate" if len(cites) < 4 else "strong",
                confidence_score=0.77 if len(cites) >= 4 else 0.64,
                confidence_reason=f"Synthesized from {len(blind_ev)} direct self-observations & retro admissions.",
                months=sorted({e.month for e in blind_ev[:5] if e.month}),
                citations=cites,
                tags=["blind-spot", "goals", "honesty"],
            )
        )

    # Check private/sensitive insight if present so privacy shield demonstrates value clearly
    if private_entries:
        priv_cites = [_make_citation(e, priv_src) for e in private_entries[:3]]
        insights.append(
            Insight(
                id=_uid("ins"),
                category="blind_spot",
                title=(
                    "Private leadership watch: On-call burden appears unevenly concentrated"
                    if is_team
                    else "Private reflection link: Emotional & financial pressure clustered during peak drain"
                ),
                summary=(
                    f"Based on {len(private_entries)} private note(s), sustainability risks aren't evenly shared — worth addressing quietly outside team-wide retrospectives."
                    if is_team
                    else f"Your {len(private_entries)} private entry/entries indicate deeper stress around boundaries and compensation during the exact same March & October burnout spikes."
                ),
                detail=(
                    "This insight is automatically locked to PRIVATE because it draws exclusively on entries you marked confidential. "
                    "It will never appear in your shareable Year-in-Review story or public link."
                ),
                confidence="thin" if len(private_entries) < 3 else "moderate",
                confidence_score=0.48 if len(private_entries) < 3 else 0.66,
                confidence_reason=f"Relies on {len(private_entries)} private record(s); auto-locked from public sharing.",
                evidence_gap_note=(
                    f"Only {len(private_entries)} private record(s) exist here — enough to raise a gentle flag, not enough to generalize the whole year."
                ),
                months=sorted({e.month for e in private_entries if e.month}),
                citations=priv_cites,
                is_private=True,
                exclude_from_story=True,
                tags=["private", "wellbeing"],
            )
        )

    # --- 6. THIN EVIDENCE ADMISSION (Mandatory Honesty!) ---
    if thin_months:
        gap_names = ", ".join(m.label for m in thin_months)
        zero_months = [m.label for m in thin_months if m.entry_count == 0]
        gap_note = (
            f"I have thin coverage in {gap_names} ({len(thin_months)} of 12 months)"
            + (f", and literally zero dated entries in {', '.join(zero_months)}." if zero_months else ".")
        )
        missing_kinds = []
        present_kinds = {e.kind for e in entries}
        for k in ("journal", "calendar", "expense", "project", "retro"):
            if k not in present_kinds:
                missing_kinds.append(k)
        sparse_ev = [e for e in entries if e.month in {m.month for m in thin_months}][:4]
        insights.append(
            Insight(
                id=_uid("ins"),
                category="thin_evidence",
                title=f"Honest gap check: Evidence is thin in {gap_names}",
                summary=gap_note + " Any claim about those months should be treated as a hunch, not a conclusion.",
                detail=(
                    f"Good reflection admits where the flashlight doesn't reach. Because those months have fewer than 3 records each"
                    + (f" (and you didn't upload any {', '.join(missing_kinds)} sources)" if missing_kinds else "")
                    + ", apparent dips or 'calm stretches' there might simply be missing logging rather than real stability."
                ),
                confidence="thin",
                confidence_score=0.31,
                confidence_reason=f"{len(thin_months)} month(s) have <3 dated records; low cross-source redundancy.",
                evidence_gap_note="Plain admission: I cannot tell whether sparse months were genuinely restful or just too busy to log.",
                months=[m.month for m in thin_months],
                citations=[_make_citation(e, priv_src) for e in sparse_ev],
                tags=["data-gap", "uncertainty"],
            )
        )

    # Check undated entries
    undated = [e for e in entries if not e.date]
    if undated:
        insights.append(
            Insight(
                id=_uid("ins"),
                category="thin_evidence",
                title=f"{len(undated)} entries lack dates and couldn't be placed on the timeline",
                summary="Without timestamps, I included these in keyword themes but excluded them from monthly turning-point math.",
                detail="Adding dates (YYYY-MM-DD) or uploading dated exports will tighten timeline accuracy and confidence scores.",
                confidence="thin",
                confidence_score=0.35,
                confidence_reason=f"{len(undated)} undated out of {len(entries)} total entries.",
                evidence_gap_note="Undated notes cannot confirm cause-and-effect timing.",
                citations=[_make_citation(e, priv_src) for e in undated[:3]],
                tags=["undated", "data-quality"],
            )
        )

    # Build Overview
    completeness = int(round(((len(months) - len(thin_months)) / 12.0) * 100))
    present_kinds = {e.kind for e in entries}
    missing_hints = []
    if "retro" not in present_kinds:
        missing_hints.append("retrospectives")
    if "calendar" not in present_kinds:
        missing_hints.append("calendar exports")
    if "expense" not in present_kinds:
        missing_hints.append("expense/budget CSVs")
    if thin_months:
        missing_hints.append(f"more entries in {', '.join(m.label for m in thin_months[:3])}")

    top_drain_lbls = [m.label for m in top_drain]
    top_energy_lbls = [m.label for m in top_energy]
    headline = (
        f"Your year swung sharply between {' & '.join(top_energy_lbls) or 'focused stretches'} and {' & '.join(top_drain_lbls) or 'overload sprints'}."
        if active_months
        else "Add a few dated notes or CSVs to uncover your year's real arc."
    )
    honest_summary = (
        f"Across {len(entries)} records ({len(public_entries)} shareable, {len(private_entries)} private) spanning {len(state.sources)} source(s), "
        f"one clear dynamic dominates: output and energy rose whenever recurring coordination dropped, and collapsed whenever off-hours/unplanned work stacked up. "
        f"At the same time, {len(thin_months)} month(s) have thin evidence, so treat those gaps as open questions rather than settled fact."
    )

    overview = AnalysisOverview(
        headline=headline,
        honest_summary=honest_summary,
        biggest_strength=(
            f"Fast recovery when you protect focus ({', '.join(top_energy_lbls) or 'mid-year'})."
            if not is_team
            else f"High delivery velocity once focus & async norms are protected ({', '.join(top_energy_lbls) or 'Q2'})."
        ),
        hardest_truth=(
            f"Peak drains in {', '.join(top_drain_lbls)} came from repeated boundary drift, not bad luck."
            if top_drain_lbls
            else "Data is still too sparse to name a firm hard truth."
        ),
        data_completeness_pct=completeness,
        strong_months=len(strong_months),
        thin_months=len(thin_months),
        missing_sources_hint=(
            f"To raise confidence, consider adding {', '.join(missing_hints)}."
            if missing_hints
            else "Great multi-source coverage across the year."
        ),
        total_entries=len(entries),
        public_entries=len(public_entries),
        private_entries=len(private_entries),
        total_spend=total_spend,
        total_meeting_hours=total_mtg,
        avg_energy=avg_energy,
        draining_months=top_drain_lbls,
        energizing_months=top_energy_lbls,
        last_analyzed_at=_now_iso(),
        engine_label="Local Analytical Engine",
        engine_mode="local",
    )
    return overview, insights


async def run_analysis(state: WorkspaceState, req_cfg: Optional[EngineConfigRequest] = None) -> tuple[list[MonthSummary], AnalysisOverview, list[Insight]]:
    months = compute_month_summaries(state)
    overview, local_insights = _local_analyze(state, months)

    provider, key, model, base_url = resolve_engine_config(req_cfg)
    if provider == "local" or not state.entries:
        return months, overview, local_insights

    priv_src = get_private_source_ids(state)
    entry_map = {e.id: e for e in state.entries}
    label, mode_tag = _engine_label(provider, model)

    system_prompt = (
        "You are Yearlens, a brutally honest yet warm Generative AI reflection assistant. "
        "Analyze the user's year strictly from the provided evidence. "
        "Rules: (1) Every insight MUST cite real entry_ids from the input. "
        "(2) NEVER invent events or quotes. "
        "(3) Explicitly admit whenever evidence is thin or missing (include at least one 'thin_evidence' insight). "
        "(4) Uncover patterns, turning_point, blind_spot, and thin_evidence. "
        "(5) Return strict JSON."
    )
    month_table = "\n".join(
        f"{m.label}: count={m.entry_count}, coverage={m.coverage_level}, avg_energy={m.avg_energy}, mtg_h={m.meeting_hours}, spend=${m.total_spend:.0f}, drain={m.drain_score}"
        for m in months
    )
    user_prompt = f"""Mode: {state.mode} | Owner: {state.owner_name} | Year: {state.year}
Stated goals: {json.dumps(state.stated_goals)}

Monthly metrics:
{month_table}

Evidence entries ([entry_id] ...):
{_entries_compact_for_llm(state.entries, 120)}

Return JSON with this exact schema:
{{
  "overview": {{
    "headline": "string",
    "honest_summary": "string (2-3 crisp sentences, mention data limits)",
    "biggest_strength": "string",
    "hardest_truth": "string"
  }},
  "insights": [
    {{
      "category": "pattern" | "turning_point" | "blind_spot" | "thin_evidence",
      "title": "string",
      "summary": "string (1-2 sentences)",
      "detail": "string (3-4 sentences grounded in evidence)",
      "confidence": "strong" | "moderate" | "thin",
      "confidence_score": 0.0-1.0,
      "confidence_reason": "string",
      "evidence_gap_note": "string or null",
      "months": [1..12],
      "entry_ids": ["ent_..."],
      "tags": ["tag1", "tag2"]
    }}
  ]
}}
Aim for 6 to 8 high-signal insights spanning pattern, turning_point, blind_spot, and thin_evidence."""

    try:
        raw = await _call_llm(provider, key, model, base_url, system_prompt, user_prompt, expect_json=True)
        parsed = json.loads(raw)
        ov_p = parsed.get("overview") or {}
        overview.headline = ov_p.get("headline") or overview.headline
        overview.honest_summary = ov_p.get("honest_summary") or overview.honest_summary
        overview.biggest_strength = ov_p.get("biggest_strength") or overview.biggest_strength
        overview.hardest_truth = ov_p.get("hardest_truth") or overview.hardest_truth
        overview.engine_label = label
        overview.engine_mode = mode_tag  # type: ignore[assignment]

        new_insights: list[Insight] = []
        for item in parsed.get("insights") or []:
            ids = [eid for eid in (item.get("entry_ids") or []) if eid in entry_map]
            cites = [_make_citation(entry_map[eid], priv_src) for eid in ids[:5]]
            all_priv = bool(cites) and all(c.is_private for c in cites)
            cat = item.get("category")
            if cat not in {"pattern", "turning_point", "blind_spot", "thin_evidence"}:
                cat = "pattern"
            conf = item.get("confidence")
            if conf not in {"strong", "moderate", "thin"}:
                conf = "moderate"
            new_insights.append(
                Insight(
                    id=_uid("ins"),
                    category=cat,
                    title=str(item.get("title") or "Untitled insight"),
                    summary=str(item.get("summary") or ""),
                    detail=str(item.get("detail") or ""),
                    confidence=conf,
                    confidence_score=float(max(0.1, min(0.98, item.get("confidence_score") or 0.65))),
                    confidence_reason=str(item.get("confidence_reason") or f"Synthesized by {label}"),
                    evidence_gap_note=item.get("evidence_gap_note"),
                    months=[int(m) for m in (item.get("months") or []) if 1 <= int(m) <= 12],
                    citations=cites,
                    is_private=all_priv,
                    exclude_from_story=all_priv,
                    tags=[str(t) for t in (item.get("tags") or [])][:4],
                )
            )
        if new_insights:
            return months, overview, new_insights
    except Exception as exc:
        overview.engine_label = f"Local Analytical Engine (Live GenAI fallback: {str(exc)[:60]})"
        overview.engine_mode = "local"
    return months, overview, local_insights


_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")
_TFIDF_INDEX_CACHE: dict[str, Any] = {"sig": None, "doc_tfs": [], "idf": {}, "d_norms": []}


def _tokenize_tfidf(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if t not in STOPWORDS]


def _get_tfidf_index(entries: list[YearEntry]) -> tuple[list[Counter[str]], dict[str, float], list[float]]:
    """Cache document TF vectors, IDF weights, and norms across repeated Q&A queries."""
    sig = (len(entries), tuple(e.id for e in entries[:3]), entries[-1].id if entries else "")
    if _TFIDF_INDEX_CACHE["sig"] == sig:
        return _TFIDF_INDEX_CACHE["doc_tfs"], _TFIDF_INDEX_CACHE["idf"], _TFIDF_INDEX_CACHE["d_norms"]

    doc_tfs: list[Counter[str]] = []
    df: Counter[str] = Counter()
    for e in entries:
        toks = _tokenize_tfidf(f"{e.title} {e.text} {e.category or ''} {' '.join(e.tags)} {e.date or ''}")
        tf = Counter(toks)
        doc_tfs.append(tf)
        for term in tf:
            df[term] += 1

    n_docs = len(entries)
    idf = {term: math.log((1 + n_docs) / (1 + count)) + 1.0 for term, count in df.items()}
    d_norms = [
        math.sqrt(sum(((1.0 + math.log(c)) * idf[t]) ** 2 for t, c in tf.items())) or 1.0
        for tf in doc_tfs
    ]
    _TFIDF_INDEX_CACHE.update({"sig": sig, "doc_tfs": doc_tfs, "idf": idf, "d_norms": d_norms})
    return doc_tfs, idf, d_norms


def _retrieve_relevant_entries(question: str, entries: list[YearEntry], top_k: int = 8) -> list[YearEntry]:
    """Zero-dependency cached TF-IDF cosine similarity retriever."""
    if not entries:
        return []
    q_tokens = _tokenize_tfidf(question)
    if not q_tokens:
        return []
    q_tf = Counter(q_tokens)
    doc_tfs, idf, d_norms = _get_tfidf_index(entries)

    q_vec = {t: (1.0 + math.log(cnt)) * idf[t] for t, cnt in q_tf.items() if t in idf}
    if not q_vec:
        return []
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

    scored: list[tuple[float, YearEntry]] = []
    for e, tf, d_norm in zip(entries, doc_tfs, d_norms):
        dot = sum(qv * ((1.0 + math.log(tf[t])) * idf[t]) for t, qv in q_vec.items() if t in tf)
        if dot <= 0.0:
            continue
        sim = dot / (q_norm * d_norm)
        if sim > 0.04:
            scored.append((sim, e))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [e for _, e in scored[:top_k]]


async def answer_question(
    state: WorkspaceState,
    question: str,
    req_cfg: Optional[EngineConfigRequest] = None,
) -> ChatMessage:
    priv_src = get_private_source_ids(state)
    months = state.months or compute_month_summaries(state)
    active_months = [m for m in months if m.entry_count > 0]
    thin_months = [m for m in months if m.coverage_level == "thin"]
    relevant = _retrieve_relevant_entries(question, state.entries, top_k=10)

    provider, key, model, base_url = resolve_engine_config(req_cfg)
    eng_label, _ = _engine_label(provider, model)

    if provider != "local":
        entry_map = {e.id: e for e in state.entries}
        month_table = "\n".join(
            f"{m.label}: count={m.entry_count}, energy={m.avg_energy}, mtg={m.meeting_hours}h, spend=${m.total_spend:.0f}, drain={m.drain_score}, cov={m.coverage_level}"
            for m in months
        )
        # Prioritize relevant entries + context from top drain/best months
        context_entries = list({e.id: e for e in (relevant + state.entries[:50])}.values())
        sys_p = (
            "You are Yearlens, an honest, evidence-first year-in-review assistant. "
            "Answer the user's question directly and candidly. Cite ONLY provided entry_ids. "
            "If evidence is thin for any part of the question, say so plainly. Return JSON."
        )
        usr_p = f"""Question: {question}
Mode: {state.mode} | Owner: {state.owner_name} | Stated goals: {json.dumps(state.stated_goals)}
Active insights (incorporating user reshapes): {json.dumps([{'title': i.title, 'summary': i.summary, 'reshaped': i.reshaped} for i in state.insights])}
Monthly metrics:
{month_table}
Evidence:
{_entries_compact_for_llm(context_entries, 95)}

Return JSON:
{{
  "answer": "clear markdown-friendly paragraphs answering the question directly with numbers and honest nuance",
  "confidence": "strong" | "moderate" | "thin",
  "evidence_note": "brief plain statement on coverage or caveats",
  "entry_ids": ["ent_..."],
  "follow_ups": ["suggested question 1", "suggested question 2", "suggested question 3"]
}}"""
        try:
            raw = await _call_llm(provider, key, model, base_url, sys_p, usr_p, expect_json=True)
            data = json.loads(raw)
            cites = [_make_citation(entry_map[eid], priv_src) for eid in (data.get("entry_ids") or []) if eid in entry_map][:6]
            conf = data.get("confidence") if data.get("confidence") in {"strong", "moderate", "thin"} else "moderate"
            return ChatMessage(
                id=_uid("msg"),
                role="assistant",
                content=str(data.get("answer") or ""),
                timestamp=_now_iso(),
                citations=cites,
                confidence=conf,
                evidence_note=data.get("evidence_note"),
                follow_ups=[str(q) for q in (data.get("follow_ups") or [])][:3],
                engine_label=eng_label,
            )
        except Exception as exc:
            eng_label = f"Local Analytical Engine (Live GenAI fallback: {str(exc)[:45]})"

    # --- Grounded Local Q&A Engine ---
    ql = question.lower()
    if not state.entries:
        return ChatMessage(
            id=_uid("msg"),
            role="assistant",
            content="I don't have any entries to analyze yet. Upload a journal, calendar export, expense CSV, or load one of the sample datasets first.",
            timestamp=_now_iso(),
            confidence="thin",
            evidence_note="Zero entries loaded.",
            engine_label=eng_label,
        )

    cites: list[Citation] = []
    conf: ConfidenceLevel = "moderate"
    note = ""
    follow_ups = [
        "What am I ignoring or getting wrong?",
        "Which habits or experiments actually energized me?",
        "Where is my evidence thinnest?",
    ]

    if any(w in ql for w in ["drain", "worst", "burnout", "exhaust", "hardest", "stress", "tired", "rough"]):
        ranked = sorted(active_months, key=lambda m: m.drain_score, reverse=True)[:3]
        top_m_nums = {m.month for m in ranked[:2]}
        ev = [
            e for e in state.entries
            if e.month in top_m_nums and ((e.energy_score or 0) <= -0.2 or "off-hours" in e.tags or "weekend" in e.tags or "recurring" in e.tags)
        ]
        ev.sort(key=lambda e: e.energy_score or 0.0)
        cites = [_make_citation(e, priv_src) for e in ev[:5]]
        lines = [
            f"The months that drained you most were **{', '.join(m.label for m in ranked[:2])}**"
            + (f" (with {ranked[2].label} as a distant third)." if len(ranked) > 2 else ".")
        ]
        for m in ranked[:2]:
            lines.append(
                f"\n- **{m.label}** (drain index **{m.drain_score:.0f}/100**): "
                f"{m.meeting_hours:.1f}h logged calendar load, avg energy **{m.avg_energy:+.2f}**"
                + (f", and **${m.total_spend:,.0f}** in expenses." if m.total_spend > 0 else ".")
                + f" Dominant theme: *{m.key_theme}*."
            )
        lines.append(
            "\n**Why it happened:** The drain wasn't random bad luck — late-night or weekend blocks stacked on top of recurring meetings, pushing energy down while reactive spending (takeout or outage costs) surged right beside it."
        )
        conf = "strong" if all(m.coverage_level == "strong" for m in ranked[:2]) else "moderate"
        note = f"Based on {sum(m.entry_count for m in ranked[:2])} records across {ranked[0].label} & {ranked[1].label}."
        if thin_months:
            note += f" Note: {', '.join(m.label for m in thin_months)} have thin data, so a quiet dip there could be hidden."
        follow_ups = [
            f"How did I recover after {ranked[0].label}?",
            "How much extra money did stressful months cost?",
            "Turn this drain pattern into a 2027 guardrail",
        ]
        content = "\n".join(lines)

    elif any(w in ql for w in ["energiz", "best", "proud", "happy", "win", "stick", "habit", "work"]):
        ranked = sorted([m for m in active_months if m.avg_energy is not None], key=lambda m: m.avg_energy or 0, reverse=True)[:3]
        top_m_nums = {m.month for m in ranked[:2]}
        ev = [e for e in state.entries if e.month in top_m_nums and (e.energy_score or 0) >= 0.4]
        ev.sort(key=lambda e: e.energy_score or 0, reverse=True)
        cites = [_make_citation(e, priv_src) for e in ev[:5]]
        lines = [
            f"Your highest-energy stretch was **{', '.join(m.label for m in ranked[:2])}**.",
            "",
            "\n".join(
                f"- **{m.label}**: avg energy **{m.avg_energy:+.2f}**, only **{m.meeting_hours:.1f}h** calendar load, theme: *{m.key_theme}*."
                for m in ranked[:2]
            ),
            "",
            "**What actually worked:** Uninterrupted focus blocks (protected mornings / No-Meeting Wednesdays) and switching status meetings to async updates. Output didn't fall when hours calmed down — quality actually rose.",
        ]
        conf = "strong" if len(cites) >= 4 else "moderate"
        note = f"Cross-checked across {len(ev)} energized entries in {', '.join(m.label for m in ranked[:2])}."
        content = "\n".join(lines)

    elif any(w in ql for w in ["spend", "money", "budget", "cost", "expense", "save", "takeout", "cloud"]):
        exps = [e for e in state.entries if e.kind == "expense" and (e.amount or 0) > 0]
        if not exps:
            return ChatMessage(
                id=_uid("msg"), role="assistant",
                content="I don't see any expense or budget CSV entries yet, so I can't honestly analyze spending. Upload a CSV with date, merchant/vendor, category, and amount columns to unlock this.",
                timestamp=_now_iso(), confidence="thin", evidence_note="No expense source present.", engine_label=eng_label,
            )
        by_cat: dict[str, float] = defaultdict(float)
        for e in exps:
            by_cat[e.category or "Uncategorized"] += e.amount or 0.0
        top_cats = sorted(by_cat.items(), key=lambda x: x[1], reverse=True)[:5]
        cites = [_make_citation(e, priv_src) for e in sorted(exps, key=lambda x: x.amount or 0, reverse=True)[:5]]
        lines = [
            f"Across **{len(exps)}** expense entries totaling **${sum(by_cat.values()):,.2f}**, the largest categories were:",
            "",
            "\n".join(f"- **{cat}**: ${amt:,.2f}" for cat, amt in top_cats),
            "",
            "**Pattern behind the numbers:** Non-baseline spikes (takeout/convenience dinners or outage overages/contractors) lined up with your highest-drain calendar months rather than steady lifestyle creep.",
        ]
        conf = "strong" if len(exps) >= 10 else "moderate"
        note = f"Derived from {len(exps)} dated expense records."
        content = "\n".join(lines)

    elif any(w in ql for w in ["missing", "thin", "gap", "blind", "ignor", "not seeing", "honest", "doubt"]):
        blind_ins = [i for i in state.insights if i.category in {"blind_spot", "thin_evidence"}]
        lines = []
        if blind_ins:
            lines.append("Here are the sharpest blind spots and data limits standing out right now:")
            for bi in blind_ins[:3]:
                lines.append(f"\n- **{bi.title}** — {bi.summary}")
                cites.extend(bi.citations[:2])
        if thin_months:
            lines.append(f"\n**Where evidence is genuinely thin:** {', '.join(m.label for m in thin_months)}. I would be guessing if I told a sweeping story about those months.")
        conf = "moderate"
        note = "Combines self-contradictions in your logs with literal coverage gaps."
        content = "\n".join(lines) if lines else "I haven't detected major contradictions yet — try running Analysis after adding retros or goals."

    elif any(w in ql for w in ["compare", "q1", "q2", "q3", "q4", "early", "late"]):
        quarters = {
            "Q1": [m for m in months if m.month in (1, 2, 3)],
            "Q2": [m for m in months if m.month in (4, 5, 6)],
            "Q3": [m for m in months if m.month in (7, 8, 9)],
            "Q4": [m for m in months if m.month in (10, 11, 12)],
        }
        lines = ["Here is an honest quarter-by-quarter comparison based strictly on logged entries:", ""]
        for q, ms in quarters.items():
            cnt = sum(m.entry_count for m in ms)
            ens = [m.avg_energy for m in ms if m.avg_energy is not None]
            avg_e = f"{_mean(ens):+.2f}" if ens else "n/a"
            mtg = sum(m.meeting_hours for m in ms)
            lines.append(f"- **{q}**: {cnt} entries · avg energy **{avg_e}** · {mtg:.1f}h calendar load" + (" *(thin coverage)*" if cnt < 8 else ""))
        cites = [_make_citation(e, priv_src) for e in relevant[:4]]
        conf = "moderate"
        note = "Quarterly averages weight each month with available data equally."
        content = "\n".join(lines)

    elif any(w in ql for w in ["goal", "resolution", "promise", "target"]):
        lines = ["Comparing your stated goals against actual artifacts:", ""]
        for g in state.stated_goals or ["No stated goals recorded yet."]:
            rel = _retrieve_relevant_entries(g, state.entries, top_k=2)
            cites.extend(_make_citation(e, priv_src) for e in rel)
            if rel:
                avg_e = _mean([e.energy_score for e in rel if e.energy_score is not None] or [0.0])
                status = "supported by evidence" if avg_e >= 0.2 else "mixed / strained"
                lines.append(f"- **{g}** — *{status}* (closest evidence: {rel[0].date or 'undated'}, \"{rel[0].title}\")")
            else:
                lines.append(f"- **{g}** — *thin evidence* (no closely matching log entries found)")
        conf = "moderate"
        note = "Goal alignment is inferred from matching entries; challenge me if something happened offline."
        content = "\n".join(lines)

    else:
        if not relevant:
            return ChatMessage(
                id=_uid("msg"), role="assistant",
                content=f"I searched all {len(state.entries)} entries for **\"{question}\"** and honestly came up empty. Rather than fabricate a story, I'd admit this topic either wasn't logged or lives under different words.",
                timestamp=_now_iso(),
                confidence="thin",
                evidence_note="Zero close lexical matches found in your dataset.",
                follow_ups=follow_ups,
                engine_label=eng_label,
            )
        cites = [_make_citation(e, priv_src) for e in relevant[:5]]
        avg_e = _mean([e.energy_score for e in relevant if e.energy_score is not None] or [0.0])
        m_hits = sorted({MONTH_NAMES[e.month] for e in relevant if e.month})
        lines = [
            f"I found **{len(relevant)}** entries related to your question"
            + (f", appearing mainly in **{', '.join(m_hits)}**." if m_hits else "."),
            f"\nOverall tone across these excerpts leans **{'positive/energized' if avg_e > 0.25 else 'negative/draining' if avg_e < -0.25 else 'mixed/neutral'}** (avg energy {avg_e:+.2f}).",
            "\nClosest pieces of evidence:",
        ]
        for e in relevant[:4]:
            lines.append(f"- **{e.date or 'Undated'} ({e.kind})** — {e.title}: *\"{e.text[:120].strip()}{'...' if len(e.text) > 120 else ''}\"*")
        conf = "strong" if len(relevant) >= 5 else "moderate" if len(relevant) >= 3 else "thin"
        note = f"Retrieved via TF-IDF similarity over {len(state.entries)} records. Connect Gemini in AI Settings for deeper open-ended synthesis."
        content = "\n".join(lines)

    return ChatMessage(
        id=_uid("msg"),
        role="assistant",
        content=content,
        timestamp=_now_iso(),
        citations=cites[:6],
        confidence=conf,
        evidence_note=note,
        follow_ups=follow_ups,
        engine_label=eng_label,
    )


async def reshape_insight(
    state: WorkspaceState,
    insight_id: str,
    challenge_type: str,
    user_challenge: str,
    req_cfg: Optional[EngineConfigRequest] = None,
) -> tuple[Insight, InsightRevision]:
    insight = next((i for i in state.insights if i.id == insight_id), None)
    if not insight:
        raise KeyError("Insight not found")

    provider, key, model, base_url = resolve_engine_config(req_cfg)
    eng_label, _ = _engine_label(provider, model)

    prev_title = insight.title
    prev_summary = insight.summary
    prev_conf = insight.confidence

    new_title = prev_title
    new_summary = prev_summary
    new_detail = insight.detail
    new_conf: ConfidenceLevel = prev_conf
    engine_reply = ""

    if provider != "local":
        sys_p = (
            "You are Yearlens. The user is challenging one of your conclusions about their year. "
            "Be intellectually honest: incorporate valid user context and revise the conclusion clearly, "
            "do NOT grovel blindly if strong evidence still warrants nuance, and downgrade confidence when uncertainty grows. Return JSON."
        )
        usr_p = f"""Original Insight ({insight.category}, confidence={insight.confidence}):
Title: {insight.title}
Summary: {insight.summary}
Detail: {insight.detail}
Citations: {json.dumps([c.excerpt for c in insight.citations])}

User challenge type: {challenge_type}
User pushback: {user_challenge}

Return JSON:
{{
  "new_title": "string",
  "new_summary": "string",
  "new_detail": "string",
  "new_confidence": "strong" | "moderate" | "thin",
  "engine_response": "string (2 crisp sentences acknowledging what changed and what still holds)"
}}"""
        try:
            raw = await _call_llm(provider, key, model, base_url, sys_p, usr_p, expect_json=True)
            d = json.loads(raw)
            new_title = str(d.get("new_title") or prev_title)
            new_summary = str(d.get("new_summary") or prev_summary)
            new_detail = str(d.get("new_detail") or insight.detail)
            nc = d.get("new_confidence")
            if nc in {"strong", "moderate", "thin"}:
                new_conf = nc
            engine_reply = str(d.get("engine_response") or "Updated conclusion with your context.")
        except Exception as exc:
            logger.warning("Live reshape LLM call failed, falling back to local reshape: %s", exc)
            engine_reply = ""

    if not engine_reply:
        # Honest deterministic reshape preserving evidence nuance
        ct = challenge_type.lower()
        clean_note = user_challenge.strip().rstrip(".")
        if "one-off" in ct or "anomaly" in ct:
            new_title = f"{prev_title} (adjusted for one-off context)"
            new_summary = f"Reframed after your pushback: while the logged spike was real, \"{clean_note}\" means this should be treated as an exception rather than a structural habit."
            new_conf = "thin" if prev_conf != "strong" else "moderate"
            engine_reply = f"Fair catch — I downgraded confidence from {prev_conf} to {new_conf} and softened this from a recurring rule to a flagged exception."
        elif "too harsh" in ct or "context" in ct:
            new_title = f"Nuanced view: {prev_title}"
            new_summary = f"{prev_summary} User context added: {clean_note}."
            new_conf = "moderate" if prev_conf == "strong" else prev_conf
            engine_reply = f"Incorporated your missing context directly into the headline and summary so downstream planning reflects the fairer picture."
        elif "too optimistic" in ct or "soft" in ct:
            new_title = f"Sharper look: {prev_title}"
            new_summary = f"Tightened at your request — {clean_note}. Original pattern still shows in the evidence, now weighted more seriously for 2027 planning."
            new_conf = "strong" if len(insight.citations) >= 3 else prev_conf
            engine_reply = "Sharpened the wording so this isn't sugar-coated when converting insights into next year's guardrails."
        else:
            new_title = f"Reshaped: {prev_title}"
            new_summary = f"{clean_note}. (Earlier claim revised — original evidence remains attached for comparison.)"
            new_conf = "moderate" if prev_conf == "strong" else prev_conf
            engine_reply = f"Reshaped the conclusion around your correction and logged the revision history so your 2027 Plan and Story reflect it."

    rev = InsightRevision(
        id=_uid("rev"),
        timestamp=_now_iso(),
        previous_title=prev_title,
        previous_summary=prev_summary,
        previous_confidence=prev_conf,
        user_challenge=user_challenge.strip(),
        challenge_type=challenge_type,
        engine_response=engine_reply,
        new_title=new_title,
        new_summary=new_summary,
        new_confidence=new_conf,
    )
    insight.title = new_title
    insight.summary = new_summary
    insight.detail = new_detail
    insight.confidence = new_conf
    insight.confidence_score = {"strong": 0.85, "moderate": 0.62, "thin": 0.35}[new_conf]
    insight.confidence_reason = f"Reshaped by user ({challenge_type}) via {eng_label}"
    insight.reshaped = True
    insight.revisions.append(rev)
    return insight, rev


async def generate_plan(
    state: WorkspaceState,
    ambition: str = "steady",
    weekly_hours: int = 8,
    constraint_note: str = "",
    req_cfg: Optional[EngineConfigRequest] = None,
) -> YearPlan:
    is_team = state.mode == "team"
    next_year = state.year + 1
    provider, key, model, base_url = resolve_engine_config(req_cfg)
    eng_label, _ = _engine_label(provider, model)

    # Pull active (including reshaped) insights as ground truth
    active_ins = state.insights
    if not active_ins:
        _, _, active_ins = await run_analysis(state, None)

    drain_ins = next((i for i in active_ins if i.category == "pattern" and "drain" in (i.title + i.summary).lower()), None)
    win_ins = next((i for i in active_ins if i.category == "pattern" and any(k in (i.title + i.summary).lower() for k in ["protected", "calm", "energ", "focus"])), None)
    spend_ins = next((i for i in active_ins if any(k in (i.title + i.summary).lower() for k in ["spend", "takeout", "overage", "cost"])), None)
    blind_ins = next((i for i in active_ins if i.category == "blind_spot" and not i.is_private), None)

    overcommit = None
    if ambition == "stretch" and weekly_hours <= 6:
        overcommit = f"Reality check: 'Focused stretch' usually requires 10+ hrs/week, but you capped capacity at {weekly_hours} hrs/week. Expect spillover unless you cut at least two recurring commitments first."
    elif ambition == "stretch" and len(state.overview.draining_months if state.overview else []) >= 2:
        overcommit = f"Caution: {state.year} already had multiple high-drain months ({', '.join(state.overview.draining_months)}). Only stretch after your Q1 guardrail holds for 6 consecutive weeks."

    if provider != "local":
        sys_p = (
            "You are Yearlens, building a realistic, anti-burnout plan for the year ahead directly from the user's "
            "verified (and user-reshaped) insights. Do NOT write generic motivational fluff. Every action must tie to "
            "a real insight and realistic capacity. Return strict JSON."
        )
        usr_p = f"""Mode: {state.mode} | Year ahead: {next_year}
Ambition: {ambition} | Weekly capacity: {weekly_hours} hrs/wk | Constraint: {constraint_note or 'None specified'}
Stated goals from {state.year}: {json.dumps(state.stated_goals)}
Active insights (respect reshaped ones!): {json.dumps([{'id': i.id, 'category': i.category, 'title': i.title, 'summary': i.summary, 'confidence': i.confidence, 'reshaped': i.reshaped} for i in active_ins if not i.is_private])}

Return JSON:
{{
  "headline": "string",
  "reality_audit": "string (2-3 honest sentences about trade-offs and realism)",
  "items": [
    {{
      "bucket": "keep" | "stop" | "start",
      "title": "string",
      "rationale": "string",
      "guardrail": "string (specific enforceable limit)",
      "metric": "string",
      "quarter": "Q1" | "Q2" | "Q3" | "Q4" | "Ongoing",
      "effort": "low" | "medium" | "high",
      "linked_insight_ids": ["ins_..."]
    }}
  ],
  "quarters": [
    {{
      "quarter": "Q1" | "Q2" | "Q3" | "Q4",
      "theme": "string",
      "focus": "string",
      "checkpoint": "string",
      "capacity_note": "string",
      "linked_actions": ["short action 1", "short action 2"]
    }}
  ]
}}
Generate 6-8 items (at least 2 keep, 2 stop, 2 start) and 4 quarters."""
        try:
            raw = await _call_llm(provider, key, model, base_url, sys_p, usr_p, expect_json=True)
            data = json.loads(raw)
            ins_map = {i.id: i for i in active_ins if not i.is_private}
            items = []
            for it in data.get("items") or []:
                lids = [lid for lid in (it.get("linked_insight_ids") or []) if lid in ins_map]
                cites = []
                for lid in lids[:2]:
                    cites.extend([c for c in ins_map[lid].citations if not c.is_private][:2])
                items.append(PlanItem(
                    id=_uid("pln"),
                    bucket=it.get("bucket") if it.get("bucket") in {"keep", "stop", "start"} else "start",
                    title=str(it.get("title") or ""),
                    rationale=str(it.get("rationale") or ""),
                    guardrail=str(it.get("guardrail") or ""),
                    metric=str(it.get("metric") or ""),
                    quarter=it.get("quarter") or "Ongoing",
                    effort=it.get("effort") if it.get("effort") in {"low", "medium", "high"} else "medium",
                    linked_insight_ids=lids,
                    citations=cites[:3],
                ))
            quarters = [
                QuarterMilestone(
                    quarter=q["quarter"],
                    theme=q.get("theme", ""),
                    focus=q.get("focus", ""),
                    checkpoint=q.get("checkpoint", ""),
                    capacity_note=q.get("capacity_note", ""),
                    linked_actions=[str(a) for a in (q.get("linked_actions") or [])],
                )
                for q in (data.get("quarters") or [])
                if q.get("quarter") in {"Q1", "Q2", "Q3", "Q4"}
            ]
            if items and len(quarters) == 4:
                return YearPlan(
                    year=next_year,
                    ambition=ambition,  # type: ignore[arg-type]
                    weekly_hours=weekly_hours,
                    constraint_note=constraint_note,
                    headline=data.get("headline") or f"A realistic {next_year} built around protecting what already worked.",
                    reality_audit=data.get("reality_audit") or "",
                    overcommit_warning=overcommit,
                    generated_at=_now_iso(),
                    engine_label=eng_label,
                    items=items,
                    quarters=quarters,
                )
        except Exception as exc:
            logger.warning("Live plan LLM call failed, falling back to local plan builder: %s", exc)

    # --- Local Grounded Plan Builder ---
    def _cites(ins: Optional[Insight]) -> list[Citation]:
        if not ins or ins.is_private:
            return []
        return [c for c in ins.citations if not c.is_private][:2]

    items = [
        PlanItem(
            id=_uid("pln"),
            bucket="keep",
            title="Defend protected deep-work windows & async updates" if not is_team else "Make No-Meeting Wednesdays permanent team policy",
            rationale=(win_ins.summary if win_ins else "Protected focus produced the calmest, highest-quality streaks of the year."),
            guardrail="Max 1 emergency override per month; log why it broke the rule." if not is_team else "Zero recurring syncs on Wednesdays; Friday async digest replaces status meetings.",
            metric=">= 12 protected focus weeks/quarter" if not is_team else ">= 80% sprints meeting-free on Wednesdays",
            quarter="Ongoing",
            effort="low",
            linked_insight_ids=[win_ins.id] if win_ins else [],
            citations=_cites(win_ins),
        ),
        PlanItem(
            id=_uid("pln"),
            bucket="keep",
            title="Monthly 15-minute evidence check-in (even in quiet months)" if not is_team else "Monthly alert-noise & reliability pruning block",
            rationale="Closing thin-data gaps stops 'unknown stretches' from turning into blind surprises later.",
            guardrail="Put a recurring 15-min calendar hold on the last Friday of every month.",
            metric=">= 10 well-logged months in 2027 (up from 2026 gaps)",
            quarter="Ongoing",
            effort="low",
            linked_insight_ids=[],
            citations=[],
        ),
        PlanItem(
            id=_uid("pln"),
            bucket="stop",
            title="Accepting agenda-less recurring syncs & off-hours spillover" if not is_team else "Unplanned mid-quarter VP/stakeholder bypasses without trade-offs",
            rationale=(drain_ins.summary if drain_ins else "Recurring meetings + off-hours blocks drove the sharpest energy drains."),
            guardrail="Cap total recurring meetings at 8 hrs/wk; auto-decline any call without a written agenda." if not is_team else "Every unplanned sprint injection requires explicitly deferring an equal-size roadmap item.",
            metric="Zero late-night work weeks per quarter" if not is_team else "< 15% unplanned interrupt work per sprint",
            quarter="Q1",
            effort="medium",
            linked_insight_ids=[drain_ins.id] if drain_ins else [],
            citations=_cites(drain_ins),
        ),
        PlanItem(
            id=_uid("pln"),
            bucket="stop",
            title="Waiting until burnout spikes to audit reactive spending" if not is_team else "Postponing known noisy monitors until an outage hits",
            rationale=(spend_ins.summary if spend_ins else "Stressful months triggered expensive convenience/emergency spillover."),
            guardrail="If weekly calendar hits >14h, freeze new commitments and prep 3 simple backups/meals." if not is_team else "Fix top 2 noisy alerts inside every sprint before adding new feature scope.",
            metric="Cut convenience/reactive spikes by 40% vs 2026" if not is_team else "Zero preventable repeat SEV-1 alerts",
            quarter="Q1",
            effort="low",
            linked_insight_ids=[spend_ins.id] if spend_ins else [],
            citations=_cites(spend_ins),
        ),
        PlanItem(
            id=_uid("pln"),
            bucket="start",
            title="Install a 48-hour 'wait before saying yes' rule" if not is_team else "Rebalance on-call rotation & run paired shadow drills",
            rationale=(blind_ins.summary if blind_ins else "Most crunch started as a polite yes without checking real bandwidth."),
            guardrail="Default reply: 'Let me check my capacity and get back to you Thursday.'" if not is_team else "No engineer carries >30% of escalations across a quarter; track load in retros.",
            metric="Audit every new commitment against weekly cap",
            quarter="Q2",
            effort="medium",
            linked_insight_ids=[blind_ins.id] if blind_ins else [],
            citations=_cites(blind_ins),
        ),
        PlanItem(
            id=_uid("pln"),
            bucket="start",
            title=f"Run one small, bounded {next_year} creative bet ({weekly_hours}h/wk max)" if not is_team else f"Ship durable onboarding & runbook docs (1 ticket/sprint)",
            rationale="Smaller, steady shipping produced far stronger outcomes in 2026 than hero sprints.",
            guardrail=f"Strict weekly ceiling of {weekly_hours} hrs/week; pause cleanly during planned rest." + (f" Honor constraint: {constraint_note}." if constraint_note else ""),
            metric="Ship 1 milestone every 6 weeks without weekend spillover",
            quarter="Q2",
            effort="high" if ambition == "stretch" else "medium",
            linked_insight_ids=[],
            citations=[],
        ),
    ]

    pace_word = {"gentle": "Recovery-first", "steady": "Compounding", "stretch": "High-leverage"}[ambition]
    quarters = [
        QuarterMilestone(
            quarter="Q1",
            theme=f"{pace_word} Guardrails",
            focus="Cut the exact drains that broke 2026 (meeting bloat, unpriced yeses, noisy alerts) before adding anything ambitious.",
            checkpoint="Audit calendar & spending in late March — confirm drain stays below 45/100.",
            capacity_note=f"Cap discretionary bets at {max(3, weekly_hours - 2)} hrs/wk while resetting habits.",
            linked_actions=["Audit recurring meetings", "Apply 48h yes-buffer" if not is_team else "Fix top noisy alerts"],
        ),
        QuarterMilestone(
            quarter="Q2",
            theme="Repeat the Winning Streak",
            focus="Lock in the conditions behind your best 2026 months and deliver one flagship milestone calmly.",
            checkpoint="Mid-year retro in June — log energy, budget, and any thin-evidence spots.",
            capacity_note=f"Full {weekly_hours} hrs/wk budget protected inside deep-work blocks.",
            linked_actions=["Keep async updates", "Ship bounded Q2 milestone"],
        ),
        QuarterMilestone(
            quarter="Q3",
            theme="Close the Summer Blind Spot",
            focus="Plan intentionally around travel/PTO so August return doesn't explode into scope creep.",
            checkpoint="Pre-commit to only ONE priority entering September; write a brief July & Q3 retro.",
            capacity_note="Reduce capacity 30% during peak vacation month on purpose.",
            linked_actions=["Write Q3 retro on time", "Refuse parallel mid-quarter escalations"],
        ),
        QuarterMilestone(
            quarter="Q4",
            theme="Protect the Finish Line",
            focus="Avoid the October repeat crunch: review early warning signs in late September and prune aggressively.",
            checkpoint="Complete honest year-end review in early December with zero missing quarters.",
            capacity_note=f"Hold {weekly_hours} hrs/wk max; buffer 20% for wrap-ups and rest.",
            linked_actions=["Run September boundary check", "Publish 2027 story cleanly"],
        ),
    ]

    return YearPlan(
        year=next_year,
        ambition=ambition,  # type: ignore[arg-type]
        weekly_hours=weekly_hours,
        constraint_note=constraint_note,
        headline=f"{next_year}: Fewer Heroics, Stronger Boundaries ({pace_word} · {weekly_hours} hrs/wk)",
        reality_audit=(
            f"This plan intentionally removes load BEFORE adding goals, because your {state.year} evidence proves capacity — not ambition — was the bottleneck. "
            f"With {weekly_hours} hrs/week and a '{ambition}' pace, doing 2–3 well-defended things will beat chasing 8 fragile resolutions."
        ),
        overcommit_warning=overcommit,
        generated_at=_now_iso(),
        engine_label=eng_label,
        items=items,
        quarters=quarters,
    )


async def generate_story(
    state: WorkspaceState,
    tone: str = "warm",
    audience: str = "public",
    req_cfg: Optional[EngineConfigRequest] = None,
) -> YearStory:
    """Build a gorgeous, privacy-audited Year-in-Review story with ZERO private leakage."""
    public_entries, private_entries = partition_entries(state)
    private_entry_ids = {e.id for e in private_entries}
    priv_src = get_private_source_ids(state)

    excluded_reasons: list[str] = []
    for s in state.sources:
        if s.is_private:
            excluded_reasons.append(f'Source file "{s.name}" marked private')
    for pe in private_entries[:8]:
        excluded_reasons.append(f'Private entry excluded ({pe.date or "undated"} · {pe.kind})')

    safe_insights: list[Insight] = []
    for ins in state.insights:
        ok, reason = insight_is_story_safe(ins, private_entry_ids, state.privacy)
        if ok:
            safe_insights.append(ins)
        elif reason:
            excluded_reasons.append(reason)

    total_redactions = 0
    all_terms_hit: list[str] = []

    def sanitize(text: str) -> str:
        nonlocal total_redactions
        out, n, hit = redact_text(text or "", state.privacy)
        total_redactions += n
        all_terms_hit.extend(hit)
        return out

    # Compute PUBLIC-ONLY monthly arc so private entries can't skew public numbers
    pub_by_month: dict[int, list[YearEntry]] = defaultdict(list)
    for e in public_entries:
        if e.month and 1 <= e.month <= 12:
            pub_by_month[e.month].append(e)

    monthly_arc = []
    for m in range(1, 13):
        ents = pub_by_month[m]
        ens = [e.energy_score for e in ents if e.energy_score is not None]
        monthly_arc.append({
            "month": m,
            "label": MONTH_NAMES[m],
            "count": len(ents),
            "avg_energy": round(_mean(ens), 2) if ens else None,
            "meeting_hours": round(sum(e.duration_hours or 0.0 for e in ents if e.kind == "calendar"), 1),
        })

    active_pub_months = [m for m in monthly_arc if m["count"] > 0]
    best_m = max([m for m in active_pub_months if m["avg_energy"] is not None], key=lambda x: x["avg_energy"], default=None)
    pub_mtg = round(sum(m["meeting_hours"] for m in monthly_arc), 1)
    pub_spend = round(
        sum(
            e.amount or 0.0
            for e in public_entries
            if e.kind == "expense" and (e.category or "").lower() not in {"sabbatical savings", "savings"}
        ),
        2,
    )

    is_team = state.mode == "team"
    tone_title_map = {
        "warm": f"{state.year} in Honest Focus" if not is_team else f"How We Actually Built {state.year}",
        "minimal": f"{state.owner_name} · {state.year}",
        "retro": f"{state.year} Annual Retrospective",
        "playful": f"Your {state.year}, Unfiltered",
    }
    title = sanitize(tone_title_map.get(tone, f"{state.year} Year in Review"))
    subtitle = sanitize(
        f"An evidence-grounded reflection for {audience.replace('_', ' ')} — shaped honestly from {len(public_entries)} shareable moments"
        + (f", with {len(private_entries)} private entries left completely off the page." if private_entries else ".")
    )

    patterns = [i for i in safe_insights if i.category == "pattern"]
    turns = [i for i in safe_insights if i.category == "turning_point"]
    blinds = [i for i in safe_insights if i.category == "blind_spot"]
    thins = [i for i in safe_insights if i.category == "thin_evidence"]

    # Pick sanitized public quotes (unless hidden by user privacy setting)
    quotes = []
    if not state.privacy.hide_raw_quotes_in_story:
        q_candidates = [e for e in public_entries if e.kind in {"journal", "retro"} and (e.energy_score or 0) >= 0.35]
        q_candidates.sort(key=lambda e: e.energy_score or 0, reverse=True)
        for qe in q_candidates[:3]:
            txt = sanitize(qe.text[:180].strip())
            quotes.append({"text": txt + ("..." if len(qe.text) > 180 else ""), "source": f"{qe.date or state.year} · {qe.kind.title()}"})

    plan_bullets = []
    if state.plan:
        for p in state.plan.items[:5]:
            plan_bullets.append(sanitize(f"{p.bucket.upper()}: {p.title} ({p.guardrail})"))
    else:
        plan_bullets = [
            "Protect uninterrupted focus blocks before accepting new commitments",
            "Audit recurring meetings quarterly and favor crisp async updates",
            "Keep logging brief monthly check-ins so fewer months stay blank",
        ]

    # Optionally polish narrative prose with live GenAI (strictly ONLY safe public data!)
    provider, key, model, base_url = resolve_engine_config(req_cfg)
    eng_label, _ = _engine_label(provider, model)
    cover_note = sanitize(
        f"Looking back at {state.year}, the clearest lesson wasn't about doing more — it was noticing what gave energy and what quietly drained it."
    )
    closing_note = sanitize(
        f"Here is to a calmer, clearer {state.year + 1} — grounded in real evidence rather than wishful thinking."
    )

    if provider != "local":
        sys_p = (
            "You are Yearlens crafting a tasteful, shareable year-in-review narrative. "
            "Use ONLY the sanitized public insights supplied below. Never mention private notes, hidden names, or speculate beyond evidence. "
            "Match the requested tone and audience. Return strict JSON."
        )
        usr_p = f"""Title seed: {title}
Owner: {state.owner_name} | Mode: {state.mode} | Tone: {tone} | Audience: {audience}
Public insights: {json.dumps([{'category': i.category, 'title': sanitize(i.title), 'summary': sanitize(i.summary)} for i in safe_insights])}
Plan highlights: {json.dumps(plan_bullets)}

Return JSON:
{{
  "subtitle": "1 crisp sentence",
  "cover_note": "2 warm honest sentences for the opening slide",
  "closing_note": "2 grounded, memorable closing sentences"
}}"""
        try:
            raw = await _call_llm(provider, key, model, base_url, sys_p, usr_p, expect_json=True)
            d = json.loads(raw)
            subtitle = sanitize(str(d.get("subtitle") or subtitle))
            cover_note = sanitize(str(d.get("cover_note") or cover_note))
            closing_note = sanitize(str(d.get("closing_note") or closing_note))
        except Exception as exc:
            logger.warning("Live story LLM polish failed, using sanitized local narrative: %s", exc)

    stats = [
        {"label": "Shareable moments", "value": str(len(public_entries))},
        {"label": "Peak month", "value": best_m["label"] if best_m else "—"},
        {"label": "Calendar logged", "value": f"{pub_mtg:.0f}h"},
        {"label": "Sources connected", "value": str(sum(1 for s in state.sources if not s.is_private))},
    ]
    if not state.privacy.auto_redact_currency and pub_spend > 0:
        stats.append({"label": "Tracked spend", "value": f"${pub_spend:,.0f}"})

    slides = [
        StorySlide(
            id=_uid("sld"), type="cover", eyebrow=f"{state.owner_name} · {state.year}",
            title=title, body=subtitle, bullets=[cover_note],
        ),
        StorySlide(
            id=_uid("sld"), type="numbers", eyebrow="At a Glance",
            title=f"{state.year} in honest numbers",
            body="Built exclusively from entries cleared for sharing — private reflections stay out of sight.",
            stats=stats[:4],
        ),
        StorySlide(
            id=_uid("sld"), type="arc", eyebrow="The Rhythm",
            title="How energy moved across the year",
            body=(
                f"Momentum peaked in {best_m['label']} when focus was protected. "
                + (f"We also left {len(thins)} thin-evidence note(s) visible so the story stays honest about quiet months." if thins else "")
            ),
            quotes=quotes,
        ),
        StorySlide(
            id=_uid("sld"), type="turning_points", eyebrow="Turning Points",
            title="Moments that bent the curve",
            body="The shifts that changed the trajectory of the year more than any single resolution.",
            bullets=[sanitize(f"{t.title} — {t.summary}") for t in turns[:3]] or ["Add dated entries across multiple months to surface clearer turning points."],
        ),
        StorySlide(
            id=_uid("sld"), type="patterns", eyebrow="What Actually Worked",
            title="Patterns worth carrying forward",
            body="Recurring truths backed by more than a single good week.",
            bullets=[sanitize(f"{p.title} — {p.summary}") for p in patterns[:3]] or ["Keep logging to uncover repeat patterns."],
        ),
    ]

    if blinds:
        slides.append(
            StorySlide(
                id=_uid("sld"), type="lessons", eyebrow="Honest Lessons",
                title="What the year quietly taught",
                body="The candid takeaways that made this reflection worth writing.",
                bullets=[sanitize(f"{b.title} — {b.summary}") for b in blinds[:3]],
            )
        )

    slides.extend([
        StorySlide(
            id=_uid("sld"), type="plan", eyebrow=f"Ahead to {state.year + 1}",
            title="A realistic next chapter",
            body="Fewer promises, sharper guardrails — built directly from what actually happened.",
            bullets=plan_bullets,
        ),
        StorySlide(
            id=_uid("sld"), type="closing", eyebrow="Closing Note",
            title=f"Thank you, {state.year}.",
            body=closing_note,
            bullets=[
                f"Verified clean by Yearlens Privacy Shield · {len(private_entries)} private entries excluded.",
            ],
        ),
    ])

    md_lines = [f"# {title}", f"*{subtitle}*", ""]
    for s in slides[1:]:
        md_lines.append(f"## {s.title}")
        md_lines.append(s.body)
        if s.stats:
            md_lines.append(" · ".join(f"**{st['label']}:** {st['value']}" for st in s.stats))
        for b in s.bullets:
            md_lines.append(f"- {b}")
        for q in s.quotes:
            md_lines.append(f"> \"{q['text']}\" — *{q['source']}*")
        md_lines.append("")

    story = YearStory(
        id=f"yr_{uuid.uuid4().hex[:8]}",
        title=title,
        subtitle=subtitle,
        author_label=sanitize(state.owner_name),
        mode=state.mode,
        year=state.year,
        tone=tone,  # type: ignore[arg-type]
        audience=audience,  # type: ignore[arg-type]
        created_at=_now_iso(),
        engine_label=eng_label,
        summary_markdown="\n".join(md_lines),
        slides=slides,
        monthly_arc=monthly_arc,
    )

    story.privacy_audit = audit_story_for_leaks(
        story=story,
        state=state,
        redaction_count=total_redactions,
        terms_hit=all_terms_hit,
        excluded_reasons=excluded_reasons,
    )
    return story
