"""Эндпоинт системной информации узла: детекция ОС/архитектуры/init-системы/root через SSH."""

import logging
import subprocess

from fastapi import APIRouter, HTTPException, Request

from . import shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/node", tags=["node"])

# SSH_BASE дублируется из config/deployer.py (импорт через relative path невозможен в FastAPI-роутерах)
SSH_BASE = ["-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/tmp/nebula_known_hosts"]


@router.get("/{node_name}/system-info")
async def get_node_system_info(node_name: str, request: Request):
    """Детекция информации об ОС узла через SSH."""
    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=404, detail="Network config not found")

    all_nodes = {**config.get("lighthouse", {}), **config.get("hosts", {})}
    node_data = all_nodes.get(node_name)
    if not node_data:
        raise HTTPException(status_code=404, detail=f"Node '{node_name}' not found")

    ssh_target = node_data.get("ssh_target", "")
    if not ssh_target:
        raise HTTPException(status_code=400, detail="no ssh_target")

    remote_host = ssh_target.split(":", 1)[0]

    # Одна SSH-команда для всей информации
    cmd = (
        'echo "OS: $(cat /etc/os-release 2>/dev/null | grep PRETTY_NAME | cut -d\'"\' -f2 || uname -s)"\n'
        'echo "ARCH: $(uname -m)"\n'
        'echo "INIT: $(if [ -d /run/systemd/system ]; then echo systemd;'
        ' elif [ -f /etc/openwrt_release ]; then echo openwrt; else echo unknown; fi)"\n'
        'echo "ROOT: $(id -u)"'
    )

    try:
        r = subprocess.run(
            ["ssh", *SSH_BASE, "-o", "ConnectTimeout=5", remote_host, cmd],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if r.returncode != 0:
            raise HTTPException(status_code=502, detail=f"ssh failed: {r.stderr[:200]}")

        info = {}
        for line in r.stdout.strip().split("\n"):
            if ":" in line:
                key, value = line.split(":", 1)
                info[key.strip().lower()] = value.strip()

        # Проверка поддержки
        init_system = info.get("init", "unknown")
        supported = init_system in ("systemd", "openwrt")
        has_root = info.get("root") == "0"

        warnings = []
        if not supported:
            warnings.append(f"Init system '{init_system}' not supported")
        if not has_root:
            warnings.append("No root access")

        return {
            "os": info.get("os", "unknown"),
            "arch": info.get("arch", "unknown"),
            "init_system": init_system,
            "supported": supported,
            "has_root": has_root,
            "warnings": warnings,
        }
    except (subprocess.TimeoutExpired, OSError) as e:
        raise HTTPException(status_code=502, detail=str(e)[:200])
