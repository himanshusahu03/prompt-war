from __future__ import annotations

import csv
import io
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from dateutil import parser as date_parser

from app.models import SourceFile, SourceKind, YearEntry

MONTH_NAMES = [
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]

POSITIVE_WORDS = {
    "energized", "energizing", "flow", "proud", "calm", "clear", "rested", "great",
    "loved", "breakthrough", "shipped", "crisp", "focused", "grateful", "joy",
    "excited", "momentum", "aligned", "win", "relief", "sustainable", "strong",
    "connected", "creative", "smooth", "happy", "steady", "healthy", "refreshed",
    "peaceful", "achieved", "milestone", "celebrated", "clicked", "thriving",
    "uninterrupted", "deep", "solid", "recharged", "light", "confident", "good",
}

NEGATIVE_WORDS = {
    "drained", "draining", "exhausted", "burnout", "burned", "burnt", "overwhelmed",
    "tired", "anxious", "stressed", "stressful", "slog", "chaotic", "chaos",
    "scattered", "frustrated", "stuck", "blocked", "late", "sleepless", "insomnia",
    "dread", "dreading", "resentful", "headache", "tension", "churn", "context",
    "switching", "missed", "slipped", "delayed", "incident", "outage", "broken",
    "messy", "depleted", "foggy", "empty", "behind", "rushed", "regret", "heavy",
    "lonely", "unclear", "ambiguous", "painful", "rough", "bad", "worse", "worst",
    "fatigue", "fatigued", "crunch", "unfocused", "spiral", "spiraled", "conflict",
}

PRIVATE_MARKER_RE = re.compile(r"\[(?:private|confidential|personal-only|redact|secret)\]", re.IGNORECASE)
DATE_ISO_RE = re.compile(r"\b(20\d{2})[-/](0?[1-9]|1[0-2])[-/](0?[1-9]|[12]\d|3[01])\b")
DATE_TEXT_RE = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\s+(\d{1,2})(?:,?\s+(20\d{2}))?\b",
    re.IGNORECASE,
)


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def infer_source_kind(filename: str, sample_text: str = "") -> SourceKind:
    lower = (filename + " " + sample_text[:400]).lower()
    if any(k in lower for k in ["calendar", ".ics", "vevent", "dtstart", "meeting", "schedule"]):
        return "calendar"
    if any(k in lower for k in ["expense", "spend", "budget", "transaction", "bank", "invoice", "cost", "amount"]):
        return "expense"
    if any(k in lower for k in ["retro", "retrospective", "postmortem", "post-mortem", "what went well"]):
        return "retro"
    if any(k in lower for k in ["project", "sprint", "jira", "linear", "roadmap", "log", "milestone", "velocity", "incident"]):
        return "project"
    if any(k in lower for k in ["activity", "habit", "workout", "run", "sleep", "steps", "tracker"]):
        return "activity"
    if any(k in lower for k in ["journal", "diary", "note", "reflection", "morning page", "weekly review"]):
        return "journal"
    return "other"


def extract_date(text: str, default_year: int = 2026) -> Optional[str]:
    if not text:
        return None
    m_iso = DATE_ISO_RE.search(text)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        return f"{y:04d}-{mo:02d}-{d:02d}"
    m_txt = DATE_TEXT_RE.search(text)
    if m_txt:
        raw = f"{m_txt.group(1)} {m_txt.group(2)}, {m_txt.group(3) or default_year}"
        try:
            dt = date_parser.parse(raw)
            return dt.strftime("%Y-%m-%d")
        except Exception:
            pass
    try:
        dt = date_parser.parse(text[:32], fuzzy=False)
        if 2000 <= dt.year <= 2035:
            return dt.strftime("%Y-%m-%d")
    except Exception:
        pass
    return None


def month_from_date(date_str: Optional[str]) -> Optional[int]:
    if not date_str:
        return None
    try:
        return int(date_str.split("-")[1])
    except Exception:
        return None


