from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from app.models import WorkspaceState, YearStory

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
STORIES_DIR = DATA_DIR / "stories"
STATE_FILE = DATA_DIR / "workspace.json"

# In-memory write-through caches eliminate repeated disk reads & Pydantic re-parsing.
_STATE_CACHE: Optional[WorkspaceState] = None
_STATE_JSON_CACHE: Optional[str] = None
_STORY_CACHE: dict[str, YearStory] = {}
_STORY_JSON_CACHE: dict[str, str] = {}


def _ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STORIES_DIR.mkdir(parents=True, exist_ok=True)


def save_state(state: WorkspaceState) -> None:
    global _STATE_CACHE, _STATE_JSON_CACHE
    _ensure_dirs()
    payload = state.model_dump_json()
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, STATE_FILE)
    _STATE_CACHE = state
    _STATE_JSON_CACHE = payload


def load_state() -> Optional[WorkspaceState]:
    global _STATE_CACHE, _STATE_JSON_CACHE
    if _STATE_CACHE is not None:
        return _STATE_CACHE
    _ensure_dirs()
    if not STATE_FILE.exists():
        return None
    try:
        raw = STATE_FILE.read_text(encoding="utf-8")
        st = WorkspaceState.model_validate_json(raw)
        _STATE_CACHE = st
        _STATE_JSON_CACHE = st.model_dump_json()
        return st
    except Exception:
        return None


def get_cached_state_json() -> Optional[str]:
    """Return pre-serialized JSON for GET /api/state fast-path."""
    if _STATE_JSON_CACHE is not None:
        return _STATE_JSON_CACHE
    st = load_state()
    return _STATE_JSON_CACHE if st is not None else None


def save_public_story(story: YearStory) -> None:
    """Persist ONLY the sanitized, privacy-audited public story artifact."""
    _ensure_dirs()
    safe_id = "".join(ch for ch in story.id if ch.isalnum() or ch in "-_")
    path = STORIES_DIR / f"{safe_id}.json"
    payload = story.model_dump_json()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)
    _STORY_CACHE[safe_id] = story
    _STORY_JSON_CACHE[safe_id] = payload


def load_public_story(story_id: str) -> Optional[YearStory]:
    safe_id = "".join(ch for ch in story_id if ch.isalnum() or ch in "-_")
    if safe_id in _STORY_CACHE:
        return _STORY_CACHE[safe_id]
    _ensure_dirs()
    path = STORIES_DIR / f"{safe_id}.json"
    if not path.exists():
        return None
    try:
        raw = path.read_text(encoding="utf-8")
        st = YearStory.model_validate_json(raw)
        _STORY_CACHE[safe_id] = st
        _STORY_JSON_CACHE[safe_id] = st.model_dump_json()
        return st
    except Exception:
        return None


def get_cached_story_json(story_id: str) -> Optional[str]:
    safe_id = "".join(ch for ch in story_id if ch.isalnum() or ch in "-_")
    if safe_id in _STORY_JSON_CACHE:
        return _STORY_JSON_CACHE[safe_id]
    st = load_public_story(safe_id)
    return _STORY_JSON_CACHE.get(safe_id) if st is not None else None


def list_public_stories() -> list[dict]:
    _ensure_dirs()
    out = []
    for p in sorted(STORIES_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({
                "id": d.get("id"),
                "title": d.get("title"),
                "mode": d.get("mode"),
                "year": d.get("year"),
                "tone": d.get("tone"),
                "audience": d.get("audience"),
                "created_at": d.get("created_at"),
                "verified_clean": (d.get("privacy_audit") or {}).get("verified_clean", False),
            })
        except Exception:
            continue
    return out
