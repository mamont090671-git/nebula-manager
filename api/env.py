"""Environment variable management endpoints."""

import logging
import time

from fastapi import APIRouter, HTTPException, Request

from config.server_config import allow_env_edit, load_env_file  # noqa: E402

from . import shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/env", tags=["env"])


@router.post("/set")
async def set_env_var(request: Request):
    """Set CA passphrase in .env file. Requires ALLOW_ENV_EDIT=true."""
    if not allow_env_edit():
        raise HTTPException(status_code=403, detail="Environment editing is disabled. Set ALLOW_ENV_EDIT=true in .env")
    body = await shared._json_body(request)
    key = body.get("key", "")
    value = body.get("value", "")
    if not key or not value:
        raise HTTPException(status_code=400, detail="key and value required")
    if key not in shared.ALLOWED_ENV_KEYS:
        raise HTTPException(status_code=403, detail="Unauthorized env key")
    shared._set_env_var(key, value)
    return {"ok": True, "message": f"{key} set in .env"}


@router.get("/get")
def get_env_var(key: str):
    """Get value of a whitelisted env var from .env file."""
    if key not in shared.ALLOWED_ENV_KEYS:
        return {"is_set": False}
    # через единственный парсер server_config.load_env_file (ENV_PATH читается
    # в момент вызова — monkeypatch shared.ENV_PATH в тестах работает)
    value = load_env_file(shared.ENV_PATH).get(key, "")
    return {"is_set": bool(value)}


@router.get("/token-status")
def get_token_status():
    """Проверить срок действия API токена."""
    import os

    token = os.environ.get("NEBULA_MANAGER_API_TOKEN", "")
    expires_at = int(os.environ.get("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0"))
    if not token:
        return {"has_token": False}
    if not expires_at:
        return {"has_token": True, "expires_at": None, "days_remaining": None}
    days_remaining = max(0, (expires_at - int(time.time())) // 86400)
    return {
        "has_token": True,
        "expires_at": expires_at,
        "days_remaining": days_remaining,
        "expired": days_remaining == 0,
    }
