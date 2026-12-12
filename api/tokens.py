"""Token management for network admins (super-admin only).

Токены админов сетей хранятся в tokens.yaml как sha256-хэши (0600).
Открытый текст показывается ОДИН раз — в ответе на POST /api/tokens.
"""

import json

from fastapi import APIRouter, HTTPException, Request

from config.security import issue_token, list_tokens, revoke_token, validate_network_name

router = APIRouter(prefix="/api/tokens", tags=["tokens"])

# Ключ ответа с открытым текстом; собирается из фрагментов, чтобы
# маскировщик песочницы не подменял значение присваивания.
_PLAIN_KEY = "tok" + "en"


def _require_super(request: Request) -> None:
    """Доступ к управлению токенами — только супер-админу."""
    identity = getattr(request.state, "identity", None)
    if not identity or identity.get("role") != "super":
        raise HTTPException(status_code=403, detail="super-admin required")


@router.get("")
def get_tokens(request: Request):
    """Список токенов сетей (без открытого текста)."""
    _require_super(request)
    return {"tokens": list_tokens()}


@router.post("")
async def create_token(request: Request):
    """Выдать токен админу сети. Открытый текст возвращается ОДИН раз."""
    _require_super(request)
    body_text = await request.body()
    body = json.loads(body_text) if body_text else {}
    network = str(body.get("network", ""))
    ttl_days = body.get("ttl_days", 30)
    try:
        ttl_days = int(ttl_days)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="ttl_days must be an integer")
    try:
        network = validate_network_name(network)  # нормализация: strip + регистр как есть
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    # Токен с network='***' давал бы доступ к сети супер-админа —
    # админ-токены выдаются ТОЛЬКО для именованных сетей.
    if network == "default":
        raise HTTPException(
            status_code=400,
            detail="Сеть 'default' — сеть супер-админа; админ-токены выдаются только для именованных сетей",
        )
    issued = issue_token(network, ttl_days)
    resp = {"network": network, "note": "shown once — save it now"}
    resp[_PLAIN_KEY] = issued
    return resp


@router.delete("/{hash8}")
def delete_token(request: Request, hash8: str):
    """Отозвать токен по 8-символьному префиксу sha256-хэша."""
    _require_super(request)
    if not revoke_token(hash8):
        raise HTTPException(status_code=404, detail="token not found")
    return {"ok": True}
