"""Map import/export endpoints (network-map ↔ конфиг сети в БД)."""

import contextlib
import ipaddress
import logging
import re
import socket
import subprocess

from fastapi import APIRouter, HTTPException, Request

from config.generator import PHYSICAL_TYPES, _norm_groups

from . import shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/map", tags=["map"])

# Стандартный порт Nebula (импортируется из api.shared для единого источника)
NEBULA_DEFAULT_PORT = shared.NEBULA_DEFAULT_PORT


def _interface_ipv4() -> set[str]:
    """Все IPv4 всех интерфейсов: ip(8) на Linux, UDP-connect как фолбэк."""
    ips: set[str] = set()
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True, text=True, timeout=5)
        if out.returncode == 0:
            for m in re.finditer(r"inet (\d+(?:\.\d+){3})/", out.stdout):
                ips.add(m.group(1))
            if ips:
                return ips
    except (OSError, subprocess.TimeoutExpired):
        pass
    # Фолбэк: основной адрес маршрута до наружного сети (connect без отправки пакетов)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        with contextlib.suppress(OSError):
            s.connect(("8.8.8.8", 80))
            ips.add(str(s.getsockname()[0]))
        s.close()
    except OSError:
        pass
    return ips


def _local_ipv4_set() -> set[str]:
    """IPv4-адреса машины, на которой запущен менеджер."""
    ips: set[str] = set()
    hostname = socket.gethostname()
    try:
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ips.add(str(info[4][0]))
    except OSError:
        pass
    with contextlib.suppress(OSError):
        ips.add(socket.gethostbyname(hostname))
    ips |= _interface_ipv4()
    return ips


