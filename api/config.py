"""Config CRUD, generate, template, export/import endpoints."""

import asyncio
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from . import shared

router = APIRouter(prefix="/api/config", tags=["config"])


@router.get("")
def get_config():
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
def save_config(data: dict):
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
def validate_config(data: dict | None = None):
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
def get_template():
    """Get config template (templates/config.yaml)."""
    if not shared.TEMPLATE_PATH.exists():
        raise HTTPException(status_code=404, detail="Template not found")
    with open(shared.TEMPLATE_PATH, encoding="utf-8") as f:
        return {"template": f.read()}


@router.post("/generate")
async def generate_configs(request: Request):
    """Generate configs + certs + binaries for all nodes."""
    body_text = await request.body()
    body = {}
    if body_text:
        body = json.loads(body_text)
    # Весь генератор (download CA-бинарника, subprocess nebula-cert, рендер) — в thread,
    # чтобы не блокировать event loop на время генерации.
    return await asyncio.to_thread(_generate_configs_impl, body)


def _generate_configs_impl(body: dict) -> dict:
    """Синхронная часть генерации — выполняется в thread pool."""
    if not shared.CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})

    from config.ip_allocator import IPAllocator

    warnings_list = []
    all_nodes = {**lighthouses, **hosts}

    for node_name, node_data in all_nodes.items():
        suffix = node_data.get("ip_suffix")
        if suffix is None:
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
        if alloc_result["ipv6"]:
            # IPAllocator.allocate() возвращает IPv6 с CIDR — храним ТОЛЬКО адрес
            ipv6_addr = alloc_result["ipv6"].split("/")[0]
            if not node_data.get("nebula_ip"):
                node_data["nebula_ip"] = {"ipv6": ipv6_addr}
            elif isinstance(node_data.get("nebula_ip"), dict):
                node_data["nebula_ip"]["ipv6"] = ipv6_addr

    # Ensure nebula-cert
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
                detail=(f"Neizvestnaya arkhitektura: {os.uname().machine}. Podderzhivaemye: {SUPPORTED_PLATFORMS}"),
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

    # Generate CA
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

    # Generate host certs (DRY — shared method)
    cert_errors = []
    if ca_crt.exists():
        try:
            cert_result = shared.gen.generate_host_certs(
                config,
                ca_passphrase,
                output_dir=shared.OUTPUT_DIR,
                find_nebula_cert=shared.find_nebula_cert,
                output_dir_cls=type(shared.OUTPUT_DIR),
            )
            for node_name, err in cert_result.get("failed", []):
                cert_errors.append(f"{node_name}: {err}")
            for node_name in cert_result.get("success", []):
                node_data = lighthouses.get(node_name) or hosts.get(node_name)
                if node_data:
                    node_data["_deployable"] = True
        except RuntimeError as e:
            cert_errors.append(str(e))

    # Generate config.yaml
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
        if node_type in ("printer", "storage", "router", "switch", "router-switch", "access-point"):
            generated["hosts"].append(host_name + " (physical — no config)")
            continue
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

    # Generate deploy.sh
    template_path = shared.TEMPLATES_DIR / "deploy.sh"
    if not template_path.exists():
        raise HTTPException(status_code=500, detail="deploy.sh template not found")
    deploy_script_template = template_path.read_text(encoding="utf-8")

    ca_crt = shared.OUTPUT_DIR / "ca" / "ca.crt"

    for node_name, node_data in {**lighthouses, **hosts}.items():
        ssh_target = node_data.get("ssh_target", "")
        if not ssh_target:
            continue
        node_type = node_data.get("_node_type", "host")
        if node_type in ("printer", "phone", "storage", "router", "switch", "router-switch", "access-point"):
            continue
        if node_data.get("_deployable") is False:
            continue
        node_dir = shared.OUTPUT_DIR / node_name
        node_dir.mkdir(parents=True, exist_ok=True)
        remote_base = ssh_target.rsplit(":", 1)[-1] if ":" in ssh_target else "/opt/nebula"
        remote_base_q = shlex.quote(remote_base)
        ssh_target_q = shlex.quote(ssh_target)
        script = deploy_script_template.replace("{{NODE_NAME}}", node_name)
        script = script.replace("{{SSH_TARGET}}", ssh_target_q)
        script = script.replace("{{REMOTE_DIR}}", remote_base_q)
        script = script.replace("{{CERT_NAME}}", node_name)
        (node_dir / "deploy.sh").write_text(script, encoding="utf-8")
        node_dir.joinpath("deploy.sh").chmod(0o755)

    # Copy ca.crt
    for node_name, node_data in {**lighthouses, **hosts}.items():
        if not node_data.get("_deployable", False):
            continue
        node_dir = shared.OUTPUT_DIR / node_name
        node_dir.mkdir(parents=True, exist_ok=True)
        if ca_crt.exists() and not (node_dir / "ca.crt").exists():
            shutil.copy2(ca_crt, node_dir / "ca.crt")

    generated["errors"].extend(cert_errors)
    if warnings_list:
        generated["warnings"] = warnings_list

    # ── Pack tar.gz for nodes without SSH target ──
    import tarfile as _tf

    packed = []
    for node_name, node_data in {**lighthouses, **hosts}.items():
        ssh_target = node_data.get("ssh_target", "")
        if ssh_target:
            continue
        node_dir = shared.OUTPUT_DIR / node_name
        if not node_dir.is_dir():
            continue
        # Skip if nothing was generated (no cert/config for this node)
        has_config = node_dir.joinpath("config.yaml").exists()
        has_crt = bool(list(node_dir.glob("*.crt")))
        has_key = bool(list(node_dir.glob("*.key")))
        if not (has_config or has_crt or has_key):
            continue
        archive_path = node_dir / f"{node_name}.tar.gz"
        with _tf.open(str(archive_path), "w:gz", compresslevel=9) as tar:
            for f in node_dir.iterdir():
                if f.is_file():
                    tar.add(f, arcname=f.name)
        packed.append(node_name)

    generated["packed_no_ssh"] = packed

    shared.secure_output_dir(shared.OUTPUT_DIR)
    return generated


@router.get("/export")
def export_config():
    """Download config-nebula.yaml."""
    if not shared.CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")
    return FileResponse(str(shared.CONFIG_PATH), media_type="text/yaml", filename="config-nebula.yaml")


@router.get("/export-node/{node_name}")
def export_node_archive(node_name: str):
    """Download deployment archive for a node without SSH target."""
    archive_path = shared.OUTPUT_DIR / node_name / f"{node_name}.tar.gz"
    if not archive_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Archive for '{node_name}' not found. Run /api/config/generate first.",
        )
    return FileResponse(
        str(archive_path),
        media_type="application/gzip",
        filename=f"{node_name}-nebula.tar.gz",
    )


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
