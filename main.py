#!/usr/bin/env python3
"""
nebula-manager — FastAPI application
Visual editor and deployment manager for Nebula VPN.
"""

import json
import os
import shlex
import shutil
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

# ── Security ──
from config.security import _load_token, require_auth, secure_output_dir  # noqa: E402

# Project paths
PROJECT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = PROJECT_DIR / "config-nebula.yaml"
TEMPLATE_PATH = PROJECT_DIR / "templates" / "config.yaml"
OUTPUT_DIR = PROJECT_DIR / "output"
FOR_ALL_DIR = PROJECT_DIR / "for-all"

# Load API token from .env
from config.security import API_TOKEN as _AT  # noqa: E402

if not _AT:
    loaded = _load_token(PROJECT_DIR)
    if loaded:
        import config.security as sec

        sec.API_TOKEN = loaded

# Подгрузить NEBULA_CA_PASSPHRASE из .env в os.environ при старте
_ENV_PATH = PROJECT_DIR / ".env"
if _ENV_PATH.exists():
    for line in _ENV_PATH.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            if k in ("NEBULA_CA_PASSPHRASE",):
                os.environ[k] = v

# Sub-modules
from config import deployer as dep_mod  # noqa: E402
from config import generator as gen_module  # noqa: E402
from config import inventory as inv_module  # noqa: E402
from config import validator as val_module  # noqa: E402

BACKUP_PATH = PROJECT_DIR / "config-nebula.yaml.bak"
_BACKUP_SENTINEL = PROJECT_DIR / ".config-protected"  # маркер защиты


def _backup_config():
    """Создать бэкап конфига перед записью."""
    if CONFIG_PATH.exists():
        size = CONFIG_PATH.stat().st_size
        if size > 0:
            shutil.copy2(CONFIG_PATH, BACKUP_PATH)


def _restore_from_backup():
    """Если config пустой — восстановить из бэкапа."""
    if CONFIG_PATH.exists() and CONFIG_PATH.stat().st_size == 0 and BACKUP_PATH.exists():
        shutil.copy2(BACKUP_PATH, CONFIG_PATH)


def _protect_config():
    """Пометить файл как защищённый — предотвращает случайное стирание."""
    _BACKUP_SENTINEL.touch(exist_ok=True)
    try:
        BACKUP_PATH.chmod(0o444)
        _BACKUP_SENTINEL.chmod(0o444)
    except OSError:
        pass  # root может не иметь проблем