def score_sentiment_and_energy(text: str) -> tuple[float, float]:
    """Compute lightweight grounded sentiment (-1..1) and energy (-2..2) scores."""
    tokens = re.findall(r"[a-z']+", text.lower())
    if not tokens:
        return 0.0, 0.0
    negations = {"not", "never", "no", "didn't", "wasn't", "isn't", "hardly", "without", "less"}
    pos = 0.0
    neg = 0.0
    for i, tok in enumerate(tokens):
        window = set(tokens[max(0, i - 2):i])
        negated = bool(window & negations)
        if tok in POSITIVE_WORDS:
            if negated:
                neg += 0.8
            else:
                pos += 1.0
        elif tok in NEGATIVE_WORDS:
            if negated:
                pos += 0.5
            else:
                neg += 1.0
    total = pos + neg
    if total == 0:
        return 0.0, 0.0
    sentiment = max(-1.0, min(1.0, (pos - neg) / max(2.5, total)))
    energy = max(-2.0, min(2.0, sentiment * 2.0))
    return round(sentiment, 2), round(energy, 2)


def _clean_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        s = str(val).strip().replace("$", "").replace("€", "").replace("£", "").replace("₹", "").replace(",", "")
        return float(s)
    except Exception:
        return None


def _parse_energy_override(val: Any) -> Optional[float]:
    f = _clean_float(val)
    if f is None:
        return None
    # Normalize 1..10 or 1..5 or -2..2
    if 0 <= f <= 10 and f > 2:
        return round((f - 5.5) / 2.25, 2)
    if -2 <= f <= 2:
        return round(f, 2)
    return None


def _is_sensitive_hint(text: str) -> bool:
    return bool(PRIVATE_MARKER_RE.search(text))


def _strip_private_marker(text: str) -> str:
    return PRIVATE_MARKER_RE.sub("", text).strip()


def _parse_csv(content: str, source: SourceFile, default_year: int) -> list[YearEntry]:
    entries: list[YearEntry] = []
    reader = csv.DictReader(io.StringIO(content.strip()))
    if not reader.fieldnames:
        return entries

    fields = {f.lower().strip(): f for f in reader.fieldnames if f}

    def pick(row: dict[str, Any], candidates: list[str]) -> Optional[str]:
        for c in candidates:
            for fl, orig in fields.items():
                if c in fl:
                    v = row.get(orig)
                    if v is not None and str(v).strip() != "":
                        return str(v).strip()
        return None

    for idx, row in enumerate(reader, start=2):
        date_raw = pick(row, ["date", "day", "timestamp", "created", "week", "month", "start"])
        date_str = extract_date(date_raw or "", default_year)
        title = pick(row, ["title", "name", "description", "summary", "event", "item", "project", "task", "merchant", "habit"])
        notes = pick(row, ["note", "notes", "comment", "detail", "reflection", "reason", "status", "outcome"])
        category = pick(row, ["category", "type", "bucket", "tag", "team", "label", "status"])
        amount = _clean_float(pick(row, ["amount", "cost", "spend", "price", "usd", "total", "budget", "value"]))
        duration = _clean_float(pick(row, ["duration", "hours", "hrs", "time_spent", "minutes"]))
        if duration is not None:
            # Heuristic: detect minutes column
            for fl in fields:
                if "minute" in fl and pick(row, ["minute"]):
                    duration = round(duration / 60.0, 2)
                    break

        energy_raw = pick(row, ["energy", "mood", "rating", "score", "morale", "vibe"])
        energy_val = _parse_energy_override(energy_raw)

        priv_raw = (pick(row, ["private", "confidential", "hidden"]) or "").lower()
        row_text_all = " | ".join(f"{k}: {v}" for k, v in row.items() if v is not None and str(v).strip())
        is_priv = priv_raw in {"true", "yes", "1", "y"} or _is_sensitive_hint(row_text_all) or source.is_private

        if not title:
            title = f"{source.kind.title()} entry (row #{idx})"
        text_parts = []
        if title:
            text_parts.append(title)
        if category:
            text_parts.append(f"Category: {category}")
        if amount is not None:
            text_parts.append(f"Amount: ${amount:,.2f}")
        if duration is not None:
            text_parts.append(f"Duration: {duration:.1f}h")
        if notes and notes != title:
            text_parts.append(notes)
        if not notes and len(row_text_all) > 0 and source.kind not in {"expense"}:
            text_parts.append(row_text_all[:360])

        full_text = _strip_private_marker(" — ".join(text_parts))
        sentiment, est_energy = score_sentiment_and_energy(f"{title} {notes or ''} {category or ''}")
        final_energy = energy_val if energy_val is not None else (est_energy if notes else None)

        tags = [t.strip().lower() for t in re.split(r"[,;]", category or "") if t.strip()][:4]

        entries.append(
            YearEntry(
                id=_uid("ent"),
                source_id=source.id,
                source_name=source.name,
                kind=source.kind,
                date=date_str,
                month=month_from_date(date_str),
                title=_strip_private_marker(title)[:120],
                text=full_text,
                amount=amount if source.kind == "expense" or "amount" in " ".join(fields.keys()) or "cost" in " ".join(fields.keys()) else None,
                duration_hours=duration,
                energy_score=final_energy,
                sentiment_score=sentiment,
                tags=tags,
                category=category,
                row_ref=f"row #{idx}",
                is_private=is_priv,
                metadata={k: str(v) for k, v in row.items() if v is not None and str(v).strip()},
            )
        )
    return entries


