"""Deployment endpoints."""

import logging

from fastapi import APIRouter, HTTPException, Request

from . import shared

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/deploy", tags=["deploy"])


@router.post("/dry-run")
def deploy_dry_run():
    """Dry-run deployment: show what would change."""
    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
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

        node_type = node_data.get("_node_type", "host")
        if node_type in ("printer", "storage"):
            results["would_skip"].append({"node": node_name, "reason": "physical device — no nebula agent"})
            continue
        # Узлы без Nebula (роутеры, свитчи и т.д.)
        if node_data.get("_deployable") is False:
            results["would_skip"].append({"node": node_name, "reason": "no nebula IP (net device)"})
            continue

        parts = ssh_target.rsplit(":", 1)
        if len(parts) != 2:
            results["errors"].append({"node": node_name, "error": f"invalid ssh_target: {ssh_target}"})
            continue

        remote_host, remote_base = parts
        node_dir = shared.OUTPUT_DIR / node_name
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
def deploy_push():
    """Deploy configs to all nodes with ssh_target."""
    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})

    # Use shared Deployer
    result = shared.dep.deploy_configs(config, lighthouses, hosts, dry_run=False)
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

    ssh_target = node_data.get("ssh_target", "")
    if not ssh_target:
        raise HTTPException(status_code=400, detail="no ssh_target")

    parts = ssh_target.rsplit(":", 1)
    if len(parts) != 2:
        raise HTTPException(status_code=400, detail="invalid ssh_target")

    remote_host, remote_base = parts

    def _blocking_work():
        ok, msg = shared.dep.remove_nebula(remote_host, remote_base, node_name)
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

    ssh_target = node_data.get("ssh_target", "")
    if not ssh_target:
        raise HTTPException(status_code=400, detail="no ssh_target")

    parts = ssh_target.rsplit(":", 1)
    if len(parts) != 2:
        raise HTTPException(status_code=400, detail="invalid ssh_target")

    remote_host, remote_base = parts

    def _blocking_work():
        res = shared.dep.stage_and_launch(remote_host, remote_base, node_name)
        return res["launched"], res["message"]

    ok, msg = await asyncio.to_thread(_blocking_work)
    print(f"Deploy single: node={node_name} result={ok} msg={msg[:100]}", flush=True)
    if not ok:
        raise HTTPException(status_code=500, detail=msg)
    return {"ok": True, "message": msg}
