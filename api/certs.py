"""Certificate management endpoints."""

import datetime
import io
import json
import os
import subprocess

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from . import shared

router = APIRouter(prefix="/api/certs", tags=["certs"])


@router.post("/generate-ca")
async def generate_ca(request: Request):
    """Generate CA certificate (with optional passphrase)."""
    import asyncio

    # Read body before threadpool
    try:
        body = await request.json()
    except Exception:
        body = {}
    passphrase = body.get("passphrase", "") if body else ""

    def _blocking_work():
        import subprocess as _subp

        if not shared.active_config_path().exists():
            raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

        config = shared.val.load_config()
        if config is None:
            raise HTTPException(status_code=400, detail="Invalid config")

        network_name = config.get("net-name", "nebula-net")
        ca_passphrase = os.environ.get("NEBULA_CA_PASSPHRASE", "")
        if not ca_passphrase:
            ca_passphrase = passphrase

        nebula_cert = shared.find_nebula_cert()
        if not nebula_cert:
            raise HTTPException(status_code=500, detail="nebula-cert not found. Install in for-all/ or PATH.")

        ca_dir = shared.active_output_dir() / "ca"
        ca_dir.mkdir(parents=True, exist_ok=True)

        ca_crt = ca_dir / "ca.crt"
        ca_key = ca_dir / "ca.key"
        if ca_crt.exists() and ca_key.exists():
            return {"ok": True, "ca_dir": str(ca_dir), "encrypted": bool(ca_passphrase), "exists": True}

        cmd = [
            nebula_cert,
            "ca",
            "-name",
            network_name,
            "-version",
            "2",
            "-out-key",
            str(ca_dir / "ca.key"),
            "-out-crt",
            str(ca_dir / "ca.crt"),
        ]
        env = {}
        if ca_passphrase:
            cmd.append("-encrypt")
            env["NEBULA_CA_PASSPHRASE"] = ca_passphrase

        try:
            result = _subp.run(cmd, capture_output=True, text=True, timeout=30, env={**os.environ, **env})
            if result.returncode != 0:
                raise HTTPException(status_code=500, detail=f"CA generation failed: {result.stderr}")
            shared.secure_output_dir(shared.active_output_dir())
            return {"ok": True, "ca_dir": str(ca_dir), "encrypted": bool(ca_passphrase)}
        except _subp.TimeoutExpired:
            raise HTTPException(status_code=500, detail="CA generation timed out")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"CA generation error: {e}")

    result = await asyncio.to_thread(_blocking_work)
    return result


@router.post("/generate-host-certs")
async def generate_host_certs(request: Request):
    """Generate host certificates for all nodes."""
    import asyncio

    try:
        body = await request.json()
    except Exception:
        body = {}
    passphrase = body.get("passphrase", "") if body else ""

    def _blocking_work(passphrase: str):
        config = shared.val.load_config()
        if config is None:
            raise HTTPException(status_code=400, detail="Invalid config")
        # D5: админ сети не перевыпускает certs маяка — только супер-админ
        if shared.is_network_admin(request):
            config = {**config, "lighthouse": {}}
        return shared.gen.generate_host_certs(
            config,
            passphrase,
            output_dir=shared.active_output_dir(),
            find_nebula_cert=shared.find_nebula_cert,
            output_dir_cls=type(shared.OUTPUT_DIR),
        )

    return await asyncio.to_thread(_blocking_work, passphrase)


@router.get("/status")
def certs_status():
    """Get status of all certificates."""
    ca_crt = shared.active_output_dir() / "ca" / "ca.crt"
    if not ca_crt.exists():
        raise HTTPException(status_code=404, detail="CA not found")

    nebula_cert = shared.find_nebula_cert()
    if not nebula_cert:
        return {"error": "nebula-cert not found"}

    results = {"ca": {}, "hosts": [], "lighthouses": []}

    try:
        result = subprocess.run(
            [nebula_cert, "print", "-path", str(ca_crt)], capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            data = json.loads(result.stdout)
            not_after = data.get("details", {}).get("notAfter", "")
            results["ca"] = {"notAfter": not_after}
    except Exception:
        results["ca"] = {"error": "could not read"}

    for node_dir in shared.active_output_dir().glob("*/"):
        if node_dir.name == "ca":
            continue
        for crt_file in node_dir.glob("*.crt"):
            try:
                result = subprocess.run(
                    [nebula_cert, "print", "-path", str(crt_file)], capture_output=True, text=True, timeout=10
                )
                if result.returncode == 0:
                    data = json.loads(result.stdout)
                    details = data.get("details", {})
                    not_after = details.get("notAfter", "")
                    now = datetime.datetime.now(datetime.UTC)
                    if not_after:
                        expiry = datetime.datetime.fromisoformat(not_after)
                        if expiry.tzinfo:
                            expiry = expiry.astimezone(datetime.UTC)
                        days_left = (expiry - now).days
                    else:
                        days_left = -1
                    results["hosts"].append(
                        {
                            "name": crt_file.stem,
                            "node": node_dir.name,
                            "notAfter": not_after,
                            "daysLeft": days_left,
                            "expired": days_left < 0,
                            "expiring_soon": 0 <= days_left <= 30,
                        }
                    )
            except Exception:
                results["hosts"].append({"name": crt_file.stem, "node": node_dir.name, "error": "read failed"})

    return results


@router.get("/ca-key-status")
def ca_key_status():
    """Check if CA key is encrypted."""
    ca_key = shared.active_output_dir() / "ca" / "ca.key"
    if not ca_key.exists():
        return {"exists": False}
    with open(ca_key) as f:
        first_line = f.readline().strip()
    return {"exists": True, "encrypted": "ENCRYPTED" in first_line}


@router.get("/renew-expiring")
def renew_expiring_certs(days: int = 30):
    """Renew certificates expiring within N days."""
    status = certs_status()
    expiring = [h for h in status.get("hosts", []) if h.get("expiring_soon") or h.get("expired")]
    return {"expiring": len(expiring), "certs": expiring}


@router.get("/download-ca")
def download_ca():
    """Download CA certificate only (ca.key must stay on server)."""
    ca_dir = shared.active_output_dir() / "ca"
    ca_crt = ca_dir / "ca.crt"

    if not ca_crt.exists():
        raise HTTPException(status_code=404, detail="CA not found")

    buffer = io.BytesIO()
    with __import__("tarfile").open(fileobj=buffer, mode="w:gz") as tar:
        tar.add(ca_crt, arcname="ca.crt")
    buffer.seek(0)

    return Response(
        content=buffer.getvalue(),
        media_type="application/gzip",
        headers={"Content-Disposition": 'attachment; filename="ca-certs.tar.gz"'},
    )
