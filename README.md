# Almanac — Honest GenAI Year-in-Review Assistant

Almanac turns a person's or team's scattered year — journal notes, calendar exports (`.ics`), expense/activity CSVs, project logs, and sprint retrospectives — into an honest, evidence-backed reflection, a realistic plan for the year ahead, and a privacy-verified shareable year-in-review story.

## Key Features

- **Multi-Source Ingestion**: Upload `.md`, `.txt`, `.csv`, `.tsv`, `.ics`, `.json`, `.docx`, `.pdf`, or paste notes directly. Auto-detects type, dates, energy cues, amounts, durations, and tags.
- **Patterns, Turning Points, Blind Spots & Honest Gaps**: Every insight links directly to exact verbatim evidence citations (`[E-014]`) with confidence badges (`Strong`, `Moderate`, `Thin evidence`) and plain admissions when data is sparse or missing.
- **Ask Anything About Your Year**: Conversational grounded Q&A (e.g., *"Which months drained me most, and why?"*) with clickable citations, honesty limits, follow-ups, and one-click promotion to Insights.
- **Challenge & Reshape Conclusions**: Dispute, refine, add context, downgrade confidence, or edit any insight directly. Revision history preserves the original claim vs. your reshaped conclusion.
- **Realistic Next-Year Plan**: Evidence-linked Q1–Q4 plan organized by Start / Stop / Protect / Experiment, with Minimum Viable Habits, early warning signals, quarterly capacity load meter, and AI Reality Check.
- **Privacy-Verified Shareable Story**: Mark any source, record, insight, or plan item **Private** (plus keyword auto-flagging). Publish frozen shareable links (`/s/<token>`) or export standalone HTML / Markdown / PDF with a live zero-leak privacy audit.
- **Dual-Mode GenAI Engine**: Works instantly offline with a local analytical reflection engine, AND supports live **Gemini** (`gemini-2.5-flash`, `gemini-2.5-pro`) or **OpenAI** (`gpt-4o-mini`, `gpt-4o`) API keys right from Settings.

## Running Locally

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open `http://127.0.0.1:8000` in your browser.
