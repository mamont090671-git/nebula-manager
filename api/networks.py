"""Network registry: list/create/delete networks.

Каждая сеть — строка в БД (единственное хранилище). Сеть "default" не удаляется.

Права:
- супер-админ: видит все сети, создает/удаляет любые;
- админ сети: видит только свою сеть (фильтр по identity), создание — только своей.
"""

import asyncio
import logging
import shlex
import shutil
import subprocess

from fastapi import APIRouter, HTTPException, Request

from config.deployer import SSH_BASE
from config.security import validate_network_name
from config.server_config import write_lock

from . import repository, shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/networks", tags=["networks"])


def _identity(request: Request) -> dict:
    return getattr(request.state, "identity", None) or {"role": "anonymous", "network": None}


def _lighthouse_unit(cfg: dict) -> str:
    """Systemd-юнит маяка сети: nebula-<имя-узла-маяка>.service.

    Совпадает с рендером {{SERVICE_NAME}} в templates/deploy.sh
    (api/config.py: nebula-<node_name>.service): юнит называется по имени
    УЗЛА (ключ секции lighthouse), а не по имени сети. Пустая строка — у
    сети нет маяка.
    """
    lh = cfg.get("lighthouse") or {}
    if not lh:
        return ""
    return f"nebula-{next(iter(lh))}.service"


def _lighthouse_ssh_host(cfg: dict) -> str:
    """SSH-хост маяка сети (ssh_target = user@host[:path] — берём user@host).

    Пустая строка — маяк на машине менеджера: systemctl выполняется ЛОКАЛЬНО.
    """
    for entry in (cfg.get("lighthouse") or {}).values():
        if isinstance(entry, dict) and entry.get("ssh_target"):
            return str(entry["ssh_target"]).split(":", 1)[0].strip()
    return ""


def _service_action(host: str, unit: str, action: str) -> tuple[bool, bool, str]:
    """Systemctl <action> <unit> на маяке сети: по ssh (host задан) или локально.

    Возвращает (успех, юнит_не_найден, детали ошибки).
    """
    if host:
        cmd = [
            "ssh",
            *SSH_BASE,
            "-o",
            "ConnectTimeout=10",
            host,
            f"systemctl {action} {shlex.quote(unit)}",
        ]
    else:
        cmd = ["systemctl", action, unit]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return False, False, f"{action} {unit}: {exc}"
    if r.returncode == 0:
        return True, False, ""
    err = (r.stderr or "").strip()
    return False, "not found" in err.lower(), err[:300]


