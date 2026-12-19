from __future__ import annotations

import html
import json
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.engine import (
    answer_question,
    close_http_client,
    compute_month_summaries,
    generate_plan,
    generate_story,
    reshape_insight,
    resolve_engine_config,
    run_analysis,
    test_engine_connection,
)

logger = logging.getLogger("yearlens.main")
from app.models import (
    ChatMessage,
    EngineConfigRequest,
    PlanItem,
    PrivacyConfig,
    SourceKind,
    WorkspaceMode,
    WorkspaceState,
    YearEntry,
)
from app.parsers import extract_text_from_binary, parse_source_content, score_sentiment_and_energy, month_from_date
from app.privacy import partition_entries
from app.samples import build_sample_workspace
from app.storage import (
    get_cached_state_json,
    get_cached_story_json,
    list_public_stories,
    load_public_story,
    load_state,
    save_public_story,
    save_state,
)

load_dotenv()

STATIC_DIR = Path(__file__).resolve().parent / "static"

@asynccontextmanager
async def lifespan(_: FastAPI):
    """Pre-warm default workspace state on startup and close pooled HTTP connections on shutdown."""
    await _get_or_init_state()
    yield
    await close_http_client()


_allowed_origins_env = os.getenv("CORS_ORIGINS", "http://127.0.0.1:8088,http://localhost:8088")
_allowed_origins = [o.strip() for o in _allowed_origins_env.split(",") if o.strip()]

