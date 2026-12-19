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


def _ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STORIES_DIR.mkdir(parents=True, exist_ok=True)


def save_state(state: WorkspaceState) -> None:
    _ensure_dirs()
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def load_state() -> Optional[WorkspaceState]:
    _ensure_dirs()
    if not STATE_FILE.exists():
        return None
    try:
        raw = STATE_FILE.read_text(encoding="utf-8")
        return WorkspaceState.model_validate_json(raw)
    except Exception:
        return None


def save_public_story(story: YearStory) -> None:
    """Persist ONLY the sanitized, privacy-audited public story artifact."""
    _ensure_dirs()
    safe_id = "".join(ch for ch in story.id if ch.isalnum() or ch in "-_")
    path = STORIES_DIR / f"{safe_id}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(story.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_public_story(story_id: str) -> Optional[YearStory]:
    _ensure_dirs()
    safe_id = "".join(ch for ch in story_id if ch.isalnum() or ch in "-_")
    path = STORIES_DIR / f"{safe_id}.json"
    if not path.exists():
        return None
    try:
        return YearStory.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:
        return None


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