def _set_blocked(name: str, blocked: bool) -> None:
    """Установить/снять флаг blocked в конфиге сети (extra-колонка БД —
    переживает рестарт). Read-modify-write под write_lock (конфиг читается
    целиком и пишется обратно без изменений, кроме флага)."""
    cfg = repository.get_network_dict(name)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"Сеть '{name}' не найдена")
    cfg["blocked"] = blocked
    with write_lock():
        repository.upsert_network(name, cfg)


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
    переключения в UI (fallback — внутреннее имя).
    blocked: список заблокированных сетей (флаг в конфиге, ставится супер-админом
    через POST /api/networks/{name}/block).
    """
    ident = _identity(request)
    is_network = ident.get("role") == "network"
    names = [str(ident.get("network") or "")] if is_network else shared.list_networks()
    net_names: dict[str, str] = {}
    blocked: list[str] = []
    for n in names:
        # конфиг читается ОДИН раз на сеть (net-name + blocked) — не по разу на поле
        cfg = shared._read_network_config(n)
        nn = str(cfg.get("net-name") or "").strip()
        net_names[n] = nn or n
        if cfg.get("blocked"):
            blocked.append(n)
    return {
        "role": "network" if is_network else ident.get("role"),
        "networks": names,
        "net_names": net_names,
        "blocked": blocked,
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
    # Каркас новой сети (CA + конфиг маяка) — сразу при создании, без отдельного
    # нажатия Generate. Генерация тяжёлая (subprocess nebula-cert) — в thread
    # pool, чтобы не блокировать event loop. Сбой генерации НЕ роняет создание:
    # сеть уже в БД, статус генерации вернём в ответе (повтор — через Generate).
    from . import config as _config

    scaffold: dict
    try:
        scaffold = await asyncio.to_thread(_config.generate_scaffold, name)
    except Exception as exc:
        logger.warning(f"Scaffold generation failed for network '{name}': {exc}")
        scaffold = {"error": str(exc)}
    return {"ok": True, "name": name, "scaffold": scaffold}


@router.delete("/{name}")
def delete_network(request: Request, name: str):
    """Удалить сеть (только супер-админ): строка БД + выходная папка сети
    (output/<net-name>/ — по отображаемому имени, не по внутреннему идентификатору)."""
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
    cfg = repository.get_network_dict(name)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"Сеть '{name}' не найдена")
    # Папка output строится от net-name — читаем его ДО удаления строки БД
    net_name = str(cfg.get("net-name") or "").strip() or name
    # Удалить сеть (каскад nodes/access_links) + её токены — иначе токен
    # бывшего админа продолжает аутентифицировать и позволяет воскресить сеть
    # (create_network разрешает админу сети только его имя).
    tokens_purged = repository.delete_network(name)
    out = shared.OUTPUT_DIR / net_name
    if out.exists():
        shutil.rmtree(out)
    logger.info(f"Network deleted successfully: {name}, tokens_purged={tokens_purged}")
    return {"ok": True, "name": name, "tokens_purged": tokens_purged}


@router.post("/{name}/block")
def block_network(request: Request, name: str):
    """Заблокировать сеть (только супер-админ): остановить сервис экземпляра
    сети на её маяке (узлы теряют связь) + поставить флаг blocked.

    Сервис: nebula-<имя-узла-маяка>.service на маяке — по ssh (если у маяка задан
    ssh_target) или локально (маяк = машина менеджера). Сеть 'default'
    блокировке не подлежит (409). Удаление — как прежде (DELETE /{name}).
    """
    ident = _identity(request)
    logger.info(f"Blocking network: user={ident.get('role')}, network={name}")

    if ident.get("role") != "super":
        logger.warning(f"Network block attempted by non-super user: {ident.get('role')}")
        raise HTTPException(status_code=403, detail="super-admin required")
    try:
        validate_network_name(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if name == "default":
        raise HTTPException(status_code=409, detail="Сеть 'default' не блокируется")
    cfg = repository.get_network_dict(name)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"Сеть '{name}' не найдена")

    host = _lighthouse_ssh_host(cfg)
    unit = _lighthouse_unit(cfg)
    if unit:
        ok, not_found, detail = _service_action(host, unit, "stop")
    else:
        ok, not_found, detail = False, True, "у сети нет маяка"
    if not ok and not not_found:
        raise HTTPException(status_code=502, detail=f"Не удалось остановить {unit}: {detail}")
    # not_found — сервиса нет = сеть уже не работает; флаг ставим (блокировка
    # достигнута), unblock потом потребует сначала задеплоить сеть
    _set_blocked(name, True)
    logger.info(f"Network blocked: {name}, service={'stopped' if ok else 'absent'}")
    return {"ok": True, "name": name, "blocked": True, "service": "stopped" if ok else "absent"}


@router.post("/{name}/unblock")
def unblock_network(request: Request, name: str):
    """Разблокировать сеть (только супер-админ): запустить сервис экземпляра
    сети на её маяке + снять флаг blocked."""
    ident = _identity(request)
    logger.info(f"Unblocking network: user={ident.get('role')}, network={name}")

    if ident.get("role") != "super":
        logger.warning(f"Network unblock attempted by non-super user: {ident.get('role')}")
        raise HTTPException(status_code=403, detail="super-admin required")
    try:
        validate_network_name(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if name == "default":
        raise HTTPException(status_code=409, detail="Сеть 'default' не блокировалась")
    cfg = repository.get_network_dict(name)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"Сеть '{name}' не найдена")

    host = _lighthouse_ssh_host(cfg)
    unit = _lighthouse_unit(cfg)
    if unit:
        ok, not_found, detail = _service_action(host, unit, "start")
    else:
        ok, not_found, detail = False, True, "у сети нет маяка"
    if not ok and not_found:
        raise HTTPException(status_code=409, detail=f"Сервис {unit} не найден — сначала задеплойте сеть")
    if not ok:
        raise HTTPException(status_code=502, detail=f"Не удалось запустить {unit}: {detail}")
    _set_blocked(name, False)
    logger.info(f"Network unblocked: {name}, service=started")
    return {"ok": True, "name": name, "blocked": False, "service": "started"}