app = FastAPI(title="Yearlens", version="1.0.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_and_cache_headers(request: Request, call_next):
    """Attach standard security headers and appropriate static/API caching policies."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    path = request.url.path
    if path.startswith("/static/css/") or path.startswith("/static/js/"):
        response.headers.setdefault("Cache-Control", "public, max-age=3600, stale-while-revalidate=86400")
    elif path in {"/", "/api/state"} or path.startswith("/story/"):
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _extract_engine_cfg(
    x_provider: Optional[str],
    x_api_key: Optional[str],
    x_model: Optional[str],
    x_base_url: Optional[str],
) -> EngineConfigRequest:
    p = (x_provider or "").strip().lower()
    if p not in {"local", "gemini", "openai", "custom"}:
        # Auto-pick server env if available
        if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
            p = "gemini"
        elif os.getenv("OPENAI_API_KEY"):
            p = "openai"
        else:
            p = "local"
    return EngineConfigRequest(
        provider=p,  # type: ignore[arg-type]
        api_key=x_api_key or None,
        model=x_model or None,
        base_url=x_base_url or None,
    )


async def _get_or_init_state() -> WorkspaceState:
    st = load_state()
    if st is not None:
        return st
    st = build_sample_workspace("personal")
    months, overview, insights = await run_analysis(st, EngineConfigRequest(provider="local"))
    st.months = months
    st.overview = overview
    st.insights = insights
    st.plan = await generate_plan(st, "steady", 8, "", EngineConfigRequest(provider="local"))
    st.story = await generate_story(st, "warm", "public", EngineConfigRequest(provider="local"))
    save_public_story(st.story)
    save_state(st)
    return st


def _refresh_entry_privacy_flags(state: WorkspaceState) -> None:
    if state.overview:
        pub, priv = partition_entries(state)
        state.overview.public_entries = len(pub)
        state.overview.private_entries = len(priv)


# --- Routes: HTML ---
@app.get("/", response_class=FileResponse)
async def serve_app():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/story/{story_id}", response_class=FileResponse)
async def serve_story_page(story_id: str):
    return FileResponse(str(STATIC_DIR / "story.html"))


# --- Routes: Health & Engine ---
@app.get("/api/health")
async def health():
    has_gem = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    has_oai = bool(os.getenv("OPENAI_API_KEY"))
    return {
        "ok": True,
        "app": "Yearlens",
        "server_env_genai": has_gem or has_oai,
        "server_provider": "gemini" if has_gem else ("openai" if has_oai else "local"),
    }


@app.post("/api/engine/test")
async def api_engine_test(cfg: EngineConfigRequest):
    return await test_engine_connection(cfg)


# --- Routes: Workspace State ---
@app.get("/api/state")
async def get_state():
    cached = get_cached_state_json()
    if cached is not None:
        return Response(content=cached, media_type="application/json")
    st = await _get_or_init_state()
    return Response(content=st.model_dump_json(), media_type="application/json")


class MetaUpdateRequest(BaseModel):
    owner_name: Optional[str] = None
    year: Optional[int] = None
    mode: Optional[WorkspaceMode] = None
    stated_goals: Optional[list[str]] = None


@app.patch("/api/workspace")
async def update_workspace(req: MetaUpdateRequest):
    st = await _get_or_init_state()
    if req.owner_name is not None:
        st.owner_name = req.owner_name.strip() or st.owner_name
    if req.year is not None and 2000 <= req.year <= 2035:
        st.year = req.year
    if req.mode is not None:
        st.mode = req.mode
    if req.stated_goals is not None:
        st.stated_goals = [g.strip() for g in req.stated_goals if g.strip()]
    save_state(st)
    return st.model_dump()


class LoadSampleRequest(BaseModel):
    mode: WorkspaceMode = "personal"


@app.post("/api/sample")
async def load_sample(
    req: LoadSampleRequest,
    x_provider: Optional[str] = Header(default=None, alias="x-ai-provider"),
    x_api_key: Optional[str] = Header(default=None, alias="x-ai-key"),
    x_model: Optional[str] = Header(default=None, alias="x-ai-model"),
    x_base_url: Optional[str] = Header(default=None, alias="x-ai-base-url"),
):
    cfg = _extract_engine_cfg(x_provider, x_api_key, x_model, x_base_url)
    st = build_sample_workspace(req.mode)
    months, overview, insights = await run_analysis(st, cfg)
    st.months = months
    st.overview = overview
    st.insights = insights
    st.chat = []
    st.plan = await generate_plan(st, "steady", 8, "", cfg)
    st.story = await generate_story(st, "retro" if req.mode == "team" else "warm", "team" if req.mode == "team" else "public", cfg)
    save_public_story(st.story)
    save_state(st)
    return st.model_dump()


@app.post("/api/workspace/clear")
async def clear_workspace():
    st = WorkspaceState(mode="personal", year=2026, owner_name="My Year", stated_goals=[])
    save_state(st)
    return st.model_dump()


@app.get("/api/workspace/export")
async def export_workspace():
    st = await _get_or_init_state()
    return Response(
        content=st.model_dump_json(indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="yearlens-workspace-{st.year}.json"'},
    )


@app.post("/api/workspace/import")
async def import_workspace(file: UploadFile = File(...)):
    raw = (await file.read()).decode("utf-8", errors="replace")
    try:
        st = WorkspaceState.model_validate_json(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid workspace JSON: {exc}")
    save_state(st)
    return st.model_dump()


# --- Routes: Ingestion (Upload / Paste / Quick Entry) ---
@app.post("/api/sources/upload")
async def upload_source(
    file: UploadFile = File(...),
    kind: Optional[str] = Form(default=None),
    is_private: bool = Form(default=False),
):
    st = await _get_or_init_state()
    raw_bytes = await file.read()
    if len(raw_bytes) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 15 MB limit.")
    raw_name = file.filename or "upload.txt"
    filename = Path(raw_name).name.replace("..", "").strip() or "upload.txt"
    text, fmt = extract_text_from_binary(filename, raw_bytes)
    chosen_kind: Optional[SourceKind] = None
    if kind and kind in {"journal", "calendar", "expense", "project", "retro", "activity", "other"}:
        chosen_kind = kind  # type: ignore[assignment]

    src, new_entries = parse_source_content(
        filename=filename,
        content=text,
        fmt=fmt,
        kind=chosen_kind,
        is_private=is_private,
        default_year=st.year,
    )
    st.sources.insert(0, src)
    st.entries.extend(new_entries)
    st.months = compute_month_summaries(st)
    _refresh_entry_privacy_flags(st)
    save_state(st)
    return {"source": src.model_dump(), "added_entries": len(new_entries), "state": st.model_dump()}


class PasteSourceRequest(BaseModel):
    name: str = "Pasted Notes"
    kind: Optional[SourceKind] = None
    format: str = "md"
    content: str
    is_private: bool = False


@app.post("/api/sources/paste")
async def paste_source(req: PasteSourceRequest):
    if not req.content.strip():
        raise HTTPException(status_code=400, detail="Content cannot be empty.")
    st = await _get_or_init_state()
    fmt = req.format.lower().strip(".") if req.format else "md"
    if fmt not in {"md", "txt", "csv", "ics", "json"}:
        fmt = "md"
    src, new_entries = parse_source_content(
        filename=req.name.strip() or "Pasted Notes",
        content=req.content,
        fmt=fmt,
        kind=req.kind,
        is_private=req.is_private,
        default_year=st.year,
    )
    st.sources.insert(0, src)
    st.entries.extend(new_entries)
    st.months = compute_month_summaries(st)
    _refresh_entry_privacy_flags(st)
    save_state(st)
    return {"source": src.model_dump(), "added_entries": len(new_entries), "state": st.model_dump()}


class QuickEntryRequest(BaseModel):
    title: str
    text: str
    date: Optional[str] = None
    kind: SourceKind = "journal"
    amount: Optional[float] = None
    duration_hours: Optional[float] = None
    is_private: bool = False


@app.post("/api/entries")
async def add_quick_entry(req: QuickEntryRequest):
    st = await _get_or_init_state()
    src = next((s for s in st.sources if s.name == "Quick Entries"), None)
    if not src:
        from app.models import SourceFile
        src = SourceFile(
            id=f"src_{uuid.uuid4().hex[:10]}",
            name="Quick Entries",
            kind=req.kind,
            format="manual",
            uploaded_at=datetime.now(timezone.utc).isoformat(),
            summary="Added manually in Yearlens",
        )
        st.sources.insert(0, src)
    s, e = score_sentiment_and_energy(f"{req.title} {req.text}")
    entry = YearEntry(
        id=f"ent_{uuid.uuid4().hex[:10]}",
        source_id=src.id,
        source_name=src.name,
        kind=req.kind,
        date=req.date or None,
        month=month_from_date(req.date) if req.date else None,
        title=req.title.strip(),
        text=req.text.strip(),
        amount=req.amount,
        duration_hours=req.duration_hours,
        sentiment_score=s,
        energy_score=e,
        is_private=req.is_private,
        row_ref="manual",
    )
    st.entries.insert(0, entry)
    src.entry_count = sum(1 for x in st.entries if x.source_id == src.id)
    st.months = compute_month_summaries(st)
    _refresh_entry_privacy_flags(st)
    save_state(st)
    return {"entry": entry.model_dump(), "state": st.model_dump()}


class PrivacyToggleRequest(BaseModel):
    is_private: bool


@app.patch("/api/sources/{source_id}/privacy")
async def toggle_source_privacy(source_id: str, req: PrivacyToggleRequest):
    st = await _get_or_init_state()
    src = next((s for s in st.sources if s.id == source_id), None)
    if not src:
        raise HTTPException(status_code=404, detail="Source not found")
    src.is_private = req.is_private
    _refresh_entry_privacy_flags(st)
    save_state(st)
    return st.model_dump()


@app.delete("/api/sources/{source_id}")
async def delete_source(source_id: str):
    st = await _get_or_init_state()
    st.sources = [s for s in st.sources if s.id != source_id]
    st.entries = [e for e in st.entries if e.source_id != source_id]
    st.months = compute_month_summaries(st)
    _refresh_entry_privacy_flags(st)
    save_state(st)
    return st.model_dump()


@app.patch("/api/entries/{entry_id}/privacy")
async def toggle_entry_privacy(entry_id: str, req: PrivacyToggleRequest):
    st = await _get_or_init_state()
    ent = next((e for e in st.entries if e.id == entry_id), None)
    if not ent:
        raise HTTPException(status_code=404, detail="Entry not found")
    ent.is_private = req.is_private
    # Keep citation privacy mirrors in sync across insights and chat
    for ins in st.insights:
        for c in ins.citations:
            if c.entry_id == entry_id:
                c.is_private = req.is_private
    for msg in st.chat:
        for c in msg.citations:
            if c.entry_id == entry_id:
                c.is_private = req.is_private
    _refresh_entry_privacy_flags(st)
    save_state(st)
    return st.model_dump()


@app.put("/api/privacy")
async def update_privacy_config(cfg: PrivacyConfig):
    st = await _get_or_init_state()
    cfg.redaction_terms = [t.strip() for t in cfg.redaction_terms if t.strip()]
    st.privacy = cfg
    save_state(st)
    return st.model_dump()


# --- Routes: Analysis & Insights ---
@app.post("/api/analyze")
async def api_analyze(
    x_provider: Optional[str] = Header(default=None, alias="x-ai-provider"),
    x_api_key: Optional[str] = Header(default=None, alias="x-ai-key"),
    x_model: Optional[str] = Header(default=None, alias="x-ai-model"),
    x_base_url: Optional[str] = Header(default=None, alias="x-ai-base-url"),
):
    st = await _get_or_init_state()
    cfg = _extract_engine_cfg(x_provider, x_api_key, x_model, x_base_url)
    months, overview, insights = await run_analysis(st, cfg)
    st.months = months
    st.overview = overview
    st.insights = insights
    save_state(st)
    return st.model_dump()


class InsightFlagsRequest(BaseModel):
    is_private: Optional[bool] = None
    exclude_from_story: Optional[bool] = None


@app.patch("/api/insights/{insight_id}")
async def patch_insight_flags(insight_id: str, req: InsightFlagsRequest):
    st = await _get_or_init_state()
    ins = next((i for i in st.insights if i.id == insight_id), None)
    if not ins:
        raise HTTPException(status_code=404, detail="Insight not found")
    if req.is_private is not None:
        ins.is_private = req.is_private
        if req.is_private:
            ins.exclude_from_story = True
    if req.exclude_from_story is not None:
        ins.exclude_from_story = req.exclude_from_story
    save_state(st)
    return st.model_dump()


class ChallengeRequest(BaseModel):
    challenge_type: str = "Missing context"
    user_challenge: str


@app.post("/api/insights/{insight_id}/challenge")
async def api_challenge_insight(
    insight_id: str,
    req: ChallengeRequest,
    x_provider: Optional[str] = Header(default=None, alias="x-ai-provider"),
    x_api_key: Optional[str] = Header(default=None, alias="x-ai-key"),
    x_model: Optional[str] = Header(default=None, alias="x-ai-model"),
    x_base_url: Optional[str] = Header(default=None, alias="x-ai-base-url"),
):
    if not req.user_challenge.strip():
        raise HTTPException(status_code=400, detail="Please describe what we got wrong or missed.")
    st = await _get_or_init_state()
    cfg = _extract_engine_cfg(x_provider, x_api_key, x_model, x_base_url)
    try:
        updated, rev = await reshape_insight(st, insight_id, req.challenge_type, req.user_challenge, cfg)
    except KeyError:
        raise HTTPException(status_code=404, detail="Insight not found")
    save_state(st)
    return {"insight": updated.model_dump(), "revision": rev.model_dump(), "state": st.model_dump()}


@app.post("/api/insights/{insight_id}/undo")
async def api_undo_reshape(insight_id: str):
    st = await _get_or_init_state()
    ins = next((i for i in st.insights if i.id == insight_id), None)
    if not ins or not ins.revisions:
        raise HTTPException(status_code=404, detail="No revision to undo")
    last = ins.revisions.pop()
    ins.title = last.previous_title
    ins.summary = last.previous_summary
    ins.confidence = last.previous_confidence
    ins.confidence_score = {"strong": 0.85, "moderate": 0.65, "thin": 0.35}[last.previous_confidence]
    ins.reshaped = len(ins.revisions) > 0
    save_state(st)
    return st.model_dump()


# --- Routes: Ask Anything Chat ---
class AskRequest(BaseModel):
    question: str


@app.post("/api/chat")
async def api_chat(
    req: AskRequest,
    x_provider: Optional[str] = Header(default=None, alias="x-ai-provider"),
    x_api_key: Optional[str] = Header(default=None, alias="x-ai-key"),
    x_model: Optional[str] = Header(default=None, alias="x-ai-model"),
    x_base_url: Optional[str] = Header(default=None, alias="x-ai-base-url"),
):
    q = req.question.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")
    st = await _get_or_init_state()
    cfg = _extract_engine_cfg(x_provider, x_api_key, x_model, x_base_url)

    user_msg = ChatMessage(
        id=f"msg_{uuid.uuid4().hex[:10]}",
        role="user",
        content=q,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    st.chat.append(user_msg)
    reply = await answer_question(st, q, cfg)
    st.chat.append(reply)
    save_state(st)
    return {"reply": reply.model_dump(), "state": st.model_dump()}


class ChatChallengeRequest(BaseModel):
    pushback: str


@app.post("/api/chat/{msg_id}/challenge")
async def api_chat_challenge(
    msg_id: str,
    req: ChatChallengeRequest,
    x_provider: Optional[str] = Header(default=None, alias="x-ai-provider"),
    x_api_key: Optional[str] = Header(default=None, alias="x-ai-key"),
    x_model: Optional[str] = Header(default=None, alias="x-ai-model"),
    x_base_url: Optional[str] = Header(default=None, alias="x-ai-base-url"),
):
    st = await _get_or_init_state()
    msg = next((m for m in st.chat if m.id == msg_id), None)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    msg.challenged = True
    msg.challenge_note = req.pushback.strip()

    follow_q = f"I'm challenging your previous conclusion ({msg.content[:120]}...). Here is my pushback: {req.pushback}. Re-evaluate honestly using my evidence."
    cfg = _extract_engine_cfg(x_provider, x_api_key, x_model, x_base_url)
    reply = await answer_question(st, follow_q, cfg)
    reply.content = f"**Re-evaluating with your pushback:** *\"{req.pushback.strip()}\"*\n\n" + reply.content
    st.chat.append(reply)
    save_state(st)
    return {"reply": reply.model_dump(), "state": st.model_dump()}


@app.delete("/api/chat")
async def clear_chat():
    st = await _get_or_init_state()
    st.chat = []
    save_state(st)
    return st.model_dump()


# --- Routes: Plan ---
class PlanRequest(BaseModel):
    ambition: str = "steady"
    weekly_hours: int = 8
    constraint_note: str = ""


@app.post("/api/plan/generate")
async def api_generate_plan(
    req: PlanRequest,
    x_provider: Optional[str] = Header(default=None, alias="x-ai-provider"),
    x_api_key: Optional[str] = Header(default=None, alias="x-ai-key"),
    x_model: Optional[str] = Header(default=None, alias="x-ai-model"),
    x_base_url: Optional[str] = Header(default=None, alias="x-ai-base-url"),
):
    st = await _get_or_init_state()
    cfg = _extract_engine_cfg(x_provider, x_api_key, x_model, x_base_url)
    amb = req.ambition if req.ambition in {"gentle", "steady", "stretch"} else "steady"
    hrs = max(2, min(25, req.weekly_hours))
    st.plan = await generate_plan(st, amb, hrs, req.constraint_note.strip(), cfg)
    save_state(st)
    return st.model_dump()


class AddPlanItemRequest(BaseModel):
    bucket: str = "start"
    title: str
    rationale: str = ""
    guardrail: str = ""
    metric: str = ""
    quarter: str = "Q1"


@app.post("/api/plan/items")
async def api_add_plan_item(req: AddPlanItemRequest):
    st = await _get_or_init_state()
    if not st.plan:
        st.plan = await generate_plan(st, "steady", 8, "", EngineConfigRequest(provider="local"))
    bucket = req.bucket if req.bucket in {"keep", "stop", "start"} else "start"
    item = PlanItem(
        id=f"pln_{uuid.uuid4().hex[:10]}",
        bucket=bucket,  # type: ignore[arg-type]
        title=req.title.strip(),
        rationale=req.rationale.strip() or "Added from your reflection conversation.",
        guardrail=req.guardrail.strip() or "Review during monthly check-in.",
        metric=req.metric.strip() or "Track completion monthly",
        quarter=req.quarter,
    )
    st.plan.items.append(item)
    save_state(st)
    return st.model_dump()


class TogglePlanItemRequest(BaseModel):
    done: Optional[bool] = None
    title: Optional[str] = None
    guardrail: Optional[str] = None


@app.patch("/api/plan/items/{item_id}")
async def api_update_plan_item(item_id: str, req: TogglePlanItemRequest):
    st = await _get_or_init_state()
    if not st.plan:
        raise HTTPException(status_code=404, detail="No plan exists")
    item = next((i for i in st.plan.items if i.id == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Plan item not found")
    if req.done is not None:
        item.done = req.done
    if req.title is not None:
        item.title = req.title.strip()
    if req.guardrail is not None:
        item.guardrail = req.guardrail.strip()
    save_state(st)
    return st.model_dump()


@app.delete("/api/plan/items/{item_id}")
async def api_delete_plan_item(item_id: str):
    st = await _get_or_init_state()
    if not st.plan:
        raise HTTPException(status_code=404, detail="No plan exists")
    st.plan.items = [i for i in st.plan.items if i.id != item_id]
    save_state(st)
    return st.model_dump()


# --- Routes: Story & Sharing ---
class StoryRequest(BaseModel):
    tone: str = "warm"
    audience: str = "public"


@app.post("/api/story/generate")
async def api_generate_story(
    req: StoryRequest,
    x_provider: Optional[str] = Header(default=None, alias="x-ai-provider"),
    x_api_key: Optional[str] = Header(default=None, alias="x-ai-key"),
    x_model: Optional[str] = Header(default=None, alias="x-ai-model"),
    x_base_url: Optional[str] = Header(default=None, alias="x-ai-base-url"),
):
    st = await _get_or_init_state()
    cfg = _extract_engine_cfg(x_provider, x_api_key, x_model, x_base_url)
    tone = req.tone if req.tone in {"warm", "minimal", "retro", "playful"} else "warm"
    aud = req.audience if req.audience in {"friends", "public", "team", "keepsake"} else "public"
    story = await generate_story(st, tone, aud, cfg)
    st.story = story
    save_public_story(story)
    save_state(st)
    return {"story": story.model_dump(), "share_url": f"/story/{story.id}", "state": st.model_dump()}


@app.get("/api/stories")
async def api_list_stories():
    return {"stories": list_public_stories()}


@app.get("/api/stories/{story_id}")
async def api_get_story(story_id: str):
    cached = get_cached_story_json(story_id)
    if cached is None:
        raise HTTPException(status_code=404, detail="Shared story not found")
    return Response(content=cached, media_type="application/json")


@app.get("/api/stories/{story_id}/export-html", response_class=HTMLResponse)
async def api_export_story_html(story_id: str):
    story = load_public_story(story_id)
    if not story:
        raise HTTPException(status_code=404, detail="Story not found")
    sections = []
    for s in story.slides:
        stats_html = "".join(
            f'<div class="stat"><div class="val">{html.escape(st["value"])}</div><div class="lbl">{html.escape(st["label"])}</div></div>'
            for st in s.stats
        )
        bullets_html = "".join(f"<li>{html.escape(b)}</li>" for b in s.bullets)
        quotes_html = "".join(
            f'<blockquote>"{html.escape(q["text"])}"<footer>— {html.escape(q["source"])}</footer></blockquote>'
            for q in s.quotes
        )
        sections.append(f"""
        <section class="card">
          <div class="eyebrow">{html.escape(s.eyebrow)}</div>
          <h2>{html.escape(s.title)}</h2>
          <p class="lead">{html.escape(s.body)}</p>
          {f'<div class="stats">{stats_html}</div>' if stats_html else ''}
          {f'<ul>{bullets_html}</ul>' if bullets_html else ''}
          {quotes_html}
        </section>""")
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(story.title)}</title>
<style>
body{{margin:0;background:#F7F4EE;color:#1C1B18;font-family:Georgia,serif;line-height:1.6;padding:32px 16px}}
.wrap{{max-width:760px;margin:0 auto;display:grid;gap:24px}}
.card{{background:#fff;border:1px solid #E5DFD3;border-radius:20px;padding:36px 32px;box-shadow:0 8px 24px rgba(28,27,24,.04)}}
.eyebrow{{font:600 11px/1 system-ui,sans-serif;text-transform:uppercase;letter-spacing:.14em;color:#C2522E;margin-bottom:10px}}
h2{{margin:0 0 12px;font-size:32px;line-height:1.15}}
.lead{{font-family:system-ui,sans-serif;color:#4E4A42;font-size:16px;margin:0 0 18px}}
ul{{font-family:system-ui,sans-serif;padding-left:20px;margin:0;display:grid;gap:10px;font-size:15px}}
.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:14px;margin:16px 0}}
.stat{{background:#F7F4EE;border-radius:14px;padding:16px;text-align:center}}
.val{{font-size:28px;font-weight:700;color:#1C1B18}}
.lbl{{font:600 11px/1.2 system-ui,sans-serif;color:#68645C;text-transform:uppercase;letter-spacing:.08em;margin-top:4px}}
blockquote{{margin:14px 0 0;padding:16px 20px;border-left:3px solid #2E5E4E;background:#FAF8F3;border-radius:0 12px 12px 0;font-style:italic}}
blockquote footer{{font:500 12px/1.4 system-ui,sans-serif;font-style:normal;color:#68645C;margin-top:6px}}
.badge{{font:600 12px/1 system-ui,sans-serif;text-align:center;color:#2E5E4E;padding:12px}}
</style></head><body><div class="wrap">{''.join(sections)}
<div class="badge">Privacy-verified Yearlens Story · {story.privacy_audit.excluded_entries_count} private entries excluded</div>
</div></body></html>"""
    return HTMLResponse(
        content=doc,
        headers={"Content-Disposition": f'attachment; filename="yearlens-story-{story.year}.html"'},
    )