def _check_wipe():
    """Проверить, не стерли ли конфиг — если стерли, восстановить."""
    if CONFIG_PATH.exists() and CONFIG_PATH.stat().st_size == 0 and BACKUP_PATH.exists():
        # КОНФИГ СТЕРТ! Восстанавливаем.
        shutil.copy2(BACKUP_PATH, CONFIG_PATH)
        _BACKUP_SENTINEL.chmod(0o644)
        BACKUP_PATH.chmod(0o644)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown hooks."""
    _restore_from_backup()
    _check_wipe()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    secure_output_dir(OUTPUT_DIR)
    yield


app = FastAPI(
    title="nebula-manager",
    description="Visual editor and deployment manager for Nebula VPN",
    version="0.1.0",
    lifespan=lifespan,
)

# Instantiate managers
val = val_module.ConfigValidator()
gen = gen_module.ConfigGenerator()
dep = dep_mod.Deployer()
inv = inv_module.InventoryManager()


# ─────────────────────────────────────────────
# Middleware: API authentication
# ─────────────────────────────────────────────


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    """Require API token on all /api/* routes."""
    if request.url.path.startswith("/api/"):
        headers = {k.lower(): v for k, v in request.headers.items()}
        if not require_auth(headers):
            return JSONResponse(
                status_code=401,
                content={"error": "unauthorized"},
                headers={"WWW-Authenticate": "Bearer"},
            )
    response = await call_next(request)
    return response


# ─────────────────────────────────────────────
# Config CRUD
# ─────────────────────────────────────────────


@app.get("/api/config")
async def get_config():
    """Get master config (config-nebula.yaml)."""
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")
    with open(CONFIG_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if data is None:
        return {}
    # Никогда не отдаём ca_passphrase — пароль только в ENV/request body
    data.pop("ca_passphrase", None)
    return data


@app.post("/api/config")
async def save_config(data: dict[str, Any]):
    """Save master config (config-nebula.yaml)."""
    # Никогда не сохраняем ca_passphrase — пароль только в ENV/request body
    data.pop("ca_passphrase", None)
    # Validate before saving
    is_valid, error = val.validate(data)
    if not is_valid:
        raise HTTPException(status_code=400, detail=f"Validation error: {error}")

    _backup_config()
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)
    return {"ok": True, "message": "Config saved"}


@app.post("/api/config/validate")
async def validate_config(data: dict[str, Any] | None = None):
    """Validate config (accepts inline data or reads from file)."""
    if data is None:
        if not CONFIG_PATH.exists():
            raise HTTPException(status_code=404, detail="config-nebula.yaml not found")
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    is_valid, error = val.validate(data)
    return {"valid": is_valid, "error": error}


@app.get("/api/config/template")
async def get_template():
    """Get config template (templates/config.yaml)."""
    if not TEMPLATE_PATH.exists():
        raise HTTPException(status_code=404, detail="Template not found")
    with open(TEMPLATE_PATH, encoding="utf-8") as f:
        return {"template": f.read()}


@app.post("/api/config/generate")
async def generate_configs(request: Request):
    """Generate configs + certs + binaries for all nodes."""
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    body = await request.json()

    config = val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    # Node lists (used throughout)
    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})

    # CA key delivery method (для nebula-cert sign -in-pub)
    in_pub = config.get("in_pub", "") or None

    # ── Step 1: Ensure nebula-cert is available (download if missing) ──
    def find_nebula_cert():
        candidates = [
            FOR_ALL_DIR / "nebula-cert",
            Path("/usr/local/bin/nebula-cert"),
            Path("/usr/bin/nebula-cert"),
        ]
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)
        result = subprocess.run(["which", "nebula-cert"], capture_output=True, text=True)
        if result.returncode == 0:
            return result.stdout.strip()
        return None

    nebula_cert = find_nebula_cert()
    if not nebula_cert:
        # Download nebula-cert from GitHub
        import io
        import ssl
        import tarfile
        import urllib.request

        os.makedirs(FOR_ALL_DIR, exist_ok=True)
        platform = "linux-amd64"
        url = f"https://github.com/slackhq/nebula/releases/download/v1.12.0/nebula-{platform}.tar.gz"
        try:
            req = urllib.request.Request(url)
            ssl_ctx = ssl.create_default_context()
            with urllib.request.urlopen(req, context=ssl_ctx, timeout=60) as resp:
                data = resp.read()
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
                tf.extract("nebula-cert", str(FOR_ALL_DIR))
            nebula_cert = str(FOR_ALL_DIR / "nebula-cert")
            Path(nebula_cert).chmod(0o755)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to download nebula-cert: {e}")

    # ── Step 2: Generate CA if missing ──
    ca_crt = OUTPUT_DIR / "ca" / "ca.crt"
    # Passphrase для шифрования CA: ENV → body (для шагов 2 и 3)
    ca_passphrase = os.environ.get("NEBULA_CA_PASSPHRASE", "")
    if not ca_passphrase:
        ca_passphrase = body.get("passphrase", "") if body else ""
    if not ca_crt.exists():
        ca_dir = OUTPUT_DIR / "ca"
        ca_dir.mkdir(parents=True, exist_ok=True)
        network_name = config.get("net-name", "nebula-net")

        cmd = [
            nebula_cert,
            "ca",
            "-name",
            network_name,
            "-out-key",
            str(ca_dir / "ca.key"),
            "-out-crt",
            str(ca_dir / "ca.crt"),
        ]

        ca_env = {}
        if ca_passphrase:
            cmd.append("-encrypt")
            ca_env["NEBULA_CA_PASSPHRASE"] = ca_passphrase

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env={**os.environ, **ca_env})
            if result.returncode != 0:
                raise HTTPException(status_code=500, detail=f"CA generation failed: {result.stderr}")
        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=500, detail="CA generation timed out")

    # ── Step 2: Generate host certs if CA exists ──
    cert_errors = []
    if ca_crt.exists():
        all_nodes = {**lighthouses, **hosts}
        ca_key = OUTPUT_DIR / "ca" / "ca.key"
        env = {}
        if ca_key.exists():
            with open(ca_key) as f:
                first_line = f.readline().strip()
            if "ENCRYPTED" in first_line:
                env["NEBULA_CA_PASSPHRASE"] = ca_passphrase

        for node_name, node_data in all_nodes.items():
            ipv4 = node_data.get("nebula_ip", {}).get("ipv4", "")
            ipv6 = node_data.get("nebula_ip", {}).get("ipv6", "")
            if not ipv4 and not ipv6:
                continue
            # Физические устройства — не генерируем nebula-сертификаты
            node_type = node_data.get("_node_type", "host")
            if node_type in ("printer", "storage"):
                continue
            # v2 certs: use -networks instead of -ip
            networks = []
            if ipv4:
                networks.append(f"{ipv4}" if "/" in ipv4 else f"{ipv4}/24")
            if ipv6:
                networks.append(f"{ipv6.split('/')[0]}/64")
            networks_str = ",".join(networks)
            groups = node_data.get("groups", "home")
            if isinstance(groups, list):
                groups = ",".join(groups)
            cert_name = node_data.get("name", node_name)  # имя в сертификате (для nebula-cert)
            # Файлы сертификатов — ТОЛЬКО ASCII-safe имя
            safe_cert_name = "".join(c for c in node_name if c.isascii() and c not in r'\/:*?"<>|')
            if not safe_cert_name:
                safe_cert_name = "node"
            node_dir = OUTPUT_DIR / node_name
            node_dir.mkdir(parents=True, exist_ok=True)
            # Удалить старые сертификаты — nebula-cert не перезаписывает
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
            # -in-pub для key-based signing (CA key delivery)
            if in_pub:
                in_pub_path = OUTPUT_DIR / in_pub if not in_pub.startswith("/") else Path(in_pub)
                if in_pub_path.exists():
                    cmd.extend(["-in-pub", in_pub])
                # else: silently skip — файл публичного ключа отсутствует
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
                if result.returncode != 0:
                    cert_errors.append(f"{node_name}: {result.stderr[:200]}")
            except Exception as e:
                cert_errors.append(f"{node_name}: {str(e)}")

    # ── Step 4: Generate config.yaml for each node ──
    if not TEMPLATE_PATH.exists():
        raise HTTPException(status_code=404, detail="Template not found")
    with open(TEMPLATE_PATH, encoding="utf-8") as f:
        template = f.read()

    relay_servers = config.get("relay_servers", [])
    blocklist = config.get("blocklist", []) or []
    network_dev = config.get("dev", "nebula1")
    network_subnet = "192.168.10.0/24"

    for _name, data in {**lighthouses, **hosts}.items():
        nebula_ip = data.get("nebula_ip", {}).get("ipv4", "")
        if nebula_ip:
            import ipaddress

            # Если CIDR нет — добавить /24 (PyYAML strip-ит /24 из IPv4)
            if "/" not in nebula_ip:
                nebula_ip = f"{nebula_ip}/24"
            network_subnet = str(ipaddress.ip_network(nebula_ip, strict=False))
            break

    generated = {"lighthouses": [], "hosts": [], "errors": []}

    for lh_name, lh_data in lighthouses.items():
        try:
            # Relay для маяка: только если am_relay=true
            node_relays = relay_servers if lh_data.get("am_relay", False) else []
            rendered = gen.render_config(
                template,
                lh_name,
                lh_data,
                "lighthouse",
                lighthouses,
                node_relays,
                blocklist,
                network_dev=network_dev,
                network_subnet=network_subnet,
            )
            node_dir = OUTPUT_DIR / lh_name
            node_dir.mkdir(parents=True, exist_ok=True)
            (node_dir / "config.yaml").write_text(rendered, encoding="utf-8")
            generated["lighthouses"].append(lh_name)
        except Exception as e:
            generated["errors"].append(f"lighthouse {lh_name}: {e}")

    for host_name, host_data in hosts.items():
        # Физические устройства — config.yaml не нужен
        node_type = host_data.get("_node_type", "host")
        if node_type in ("printer", "storage"):
            generated["hosts"].append(host_name + " (physical — no config)")
            continue
        # Relay для хоста: только если use_relays=true
        node_relays = relay_servers if host_data.get("use_relays", False) else []
        try:
            rendered = gen.render_config(
                template,
                host_name,
                host_data,
                "host",
                lighthouses,
                node_relays,
                blocklist,
                network_dev=network_dev,
                network_subnet=network_subnet,
            )
            node_dir = OUTPUT_DIR / host_name
            node_dir.mkdir(parents=True, exist_ok=True)
            (node_dir / "config.yaml").write_text(rendered, encoding="utf-8")
            generated["hosts"].append(host_name)
        except Exception as e:
            generated["errors"].append(f"host {host_name}: {e}")

    # ── Step 5: Generate deploy.sh for each node ──
    deploy_script_template = """#!/bin/bash
# Deploy script for {{NODE_NAME}}
set -e

REMOTE="{{SSH_TARGET}}"
REMOTE_DIR="{{REMOTE_DIR}}"
NEBULA_VERSION="1.12.0"

# Detect remote architecture
ARCH=$(ssh -o StrictHostKeyChecking=accept-new "$REMOTE" "uname -m")
case "$ARCH" in
    x86_64)   NEBULA_ARCH="linux-amd64" ;;
    aarch64)  NEBULA_ARCH="linux-arm64" ;;
    armv7l)   NEBULA_ARCH="linux-arm-7" ;;
    armv6l)   NEBULA_ARCH="linux-arm-6" ;;
    armv5l)   NEBULA_ARCH="linux-arm-5" ;;
    i686|i386) NEBULA_ARCH="linux-386" ;;
    loongarch64) NEBULA_ARCH="linux-loong64" ;;
    *) echo "ERROR: unsupported arch $ARCH"; exit 1 ;;
esac

# Install nebula binary if missing
if ! ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \
    "test -f '$REMOTE_DIR'/nebula && test -f '$REMOTE_DIR'/nebula-cert"; then
    ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \
        "curl -L -o /tmp/nebula.tgz \
         https://github.com/slackhq/nebula/releases/download/v${NEBULA_VERSION}/nebula-${NEBULA_ARCH}.tar.gz"
    ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \
        "tar -xzf /tmp/nebula.tgz -C '$REMOTE_DIR'/ && rm /tmp/nebula.tgz"
fi

# SCP files
scp -o StrictHostKeyChecking=accept-new \
    config.yaml ca.crt {{CERT_NAME}}.crt {{CERT_NAME}}.key \
    "$REMOTE":"${REMOTE_DIR}/"

# Create systemd service
ssh -o StrictHostKeyChecking=accept-new "$REMOTE" "cat > /etc/systemd/system/nebula.service << 'SVCEOF'
[Unit]
Description=Nebula VPN
After=network-online.target

[Service]
ExecStart={{REMOTE_DIR}}/nebula -config {{REMOTE_DIR}}/config.yaml
ExecReload=/bin/kill -HUP $MAINPID
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
SVCEOF"

ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \
    "systemctl daemon-reload && systemctl enable nebula && systemctl restart nebula"

echo "Deployed to $REMOTE"
"""

    ca_crt = OUTPUT_DIR / "ca" / "ca.crt"
    ca_key = OUTPUT_DIR / "ca" / "ca.key"

    for node_name, node_data in {**lighthouses, **hosts}.items():
        ssh_target = node_data.get("ssh_target", "")
        if not ssh_target:
            continue
        # Физические устройства — не деплоятся (по типу узла)
        node_type = node_data.get("_node_type", "host")
        if node_type in ("printer", "phone", "storage"):
            continue
        node_dir = OUTPUT_DIR / node_name
        node_dir.mkdir(parents=True, exist_ok=True)

        remote_base = ssh_target.split(":", 1)[-1] if ":" in ssh_target else "/opt/nebula"
        remote_base_q = shlex.quote(remote_base)
        ssh_target_q = shlex.quote(ssh_target)

        cert_name = node_data.get("name", node_name)  # имя в сертификате (для nebula-cert)
        # Файлы сертификатов — ТОЛЬКО ASCII-safe имя
        safe_cert_name = "".join(c for c in node_name if c.isascii() and c not in r'\/:*?"<>|')
        if not safe_cert_name:
            safe_cert_name = "node"

        script = deploy_script_template.replace("{{NODE_NAME}}", node_name)
        script = script.replace("{{SSH_TARGET}}", ssh_target_q)
        script = script.replace("{{REMOTE_DIR}}", remote_base_q)
        script = script.replace("{{CERT_NAME}}", safe_cert_name)

        (node_dir / "deploy.sh").write_text(script, encoding="utf-8")
        node_dir.joinpath("deploy.sh").chmod(0o755)

    # ── Copy ca.crt to ALL nodes (including phones) — ca.key NEVER goes to nodes ──
    for node_name, _node_data in {**lighthouses, **hosts}.items():
        node_dir = OUTPUT_DIR / node_name
        if ca_crt.exists() and not (node_dir / "ca.crt").exists():
            import shutil

            shutil.copy2(ca_crt, node_dir / "ca.crt")

    generated["errors"].extend(cert_errors)

    # ── Step 6: Secure all output files ──
    secure_output_dir(OUTPUT_DIR)

    return generated


# ─────────────────────────────────────────────
# Certificate Management
# ─────────────────────────────────────────────


@app.post("/api/certs/generate-ca")
async def generate_ca(request: Request):
    """Generate CA certificate (with optional passphrase)."""
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    network_name = config.get("net-name", "nebula-net")
    # Passphrase: из ENV → request body (НЕ из конфига)
    passphrase = os.environ.get("NEBULA_CA_PASSPHRASE", "")
    if not passphrase:
        try:
            body = await request.json()
        except Exception:
            body = {}
        passphrase = body.get("passphrase", "") if body else ""

    # Check for nebula-cert
    nebula_cert = None
    for candidate in [FOR_ALL_DIR / "nebula-cert", Path("/usr/local/bin/nebula-cert"), Path("/usr/bin/nebula-cert")]:
        if candidate.exists():
            nebula_cert = str(candidate)
            break

    if not nebula_cert:
        # Try PATH
        result = subprocess.run(["which", "nebula-cert"], capture_output=True, text=True)
        if result.returncode == 0:
            nebula_cert = result.stdout.strip()

    if not nebula_cert:
        raise HTTPException(status_code=500, detail="nebula-cert not found. Install in for-all/ or PATH.")

    ca_dir = OUTPUT_DIR / "ca"
    ca_dir.mkdir(parents=True, exist_ok=True)

    # НЕ перезаписывать существующий CA — пользователь их бережёт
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
        secure_output_dir(OUTPUT_DIR)
        return {"ok": True, "ca_dir": str(ca_dir), "encrypted": bool(passphrase)}
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="CA generation timed out")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"CA generation error: {e}")


@app.post("/api/certs/generate-host-certs")
async def generate_host_certs(request: Request):
    """Generate host certificates for all nodes."""
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    ca_crt = OUTPUT_DIR / "ca" / "ca.crt"
    if not ca_crt.exists():
        raise HTTPException(status_code=400, detail="CA not found. Generate CA first.")

    # Check for nebula-cert
    nebula_cert = None
    for candidate in [FOR_ALL_DIR / "nebula-cert", Path("/usr/local/bin/nebula-cert"), Path("/usr/bin/nebula-cert")]:
        if candidate.exists():
            nebula_cert = str(candidate)
            break
    if not nebula_cert:
        result = subprocess.run(["which", "nebula-cert"], capture_output=True, text=True)
        if result.returncode == 0:
            nebula_cert = result.stdout.strip()
    if not nebula_cert:
        raise HTTPException(status_code=500, detail="nebula-cert not found")

    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})
    all_nodes = {**lighthouses, **hosts}

    # Handle encrypted CA key
    ca_key = OUTPUT_DIR / "ca" / "ca.key"
    env = {}
    if ca_key.exists():
        with open(ca_key) as f:
            first_line = f.readline().strip()
        if "ENCRYPTED" in first_line:
            # Passphrase из тела запроса или ENV (НЕ input() — блокирует сервер)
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
        node_dir = OUTPUT_DIR / node_name
        node_dir.mkdir(parents=True, exist_ok=True)
        # Удалить старые сертификаты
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
        # -in-pub для key-based signing (CA key delivery)
        in_pub = config.get("in_pub", "") or None
        if in_pub:
            in_pub_path = OUTPUT_DIR / in_pub if not in_pub.startswith("/") else Path(in_pub)
            if in_pub_path.exists():
                cmd.extend(["-in-pub", in_pub])
            # else: silently skip — файл публичного ключа отсутствует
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


@app.get("/api/certs/status")
async def certs_status():
    """Get status of all certificates."""
    ca_crt = OUTPUT_DIR / "ca" / "ca.crt"
    if not ca_crt.exists():
        raise HTTPException(status_code=404, detail="CA not found")

    nebula_cert = None
    for candidate in [FOR_ALL_DIR / "nebula-cert", Path("/usr/local/bin/nebula-cert"), Path("/usr/bin/nebula-cert")]:
        if candidate.exists():
            nebula_cert = str(candidate)
            break
    if not nebula_cert:
        result = subprocess.run(["which", "nebula-cert"], capture_output=True, text=True)
        if result.returncode == 0:
            nebula_cert = result.stdout.strip()
    if not nebula_cert:
        return {"error": "nebula-cert not found"}

    import datetime

    results = {"ca": {}, "hosts": [], "lighthouses": []}

    # Check CA cert
    try:
        result = subprocess.run(
            [nebula_cert, "print", "-path", str(ca_crt)], capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            import json

            data = json.loads(result.stdout)
            not_after = data.get("details", {}).get("notAfter", "")
            results["ca"] = {"notAfter": not_after}
    except Exception:
        results["ca"] = {"error": "could not read"}

    # Check all host certs
    for node_dir in OUTPUT_DIR.glob("*/"):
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


