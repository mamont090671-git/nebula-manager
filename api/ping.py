"""Ping endpoints: fast_ping по всем IPv4/IPv6-адресам карточек узлов."""

import logging
import re
import subprocess

from fastapi import APIRouter, HTTPException, Request

from . import shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ping", tags=["ping"])

FAST_PING = shared.PROJECT_DIR / "fast_ping"
PING_TIMEOUT = 5  # секунд на весь вызов

_STATUS_RE = re.compile(r"\[\s*(ONLINE|OFFLINE|ERROR)\s*\]\s*(\S+)")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
# цель пинга — IPv4/IPv6/hostname. Значение, начинающееся с '-', или
# значение с пробелами — не цель, а попытка подсунуть fast_ping флаг (argv-инъекция).
_SAFE_TARGET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


def collect_ping_targets(config: dict, is_admin: bool = False) -> list[str]:
    """Собрать все IPv4/IPv6-адреса из карточек узлов.

    Источники на каждый узел: nebula_ip.ipv4/ipv6 (dict) или nebula_ip
    (строка), public_ip / ip_public, ip_local. Пустые пропускаются,
    CIDR-префикс срезается, дубли убираются с сохранением порядка.

    Для админа сети маяк пингуется ТОЛЬКО по nebula-адресам: public_ip и
    ip_local маяка не раскрываются — иначе публичный адрес маяка утекал бы
    ключами ответа /api/ping (требование: админ не видит публичный адрес
    маяка; маяк для админа — только пинг). Узлы-хосты админа — без ограничений.
    """
    targets: list[str] = []
    seen: set[str] = set()
    sections = (
        ("lighthouse", config.get("lighthouse") or {}),
        ("hosts", config.get("hosts") or {}),
    )
    for section_name, section in sections:
        for node in section.values():
            if not isinstance(node, dict):
                continue
            candidates = []
            nebula_ip = node.get("nebula_ip")
            if isinstance(nebula_ip, dict):
                candidates.append(nebula_ip.get("ipv4", ""))
                candidates.append(nebula_ip.get("ipv6", ""))
            elif isinstance(nebula_ip, str):
                candidates.append(nebula_ip)
            if not (is_admin and section_name == "lighthouse"):
                candidates.append(node.get("public_ip", "") or node.get("ip_public", ""))
                candidates.append(node.get("ip_local", ""))
            for raw in candidates:
                addr = str(raw or "").strip().split("/")[0]
                if addr and addr not in seen and _SAFE_TARGET_RE.match(addr):
                    seen.add(addr)
                    targets.append(addr)
    return targets


def parse_ping_output(stdout: str) -> dict[str, str]:
    """Разобрать вывод fast_ping: ONLINE → up, OFFLINE/ERROR → down."""
    stdout = _ANSI_RE.sub("", stdout)
    results: dict[str, str] = {}
    for line in stdout.splitlines():
        m = _STATUS_RE.search(line)
        if not m:
            continue
        status, addr = m.group(1), m.group(2)
        results[addr] = "up" if status == "ONLINE" else "down"
    return results


def _load_config() -> dict | None:
    """Конфиг сети: SQLite — единый источник истины.

    None, если сети нет в БД. Читает через shared._read_network_config (DB-only).
    """
    data = shared._read_network_config(shared.current_network())
    return data or None


@router.get("")
def ping_all(request: Request):
    """GET /api/ping — пинг всех IPv4/IPv6-адресов узлов через fast_ping."""
    if not FAST_PING.is_file():
        raise HTTPException(status_code=503, detail="fast_ping not built — run install.sh")
    config = _load_config()
    is_admin = shared.is_network_admin(request)
    targets = collect_ping_targets(config, is_admin=is_admin) if config else []
    if not targets:
        return {"results": {}}
    try:
        proc = subprocess.run(
            [str(FAST_PING), "-c", "1", *targets],
            capture_output=True,
            text=True,
            timeout=PING_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return {"results": {}, "error": "fast_ping timeout"}
    except OSError as e:
        return {"results": {}, "error": str(e)}
    return {"results": parse_ping_output(proc.stdout)}
