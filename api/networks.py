"""Network registry: list/create/delete networks.

Каждая сеть — строка в БД (единственное хранилище). Сеть "default" не удаляется.

Права:
- супер-админ: видит все сети, создает/удаляет любые;
- админ сети: видит только свою сеть (фильтр по identity), создание — только своей.
"""

import logging
import shutil

from fastapi import APIRouter, HTTPException, Request

from config.security import validate_network_name
from config.server_config import write_lock

from . import repository, shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/networks", tags=["networks"])


def _identity(request: Request) -> dict:
    return getattr(request.state, "identity", None) or {"role": "anonymous", "network": None}


def _net_name_of(name: str) -> str:
    """Отображаемое имя сети (net-name из её конфига), fallback — внутреннее имя.

    Требование пользователя 2026-12-12: кнопки переключения сетей показывают
    ИМЯ СЕТИ, которое она показывает (net-name), а не внутренний идентификатор;
    «default» как надпись — нет.
    """
    try:
        data = shared._read_network_config(name)
        nn = str(data.get("net-name") or "").strip()
        if nn:
            return nn
    except Exception:
        pass
    return name


def _empty_network(name: str, source: dict | None = None) -> dict:
    """Минимальный валидный каркас новой сети (формат конфигурации сети).

    маяк появляется в каждой сети автоматически при создании (заглушка;
    точный IP/порт задаёт супер-админ). Для админа сети маяк READ-ONLY.
    source — маяк из сети супер-админа, на котором создаётся новая сеть
    (настройка «маяк для новых сетей»); None — авто-деривация.
    """
    return {
        "net-name": name,
        # tun.dev = <net-name> (имя сети), БЕЗ префикса "nebula-".
        # У новой сети net-name == внутреннему имени, поэтому dev = name.
        "dev": name,
        "lighthouse": {name: shared.placeholder_lighthouse(name, source=source)},
        "hosts": {},
        "blocklist": [],
    }


@router.get("")
def get_networks(request: Request):
    """Список сетей. Супер-админ видит все; админ сети — только свою (даже до создания файла).

    net_names: отображаемое имя каждой сети (net-name из её конфига) — для кнопок
    переключения в UI.
    """
    ident = _identity(request)
    is_network = ident.get("role") == "network"
    names = [str(ident.get("network") or "")] if is_network else shared.list_networks()
    return {
        "role": "network" if is_network else ident.get("role"),
        "networks": names,
        "net_names": {n: _net_name_of(n) for n in names},
    }