def _parse_ics_dt(raw: str) -> Optional[datetime]:
    val = raw.strip().replace("Z", "")
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M", "%Y%m%d"):
        try:
            return datetime.strptime(val[: len(fmt.replace("%Y", "2026").replace("%m", "01").replace("%d", "01").replace("%H", "00").replace("%M", "00").replace("%S", "00"))], fmt)
        except Exception:
            continue
    return None


def _parse_ics(content: str, source: SourceFile) -> list[YearEntry]:
    entries: list[YearEntry] = []
    # Unfold ICS folded lines
    unfolded = re.sub(r"\r?\n[ \t]", "", content)
    blocks = re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", unfolded, re.DOTALL | re.IGNORECASE)
    for idx, blk in enumerate(blocks, start=1):
        def get_field(name: str) -> Optional[str]:
            m = re.search(rf"^{name}(?:;[^:]*)?:(.*)$", blk, re.MULTILINE | re.IGNORECASE)
            return m.group(1).strip() if m else None

        summary = get_field("SUMMARY") or f"Calendar Event #{idx}"
        desc = get_field("DESCRIPTION") or ""
        dt_start_raw = get_field("DTSTART") or ""
        dt_end_raw = get_field("DTEND") or ""
        attendees = re.findall(r"^ATTENDEE", blk, re.MULTILINE | re.IGNORECASE)
        rrule = get_field("RRULE")

        dt_start = _parse_ics_dt(dt_start_raw)
        dt_end = _parse_ics_dt(dt_end_raw)
        duration = 1.0
        if dt_start and dt_end and dt_end >= dt_start:
            duration = round(max(0.25, (dt_end - dt_start).total_seconds() / 3600.0), 2)
        date_str = dt_start.strftime("%Y-%m-%d") if dt_start else None

        tags = []
        if rrule:
            tags.append("recurring")
        if dt_start and dt_start.weekday() >= 5:
            tags.append("weekend")
        if dt_start and (dt_start.hour >= 18 or dt_start.hour < 8):
            tags.append("off-hours")
        if len(attendees) >= 4:
            tags.append("group-meeting")

        body = f"{summary} ({duration:.1f}h)"
        if attendees:
            body += f" · {len(attendees)} attendees"
        if rrule:
            body += " · recurring"
        if desc:
            body += f" — {desc[:280]}"
        is_priv = _is_sensitive_hint(summary + " " + desc) or source.is_private
        sentiment, energy = score_sentiment_and_energy(summary + " " + desc)
        if "off-hours" in tags or "weekend" in tags:
            energy = min(energy, -0.6)

        entries.append(
            YearEntry(
                id=_uid("ent"),
                source_id=source.id,
                source_name=source.name,
                kind="calendar",
                date=date_str,
                month=dt_start.month if dt_start else None,
                title=_strip_private_marker(summary)[:120],
                text=_strip_private_marker(body),
                duration_hours=duration,
                energy_score=energy if (desc or "off-hours" in tags or "weekend" in tags) else None,
                sentiment_score=sentiment,
                tags=tags,
                category="Recurring" if rrule else "Event",
                row_ref=f"event #{idx}",
                is_private=is_priv,
                metadata={"attendees": len(attendees), "recurring": bool(rrule)},
            )
        )
    return entries


