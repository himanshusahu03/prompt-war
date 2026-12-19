# Yearlens — Honest GenAI Year-in-Review Assistant

Yearlens turns a person's or team's scattered year — journal notes, calendar `.ics` exports, expense or activity CSVs, project logs, retrospectives, PDFs, and DOCX files — into an honest, evidence-backed reflection, an interactive Q&A conversation, a realistic year-ahead plan, and a privacy-verified shareable story.

## Key Features
- **Personal & Team modes** with cohesive sample datasets (`Maya Chen 2026` & `Northstar Platform Team 2026`).
- **Multi-format ingestion**: `.csv`, `.ics`, `.md`, `.txt`, `.json`, `.pdf`, `.docx`, drag-and-drop upload, or direct paste.
- **Hybrid Generative AI Engine**: Works immediately with a grounded Local Analytical Engine, and supports live **Google Gemini**, **OpenAI**, or custom OpenAI-compatible API keys directly in **AI Engine Settings** (or via `.env`).
- **Evidence-tied insights**: Patterns, Turning Points, Blind Spots, and plain **Thin-Evidence Admissions** with confidence scores and clickable Citation Chips opening the **Evidence Inspector Drawer**.
- **Ask Anything & Challenge/Reshape**: Ask free-form questions like *"Which months drained me most, and why?"*, challenge any insight or answer, revise conclusions in place with Revision History + Undo, and carry reshaped truths into next year's plan.
- **Realistic 2027 Plan Builder**: Keep / Stop / Start actions, Q1–Q4 arc, weekly capacity limits, Reality Audit, overcommitment warnings, inline editing, and Markdown export.
- **Privacy-First Shareable Story**: File-level, entry-level, and insight-level privacy locks, custom term/email/currency redaction, live **Privacy Shield Audit**, Slide Deck & Scroll views, persistent `/story/{id}` link, standalone HTML export, Markdown copy, and print-to-PDF.

## Quick Start
```powershell
cd C:\Users\ASUS\.gemini\antigravity\scratch\yearlens
python -m uvicorn app.main:app --host 127.0.0.1 --port 8088
```
Then open `http://127.0.0.1:8088` in your browser.

## Tests
```powershell
python -m pytest -q
```
