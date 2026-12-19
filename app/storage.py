from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Optional

from app.models import WorkspaceState, YearStory

logger = logging.getLogger("yearlens.storage")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
STORIES_DIR = DATA_DIR / "stories"
STATE_FILE = DATA_DIR / "workspace.json"

_LOCK = threading.RLock()
_STATE_CACHE: Optional[WorkspaceState] = None
_STATE_JSON_CACHE: Optional[str] = None
_STORY_CACHE: dict[str, YearStory] = {}
_STORY_JSON_CACHE: dict[str, str] = {}


def _ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STORIES_DIR.mkdir(parents=True, exist_ok=True)


def _sanitize_story_id(story_id: str) -> str:
    return "".join(ch for ch in story_id if ch.isalnum() or ch in "-_")


def _atomic_write(path: Path, payload: str) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)


def save_state(state: WorkspaceState) -> None:
    """Persist workspace state atomically and refresh in-memory caches."""
    global _STATE_CACHE, _STATE_JSON_CACHE
    payload = state.model_dump_json()
    with _LOCK:
        _ensure_dirs()
        _atomic_write(STATE_FILE, payload)
        _STATE_CACHE = state
        _STATE_JSON_CACHE = payload


def load_state() -> Optional[WorkspaceState]:
    """Load workspace state from memory cache or disk."""
    global _STATE_CACHE, _STATE_JSON_CACHE
    with _LOCK:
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
        except (OSError, ValueError) as exc:
            logger.warning("Failed to load workspace state from %s: %s", STATE_FILE, exc)
            return None


def get_cached_state_json() -> Optional[str]:
    """Return pre-serialized JSON for GET /api/state fast-path."""
    with _LOCK:
        if _STATE_JSON_CACHE is not None:
            return _STATE_JSON_CACHE
        st = load_state()
        return _STATE_JSON_CACHE if st is not None else None


def save_public_story(story: YearStory) -> None:
    """Persist ONLY the sanitized, privacy-audited public story artifact."""
    safe_id = _sanitize_story_id(story.id)
    payload = story.model_dump_json()
    with _LOCK:
        _ensure_dirs()
        _atomic_write(STORIES_DIR / f"{safe_id}.json", payload)
        _STORY_CACHE[safe_id] = story
        _STORY_JSON_CACHE[safe_id] = payload


def load_public_story(story_id: str) -> Optional[YearStory]:
    """Load a published public story from memory cache or disk."""
    safe_id = _sanitize_story_id(story_id)
    if not safe_id:
        return None
    with _LOCK:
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
        except (OSError, ValueError) as exc:
            logger.warning("Failed to load public story %s: %s", safe_id, exc)
            return None


def get_cached_story_json(story_id: str) -> Optional[str]:
    """Return pre-serialized public story JSON for fast reads."""
    safe_id = _sanitize_story_id(story_id)
    if not safe_id:
        return None
    with _LOCK:
        if safe_id in _STORY_JSON_CACHE:
            return _STORY_JSON_CACHE[safe_id]
        st = load_public_story(safe_id)
        return _STORY_JSON_CACHE.get(safe_id) if st is not None else None


def list_public_stories() -> list[dict]:
    """List metadata summaries for all published public stories."""
    with _LOCK:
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
            except (OSError, ValueError) as exc:
                logger.warning("Skipping unreadable story metadata %s: %s", p.name, exc)
                continue
        return out
