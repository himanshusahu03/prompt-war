# Yearlens

> **Honest, evidence-backed GenAI year-in-review for individuals and teams.**

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Railway-c2522e?style=flat-square)](https://yearlens-production.up.railway.app)
[![Python](https://img.shields.io/badge/Python-3.12-354f7c?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-2e5e4e?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![GenAI](https://img.shields.io/badge/GenAI-Gemini%20%7C%20OpenAI%20%7C%20Local-1c1a16?style=flat-square)](#ai-engine-configuration)
[![Tests](https://img.shields.io/badge/Tests-pytest%20passing-2e5e4e?style=flat-square)](#running-tests)

**Yearlens** transforms whatever fragments of a year a person or team brings — journal notes, calendar `.ics` exports, expense or activity CSVs, project logs, retrospectives, PDFs, and Word docs — into candid, insight-rich reflection. Every insight is tied to specific source evidence, every gap comes with a plain admission when evidence is thin, users can challenge and reshape conclusions, and the result converts into a realistic year-ahead plan plus a **privacy-verified shareable story**.

- **Live App:** https://yearlens-production.up.railway.app
- **Sample Shareable Story (Privacy-Verified):** https://yearlens-production.up.railway.app/story/yr_e5bd9fd6
- **Source Repository:** https://github.com/himanshusahu03/prompt-war

---

## Table of Contents

- [Why Yearlens](#why-yearlens)
- [Core Features](#core-features)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Quick Start (Local)](#quick-start-local)
- [AI Engine Configuration](#ai-engine-configuration)
- [Privacy & Zero-Leak Guarantee](#privacy--zero-leak-guarantee)
- [REST API Reference](#rest-api-reference)
- [Running Tests](#running-tests)
- [Deployment](#deployment)
- [Author](#author)

---

## Why Yearlens

Most "year in review" tools produce generic highlight reels that flatter users and hide what actually went wrong. Yearlens is built around four principles:

1. **Evidence first, never fluff:** Every pattern, turning point, and blind spot links back to verbatim source excerpts (`Journal · Mar 23`, `Expenses · row #14`, `Retro · Q3`) in a slide-over **Evidence Inspector Drawer**.
2. **Intellectual honesty:** When a month has fewer than 3 records or lacks calendar/retro data, Yearlens **plainly admits the evidence is thin** rather than fabricating certainty.
3. **Human-in-the-loop reflection:** Users can ask anything (*"Which months drained me most, and why?"*), push back on conclusions (*missing context*, *one-off anomaly*, *too harsh*, *too optimistic*, *wrong cause*), reshape claims in place with full **Revision History** + **Undo**, and propagate edits into their next-year plan and story.
4. **Privacy by construction:** Private files, individual entries, confidential insights, and custom redacted terms are stripped *before* story generation and scanned afterward by a residual-leak **Privacy Shield** audit.

---

## Core Features

| Feature | Description |
| :--- | :--- |
| **Personal & Team Modes** | Switch seamlessly between individual and team reflection lenses, terminology, sample datasets (`Maya Chen 2026` & `Northstar Platform Team 2026`), and story tones. |
| **Multi-Format Ingestion** | Drag-and-drop upload or paste `.csv`, `.ics`, `.md`, `.txt`, `.json`, `.pdf`, and `.docx`. Auto-detects dates, durations, amounts, categories, sentiment/energy scores, and `[PRIVATE]` markers. |
| **Overview & Coverage Map** | Executive honest summary, key strengths vs. hardest truths, interactive **12-month Energy & Calendar Load SVG Chart**, and a **Source Coverage Matrix** highlighting sparse/thin-data months. |
| **Insights & Evidence** | Categorized into **Patterns**, **Turning Points**, **Blind Spots**, and **Thin-Evidence Admissions** with calibrated confidence badges (`Strong`, `Moderate`, `Thin evidence`) and clickable citation chips. |
| **Ask Your Year (Q&A)** | Conversational assistant answering free-form questions via grounded retrieval (`TF-IDF` + live LLM synthesis when configured), complete with citations, caveats, follow-up prompts, inline challenge, and one-click promotion to the 2027 plan. |
| **Challenge & Reshape** | Challenge any insight with preset pushback categories or custom context. Rewrites conclusions, updates confidence, logs **Revision History**, supports **Undo**, and flows into the Plan and Story. |
| **Realistic 2027 Plan Builder** | Tune ambition (`Gentle reset`, `Steady compound`, `Focused stretch`), weekly capacity (`3–20 hrs/wk`), and constraints. Produces **Keep / Stop / Start** actions, a **Q1–Q4** arc, a **Reality Audit** with overcommitment warnings, inline editing, and Markdown export. |
| **Privacy-Verified Shareable Story** | Interactive **Slide Deck** (arrow-key navigation) and **Scrollable Editorial** views with tone (`Warm`, `Minimal`, `Retro`, `Playful`) and audience presets, live **Privacy Shield** audit report, persistent `/story/{id}` link, standalone HTML export, Markdown copy, and print-to-PDF. |
| **Hybrid GenAI Engine** | Works immediately out of the box with its grounded Local Analytical Engine (`pandas` + `scikit-learn`), and supports **Google Gemini**, **OpenAI**, or any **OpenAI-compatible endpoint** via the UI or `.env`. |

---

## Architecture

```mermaid
flowchart LR
    U["User Inputs\n(CSV · ICS · MD · TXT · JSON · PDF · DOCX)"] --> P["parsers.py\nNormalize, date & signal extract"]
    P --> S["storage.py\nAtomic workspace.json"]
    S --> PR["privacy.py\nPartition public/private\n& redaction engine"]
    S --> E["engine.py\nHybrid GenAI (Gemini / OpenAI)\n+ Local Analytical Engine"]
    E --> I["Insights · Q&A · Reshapes\n& 2027 Plan"]
    PR --> ST["Shareable Story\n+ Residual-Leak Audit"]
    ST --> PUB["/story/{id}\nSanitized Public Snapshot"]
    I --> UI["Editorial Web UI\n(HTML · CSS · ES Modules · SVG)"]
    PUB --> UI
```

---

## Project Structure

```text
yearlens/
├── app/
│   ├── __init__.py          # Package marker
│   ├── main.py              # FastAPI app, REST endpoints, upload/export routes & static mount
│   ├── models.py            # Pydantic schemas for sources, entries, insights, chat, plans, stories & privacy
│   ├── parsers.py           # Smart multi-format parser (.csv, .ics, .md, .txt, .json, .pdf, .docx)
│   ├── privacy.py           # File/entry/insight privacy partitioning, redaction & zero-leak auditor
│   ├── engine.py            # Hybrid live GenAI (Gemini/OpenAI) + grounded Local Analytical Engine
│   ├── samples.py           # Cohesive 2026 Personal ("Maya Chen") & Team ("Northstar Platform") datasets
│   ├── storage.py           # Atomic JSON persistence for workspace state & public story snapshots
│   └── static/
│       ├── index.html       # Main SPA shell, Evidence Inspector drawer & modals
│       ├── story.html       # Standalone read-only public Year-in-Review viewer (/story/{id})
│       ├── css/
│       │   └── styles.css   # Editorial paper design system, responsive layout & print styles
│       └── js/
│           ├── api.js       # Fetch wrapper, browser-only AI key headers & safe markdown renderer
│           ├── charts.js    # Interactive SVG 12-month Energy/Calendar arc & Source Coverage heatmap
│           └── app.js       # State, routing, and interactivity across all 6 views
├── tests/
│   └── test_yearlens.py     # pytest suite covering parsing, workflows, reshaping, planning & privacy zero-leak
├── Dockerfile               # Python 3.12-slim production image
├── .dockerignore
├── railway.json             # Railway build & health-check configuration
├── render.yaml              # Render blueprint configuration
├── Procfile                 # Process definition for PaaS deployments
├── requirements.txt         # Python dependencies
├── .env.example             # Optional server-side GenAI environment variables
├── .gitignore
└── README.md
```

---

## Quick Start (Local)

### Prerequisites
- Python **3.11+** (tested on **3.12** & **3.13**)

### 1. Clone and install dependencies
```bash
git clone https://github.com/himanshusahu03/prompt-war.git
cd prompt-war
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Run the development server
```bash
uvicorn app.main:app --host 127.0.0.1 --port 8088 --reload
```

Open **http://127.0.0.1:8088** in your browser. On first boot, Yearlens loads the **Maya Chen (2026)** sample workspace automatically — switch to **Team (2026)** anytime from the sidebar or upload your own files under **Sources & Privacy**.

---

## AI Engine Configuration

Yearlens runs immediately with **zero API key required** via its grounded **Local Analytical Engine** (`pandas`, `numpy`, and `scikit-learn` TF-IDF retrieval + monthly correlation and gap analysis).

To enable **Live Generative AI** synthesis, Q&A, reshaping, planning, and storytelling, choose either option:

### Option A — In the browser UI (recommended for demos)
Click the **Local Engine** pill in the top bar → select **Google Gemini**, **OpenAI**, or **Custom OpenAI-Compatible Endpoint** → paste your API key → click **Test Connection** → **Save Engine Settings**. Keys remain in browser `localStorage`, are sent only as per-request headers, and are **never** stored in public stories or server logs.

### Option B — Server-side environment variables
Copy `.env.example` to `.env` (or configure variables in Railway/Render):

```env
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-2.5-flash

# Or OpenAI / compatible endpoint:
OPENAI_API_KEY=your_openai_api_key
OPENAI_MODEL=gpt-4o-mini
OPENAI_BASE_URL=https://api.openai.com/v1
```

> Yearlens always displays honestly in the top bar whether the current analysis came from **Live GenAI** or the **Local Analytical Engine**.

---

## Privacy & Zero-Leak Guarantee

1. **Multi-layer privacy controls:** Mark entire **source files**, **individual entries**, or **derived insights** as private — or prefix any note/row with `[PRIVATE]` during ingestion to auto-lock it.
2. **Global redaction rules:** Configure custom terms (names, clients, salaries, companies), plus toggles for auto-redacting emails, currency amounts, raw quotes, and blind-spot insights.
3. **Strict prompt isolation:** Private entries are excluded *before* generating the shareable story — they are never sent to the LLM during story generation.
4. **Automated residual-leak audit:** `app/privacy.py` scans every rendered slide title, body, bullet, stat, quote, and markdown line to verify zero private entry titles, excerpts, emails, or redacted terms survive. The resulting `PrivacyAuditReport` is displayed live in the **Privacy Shield** banner.
5. **Isolated public storage:** Published stories saved under `data/stories/{id}.json` contain **only** the sanitized public payload — never raw workspace entries.

---

## REST API Reference

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Service health & server GenAI availability check |
| `GET` | `/api/state` | Retrieve active workspace state |
| `PATCH` | `/api/workspace` | Update owner name, year, mode, or stated goals |
| `POST` | `/api/sample` | Load Personal (`personal`) or Team (`team`) 2026 demo dataset |
| `GET` / `POST` | `/api/workspace/export` · `/import` | Full workspace JSON backup and restore |
| `POST` | `/api/sources/upload` | Upload `.csv`, `.ics`, `.md`, `.txt`, `.json`, `.pdf`, or `.docx` |
| `POST` | `/api/sources/paste` | Ingest pasted notes, CSV rows, or ICS snippets |
| `PATCH` / `DELETE` | `/api/sources/{id}/privacy` · `/api/sources/{id}` | Toggle file privacy or remove source |
| `PATCH` | `/api/entries/{id}/privacy` | Toggle entry-level privacy (syncs citation badges) |
| `PUT` | `/api/privacy` | Update global redaction terms & story privacy flags |
| `POST` | `/api/analyze` | Re-run reflection engine across all sources |
| `POST` | `/api/insights/{id}/challenge` | Challenge & reshape an insight (records revision history) |
| `POST` | `/api/insights/{id}/undo` | Revert the latest reshape revision |
| `POST` | `/api/chat` | Ask any question about your year with cited evidence |
| `POST` | `/api/chat/{id}/challenge` | Push back on an AI reply and re-evaluate |
| `POST` | `/api/plan/generate` | Generate realistic next-year plan + Q1–Q4 arc |
| `POST` / `PATCH` / `DELETE` | `/api/plan/items` · `/{id}` | Add, check off, edit, or delete plan items |
| `POST` | `/api/story/generate` | Generate & privacy-audit a shareable year-in-review story |
| `GET` | `/api/stories/{id}` | Fetch sanitized public story JSON |
| `GET` | `/api/stories/{id}/export-html` | Download self-contained standalone HTML story |
| `GET` | `/story/{id}` | Render public read-only shareable Year-in-Review page |
| `POST` | `/api/engine/test` | Verify Live GenAI provider connectivity |

---

## Running Tests

```bash
python -m pytest -q
```

`tests/test_yearlens.py` verifies:
- CSV, ICS, and `[PRIVATE]` marker parsing
- Personal & Team workflows end to end (all 4 insight categories, grounded citations, Q&A)
- Insight challenge/reshape + Undo revision history
- Overcommitment warning generation on low-capacity stretch plans
- Standalone HTML story export
- **Zero-leak privacy audit:** asserts confidential strings (`Dr. Patel`, `Apex Studio`, `$92,000`, `$105,000`, `therapy session`, `Jordan`) never appear in published story JSON or exported HTML

---

## Deployment

### Railway (currently live)
1. Install Railway CLI or connect this GitHub repo in [Railway](https://railway.com).
2. Railway builds using [Dockerfile](Dockerfile) and [railway.json](railway.json) with `/api/health` readiness checks.
3. Optionally set `GEMINI_API_KEY` (and `GEMINI_MODEL`) under **Variables** to enable live Gemini by default.

### Render (free-tier Blueprint)
1. Go to [render.com](https://render.com) → **New + → Blueprint**.
2. Select `himanshusahu03/prompt-war` — Render reads [render.yaml](render.yaml) automatically.
3. Optionally add `GEMINI_API_KEY` in Environment Variables.

### Docker (self-host)
```bash
docker build -t yearlens .
docker run -p 8088:8088 -e GEMINI_API_KEY=your_key_here yearlens
```

> **Note:** Runtime workspace persistence uses local JSON files under `data/`. For long-term multi-user production hosting, mount a persistent volume at `/app/data` or swap `app/storage.py` to Postgres/SQLite.

---

## Author

Built by **Himanshu Sahu** — [@himanshusahu03](https://github.com/himanshusahu03)

*Challenge Submission · Yearlens (Honest GenAI Year-in-Review Assistant)*
