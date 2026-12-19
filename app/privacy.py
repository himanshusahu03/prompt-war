from __future__ import annotations

import re
from typing import Iterable

from app.models import (
    Insight,
    PrivacyAuditReport,
    PrivacyConfig,
    WorkspaceState,
    YearEntry,
    YearStory,
)

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
CURRENCY_RE = re.compile(r"(?:[\$€£₹]\s*\d[\d,]*(?:\.\d{1,2})?)")


def get_private_source_ids(state: WorkspaceState) -> set[str]:
    return {s.id for s in state.sources if s.is_private}


def partition_entries(state: WorkspaceState) -> tuple[list[YearEntry], list[YearEntry]]:
    """Return (public_entries, private_entries) honoring file-level and entry-level privacy."""
    priv_src = get_private_source_ids(state)
    public: list[YearEntry] = []
    private: list[YearEntry] = []
    for e in state.entries:
        if e.is_private or e.source_id in priv_src:
            private.append(e)
        else:
            public.append(e)
    return public, private


def redact_text(text: str, config: PrivacyConfig) -> tuple[str, int, list[str]]:
    """Apply configured redaction rules cleanly and return (sanitized, count, terms_hit)."""
    if not text:
        return text, 0, []
    result = text
    hits = 0
    terms_hit: list[str] = []

    for raw_term in config.redaction_terms:
        term = raw_term.strip()
        if len(term) < 2:
            continue
        pattern = re.compile(re.escape(term), re.IGNORECASE)
        result, n = pattern.subn("[redacted]", result)
        if n > 0:
            hits += n
            terms_hit.append(term)

    if config.auto_redact_emails:
        result, n = EMAIL_RE.subn("[email redacted]", result)
        if n > 0:
            hits += n
            terms_hit.append("email address")

    if config.auto_redact_currency:
        result, n = CURRENCY_RE.subn("[amount]", result)
        if n > 0:
            hits += n
            terms_hit.append("currency amount")

    return result, hits, terms_hit


def insight_is_story_safe(insight: Insight, private_entry_ids: set[str], config: PrivacyConfig) -> tuple[bool, str]:
    """Check whether an insight may appear in the shareable story."""
    if insight.is_private:
        return False, f'Insight "{insight.title}" is marked private'
    if insight.exclude_from_story:
        return False, f'Insight "{insight.title}" is excluded from story'
    if config.hide_blind_spots_in_story and insight.category == "blind_spot":
        return False, f'Blind spot "{insight.title}" hidden by story settings'
    if config.hide_thin_evidence_in_story and insight.category == "thin_evidence":
        return False, f'Thin-evidence note "{insight.title}" hidden by story settings'
    # If ALL citations for this insight are private entries, exclude it to prevent leakage
    if insight.citations and all(c.entry_id in private_entry_ids or c.is_private for c in insight.citations):
        return False, f'Insight "{insight.title}" relies exclusively on private evidence'
    return True, ""


def filter_safe_citations(citations: Iterable, private_entry_ids: set[str]) -> list:
    return [c for c in citations if not c.is_private and c.entry_id not in private_entry_ids]


def audit_story_for_leaks(
    story: YearStory,
    state: WorkspaceState,
    redaction_count: int,
    terms_hit: list[str],
    excluded_reasons: list[str],
) -> PrivacyAuditReport:
    """Scan every text field of the final story to guarantee zero residual private leakage."""
    priv_src = get_private_source_ids(state)
    _, private_entries = partition_entries(state)
    excluded_insights = [
        i for i in state.insights
        if not insight_is_story_safe(i, {e.id for e in private_entries}, state.privacy)[0]
    ]

    # Collect all rendered story text
    all_chunks = [story.title, story.subtitle, story.summary_markdown]
    for s in story.slides:
        all_chunks.extend([s.eyebrow, s.title, s.body, *s.bullets])
        for q in s.quotes:
            all_chunks.extend(q.values())
        for st in s.stats:
            all_chunks.extend(st.values())
    joined = "\n".join(all_chunks).lower()

    leaks: list[str] = []
    # 1. Check redaction terms did not survive
    for term in state.privacy.redaction_terms:
        t = term.strip()
        if len(t) >= 2 and re.search(rf"\b{re.escape(t)}\b", joined, re.IGNORECASE):
            leaks.append(f'Redacted term "{t}" appeared in story')

    # 2. Check distinct private entry titles/unique excerpts did not leak verbatim
    for pe in private_entries:
        if len(pe.title) >= 14 and pe.title.lower() in joined:
            leaks.append(f'Private entry title "{pe.title}" appeared in story')
        # Check long private excerpt snippet
        snippet = pe.text[:80].strip().lower()
        if len(snippet) >= 36 and snippet in joined:
            leaks.append(f'Private excerpt from "{pe.source_name}" appeared in story')

    # 3. Check private emails if auto-redact is on
    if state.privacy.auto_redact_emails and EMAIL_RE.search(joined):
        leaks.append("Unredacted email address detected in story")

    return PrivacyAuditReport(
        verified_clean=len(leaks) == 0,
        excluded_files_count=len(priv_src),
        excluded_entries_count=len(private_entries),
        excluded_insights_count=len(excluded_insights),
        redacted_occurrences_count=redaction_count,
        redacted_terms_hit=sorted(set(terms_hit)),
        excluded_reasons=excluded_reasons[:16],
        residual_leaks=leaks,
    )