@app.get("/api/certs/ca-key-status")
async def ca_key_status():
    """Check if CA key is encrypted."""
    ca_key = OUTPUT_DIR / "ca" / "ca.key"
    if not ca_key.exists():
        return {"exists": False}
    with open(ca_key) as f:
        first_line = f.readline().strip()
    return {"exists": True, "encrypted": "ENCRYPTED" in first_line}


@app.get("/api/certs/renew-expiring")
async def renew_expiring_certs(days: int = 30):
    """Renew certificates expiring within N days."""
    status = await certs_status()
    expiring = [h for h in status.get("hosts", []) if h.get("expiring_soon") or h.get("expired")]
    return {"expiring": len(expiring), "certs": expiring}


@app.get("/api/certs/download-ca")
async def download_ca():
    """Download CA certificate only (ca.key must stay on server)."""
    ca_dir = OUTPUT_DIR / "ca"
    ca_crt = ca_dir / "ca.crt"

    if not ca_crt.exists():
        raise HTTPException(status_code=404, detail="CA not found")

    import io
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        tar.add(ca_crt, arcname="ca.crt")
    buffer.seek(0)

    return Response(
        content=buffer.getvalue(),
        media_type="application/gzip",
        headers={"Content-Disposition": 'attachment; filename="ca-certs.tar.gz"'},
    )


