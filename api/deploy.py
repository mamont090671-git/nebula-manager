"""Deployment endpoints."""

import shlex
import subprocess

from fastapi import APIRouter, HTTPException

from . import shared

router = APIRouter(prefix="/api/deploy", tags=["deploy"])


@router.post("/dry-run")
async def deploy_dry_run():
    """Dry-run deployment: show what would change."""
    if not shared.CONFIG_PATH.exists():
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
        if node_type in ("printer", "phone", "storage"):
            results["would_skip"].append({"node": node_name, "reason": "physical device — no nebula agent"})
            continue

        parts = ssh_target.split(":", 1)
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
async def deploy_push():
    """Deploy configs to all nodes with ssh_target."""
    if not shared.CONFIG_PATH.exists():
        raise HTTPException(status_code=404, detail="config-nebula.yaml not found")

    config = shared.val.load_config()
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

        node_dir = shared.OUTPUT_DIR / node_name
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
            service_path = shared.PROJECT_DIR / "templates" / "nebula.service"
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
                results["deployed"].append(
                    {
                        "node": node_name,
                        "output": restart.stdout.strip().split("\n")[-3:],
                    }
                )
            else:
                results["failed"].append({"node": node_name, "error": f"restart failed: {restart.stderr[:200]}"})

        except subprocess.TimeoutExpired:
            results["failed"].append({"node": node_name, "error": "timeout"})
        except Exception as e:
            results["failed"].append({"node": node_name, "error": str(e)})

    return results
