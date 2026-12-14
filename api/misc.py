"""Miscellaneous endpoints: backup, ansible inventory, shutdown."""

import io
import json
import os
import signal
import tarfile
from datetime import datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from config.server_config import allow_shutdown  # noqa: E402

from . import shared

router = APIRouter(prefix="/api", tags=["misc"])


@router.post("/backup/create")
def create_backup():
    """Create backup of output/ + config-nebula.yaml as tar.gz."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        if shared.active_config_path().exists():
            tar.add(shared.active_config_path(), arcname="config/config-nebula.yaml")
        if shared.OUTPUT_DIR.exists():
            for item in shared.OUTPUT_DIR.rglob("*"):
                if item.is_file():
                    arcname = str(item.relative_to(shared.OUTPUT_DIR))
                    tar.add(item, arcname=f"output/{arcname}")

    buffer.seek(0)
    data = buffer.getvalue()
    filename = f"nebula-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}" + ".tar.gz"

    return Response(
        content=data,
        media_type="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/ansible-inventory")
def ansible_inventory():
    """Get Ansible dynamic inventory as JSON."""
    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    inventory = shared.inv.build_inventory(config)
    return inventory


@router.get("/ansible-inventory/download")
def ansible_inventory_download():
    """Download Ansible inventory as JSON file."""
    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    inventory = shared.inv.build_inventory(config)
    # A2: per-network изоляция (Фаза 5) — файл сети пишется в её output-каталог,
    # а не в плоский output/ (иначе две сети перезатирают файл друг друга).
    # Каталог мог не создаваться (generate ещё не было) — mkdir перед записью.
    inv_dir = shared.active_output_dir()
    inv_dir.mkdir(parents=True, exist_ok=True)
    inv_path = inv_dir / "ansible_inventory.json"
    with open(inv_path, "w", encoding="utf-8") as f:
        json.dump(inventory, f, indent=2, ensure_ascii=False)
    return FileResponse(str(inv_path), media_type="application/json", filename="ansible_inventory.json")


@router.get("/shutdown-status")
def shutdown_status():
    """Return current ALLOW_SHUTDOWN value."""
    from config.server_config import allow_shutdown as _allow_shutdown

    return {"allow_shutdown": _allow_shutdown()}


@router.get("/flags-status")
def flags_status():
    """Требование 2026-12-14: состояние опциональных кнопок тулбара (по аналогии
    с /shutdown-status). ALLOW_DEPLOY гейтит только массовый деплой (/deploy/push);
    индивидуальный deploy-single не гейтится. ALLOW_NETWORKS гейтит только создание
    сетей (POST /api/networks)."""
    from config.server_config import allow_deploy as _allow_deploy
    from config.server_config import allow_networks as _allow_networks

    return {"allow_deploy": _allow_deploy(), "allow_networks": _allow_networks()}


@router.post("/shutdown")
def shutdown():
    """Graceful shutdown. Requires ALLOW_SHUTDOWN=true."""
    if not allow_shutdown():
        raise HTTPException(status_code=403, detail="Shutdown is disabled. Set ALLOW_SHUTDOWN=true in .env")
    os.kill(os.getpid(), signal.SIGTERM)
    return {"ok": True, "message": "Shutting down..."}


@router.post("/auth/rotate")
def auth_rotate():
    """Rotate API token. Только супер-админ (эндпоинт в _SERVER_ONLY_PREFIXES, main.py)."""
    from config.security import rotate_token

    new_token = rotate_token()
    return {"ok": True, "message": "Token rotated", "new_token": new_token}