@app.post("/api/backup/create")
async def create_backup():
    """Create backup of output/ + config-nebula.yaml as tar.gz."""
    import io
    import tarfile
    from datetime import datetime

    # Create tar.gz
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        # Add config
        if CONFIG_PATH.exists():
            tar.add(CONFIG_PATH, arcname="config/config-nebula.yaml")
        # Add output dir
        if OUTPUT_DIR.exists():
            for item in OUTPUT_DIR.rglob("*"):
                if item.is_file():
                    arcname = str(item.relative_to(OUTPUT_DIR))
                    tar.add(item, arcname=f"output/{arcname}")

    buffer.seek(0)
    data = buffer.getvalue()
    filename = f"nebula-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}" + ".tar.gz"

    return Response(
        content=data,
        media_type="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ─────────────────────────────────────────────
# Deployment
# ─────────────────────────────────────────────


@app.post("/api/deploy/dry-run")
async def deploy_dry_run():
    """Dry-run deployment: show what would change."""
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})
    all_nodes = {**lighthouses, **hosts}

    results = {"would_deploy": [], "would_skip": [], "errors": []}

    for node_name, node_data in all_nodes.items():
        ssh_target = node_data.get("ssh_target", "")
        if not ssh_target:
            results["would_skip"].append({"node": node_name, "reason": "no ssh_target"})
            continue

        # Физические устройства (printer/phone/storage) — не деплоятся
        node_type = node_data.get("_node_type", "host")
        if node_type in ("printer", "phone", "storage"):
            results["would_skip"].append({"node": node_name, "reason": "physical device — no nebula agent"})
            continue

        # Parse user@host:/path
        parts = ssh_target.split(":", 1)
        if len(parts) != 2:
            results["errors"].append({"node": node_name, "error": f"invalid ssh_target: {ssh_target}"})
            continue

        remote_host, remote_base = parts

        # Check files
        node_dir = OUTPUT_DIR / node_name
        if not node_dir.exists():
            results["errors"].append({"node": node_name, "error": "output dir not found"})
            continue

        files = [f.name for f in node_dir.iterdir() if f.is_file()]
        results["would_deploy"].append(
            {
                "node": node_name,
                "host": remote_host,
                "files": files,
                "remote_path": remote_base,
            }
        )

    return results


