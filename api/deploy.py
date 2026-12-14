"""Deployment endpoints."""

from fastapi import APIRouter, HTTPException, Request

from config.generator import node_remote_dir

from . import shared

router = APIRouter(prefix="/api/deploy", tags=["deploy"])

# A5/D5: деплой маяка — только супер-админ
_LH_SKIP_REASON = "lighthouse — super-admin only"


@router.post("/dry-run")
def deploy_dry_run(request: Request):
    """Dry-run deployment: show what would change.

    B4: превью использует ТЕ ЖЕ фильтры, что и push — эндпоинт делегирует
    deploy_configs(dry_run=True), единый источник фильтрации (фильтры живут
    в config/deployer.py::deploy_configs, а не здесь).
    """
    if not shared.active_config_path().exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
    if config is None:
        raise HTTPException(status_code=400, detail="Invalid config")

    is_admin = shared.is_network_admin(request)
    lighthouses = config.get("lighthouse", {})
    hosts = config.get("hosts", {})

    # A5: админ сети не деплоит маяк — тот же приём, что в /push
    lh_to_deploy = {} if is_admin else lighthouses

    result = shared.dep.deploy_configs(
        config,
        lh_to_deploy,
        hosts,
        dry_run=True,
        output_root=shared.active_output_dir(),
        network_name=shared.current_net_name(),
    )
    if is_admin:
        for name in lighthouses:
            result["skipped"].append({"node": name, "reason": _LH_SKIP_REASON})

    # Презентационный маппинг в документированный формат {would_deploy, would_skip, errors}
    would_deploy = []
    for entry in result["deployed"]:
        node_dir = shared.active_output_dir() / entry["node"]
        files = sorted(f.name for f in node_dir.iterdir() if f.is_file()) if node_dir.is_dir() else []
        would_deploy.append(
            {"node": entry["node"], "host": entry["host"], "files": files, "remote_path": entry["remote_path"]}
        )

    return {"would_deploy": would_deploy, "would_skip": result["skipped"], "errors": result["failed"]}


@router.post("/push")
def deploy_push(request: Request):
    """Deploy configs to all nodes with ssh_target."""
    # Требование 2026-12-14: массовый деплой опционален (ALLOW_DEPLOY в .env,
    # по аналогии с ALLOW_SHUTDOWN). Индивидуальный deploy-single НЕ гейтится.
    from config.server_config import allow_deploy

    if not allow_deploy():
        raise HTTPException(status_code=403, detail="Bulk deploy is disabled. Set ALLOW_DEPLOY=true in .env")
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

    body = await shared._json_body(request)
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

    body = await shared._json_body(request)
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