@router.post("/import")
def import_map(data: dict, request: Request):
    """Import map data (nodes/access_links from network-map) into конфиг сети (БД — единственное хранилище)."""
    is_net_admin = shared.is_network_admin(request)

    nodes = data.get("nodes", [])
    access_links = data.get("access_links", [])

    # Дубли имён узлов → 400: label — ключ конфига (new_hosts/new_lighthouse),
    # дубль молча затирает узел (тихая потеря данных). Проверка до построки словарей.
    seen_labels = set()
    for node in nodes:
        name = node.get("label", node.get("name", ""))
        if not name:
            continue
        if name in seen_labels:
            raise HTTPException(status_code=400, detail=f"Дубль имени узла '{name}'")
        seen_labels.add(name)

    config = shared.val.load_config()
    if config is None:
        # Новая сеть (нет в БД): сидируем net-name (конвенция: default → "nebula-net";
        # именованная сеть → её имя). Маяк для админа сети сидирует
        # apply_lighthouse_enforcement ниже.
        _name = shared.current_network()
        config = {"net-name": "nebula-net" if _name == "default" else _name}
    # dev = <net-name> (ОТОБРАЖАЕМОЕ имя сети), БЕЗ префикса "nebula-" — та же
    # инвариантность, что в save_config (api/config.py).
    config["dev"] = str(config.get("net-name") or "").strip() or shared.current_net_name()
    # routines: глобальная настройка сети (из payload или дефолт 4)
    config["routines"] = data.get("routines", 4)
    # handshakes: tuning рукопожатий (из payload или дефолт {})
    config["handshakes"] = data.get("handshakes", {}) or {}
    new_lighthouse = {}
    new_hosts = {}

    def _has_cyrillic(text):
        return any("\u0400" <= c <= "\u04ff" for c in text)

    for node in nodes:
        name = node.get("label", node.get("name", ""))
        if not name:
            continue
        if _has_cyrillic(name):
            msg = f"Имя узла содержит кириллицу: '{name}'"
            raise HTTPException(status_code=400, detail=f"{msg}. Только a-z, A-Z, 0-9, -, _")

        ip_nebula = node.get("ip_nebula", "")
        ipv6_nebula = node.get("ipv6_nebula", "")
        has_nebula = bool(ip_nebula or ipv6_nebula)

        entry = {
            "groups": node.get("groups", "home"),
            "nebula_ip": {},
            "port": node.get("port_nebula", str(NEBULA_DEFAULT_PORT)),
            "_map_id": node.get("id", ""),
            "_map_x": node.get("x", 0),
            "_map_y": node.get("y", 0),
        }
        if has_nebula:
            if node.get("ip_nebula"):
                entry["nebula_ip"]["ipv4"] = node["ip_nebula"]
            if node.get("ipv6_nebula"):
                entry["nebula_ip"]["ipv6"] = node["ipv6_nebula"]
        if node.get("ip_public"):
            entry["public_ip"] = node["ip_public"]
        if node.get("ip_local"):
            entry["ip_local"] = node["ip_local"]
        if node.get("desc"):
            entry["desc"] = node["desc"]
        if node.get("ssh_target"):
            entry["ssh_target"] = node["ssh_target"]
        if node.get("name"):
            entry["name"] = node["name"]
        if node.get("type") and node.get("type") != "host":
            entry["_node_type"] = node["type"]
        if node.get("ip_suffix"):
            with contextlib.suppress(ValueError, TypeError):
                entry["ip_suffix"] = int(node["ip_suffix"])
        # Base IPv4/IPv6 — префикс для авто-IP
        if node.get("base_ipv4"):
            entry["base_ipv4"] = node["base_ipv4"]
        if node.get("base_ipv6"):
            entry["base_ipv6"] = node["base_ipv6"]
        # Advertised Routes: список CIDR, нормализация через ip_network(strict=False)
        adv_raw = node.get("advertised_routes") or []
        if isinstance(adv_raw, str):
            adv_raw = [s.strip() for s in adv_raw.split(",") if s.strip()]
        adv_norm = []
        for raw in adv_raw:
            with contextlib.suppress(ValueError):
                adv_norm.append(str(ipaddress.ip_network(str(raw), strict=False)))
        if adv_norm:
            entry["advertised_routes"] = adv_norm
        # Subnet access group: группа, получающая полный доступ (any port)
        # к объявленным подсетям шлюза (правило local_cidr в генераторе).
        sgroup = str(node.get("subnet_access_group", "") or "").strip()
        if sgroup:
            entry["subnet_access_group"] = sgroup
        # Advertise Addrs: список ip:port (для port forwarding / multiple paths)
        adv_addrs_raw = node.get("advertise_addrs") or []
        if isinstance(adv_addrs_raw, str):
            adv_addrs_raw = [s.strip() for s in adv_addrs_raw.split(",") if s.strip()]
        if adv_addrs_raw:
            entry["advertise_addrs"] = adv_addrs_raw
        # Services: список {group, ports, proto} — сервисы, которые узел открывает.
        # Нормализация здесь; валидация — на записи (save_validated_config -> validate).
        svc_raw = node.get("services") or []
        svc_norm = []
        if isinstance(svc_raw, list):
            for svc in svc_raw:
                if isinstance(svc, dict) and str(svc.get("group", "") or "").strip():
                    svc_norm.append(
                        {
                            "group": str(svc["group"]).strip(),
                            "ports": str(svc.get("ports", "any") or "any").strip() or "any",
                            "proto": str(svc.get("proto", "any") or "any").strip() or "any",
                        }
                    )
        if svc_norm:
            entry["services"] = svc_norm
        # admin_access флаг (пишем только если задан; дефолт true — в генераторе)
        if "admin_access" in node:
            entry["admin_access"] = bool(node["admin_access"])
        # inline_certs флаг (пишем только если задан; дефолт false — в генераторе)
        if "inline_certs" in node:
            entry["inline_certs"] = bool(node["inline_certs"])

        if node.get("is_lh") or node.get("type") == "lighthouse":
            if is_net_admin:
                continue  # маяк read-only для админа сети (am_relay принудительно true)
            entry["am_lighthouse"] = True
            entry["am_relay"] = node.get("is_relay", False)
            # deployable: false для узлов без Nebula
            entry["_deployable"] = has_nebula
            new_lighthouse[name] = entry
        else:
            entry["am_relay"] = node.get("is_relay", False)
            # deployable: false только для типов БЕЗ Nebula-агента (PHYSICAL_TYPES).
            # phone НЕ исключается: телефон — клиент Nebula, ему нужны config.yaml/ca.crt,
            # но по SSH он не деплоится (фильтр NO_DEPLOY_TYPES в deployer.py и deploy.sh-цикле).
            entry["_deployable"] = has_nebula and node.get("type") not in PHYSICAL_TYPES
            new_hosts[name] = entry

        if "use_relays" in node:
            target = new_lighthouse.get(name) or new_hosts.get(name)
            if target:
                target["use_relays"] = node["use_relays"]

    # принуждение (единая точка): для админа сети lighthouse берётся ИЗ ХРАНИЛИЩА
    config = shared.apply_lighthouse_enforcement(request, config)
    if not is_net_admin:
        config["lighthouse"] = new_lighthouse
    config["hosts"] = new_hosts

    relay_ips = []
    for node_data in {**(config.get("lighthouse") or {}), **(config.get("hosts") or {})}.values():
        if node_data.get("am_relay"):
            ip = node_data.get("nebula_ip", {}).get("ipv4", "")
            if ip:
                relay_ips.append(ip.split("/")[0])
    config["relay_servers"] = relay_ips

    # Сохраняем позицию облака
    cloud_data = data.get("cloud")
    if cloud_data and cloud_data.get("visible"):
        config["internet"] = {
            "x": cloud_data.get("x", 0),
            "y": cloud_data.get("y", 0),
            "name": cloud_data.get("name", "Internet"),
        }
    elif "internet" in config:
        del config["internet"]

    if not config.get("net-name"):
        config["net-name"] = "nebula-net"

    if access_links is not None:
        config["access_links"] = access_links

    config.pop("ca_passphrase", None)
    try:
        shared.save_validated_config(config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Validation error: {exc}")

    return {"ok": True, "lighthouses": len(config.get("lighthouse") or {}), "hosts": len(new_hosts)}


@router.get("/export")
def export_map(request: Request):
    """Export конфиг сети как map data (nodes/access_links)."""
    config = shared.val.load_config()
    if config is None:
        # сети нет в БД → 404; конфиг есть, но невалиден → пустая карта
        if not shared._read_network_config(shared.current_network()):
            raise HTTPException(status_code=404, detail="Network config not found")
        config = {}
    data = _export_map_data(config)
    # Админ сети не видит чувствительные поля маяка: ssh_target (ssh-доступ
    # к машине супер-админа), public_ip и ip_local. Публичный адрес маяка
    # админу запрещён; маяк для админа — только пинг по nebula-адресу.
    if shared.is_network_admin(request):
        for node in data["nodes"]:
            if node.get("is_lh"):
                for key in ("ssh_target", "ip_public", "ip_local"):
                    node[key] = ""
    return data


def _admin_network_card(name: str, cfg: dict) -> dict:
    """Данные сводной карточки сети админа (сводная карта): отображаемое имя,
    диапазон адресов, привязанный маяк (bound_lighthouse), число узлов
    и флаг блокировки (blocked).

    Диапазон адресов — из СОБСТВЕННОГО маяка-заглушки сети (ключ секции
    lighthouse == имя сети; его nebula IP несут подсеть сети). bound_lighthouse —
    это имя маяка в сети СУПЕР-АДМИНА (на котором сеть создана) — отдельное
    поле карточки, не ключ секции lighthouse новой сети.
    """
    net_name = str(cfg.get("net-name") or "").strip() or name
    lh_section = cfg.get("lighthouse") or {}
    own_lh = lh_section.get(name) or next(iter(lh_section.values()), {}) or {}
    lh_name = str(cfg.get("bound_lighthouse") or "").strip() or next(iter(lh_section), "")
    # Диапазон адресов: base_ipv4 (адрес сети) с префиксом /24 — конвенция
    # проекта (та же пара base_ipv4/24 в _overlay_cidrs_of, api/shared.py).
    # Фолбэк — nebula IP маяка, если в нём явно задана маска.
    subnet = ""
    base4 = str(own_lh.get("base_ipv4") or "").strip()
    if base4:
        with contextlib.suppress(ValueError):
            subnet = str(ipaddress.ip_network(f"{base4}/24", strict=False))
    else:
        ip_full = str((own_lh.get("nebula_ip") or {}).get("ipv4", "") or "")
        if "/" in ip_full:
            with contextlib.suppress(ValueError):
                subnet = str(ipaddress.ip_network(ip_full, strict=False))
    return {
        "name": name,
        "net_name": net_name,
        "subnet": subnet,
        "lighthouse": lh_name,
        "nodes": len(cfg.get("hosts") or {}),
        "blocked": bool(cfg.get("blocked")),
    }


@router.get("/export-all")
def export_all(request: Request):
    """Сводная карта супер-админа: полноценная карта СВОЕЙ сети (default)
    + список сетей админов одной карточкой каждая (имя + диапазон адресов +
    привязанный маяк + число узлов + blocked).

    Только супер-админ — остальным 403 (админ сети видит свою карту через
    /api/map/export). Отдельной кнопки «Сводка» нет: сводный обзор и есть
    карта супер-админа с карточками сетей админов.
    """
    ident = getattr(request.state, "identity", None) or {}
    if ident.get("role") != "super":
        logger.warning(f"export-all attempted by non-super user: {ident.get('role')}")
        raise HTTPException(status_code=403, detail="super-admin required")
    own = _export_map_data(shared._read_network_config("default") or {})
    admin_networks = []
    for name in shared.list_networks():
        if name == "default":
            continue
        admin_networks.append(_admin_network_card(name, shared._read_network_config(name)))
    return {"network": own, "admin_networks": admin_networks}


def _export_map_data(config: dict) -> dict:
    """Сборка map data из конфига сети (общая для /export и /export-all)."""
    nodes = []
    access_links = list(config.get("access_links", []) or [])
    local_ips = _local_ipv4_set()

    def _is_local(data: dict) -> bool:
        """Узел локальный, если его IP совпадает с IP машины менеджера."""
        candidates = (
            data.get("nebula_ip", {}).get("ipv4", ""),
            data.get("public_ip", ""),
            data.get("ip_local", ""),
        )
        return any(str(ip).split("/")[0] in local_ips for ip in candidates if ip)

    # Читаем позицию облака из конфига
    internet = config.get("internet")
    cloud = {}
    if internet:
        cloud = {
            "visible": True,
            "x": internet.get("x", 0),
            "y": internet.get("y", 0),
            "name": internet.get("name", "Internet"),
        }

    def _node_entry(name: str, data: dict, is_lh: bool) -> dict:
        """Единственный билдер карты-ноды: lighthouse и host отличаются 3 полями."""
        nebula_ip = data.get("nebula_ip", {}) or {}
        groups = data.get("groups", "")
        entry = {
            # _map_id может быть пустым (узлы, заведённые мимо UI) — фолбэк на имя
            # узла. .get("_map_id", name) тут не годится: ключ существует со значением
            # '' и вернёт пустую строку, а id='' ломает на фронте драг/селекты по
            # data-id/data-node (узел с пустым id нельзя связать — targetId falsy).
            "id": data.get("_map_id") or name,
            "label": data.get("name", name),
            # Тип маяка всегда server (единственный допустимый тип; legacy нормализуется)
            "type": "server" if is_lh else data.get("_node_type", "host"),
            "ip_nebula": nebula_ip.get("ipv4", ""),
            "ipv6_nebula": nebula_ip.get("ipv6", ""),
            "port_nebula": data.get("port", str(NEBULA_DEFAULT_PORT)),
            "ip_public": data.get("public_ip", ""),
            "groups": _norm_groups(groups),  # единый нормализатор (str|list → список имён)
            "is_lh": is_lh,
            "is_relay": data.get("am_relay", False),
            "use_relays": data.get("use_relays", False),
            "ssh_target": data.get("ssh_target", ""),
            "ip_local": data.get("ip_local", ""),
            "desc": data.get("desc", ""),
            "advertised_routes": data.get("advertised_routes", []) or [],
            "subnet_access_group": data.get("subnet_access_group", "") or "",
            "advertise_addrs": data.get("advertise_addrs", []) or [],
            "has_nebula": bool(nebula_ip.get("ipv4") or nebula_ip.get("ipv6")),
            "is_local": _is_local(data),
            "x": data.get("_map_x", 0),
            "y": data.get("_map_y", 0),
            "ip_suffix": data.get("ip_suffix"),
            "base_ipv4": data.get("base_ipv4", ""),
            "base_ipv6": data.get("base_ipv6", ""),
            "services": data.get("services", []) or [],
            "admin_access": data.get("admin_access", True),
            "inline_certs": data.get("inline_certs", False),
        }
        if not is_lh:
            entry["deployable"] = data.get("_deployable", True)
        return entry

    for name, data in config.get("lighthouse", {}).items():
        nodes.append(_node_entry(name, data, is_lh=True))

    for name, data in config.get("hosts", {}).items():
        nodes.append(_node_entry(name, data, is_lh=False))

    return {
        "nodes": nodes,
        "access_links": access_links,
        "cloud": cloud,
        "routines": config.get("routines", 4),
        "handshakes": config.get("handshakes", {}),
    }