@app.post("/api/deploy/push")
async def deploy_push():
    """Deploy configs to all nodes with ssh_target."""
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})
    all_nodes = {**lighthouses, **hosts}

    results = {"deployed": [], "failed": [], "skipped": []}

    for node_name, node_data in all_nodes.items():
        ssh_target = node_data.get("ssh_target", "")
        if not ssh_target:
            results["skipped"].append(node_name)
            continue

        # Физические устройства (printer/phone/storage) — не деплоятся
        node_type = node_data.get("_node_type", "host")
        if node_type in ("printer", "phone", "storage"):
            results["skipped"].append(node_name + " (physical device)")
            continue

        parts = ssh_target.split(":", 1)
        if len(parts) != 2:
            results["failed"].append({"node": node_name, "error": f"invalid ssh_target: {ssh_target}"})
            continue

        remote_host, remote_base = parts
        remote_base_q = shlex.quote(remote_base)

        node_dir = OUTPUT_DIR / node_name
        if not node_dir.exists():
            results["failed"].append({"node": node_name, "error": "output dir not found"})
            continue

        try:
            # 1. Check nebula binary
            subprocess.run(
                [
                    "ssh",
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    remote_host,
                    f"test -f {remote_base_q}/nebula && test -f {remote_base_q}/nebula-cert",
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )

            # 2. SCP files
            files = [f for f in node_dir.iterdir() if f.is_file()]
            scp_result = subprocess.run(
                ["scp"] + [str(f) for f in files] + [f"{remote_host}:{remote_base_q}/"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if scp_result.returncode != 0:
                results["failed"].append({"node": node_name, "error": f"scp failed: {scp_result.stderr[:200]}"})
                continue

            # 3. Backup config
            subprocess.run(
                [
                    "ssh",
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    remote_host,
                    f"cp -f {remote_base_q}/config.yaml {remote_base_q}/config.yaml.bak 2>/dev/null || true",
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )

            # 4. Test config
            test_result = subprocess.run(
                [
                    "ssh",
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    remote_host,
                    f"{remote_base_q}/nebula -test -config {remote_base_q}/config.yaml",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if test_result.returncode != 0:
                # Rollback
                subprocess.run(
                    [
                        "ssh",
                        "-o",
                        "StrictHostKeyChecking=accept-new",
                        remote_host,
                        f"test -f {remote_base_q}/config.yaml.bak && "
                        f"cp -f {remote_base_q}/config.yaml.bak {remote_base_q}/config.yaml",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                results["failed"].append({"node": node_name, "error": "config test failed, rolled back"})
                continue

            # 5. Deploy systemd service
            service_path = PROJECT_DIR / "templates" / "nebula.service"
            with open(service_path) as f:
                service_content = f.read().replace("{{NEBULA_PATH}}", remote_base)

            subprocess.run(
                ["ssh", "-o", "StrictHostKeyChecking=accept-new", remote_host],
                input=(
                    f"cat > /etc/systemd/system/nebula.service << 'EOF'\n"
                    f"{service_content}\n"
                    f"EOF\n"
                    f"systemctl daemon-reload\n"
                    f"systemctl enable nebula\n"
                ),
                capture_output=True,
                text=True,
                timeout=30,
            )

            # 6. Restart nebula
            restart = subprocess.run(
                [
                    "ssh",
                    "-o",
                    "StrictHostKeyChecking=accept-new",
                    remote_host,
                    "systemctl restart nebula && systemctl status nebula --no-pager | head -5",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if restart.returncode == 0:
                results["deployed"].append({"node": node_name, "output": restart.stdout.strip().split("\n")[-3:]})
            else:
                results["failed"].append({"node": node_name, "error": f"restart failed: {restart.stderr[:200]}"})

        except subprocess.TimeoutExpired:
            results["failed"].append({"node": node_name, "error": "timeout"})
        except Exception as e:
            results["failed"].append({"node": node_name, "error": str(e)})

    return results


# ─────────────────────────────────────────────
# Inventory
# ─────────────────────────────────────────────


@app.get("/api/ansible-inventory")
async def ansible_inventory():
    """Get Ansible dynamic inventory as JSON."""
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    inventory = inv.build_inventory(config)
    return inventory


@app.get("/api/ansible-inventory/download")
async def ansible_inventory_download():
    """Download Ansible inventory as JSON file."""
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    inventory = inv.build_inventory(config)
    inv_path = OUTPUT_DIR / "ansible_inventory.json"
    with open(inv_path, "w", encoding="utf-8") as f:
        json.dump(inventory, f, indent=2, ensure_ascii=False)
    return FileResponse(str(inv_path), media_type="application/json", filename="ansible_inventory.json")


# ─────────────────────────────────────────────
# Data mapping (data.json ↔ config-nebula.yaml)
# ─────────────────────────────────────────────


@app.post("/api/map/import")
async def import_map(data: dict):
    """Import map data (nodes/links from network-map) into config-nebula.yaml."""
    # Авто-создание config если отсутствует (первый импорт)
    if not CONFIG_PATH.exists():
        _backup_config()
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.dump({"net-name": "nebula-net"}, f)
        _protect_config()

    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    nodes = data.get("nodes", [])
    links = data.get("links", [])  # <-- сохраняем связи!

    config = val.load_config() or {}

    # Map nodes to lighthouse/hosts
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

        # Пропускаем ноды без nebula IP — они не могут быть частью сети
        ip_nebula = node.get("ip_nebula", "")
        ipv6_nebula = node.get("ipv6_nebula", "")
        if not ip_nebula and not ipv6_nebula:
            continue  # silently skip — no nebula IP means not a valid node

        entry = {
            "groups": node.get("groups", "home"),
            "nebula_ip": {},
            "port": node.get("port_nebula", "4242"),
            "_map_id": node.get("id", ""),  # сохранить frontend id
            "_map_x": node.get("x", 0),  # координаты позиции
            "_map_y": node.get("y", 0),
        }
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
        # Сохраняем тип узла
        if node.get("type") and node.get("type") != "host":
            entry["_node_type"] = node["type"]

        if node.get("is_lh") or node.get("type") == "lighthouse":
            entry["am_lighthouse"] = True
            entry["am_relay"] = node.get("is_relay", False)
            new_lighthouse[name] = entry
        else:
            # printer/phone/storage — физические устройства, не деплоятся
            entry["_deployable"] = node.get("type") not in ("printer", "phone", "storage")
            entry["am_relay"] = node.get("is_relay", False)
            new_hosts[name] = entry

        # use_relays для всех типов узлов
        if "use_relays" in node:
            target = new_lighthouse.get(name) or new_hosts.get(name)
            if target:
                target["use_relays"] = node["use_relays"]

    config["lighthouse"] = new_lighthouse
    config["hosts"] = new_hosts

    # Синхронизировать relay_servers из узлов с am_relay=true
    relay_ips = []
    for node_data in {**new_lighthouse, **new_hosts}.values():
        if node_data.get("am_relay"):
            ip = node_data.get("nebula_ip", {}).get("ipv4", "")
            if ip:
                # Strip CIDR — relay_servers требует чистый IP (не 192.168.10.101/24)
                relay_ips.append(ip.split("/")[0])
    config["relay_servers"] = relay_ips

    # Установить дефолтный net-name если пустой (валидатор требует)
    if not config.get("net-name"):
        config["net-name"] = "nebula-net"

    # Сохраняем связи в config
    if links is not None:
        config["_links"] = links

    # Save
    is_valid, error = val.validate(config)
    if not is_valid:
        raise HTTPException(status_code=400, detail=f"Validation error: {error}")

    # Никогда не сохраняем ca_passphrase — пароль только в ENV/request body
    config.pop("ca_passphrase", None)

    # Нормализовать пустые секции

    _backup_config()
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.dump(config, f, default_flow_style=False, allow_unicode=True)

    return {"ok": True, "lighthouses": len(new_lighthouse), "hosts": len(new_hosts)}


@app.get("/api/map/export")
async def export_map():
    """Export config-nebula.yaml as map data (nodes/links)."""
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = val.load_config()
    if config is None:
        config = {}

    nodes = []
    links = list(config.get("_links", []) or [])  # <-- вернуть связи

    # Map lighthouses to nodes
    for name, data in config.get("lighthouse", {}).items():
        nodes.append(
            {
                "id": data.get("_map_id", name),
                "label": data.get("name", name),
                "type": data.get("_node_type", "lighthouse"),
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
                "x": data.get("_map_x", 0),
                "y": data.get("_map_y", 0),
            }
        )

    # Map hosts to nodes
    for name, data in config.get("hosts", {}).items():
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
                "x": data.get("_map_x", 0),
                "y": data.get("_map_y", 0),
                "deployable": data.get("_deployable", True),
            }
        )

    # Не генерировать дефолтные связи — если пользователь стер все связи, вернуть пустые
    if not links:
        links = []

    return {"nodes": nodes, "links": links}


# ─────────────────────────────────────────────
# Config export/import
# ─────────────────────────────────────────────


@app.get("/api/config/export")
async def export_config():
    """Download config-nebula.yaml."""
    if not CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")
    return FileResponse(str(CONFIG_PATH), media_type="text/yaml", filename="config-nebula.yaml")


@app.post("/api/config/import")
async def import_config(request: Request):
    """Upload config-nebula.yaml as multipart file."""
    form = await request.form()
    file_data = form.get("file")
    if not file_data:
        raise HTTPException(status_code=400, detail="No file uploaded")
    content = await file_data.read()
    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as e:
        raise HTTPException(status_code=400, detail=f"Invalid YAML: {e}")

    is_valid, error = val.validate(data)
    if not is_valid:
        raise HTTPException(status_code=400, detail=f"Validation error: {error}")

    # Никогда не сохраняем ca_passphrase — пароль только в ENV/request body
    data.pop("ca_passphrase", None)

    _backup_config()
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)
    return {"ok": True, "message": "Config imported"}


# ─────────────────────────────────────────────
# ENV management
# ─────────────────────────────────────────────


ENV_PATH = PROJECT_DIR / ".env"
ALLOWED_ENV_KEYS = {"NEBULA_CA_PASSPHRASE"}


def _read_env():
    if ENV_PATH.exists():
        return ENV_PATH.read_text()
    return ""


def _write_env(text: str):
    ENV_PATH.write_text(text)


def _set_env_var(key: str, value: str):
    """Установить переменную в .env и в os.environ."""
    if key not in ALLOWED_ENV_KEYS:
        raise ValueError(f"Unauthorized env key: {key}")
    content = _read_env()
    prefix = f"{key}="
    found = False
    lines = []
    for line in content.splitlines():
        if line.startswith(prefix):
            lines.append(f"{key}={value}")
            found = True
        else:
            lines.append(line)
    if not found:
        lines.append(f"{key}={value}")
    _write_env("\n".join(lines) + "\n")
    os.environ[key] = value


@app.post("/api/env/set")
async def set_env_var(request: Request):
    """Set CA passphrase in .env file."""
    body = await request.json()
    key = body.get("key", "")
    value = body.get("value", "")
    if not key or not value:
        raise HTTPException(status_code=400, detail="key and value required")
    if key not in ALLOWED_ENV_KEYS:
        raise HTTPException(status_code=403, detail="Unauthorized env key")
    _set_env_var(key, value)
    return {"ok": True, "message": f"{key} set in .env"}


@app.get("/api/env/get")
async def get_env_var(key: str):
    """Get value of a whitelisted env var from .env file."""
    if key not in ALLOWED_ENV_KEYS:
        return {"is_set": False}
    content = _read_env()
    prefix = f"{key}="
    for line in content.splitlines():
        if line.startswith(prefix):
            value = line.split("=", 1)[1].strip()
            return {"is_set": bool(value)}
    return {"is_set": False}


# ─────────────────────────────────────────────
# Shutdown
# ─────────────────────────────────────────────


@app.post("/api/shutdown")
async def shutdown():
    """Graceful shutdown."""
    import os
    import signal

    os.kill(os.getpid(), signal.SIGTERM)
    return {"ok": True, "message": "Shutting down..."}


# ─────────────────────────────────────────────
# Serve frontend
# ─────────────────────────────────────────────

PUBLIC_DIR = PROJECT_DIR / "public"

if PUBLIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(PUBLIC_DIR), html=True), name="public")


# ─────────────────────────────────────────────
# Run
# ─────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=3000)