def _parse_json(content: str, source: SourceFile, default_year: int) -> list[YearEntry]:
    data = json.loads(content)
    items: list[Any]
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for key in ("entries", "items", "data", "events", "records", "logs"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
        else:
            items = [data]
    else:
        return []

    entries: list[YearEntry] = []
    for idx, item in enumerate(items, start=1):
        if isinstance(item, str):
            date_str = extract_date(item, default_year)
            s, e = score_sentiment_and_energy(item)
            entries.append(
                YearEntry(
                    id=_uid("ent"),
                    source_id=source.id,
                    source_name=source.name,
                    kind=source.kind,
                    date=date_str,
                    month=month_from_date(date_str),
                    title=item[:70],
                    text=_strip_private_marker(item),
                    sentiment_score=s,
                    energy_score=e,
                    row_ref=f"item #{idx}",
                    is_private=_is_sensitive_hint(item) or source.is_private,
                )
            )
        elif isinstance(item, dict):
            date_raw = str(item.get("date") or item.get("created_at") or item.get("timestamp") or "")
            date_str = extract_date(date_raw, default_year)
            title = str(item.get("title") or item.get("name") or item.get("summary") or f"Entry #{idx}")
            text = str(item.get("text") or item.get("body") or item.get("content") or item.get("notes") or json.dumps(item)[:320])
            amount = _clean_float(item.get("amount") or item.get("cost") or item.get("spend"))
            duration = _clean_float(item.get("duration_hours") or item.get("hours") or item.get("duration"))
            energy_override = _parse_energy_override(item.get("energy") or item.get("energy_score") or item.get("mood"))
            s, e = score_sentiment_and_energy(f"{title} {text}")
            is_priv = bool(item.get("is_private") or item.get("private")) or _is_sensitive_hint(f"{title} {text}") or source.is_private
            tags = item.get("tags") if isinstance(item.get("tags"), list) else []
            entries.append(
                YearEntry(
                    id=_uid("ent"),
                    source_id=source.id,
                    source_name=source.name,
                    kind=source.kind,
                    date=date_str,
                    month=month_from_date(date_str),
                    title=_strip_private_marker(title)[:120],
                    text=_strip_private_marker(text),
                    amount=amount,
                    duration_hours=duration,
                    energy_score=energy_override if energy_override is not None else e,
                    sentiment_score=s,
                    tags=[str(t).lower() for t in tags][:5],
                    category=str(item.get("category")) if item.get("category") else None,
                    row_ref=f"item #{idx}",
                    is_private=is_priv,
                )
            )
    return entries


def _parse_text_or_markdown(content: str, source: SourceFile, default_year: int) -> list[YearEntry]:
    entries: list[YearEntry] = []
    lines = content.splitlines()
    chunks: list[tuple[int, str, str]] = []
    current_start = 1
    current_title = ""
    current_lines: list[str] = []

    def flush():
        nonlocal current_lines, current_title, current_start
        body = "\n".join(current_lines).strip()
        if body or current_title:
            title = current_title.strip() or body.splitlines()[0][:80]
            chunks.append((current_start, title, body or title))
        current_lines = []
        current_title = ""

    for i, line in enumerate(lines, start=1):
        stripped = line.strip()
        if re.match(r"^#{1,3}\s+", stripped):
            flush()
            current_start = i
            current_title = re.sub(r"^#{1,3}\s+", "", stripped)
        elif stripped == "---":
            flush()
            current_start = i + 1
        elif re.match(r"^(20\d{2}[-/]\d{1,2}[-/]\d{1,2})\b", stripped) and not current_lines:
            current_start = i
            current_title = stripped
        elif stripped == "":
            if len("\n".join(current_lines)) >= 90 or (current_title and current_lines):
                flush()
                current_start = i + 1
        else:
            if not current_lines and not current_title:
                current_start = i
            current_lines.append(stripped)
    flush()

    for start_line, title, body in chunks:
        full = f"{title}\n{body}" if title not in body else body
        if len(full.strip()) < 6:
            continue
        date_str = extract_date(title, default_year) or extract_date(body[:180], default_year)
        is_priv = _is_sensitive_hint(full) or source.is_private
        sentiment, energy = score_sentiment_and_energy(full)
        tags = [t.lower() for t in re.findall(r"#([a-zA-Z][a-zA-Z0-9_-]{1,24})", full)][:5]
        entries.append(
            YearEntry(
                id=_uid("ent"),
                source_id=source.id,
                source_name=source.name,
                kind=source.kind,
                date=date_str,
                month=month_from_date(date_str),
                title=_strip_private_marker(title)[:120],
                text=_strip_private_marker(body),
                energy_score=energy,
                sentiment_score=sentiment,
                tags=tags,
                row_ref=f"line {start_line}",
                is_private=is_priv,
            )
        )
    return entries


def extract_text_from_binary(filename: str, raw_bytes: bytes) -> tuple[str, str]:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
                text = "\n\n".join((p.extract_text() or "") for p in pdf.pages)
            return text, "pdf"
        except Exception:
            from PyPDF2 import PdfReader
            reader = PdfReader(io.BytesIO(raw_bytes))
            text = "\n\n".join((p.extract_text() or "") for p in reader.pages)
            return text, "pdf"
    if lower.endswith(".docx"):
        import docx
        doc = docx.Document(io.BytesIO(raw_bytes))
        text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        return text, "docx"
    ext = lower.rsplit(".", 1)[-1] if "." in lower else "txt"
    return raw_bytes.decode("utf-8", errors="replace"), ext


def parse_source_content(
    filename: str,
    content: str,
    fmt: str,
    kind: Optional[SourceKind] = None,
    is_private: bool = False,
    default_year: int = 2026,
) -> tuple[SourceFile, list[YearEntry]]:
    inferred_kind = kind or infer_source_kind(filename, content)
    source = SourceFile(
        id=_uid("src"),
        name=filename,
        kind=inferred_kind,
        format=fmt,
        uploaded_at=datetime.now(timezone.utc).isoformat(),
        is_private=is_private,
        raw_preview=content[:1200],
    )

    entries: list[YearEntry] = []
    if fmt == "csv":
        entries = _parse_csv(content, source, default_year)
    elif fmt == "ics" or "BEGIN:VEVENT" in content[:1500]:
        source.format = "ics"
        source.kind = "calendar"
        entries = _parse_ics(content, source)
    elif fmt == "json":
        try:
            entries = _parse_json(content, source, default_year)
        except Exception:
            entries = _parse_text_or_markdown(content, source, default_year)
    else:
        entries = _parse_text_or_markdown(content, source, default_year)

    if not entries and content.strip():
        s, e = score_sentiment_and_energy(content)
        d = extract_date(content[:200], default_year)
        entries = [
            YearEntry(
                id=_uid("ent"),
                source_id=source.id,
                source_name=source.name,
                kind=source.kind,
                date=d,
                month=month_from_date(d),
                title=filename,
                text=_strip_private_marker(content.strip()[:2000]),
                energy_score=e,
                sentiment_score=s,
                row_ref="line 1",
                is_private=is_private or _is_sensitive_hint(content),
            )
        ]

    source.entry_count = len(entries)
    dated = [e.date for e in entries if e.date]
    if dated:
        source.summary = f"{len(entries)} entries · {min(dated)} to {max(dated)}"
    else:
        source.summary = f"{len(entries)} entries · undated"
    return source, entries
