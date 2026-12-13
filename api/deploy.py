"""Deployment endpoints."""

import logging

from fastapi import APIRouter, HTTPException, Request

from config.generator import node_remote_dir

from . import shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/deploy", tags=["deploy"])

# A5/D5: деплой маяка — только супер-админ
_LH_SKIP_REASON = "lighthouse — super-admin only"


@router.post("/dry-run")
def deploy_dry_run(request: Request):
    """Dry-run deployment: show what would change."""
    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    is_admin = shared.is_network_admin(request)
    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})
    all_nodes = {**lighthouses, **hosts}

    results = {"would_deploy": [], "would_skip": [], "errors": []}

    for node_name, node_data in all_nodes.items():
        if is_admin and node_name in lighthouses:
            # A5: админ сети не деплоит маяк
            results["would_skip"].append({"node": node_name, "reason": _LH_SKIP_REASON})
            continue
        ssh_target = node_data.get("ssh_target", "")
        if not ssh_target:
            results["would_skip"].append({"node": node_name, "reason": "no ssh_target"})
            continue

        node_type = node_data.get("_node_type", "host")
        if node_type in ("printer", "storage"):
            results["would_skip"].append({"node": node_name, "reason": "physical device — no nebula agent"})
            continue
        # Узлы без Nebula (роутеры, свитчи и т.д.)
        if node_data.get("_deployable") is False:
            results["would_skip"].append({"node": node_name, "reason": "no nebula IP (net device)"})
            continue

        # ssh_target = user@host (требование 2026-12-13: путь убран из поля).
        # Деплой-каталог ОДИНАКОВ для всех узлов сети = /etc/nebula-<имя_сети>.
        remote_host = ssh_target.split(":", 1)[0]
        remote_base = node_remote_dir(shared.current_net_name())
        node_dir = shared.active_output_dir() / node_name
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


@router.post("/push")
def deploy_push(request: Request):
    """Deploy configs to all nodes with ssh_target."""
    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    is_admin = shared.is_network_admin(request)
    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})

    # A5: админ сети не деплоит маяк — волна маяков исключается
    lh_to_deploy = {} if is_admin else lighthouses

    # Use shared Deployer
    result = shared.dep.deploy_configs(
        config,
        lh_to_deploy,
        hosts,
        dry_run=False,
        output_root=shared.active_output_dir(),
        network_name=shared.current_net_name(),
    )
    if is_admin:
        skipped = result.setdefault("skipped", [])
        for name in lighthouses:
            skipped.append({"node": name, "reason": _LH_SKIP_REASON})
    return result


@router.post("/remove")
async def deploy_remove(request: Request):
    """Remove Nebula from a single node."""
    import asyncio

    body = await request.json()
    node_name = body.get("node", "")
    if not node_name:
        raise HTTPException(status_code=400, detail="missing 'node'")

    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    all_nodes = {**config.get("lighthouse", {}), **config.get("hosts", {})}
    node_data = all_nodes.get(node_name)
    if not node_data:
        raise HTTPException(status_code=404, detail=f"Node '{node_name}' not found")

    # A5/D5: админ сети не удаляет Nebula с маяка
    if shared.is_network_admin(request) and node_name in (config.get("lighthouse") or {}):
        raise HTTPException(status_code=403, detail="super-admin required")

    ssh_target = node_data.get("ssh_target", "")
    if not ssh_target:
        raise HTTPException(status_code=400, detail="no ssh_target")

    # ssh_target = user@host (требование 2026-12-13: путь убран из поля).
    # Деплой-каталог ОДИНАКОВ для всех узлов сети = /etc/nebula-<имя_сети>.
    remote_host = ssh_target.split(":", 1)[0]
    remote_base = node_remote_dir(shared.current_net_name())

    def _blocking_work():
        ok, msg = shared.dep.remove_nebula(
            remote_host,
            remote_base,
            node_name,
            service_name=f"nebula-{shared.current_network()}.service",
        )
        return ok, msg

    ok, msg = await asyncio.to_thread(_blocking_work)
    print(f"Remove: node={node_name} result={ok} msg={msg[:100]}", flush=True)
    if not ok:
        raise HTTPException(status_code=500, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/deploy-single")
async def deploy_single(request: Request):
    """Deploy Nebula configs to a single node."""
    import asyncio

    body = await request.json()
    node_name = body.get("node", "")
    if not node_name:
        raise HTTPException(status_code=400, detail="missing 'node'")

    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    all_nodes = {**config.get("lighthouse", {}), **config.get("hosts", {})}
    node_data = all_nodes.get(node_name)
    if not node_data:
        raise HTTPException(status_code=404, detail=f"Node '{node_name}' not found")

    # A5/D5: админ сети не деплоит на маяк
    if shared.is_network_admin(request) and node_name in (config.get("lighthouse") or {}):
        raise HTTPException(status_code=403, detail="super-admin required")

    ssh_target = node_data.get("ssh_target", "")
    if not ssh_target:
        raise HTTPException(status_code=400, detail="no ssh_target")

    # ssh_target = user@host (требование 2026-12-13: путь убран из поля).
    # Деплой-каталог ОДИНАКОВ для всех узлов сети = /etc/nebula-<имя_сети>.
    remote_host = ssh_target.split(":", 1)[0]
    remote_base = node_remote_dir(shared.current_net_name())

    output_root = shared.active_output_dir()

    def _blocking_work():
        res = shared.dep.stage_and_launch(remote_host, remote_base, node_name, output_root=output_root)
        return res["launched"], res["message"]

    ok, msg = await asyncio.to_thread(_blocking_work)
    print(f"Deploy single: node={node_name} result={ok} msg={msg[:100]}", flush=True)
    if not ok:
        raise HTTPException(status_code=500, detail=msg)
    return {"ok": True, "message": msg}
