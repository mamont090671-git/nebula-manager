"""Config CRUD, generate, template, export/import endpoints."""

import os
import shutil
import subprocess
from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from . import shared

router = APIRouter(prefix="/api/config", tags=["config"])


@router.get("")
async def get_config():
    """Get master config (config-nebula.yaml)."""
    if not shared.CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")
    with open(shared.CONFIG_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if data is None:
        return {}
    data.pop("ca_passphrase", None)
    return data


@router.post("")
async def save_config(data: dict):
    """Save master config (config-nebula.yaml)."""
    data.pop("ca_passphrase", None)
    is_valid, error = shared.val.validate(data)
    if not is_valid:
        raise HTTPException(status_code=400, detail=f"Validation error: {error}")
    shared._backup_config()
    with open(shared.CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)
    return {"ok": True, "message": "Config saved"}


@router.post("/validate")
async def validate_config(data: dict | None = None):
    """Validate config (accepts inline data or reads from file)."""
    if data is None:
        if not shared.CONFIG_PATH.exists():
            raise HTTPException(status_code=404, detail="config-nebula.yaml not found")
        with open(shared.CONFIG_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    if data is None:
        data = {}
    is_valid, error = shared.val.validate(data)
    return {"valid": is_valid, "error": error}


@router.get("/template")
async def get_template():
    """Get config template (templates/config.yaml)."""
    if not shared.TEMPLATE_PATH.exists():
        raise HTTPException(status_code=404, detail="Template not found")
    with open(shared.TEMPLATE_PATH, encoding="utf-8") as f:
        return {"template": f.read()}


@router.post("/generate")
async def generate_configs(request: Request):
    """Generate configs + certs + binaries for all nodes."""
    if not shared.CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    body_text = await request.body()
    body = {}
    if body_text:
        body = __import__("json").loads(body_text)

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})
    in_pub = config.get("in_pub", "") or None

    # ── IP allocation from ip_suffix ──
    from config.ip_allocator import IPAllocator

    warnings_list = []
    all_nodes = {**lighthouses, **hosts}

    for node_name, node_data in all_nodes.items():
        suffix = node_data.get("ip_suffix")
        if suffix is None:
            # Есть IP но нет suffix — warning
            if node_data.get("nebula_ip") or node_data.get("ipv6_nebula"):
                warnings_list.append(f"Узел '{node_name}' имеет IP, но без ip_suffix")
            continue

        alloc_result = IPAllocator.allocate(node_data, lighthouses, hosts, exclude_node=node_name)
        if alloc_result["warning"]:
            warnings_list.append(alloc_result["warning"])

        if alloc_result["ipv4"] and not node_data.get("nebula_ip"):
            node_data["nebula_ip"] = {"ipv4": alloc_result["ipv4"]}
        elif alloc_result["ipv4"] and isinstance(node_data.get("nebula_ip"), dict):
            node_data["nebula_ip"]["ipv4"] = alloc_result["ipv4"]

        if alloc_result["ipv6"] and not node_data.get("ipv6_nebula"):
            node_data["ipv6_nebula"] = alloc_result["ipv6"]

    # ── Step 1: Ensure nebula-cert is available ──
    nebula_cert = shared.find_nebula_cert()
    if not nebula_cert:
        import io
        import ssl
        import tarfile
        import urllib.request

        os.makedirs(shared.FOR_ALL_DIR, exist_ok=True)
        from config.arch_map import SUPPORTED_PLATFORMS, uname_to_nebula_arch

        arch = uname_to_nebula_arch(os.uname().machine)
        if arch is None:
            raise HTTPException(
                status_code=500,
                detail=(f"Неизвестная архитектура: {os.uname().machine}. Поддерживаемые: {SUPPORTED_PLATFORMS}"),
            )
        url = f"https://github.com/slackhq/nebula/releases/download/v1.12.0/nebula-linux-{arch}.tar.gz"
        try:
            req = urllib.request.Request(url)
            ssl_ctx = ssl.create_default_context()
            with urllib.request.urlopen(req, context=ssl_ctx, timeout=60) as resp:
                data = resp.read()
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
                tf.extract("nebula-cert", str(shared.FOR_ALL_DIR))
            nebula_cert = str(shared.FOR_ALL_DIR / "nebula-cert")
            Path(nebula_cert).chmod(0o755)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to download nebula-cert: {e}")

    # ── Step 2: Generate CA if missing ──
    ca_crt = shared.OUTPUT_DIR / "ca" / "ca.crt"
    ca_passphrase = os.environ.get("NEBULA_CA_PASSPHRASE", "")
    if not ca_passphrase:
        ca_passphrase = body.get("passphrase", "") if body else ""
    if not ca_crt.exists():
        ca_dir = shared.OUTPUT_DIR / "ca"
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

    # ── Step 2b: Generate host certs if CA exists ──
    cert_errors = []
    if ca_crt.exists():
        all_nodes = {**lighthouses, **hosts}
        ca_key = shared.OUTPUT_DIR / "ca" / "ca.key"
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
                # Узел без IP небула — пометить как non-deployable, но не удалять
                node_data["_deployable"] = False
                continue
            # Сбросить флаг для узлов с IP
            node_data["_deployable"] = True
            node_type = node_data.get("_node_type", "host")
            if node_type in ("printer", "storage"):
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
                if result.returncode != 0:
                    cert_errors.append(f"{node_name}: {result.stderr[:200]}")
            except Exception as e:
                cert_errors.append(f"{node_name}: {str(e)}")

    # ── Step 4: Generate config.yaml for each node ──
    if not shared.TEMPLATE_PATH.exists():
        raise HTTPException(status_code=404, detail="Template not found")
    with open(shared.TEMPLATE_PATH, encoding="utf-8") as f:
        template = f.read()

    relay_servers = config.get("relay_servers", [])
    blocklist = config.get("blocklist", []) or []
    network_dev = config.get("dev", "nebula1")
    network_subnet = "192.168.10.0/24"

    for _name, data in {**lighthouses, **hosts}.items():
        nebula_ip = data.get("nebula_ip", {}).get("ipv4", "")
        if nebula_ip:
            import ipaddress

            if "/" not in nebula_ip:
                nebula_ip = f"{nebula_ip}/24"
            network_subnet = str(ipaddress.ip_network(nebula_ip, strict=False))
            break

    generated = {"lighthouses": [], "hosts": [], "errors": []}

    for lh_name, lh_data in lighthouses.items():
        try:
            node_relays = relay_servers if lh_data.get("am_relay", False) else []
            rendered = shared.gen.render_config(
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
            node_dir = shared.OUTPUT_DIR / lh_name
            node_dir.mkdir(parents=True, exist_ok=True)
            (node_dir / "config.yaml").write_text(rendered, encoding="utf-8")
            generated["lighthouses"].append(lh_name)
        except Exception as e:
            generated["errors"].append(f"lighthouse {lh_name}: {e}")

    for host_name, host_data in hosts.items():
        node_type = host_data.get("_node_type", "host")
        if node_type in ("printer", "storage"):
            generated["hosts"].append(host_name + " (physical — no config)")
            continue
        # Пропустить узлы без Nebula
        if host_data.get("_deployable") is False:
            generated["hosts"].append(host_name + " (no nebula IP)")
            continue
        node_relays = relay_servers if host_data.get("use_relays", False) else []
        try:
            rendered = shared.gen.render_config(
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
            node_dir = shared.OUTPUT_DIR / host_name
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
if ! ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \\
    "test -f '$REMOTE_DIR'/nebula && test -f '$REMOTE_DIR'/nebula-cert"; then
    ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \\
        "curl -L -o /tmp/nebula.tgz \\
         https://github.com/slackhq/nebula/releases/download/v${NEBULA_VERSION}/nebula-${NEBULA_ARCH}.tar.gz"
    ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \\
        "tar -xzf /tmp/nebula.tgz -C '$REMOTE_DIR'/ && rm /tmp/nebula.tgz"
fi

# SCP files
scp -o StrictHostKeyChecking=accept-new \\
    config.yaml ca.crt {{CERT_NAME}}.crt {{CERT_NAME}}.key \\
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

ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \\
    "systemctl daemon-reload && systemctl enable nebula && systemctl restart nebula"

echo "Deployed to $REMOTE"
"""

    ca_crt = shared.OUTPUT_DIR / "ca" / "ca.crt"
    ca_key = shared.OUTPUT_DIR / "ca" / "ca.key"

    for node_name, node_data in {**lighthouses, **hosts}.items():
        ssh_target = node_data.get("ssh_target", "")
        if not ssh_target:
            continue
        node_type = node_data.get("_node_type", "host")
        if node_type in ("printer", "phone", "storage"):
            continue
        # Пропустить узлы без Nebula (сетевые устройства)
        if node_data.get("_deployable") is False:
            continue
        node_dir = shared.OUTPUT_DIR / node_name
        node_dir.mkdir(parents=True, exist_ok=True)

        remote_base = ssh_target.split(":", 1)[-1] if ":" in ssh_target else "/opt/nebula"
        remote_base_q = __import__("shlex").quote(remote_base)
        ssh_target_q = __import__("shlex").quote(ssh_target)

        cert_name = node_data.get("name", node_name)
        safe_cert_name = "".join(c for c in node_name if c.isascii() and c not in r'\/:*?"<>|')
        if not safe_cert_name:
            safe_cert_name = "node"

        script = deploy_script_template.replace("{{NODE_NAME}}", node_name)
        script = script.replace("{{SSH_TARGET}}", ssh_target_q)
        script = script.replace("{{REMOTE_DIR}}", remote_base_q)
        script = script.replace("{{CERT_NAME}}", safe_cert_name)

        (node_dir / "deploy.sh").write_text(script, encoding="utf-8")
        node_dir.joinpath("deploy.sh").chmod(0o755)

    # ── Copy ca.crt to ALL deployable nodes ──
    for node_name, node_data in {**lighthouses, **hosts}.items():
        if not node_data.get("_deployable", False):
            continue
        node_dir = shared.OUTPUT_DIR / node_name
        node_dir.mkdir(parents=True, exist_ok=True)
        if ca_crt.exists() and not (node_dir / "ca.crt").exists():
            shutil.copy2(ca_crt, node_dir / "ca.crt")

    generated["errors"].extend(cert_errors)

    # ── Warnings from IP allocation ──
    if warnings_list:
        generated["warnings"] = warnings_list

    # ── Step 6: Secure all output files ──
    shared.secure_output_dir(shared.OUTPUT_DIR)

    return generated


@router.get("/export")
async def export_config():
    """Download config-nebula.yaml."""
    if not shared.CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")
    return FileResponse(str(shared.CONFIG_PATH), media_type="text/yaml", filename="config-nebula.yaml")


@router.post("/import")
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

    is_valid, error = shared.val.validate(data)
    if not is_valid:
        raise HTTPException(status_code=400, detail=f"Validation error: {error}")

    data.pop("ca_passphrase", None)
    shared._backup_config()
    with open(shared.CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)
    return {"ok": True, "message": "Config imported"}
