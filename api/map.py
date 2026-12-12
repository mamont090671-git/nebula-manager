"""Map import/export endpoints (network-map ↔ config-nebula.yaml)."""

import contextlib
import ipaddress
import re
import socket
import subprocess

import yaml
from fastapi import APIRouter, HTTPException, Request

from . import shared

router = APIRouter(prefix="/api/map", tags=["map"])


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
    """Import map data (nodes/links from network-map) into config-nebula.yaml."""
    is_net_admin = shared.is_network_admin(request)
    if not shared.active_config_path().exists():
        shared._backup_config()
        boot = {"net-name": "nebula-net"}
        if is_net_admin:
            # A3/D5: маяк-заглушка для сети админа появляется автоматически
            boot["lighthouse"] = {shared.current_network(): shared.placeholder_lighthouse(shared.current_network())}
        with open(shared.active_config_path(), "w", encoding="utf-8") as f:
            yaml.dump(boot, f)
        shared._protect_config()

    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    nodes = data.get("nodes", [])
    links = data.get("links", [])

    config = shared.val.load_config() or {}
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
            "port": node.get("port_nebula", "4242"),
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
        # Base IPv4/IPv6 — префикс для авто-IП
        if node.get("base_ipv4"):
            entry["base_ipv4"] = node["base_ipv4"]
        if node.get("base_ipv6"):
            entry["base_ipv6"] = node["base_ipv6"]
        # Advertised Routes (D1/D4): список CIDR, нормализация через ip_network(strict=False)
        adv_raw = node.get("advertised_routes") or []
        if isinstance(adv_raw, str):
            adv_raw = [s.strip() for s in adv_raw.split(",") if s.strip()]
        adv_norm = []
        for raw in adv_raw:
            with contextlib.suppress(ValueError):
                adv_norm.append(str(ipaddress.ip_network(str(raw), strict=False)))
        if adv_norm:
            entry["advertised_routes"] = adv_norm

        if node.get("is_lh") or node.get("type") == "lighthouse":
            if is_net_admin:
                # D5: маяк read-only для админа сети — узлы-маяки из payload игнорируются
                continue
            entry["am_lighthouse"] = True
            entry["am_relay"] = node.get("is_relay", False)
            # deployable: false для узлов без Nebula
            entry["_deployable"] = has_nebula
            new_lighthouse[name] = entry
        else:
            entry["am_relay"] = node.get("is_relay", False)
            # deployable: false для узлов без Nebula или физических устройств
            entry["_deployable"] = has_nebula and node.get("type") not in ("printer", "phone", "storage")
            new_hosts[name] = entry

        if "use_relays" in node:
            target = new_lighthouse.get(name) or new_hosts.get(name)
            if target:
                target["use_relays"] = node["use_relays"]

    # D5-принуждение (единая точка): для админа сети lighthouse берётся ИЗ ХРАНИЛИЩА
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

    if links is not None:
        config["_links"] = links

    is_valid, error = shared.val.validate(config)
    if not is_valid:
        raise HTTPException(status_code=400, detail=f"Validation error: {error}")

    config.pop("ca_passphrase", None)
    shared._backup_config()
    with open(shared.active_config_path(), "w", encoding="utf-8") as f:
        yaml.dump(config, f, default_flow_style=False, allow_unicode=True)

    return {"ok": True, "lighthouses": len(config.get("lighthouse") or {}), "hosts": len(new_hosts)}


@router.get("/export")
def export_map():
    """Export config-nebula.yaml as map data (nodes/links)."""
    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        config = {}

    nodes = []
    links = list(config.get("_links", []) or [])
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

    for name, data in config.get("lighthouse", {}).items():
        has_nebula = bool(data.get("nebula_ip", {}).get("ipv4") or data.get("nebula_ip", {}).get("ipv6"))
        nodes.append(
            {
                "id": data.get("_map_id", name),
                "label": data.get("name", name),
                "type": data.get("_node_type", "server"),  # тип маяка всегда server (единственный тип маяка)
                "ip_nebula": data.get("nebula_ip", {}).get("ipv4", ""),
                "ipv6_nebula": data.get("nebula_ip", {}).get("ipv6", ""),
                "port_nebula": data.get("port", "4242"),
                "ip_public": data.get("public_ip", ""),
                "groups": (
                    data.get("groups", "")
                    if isinstance(data.get("groups"), list)
                    else (data.get("groups", "").split(",") if data.get("groups") else [])
                ),
                "is_lh": True,
                "is_relay": data.get("am_relay", False),
                "use_relays": data.get("use_relays", False),
                "ssh_target": data.get("ssh_target", ""),
                "ip_local": data.get("ip_local", ""),
                "desc": data.get("desc", ""),
                "advertised_routes": data.get("advertised_routes", []) or [],
                "has_nebula": has_nebula,
                "is_local": _is_local(data),
                "x": data.get("_map_x", 0),
                "y": data.get("_map_y", 0),
                "ip_suffix": data.get("ip_suffix"),
                "base_ipv4": data.get("base_ipv4", ""),
                "base_ipv6": data.get("base_ipv6", ""),
            }
        )

    for name, data in config.get("hosts", {}).items():
        has_nebula = bool(data.get("nebula_ip", {}).get("ipv4") or data.get("nebula_ip", {}).get("ipv6"))
        nodes.append(
            {
                "id": data.get("_map_id", name),
                "label": data.get("name", name),
                "type": data.get("_node_type", "host"),
                "ip_nebula": data.get("nebula_ip", {}).get("ipv4", ""),
                "ipv6_nebula": data.get("nebula_ip", {}).get("ipv6", ""),
                "port_nebula": data.get("port", "4242"),
                "ip_public": data.get("public_ip", ""),
                "groups": (
                    data.get("groups", "")
                    if isinstance(data.get("groups"), list)
                    else (data.get("groups", "").split(",") if data.get("groups") else [])
                ),
                "is_lh": False,
                "is_relay": data.get("am_relay", False),
                "use_relays": data.get("use_relays", False),
                "ssh_target": data.get("ssh_target", ""),
                "ip_local": data.get("ip_local", ""),
                "desc": data.get("desc", ""),
                "advertised_routes": data.get("advertised_routes", []) or [],
                "has_nebula": has_nebula,
                "is_local": _is_local(data),
                "x": data.get("_map_x", 0),
                "y": data.get("_map_y", 0),
                "deployable": data.get("_deployable", True),
                "ip_suffix": data.get("ip_suffix"),
                "base_ipv4": data.get("base_ipv4", ""),
                "base_ipv6": data.get("base_ipv6", ""),
            }
        )

    if not links:
        links = []

    return {"nodes": nodes, "links": links, "cloud": cloud}
