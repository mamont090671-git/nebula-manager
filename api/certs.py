"""Certificate management endpoints."""

import datetime
import io
import json
import os
import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from . import shared

router = APIRouter(prefix="/api/certs", tags=["certs"])


@router.post("/generate-ca")
async def generate_ca(request: Request):
    """Generate CA certificate (with optional passphrase)."""
    if not shared.CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    network_name = config.get("net-name", "nebula-net")
    passphrase = os.environ.get("NEBULA_CA_PASSPHRASE", "")
    if not passphrase:
        try:
            body = await request.json()
        except Exception:
            body = {}
        passphrase = body.get("passphrase", "") if body else ""

    nebula_cert = shared.find_nebula_cert()
    if not nebula_cert:
        raise HTTPException(status_code=500, detail="nebula-cert not found. Install in for-all/ or PATH.")

    ca_dir = shared.OUTPUT_DIR / "ca"
    ca_dir.mkdir(parents=True, exist_ok=True)

    ca_crt = ca_dir / "ca.crt"
    ca_key = ca_dir / "ca.key"
    if ca_crt.exists() and ca_key.exists():
        return {"ok": True, "ca_dir": str(ca_dir), "encrypted": bool(passphrase), "exists": True}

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
    if passphrase:
        cmd.append("-encrypt")
        env["NEBULA_CA_PASSPHRASE"] = passphrase

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env={**os.environ, **env})
        if result.returncode != 0:
            raise HTTPException(status_code=500, detail=f"CA generation failed: {result.stderr}")
        shared.secure_output_dir(shared.OUTPUT_DIR)
        return {"ok": True, "ca_dir": str(ca_dir), "encrypted": bool(passphrase)}
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="CA generation timed out")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"CA generation error: {e}")


@router.post("/generate-host-certs")
async def generate_host_certs(request: Request):
    """Generate host certificates for all nodes."""
    if not shared.CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    ca_crt = shared.OUTPUT_DIR / "ca" / "ca.crt"
    if not ca_crt.exists():
        raise HTTPException(status_code=400, detail="CA not found. Generate CA first.")

    nebula_cert = shared.find_nebula_cert()
    if not nebula_cert:
        raise HTTPException(status_code=500, detail="nebula-cert not found")

    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})
    all_nodes = {**lighthouses, **hosts}

    ca_key = shared.OUTPUT_DIR / "ca" / "ca.key"
    env = {}
    if ca_key.exists():
        with open(ca_key) as f:
            first_line = f.readline().strip()
        if "ENCRYPTED" in first_line:
            try:
                body = await request.json()
            except Exception:
                body = {}
            passphrase = body.get("passphrase", "") if body else ""
            if not passphrase:
                passphrase = os.environ.get("NEBULA_CA_PASSPHRASE", "")
            if not passphrase:
                detail = "CA key is encrypted. Pass 'passphrase' in request body or set NEBULA_CA_PASSPHRASE env."
                raise HTTPException(status_code=400, detail=detail)
            env["NEBULA_CA_PASSPHRASE"] = passphrase

    results = {"success": [], "failed": []}

    for node_name, node_data in all_nodes.items():
        ipv4 = node_data.get("nebula_ip", {}).get("ipv4", "")
        ipv6 = node_data.get("nebula_ip", {}).get("ipv6", "")
        if not ipv4 and not ipv6:
            results["failed"].append((node_name, "no nebula_ip"))
            continue

        networks = []
        if ipv4:
            networks.append(f"{ipv4}" if "/" in ipv4 else f"{ipv4}/24")
        if ipv6:
            networks.append(f"{ipv6.split('/')[0]}/64")
        networks_str = ",".join(networks)
        groups = node_data.get("groups", "home")
        if isinstance(groups, list):
            groups = ",".join(groups)
        cert_name = node_data.get("name", node_name)
        safe_cert_name = "".join(c for c in node_name if c.isascii() and c not in r'\/:*?"<>|')
        if not safe_cert_name:
            safe_cert_name = "node"
        node_dir = shared.OUTPUT_DIR / node_name
        node_dir.mkdir(parents=True, exist_ok=True)
        for ext in (".crt", ".key"):
            old = node_dir / f"{safe_cert_name}{ext}"
            if old.exists():
                old.unlink()
        cmd = [
            nebula_cert,
            "sign",
            "-name",
            cert_name,
            "-networks",
            networks_str,
            "-groups",
            groups,
            "-ca-crt",
            str(ca_crt),
            "-ca-key",
            str(ca_key),
        ]
        in_pub = config.get("in_pub", "") or None
        if in_pub:
            in_pub_path = shared.OUTPUT_DIR / in_pub if not in_pub.startswith("/") else Path(in_pub)
            if in_pub_path.exists():
                cmd.extend(["-in-pub", in_pub])
        cmd.extend(
            [
                "-out-crt",
                str(node_dir / f"{safe_cert_name}.crt"),
                "-out-key",
                str(node_dir / f"{safe_cert_name}.key"),
            ]
        )

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env={**os.environ, **env})
            if result.returncode == 0:
                results["success"].append(node_name)
            else:
                results["failed"].append((node_name, result.stderr[:200]))
        except subprocess.TimeoutExpired:
            results["failed"].append((node_name, "timeout"))
        except Exception as e:
            results["failed"].append((node_name, str(e)))

    return results


@router.get("/status")
async def certs_status():
    """Get status of all certificates."""
    ca_crt = shared.OUTPUT_DIR / "ca" / "ca.crt"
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

    for node_dir in shared.OUTPUT_DIR.glob("*/"):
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
async def ca_key_status():
    """Check if CA key is encrypted."""
    ca_key = shared.OUTPUT_DIR / "ca" / "ca.key"
    if not ca_key.exists():
        return {"exists": False}
    with open(ca_key) as f:
        first_line = f.readline().strip()
    return {"exists": True, "encrypted": "ENCRYPTED" in first_line}


@router.get("/renew-expiring")
async def renew_expiring_certs(days: int = 30):
    """Renew certificates expiring within N days."""
    status = await certs_status()
    expiring = [h for h in status.get("hosts", []) if h.get("expiring_soon") or h.get("expired")]
    return {"expiring": len(expiring), "certs": expiring}


@router.get("/download-ca")
async def download_ca():
    """Download CA certificate only (ca.key must stay on server)."""
    ca_dir = shared.OUTPUT_DIR / "ca"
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