@router.post("")
async def create_network(request: Request):
    """Создать сеть. SUPER: любое уникальное имя; admin сети: только имя, привязанное к его токену.

    Дубль существующей сети → 409. Имя "default" → 409 (зарезервировано).
    """
    ident = _identity(request)
    logger.info(f"Creating network: user={ident.get('role')}, network={ident.get('network')}")

    # создание сетей опционально (ALLOW_NETWORKS в .env).
    # Удаление сетей и выдача токенов НЕ гейтятся — по требованию.
    from config.server_config import allow_networks

    if not allow_networks():
        logger.warning("Network creation attempted but disabled (ALLOW_NETWORKS=false)")
        raise HTTPException(status_code=403, detail="Network creation is disabled. Set ALLOW_NETWORKS=true in .env")
    body = await shared._json_body(request)
    name = str(body.get("name", ""))
    try:
        name = validate_network_name(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if name == "default":
        raise HTTPException(status_code=409, detail="Имя 'default' зарезервировано")
    # Лимит 15 символов (IFNAMSIZ=16, tun.dev = <net-name> = имя TUN-интерфейса)
    # уже enforced в validate_network_name (NETWORK_NAME_RE {1,15}) → 400 выше.
    if ident.get("role") == "network" and ident.get("network") != name:
        raise HTTPException(status_code=403, detail="Админ сети может создать только свою сеть")

    # Check-then-write под process-wide локом: иначе два одновременных создания
    # одной сети оба пройдут проверку дубля и запишут строку.
    # write_lock — RLock (ср. save_validated_config): вложенный захват не дедлокится.
    with write_lock():
        # ЖЁСТКИЙ ЗАПРЕТ: двух сетей с одинаковым именем не быть.
        # Сравнение БЕЗ учёта регистра: "OFFICE" и "office" — одно имя
        # (tun.dev = <net-name> → конфликт имён TUN-интерфейсов).
        for existing in shared.list_networks():
            if existing.lower() == name.lower():
                raise HTTPException(
                    status_code=409,
                    detail=f"Сеть '{name}' уже существует; имена сетей уникальны без учёта регистра",
                )
        # имя сети не должно коллизировать с каталогом output/<имя> —
        # иначе DELETE сети удалил бы артефакты узла default-сети с тем же именем.
        if (shared.OUTPUT_DIR / name).exists():
            raise HTTPException(status_code=409, detail=f"Имя сети '{name}' конфликтует с каталогом output/{name}")

        empty = _empty_network(name)
        # Маяк для НОВЫХ сетей (глобальная настройка супер-админа): новая сеть
        # привязывается к выбранному маяку из сети супер-админа — публичный IP
        # и ssh берутся из него. Настройка не задана (или маяк удалён) —
        # фолбэк на авто-деривацию (прежнее поведение). СУЩЕСТВУЮЩИЕ сети не
        # перепривязываются — настройка действует только на создание.
        lh_setting = str(repository.get_setting("new_net_lighthouse") or "").strip()
        default_lh = (shared._read_network_config("default") or {}).get("lighthouse") or {}
        source = default_lh.get(lh_setting) if lh_setting else None
        if not isinstance(source, dict):
            source = None
        if source is not None:
            empty["lighthouse"][name] = shared.placeholder_lighthouse(name, source=source)
            empty["bound_lighthouse"] = lh_setting
        else:
            # Фиксируем маяк, который фактически использован (первый с public_ip
            # в сети default) — для отображения привязки на сводной карте.
            _, _, used_lh = shared._default_lighthouse_public()
            if used_lh:
                empty["bound_lighthouse"] = used_lh
        # ЖЁСТКИЙ ЗАПРЕТ: overlay-подсети разных сетей не пересекаются.
        # Авто-адресация обычно уже выдаёт свободную подсеть — это страховка (напр.,
        # две сети без якоря получили бы одинаковый фолбэк 0.0.0.0/32).
        conflicts = shared.find_overlay_conflicts(name, empty)
        if conflicts:
            raise HTTPException(
                status_code=400,
                detail="ЖЁСТКИЙ ЗАПРЕТ: пересечение overlay-подсетей — "
                + "; ".join(conflicts)
                + ". Выберите другую подсеть.",
            )
        # БД — единственное хранилище
        repository.upsert_network(name, empty)
    return {"ok": True, "name": name}


@router.delete("/{name}")
def delete_network(request: Request, name: str):
    """Удалить сеть (только супер-админ): строка БД + output/<name>/."""
    ident = _identity(request)
    logger.info(f"Deleting network: user={ident.get('role')}, network={name}")

    if ident.get("role") != "super":
        logger.warning(f"Network deletion attempted by non-super user: {ident.get('role')}")
        raise HTTPException(status_code=403, detail="super-admin required")
    if name == "default":
        raise HTTPException(status_code=409, detail="Сеть 'default' не удаляется")
    try:
        validate_network_name(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    # БД — единственное хранилище: 404 если сети нет
    if repository.get_network_dict(name) is None:
        raise HTTPException(status_code=404, detail=f"Сеть '{name}' не найдена")
    # Удалить сеть (каскад nodes/access_links) + её токены — иначе токен
    # бывшего админа продолжает аутентифицировать и позволяет воскресить сеть
    # (create_network разрешает админу сети только его имя).
    tokens_purged = repository.delete_network(name)
    out = shared.OUTPUT_DIR / name
    if out.exists():
        shutil.rmtree(out)
    logger.info(f"Network deleted successfully: {name}, tokens_purged={tokens_purged}")
    return {"ok": True, "name": name, "tokens_purged": tokens_purged}
