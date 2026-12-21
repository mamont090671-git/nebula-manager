"""Miscellaneous endpoints: backup, ansible inventory, shutdown."""

import io
import json
import logging
import os
import signal
import tarfile
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from config.server_config import allow_shutdown, atomic_write_text  # noqa: E402

from . import shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["misc"])


@router.post("/backup/create")
def create_backup():
    """Create backup of output/ + config-nebula.yaml + SQLite DB as tar.gz."""
    import sqlite3
    import tempfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        if shared.active_config_path().exists():
            tar.add(shared.active_config_path(), arcname="config/config-nebula.yaml")
        # SQLite БД — консистентный снимок через backup API (WAL-safe):
        # src.backup(dst) копирует БД даже при активных читателях.
        from api import db

        db_file = db.db_path()
        if db_file.exists():
            fd, tmp_db = tempfile.mkstemp(suffix=".db")
            os.close(fd)
            try:
                src_conn = sqlite3.connect(str(db_file))
                dst_conn = sqlite3.connect(tmp_db)
                try:
                    src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
                    src_conn.close()
                tar.add(tmp_db, arcname="db/nebula.db")
            finally:
                if os.path.exists(tmp_db):
                    os.unlink(tmp_db)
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
    # per-network изоляция — файл сети пишется в её output-каталог,
    # а не в плоский output/ (иначе две сети перезатирают файл друг друга).
    # Каталог мог не создаваться (generate ещё не было) — mkdir перед записью.
    inv_dir = shared.active_output_dir()
    inv_dir.mkdir(parents=True, exist_ok=True)
    inv_path = inv_dir / "ansible_inventory.json"
    atomic_write_text(inv_path, json.dumps(inventory, indent=2, ensure_ascii=False))
    return FileResponse(str(inv_path), media_type="application/json", filename="ansible_inventory.json")


@router.get("/shutdown-status")
def shutdown_status():
    """Return current ALLOW_SHUTDOWN value."""
    from config.server_config import allow_shutdown as _allow_shutdown

    return {"allow_shutdown": _allow_shutdown()}


@router.get("/flags-status")
def flags_status():
    """состояние опциональных кнопок тулбара (по аналогии
    с /shutdown-status). ALLOW_DEPLOY гейтит только массовый деплой (/deploy/push);
    индивидуальный deploy-single не гейтится. ALLOW_NETWORKS гейтит только создание
    сетей (POST /api/networks)."""
    from config.server_config import allow_deploy as _allow_deploy
    from config.server_config import allow_networks as _allow_networks

    return {"allow_deploy": _allow_deploy(), "allow_networks": _allow_networks()}


@router.post("/shutdown")
def shutdown(request: Request):
    """Graceful shutdown. Requires ALLOW_SHUTDOWN=true."""
    identity = getattr(request.state, "identity", None)
    logger.info(f"Shutdown request: user={identity}")

    if not allow_shutdown():
        logger.warning(f"Shutdown attempted but disabled: user={identity}")
        raise HTTPException(status_code=403, detail="Shutdown is disabled. Set ALLOW_SHUTDOWN=true in .env")

    logger.info(f"Shutdown initiated: user={identity}")
    os.kill(os.getpid(), signal.SIGTERM)
    return {"ok": True, "message": "Shutting down..."}


@router.post("/auth/rotate")
def auth_rotate(request: Request):
    """Rotate API token. Только супер-админ (эндпоинт в _SERVER_ONLY_PREFIXES, main.py)."""
    from config.security import rotate_token

    identity = getattr(request.state, "identity", None)
    logger.info(f"Token rotation request: user={identity}")

    new_token = rotate_token()
    logger.info(f"Token rotated successfully: user={identity}")
    return {"ok": True, "message": "Token rotated", "new_token": new_token}
