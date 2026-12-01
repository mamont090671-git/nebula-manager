"""UI state storage — cloud position, viewport, etc. Separate from config-nebula.yaml."""

import json
from pathlib import Path

from fastapi import APIRouter

PROJECT_DIR = Path(__file__).resolve().parent.parent
UI_STATE_PATH = PROJECT_DIR / "ui-state.json"

router = APIRouter(prefix="/api/ui-state", tags=["ui-state"])


def _read():
    if UI_STATE_PATH.exists():
        try:
            return json.loads(UI_STATE_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _write(data: dict):
    UI_STATE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@router.get("")
async def get_ui_state():
    return _read()


@router.post("")
async def save_ui_state(data: dict):
    current = _read()
    current.update(data)
    _write(current)
    return {"ok": True}
