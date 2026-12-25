"""Глобальные настройки супер-админа (ключ-значение в БД).

Пока одна настройка: «маяк для новых сетей» (new_net_lighthouse) — имя узла-
маяка из сети супер-админа (default), на котором создаются НОВЫЕ сети.
Существующие сети не перепривязываются — настройка действует только на
создание (решение пользователя, P2 плана сводной карты).

Доступ ТОЛЬКО супер-админ: middleware-гейт (_SERVER_ONLY_PREFIXES в main.py)
+ проверка роли в эндпоинтах (защита в глубину).
"""

import logging

from fastapi import APIRouter, HTTPException, Request

from . import repository, shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["settings"])

# Ключи глобальных настроек, доступные через API (whitelist).
SETTING_KEYS = {"new_net_lighthouse", "ping_interval"}


def _identity(request: Request) -> dict:
    return getattr(request.state, "identity", None) or {"role": "anonymous", "network": None}


def _require_super(request: Request) -> None:
    ident = _identity(request)
    if ident.get("role") != "super":
        logger.warning(f"Settings access attempted by non-super user: {ident.get('role')}")
        raise HTTPException(status_code=403, detail="super-admin required")


def _default_lighthouses() -> list[dict]:
    """Узлы-маяки сети супер-админа (default): имя + публичный IP.

    Источник списка для выбора «маяка для новых сетей» — маяки-узлы в сети
    супер-админа (как в макете сводной карты).
    """
    cfg = shared._read_network_config("default") or {}
    out = []
    for name, entry in (cfg.get("lighthouse") or {}).items():
        if not isinstance(entry, dict):
            continue
        out.append({"name": name, "public_ip": str(entry.get("public_ip") or "").strip()})
    return out


@router.get("")
def get_settings(request: Request):
    """Глобальные настройки + список доступных маяков (только супер-админ)."""
    _require_super(request)
    return {
        "new_net_lighthouse": repository.get_setting("new_net_lighthouse"),
        "ping_interval": repository.get_setting("ping_interval", "30000"),
        "lighthouses": _default_lighthouses(),
    }


@router.post("")
async def set_settings(request: Request):
    """Обновить глобальные настройки (только супер-админ).

    Тело: {"new_net_lighthouse": "<имя маяка>" | ""}. Пустая строка — сброс
    настройки (новые сети возвращаются к авто-деривации). Имя маяка обязано
    существовать в секции lighthouse сети default — иначе 400.
    """
    _require_super(request)
    body = await shared._json_body(request)
    unknown = body.keys() - SETTING_KEYS
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"Неизвестные ключи настройки: {', '.join(sorted(unknown))}",
        )
    lh = str(body.get("new_net_lighthouse", "") or "").strip()
    if lh:
        default_lh = (shared._read_network_config("default") or {}).get("lighthouse") or {}
        if lh not in default_lh:
            raise HTTPException(
                status_code=400,
                detail=f"Маяк '{lh}' не найден в сети супер-админа — выберите из доступных",
            )
    repository.set_setting("new_net_lighthouse", lh)

    # Ping interval: валидация (5000-300000 мс, дефолт 30000)
    ping_interval = str(body.get("ping_interval", "") or "").strip()
    if ping_interval:
        try:
            ping_val = int(ping_interval)
            if ping_val < 5000 or ping_val > 300000:
                raise HTTPException(
                    status_code=400,
                    detail=f"Ping interval: число 5000-300000 мс, получено {ping_val}",
                )
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=f"Ping interval: должно быть числом, получено '{ping_interval}'",
            )
    else:
        ping_interval = "30000"  # дефолт
    repository.set_setting("ping_interval", ping_interval)

    logger.info(f"Settings updated: new_net_lighthouse='{lh}', ping_interval='{ping_interval}'")
    return {"ok": True, "new_net_lighthouse": lh, "ping_interval": ping_interval}
