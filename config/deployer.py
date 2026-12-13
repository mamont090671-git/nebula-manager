"""
Deployment logic for nebula-manager.
Based on deploy logic from generate_configs.py in nebula-config.

Деплой по плану task_plan.md (2026-12-08): fire-and-forget (D4),
архив+скрипт кладутся в /tmp узла, запуск detached, волны 1→2→3.

D1 (2026-12-13): удалена мёртвая цепочка без боевых вызовов —
parse_ssh_target, detect_arch, get_latest_release, deploy_binaries,
deploy_service, _render_template, TEMPLATE_DIR, dry_run у stage_and_launch.
Production-деплой идёт единственно через stage_and_launch → templates/deploy.sh
на узле (юнит и бинарники создаёт/скачивает сам deploy.sh).
"""

import shlex
import subprocess
import sys
from pathlib import Path

from config.generator import ADMIN_GROUP, NO_DEPLOY_TYPES, _norm_groups, node_remote_dir

PROJECT_DIR = Path(__file__).resolve().parent.parent

SSH_BASE = ["-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/tmp/nebula_known_hosts"]


def _wave_of(node_name: str, node_data: dict, is_lighthouse: bool) -> int:
    """Волна деплоя (plan B): 1=обычные, 2=маяки, 3=админ-узлы (D1: admin — последний)."""
    groups = _norm_groups(node_data.get("groups", []))
    if ADMIN_GROUP in groups:
        return 3
    if is_lighthouse:
        return 2
    return 1


class Deployer:
    """Деплой конфигов Nebula на удалённые сервера."""

    def deploy_configs(
        self,
        config: dict,
        lighthouses: dict,
        hosts: dict,
        dry_run: bool = False,
        max_workers: int = 5,
        output_root: Path | None = None,
        network_name: str = "default",
    ) -> dict:
        """Волновой деплой (plan B): 1=обычные, 2=маяки, 3=админ-узлы (D1).

        Волны запускаются строго последовательно, внутри волны — параллельно.
        Fire-and-forget (D4): менеджер scp-ит архив+скрипт в /tmp узла,
        запускает detached и забывает.
        Возвращает: {"deployed": [...], "failed": [...], "skipped": [...], "waves": [...]}
        """
        import concurrent.futures

        # Фаза 5: корень выходных артефактов per-network (api/deploy.py передаёт
        # shared.active_output_dir()); None → плоская раскладка output/<узел> (default).
        out_root = Path(output_root) if output_root else PROJECT_DIR / "output"
        all_nodes = {**lighthouses, **hosts}
        lh_names = set(lighthouses)
        results: dict = {"deployed": [], "failed": [], "skipped": [], "waves": []}

        # 1. Валидация и раскладка по волнам (серийно — быстро)
        waves: dict[int, list[tuple]] = {1: [], 2: [], 3: []}
        for node_name, node_data in all_nodes.items():
            ssh_target = node_data.get("ssh_target", "")
            if not ssh_target:
                results["skipped"].append({"node": node_name, "reason": "no ssh_target"})
                continue

            # B4: ЕДИНЫЙ фильтр превью и исполнения — типы без SSH-деплоя
            # (C1: NO_DEPLOY_TYPES = PHYSICAL_TYPES + phone) и узлы без Nebula
            # не деплоятся ни в dry-run, ни в push (ранее фильтр жил только
            # в dry-run эндпоинте, push их деплоил).
            # C1: единый источник истины — config.generator.NO_DEPLOY_TYPES.
            node_type = node_data.get("_node_type", "host")
            if node_type in NO_DEPLOY_TYPES:
                results["skipped"].append({"node": node_name, "reason": "physical device — no nebula agent"})
                continue
            if node_data.get("_deployable") is False:
                results["skipped"].append({"node": node_name, "reason": "no nebula IP (net device)"})
                continue

            # ssh_target = user@host (требование 2026-12-13: путь убран из поля).
            # Старый формат user@host:/path — терпим: берём user@host-часть.
            remote_host = ssh_target.split(":", 1)[0]
            # Деплой-каталог ОДИНАКОВ для всех узлов сети = /etc/nebula-<имя_сети>.
            remote_base = node_remote_dir(network_name)
            node_dir = out_root / node_name
            if not node_dir.exists():
                results["failed"].append({"node": node_name, "error": f"output dir not found: {node_dir}"})
                continue

            waves[_wave_of(node_name, node_data, node_name in lh_names)].append((node_name, remote_host, remote_base))

        # 2. Волны: запуск последовательный, внутри волны параллельный
        for wave_num in (1, 2, 3):
            wave_tasks = waves[wave_num]
            if not wave_tasks:
                continue
            results["waves"].append({"wave": wave_num, "nodes": [t[0] for t in wave_tasks]})
            if dry_run:
                for node_name, remote_host, remote_base in wave_tasks:
                    results["deployed"].append(
                        {"node": node_name, "host": remote_host, "remote_path": remote_base, "dry_run": True}
                    )
                continue
            sys.stderr.write(f"Deploy wave {wave_num}: {len(wave_tasks)} node(s)\n")
            sys.stderr.flush()

            def _deploy_one(task):
                node_name, remote_host, remote_base = task
                return self.stage_and_launch(remote_host, remote_base, node_name, output_root=out_root)

            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {pool.submit(_deploy_one, t): t[0] for t in wave_tasks}
                for future in concurrent.futures.as_completed(futures):
                    node_name = futures[future]
                    try:
                        res = future.result()
                    except Exception as e:
                        results["failed"].append({"node": node_name, "error": str(e)})
                        continue
                    if res["launched"]:
                        results["deployed"].append({"node": node_name, "launched": True, "message": res["message"]})
                    else:
                        sys.stderr.write(f"Deploy: ERROR {node_name}: {res['message']}\n")
                        sys.stderr.flush()
                        results["failed"].append({"node": node_name, "error": res["message"]})

        return results

    def stage_and_launch(self, host: str, remote_base: str, node_name: str, output_root: Path | None = None) -> dict:
        """Fire-and-forget деплой (D4/D5): scp архив+скрипт в /tmp узла, запуск detached.

        Возвращает {"node", "launched": bool, "message"}.
        Ошибка scp (узел недоступен) → launched=False.
        Ошибка запуска (тунель умер вместе с командой) → по D4 НЕ провал.
        """
        node_dir = (Path(output_root) if output_root else PROJECT_DIR / "output") / node_name
        archive = node_dir / f"{node_name}.tar.gz"
        script = node_dir / "deploy.sh"
        if not archive.is_file() or not script.is_file():
            return {
                "node": node_name,
                "launched": False,
                "message": f"archive or deploy.sh not found in {node_dir} — run generate first",
            }

        remote_archive = f"/tmp/nebula-{node_name}.tar.gz"
        remote_script = f"/tmp/nebula-deploy-{node_name}.sh"

        # 1. scp архива и скрипта в /tmp узла (пока тунель жив)
        for local, remote in ((archive, remote_archive), (script, remote_script)):
            r = subprocess.run(
                ["scp", *SSH_BASE, str(local), f"{host}:{remote}"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if r.returncode != 0:
                return {"node": node_name, "launched": False, "message": f"scp {remote}: {r.stderr.strip()[:300]}"}

        # 2. Запуск detached — D4: ошибку запуска (тунель умер) не считаем провалом
        launch_cmd = f"setsid nohup bash {shlex.quote(remote_script)} &"
        try:
            subprocess.run(
                ["ssh", *SSH_BASE, "-o", "ConnectTimeout=10", host, launch_cmd],
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (subprocess.TimeoutExpired, OSError) as e:
            sys.stderr.write(f"Deploy launch note {node_name}: {e}\n")
            sys.stderr.flush()

        return {"node": node_name, "launched": True, "message": f"launched on {host} (fire-and-forget)"}

    def remove_nebula(
        self, host: str, remote_base: str, node_name: str = "unknown", service_name: str = "nebula.service"
    ) -> tuple[bool, str]:
        """Удаляет Nebula с удалённого сервера.

        service_name (2026-12-12): имя именованного юнита nebula-<имя-сети>.service.
        Legacy-юнит nebula.service намеренно НЕ трогает — его удаляет миграция
        в deploy.sh при следующем деплое (владение legacy-юнитом на машине,
        где живёт несколько сетей, однозначно не определить).
        """
        print(f"Remove: node={node_name} host={host} base={remote_base} service={service_name}", flush=True)
        svc_q = shlex.quote(service_name)
        steps = [
            (f"systemctl stop {svc_q} 2>/dev/null; systemctl disable {svc_q} 2>/dev/null", "stop"),
            (f"rm -f {shlex.quote(remote_base)}/nebula {shlex.quote(remote_base)}/nebula-cert", "binaries"),
            (f"rm -f {shlex.quote(remote_base)}/config.yaml", "config"),
            (f"rm -f {shlex.quote(remote_base)}/*.crt", "certs"),
            (f"rm -f {shlex.quote(remote_base)}/*.key", "keys"),
            (f"rm -f {shlex.quote(remote_base)}/deploy.sh", "deploy_sh"),
            (f"rm -f {shlex.quote(remote_base)}/config.yaml.bak", "backup"),
            (f"rm -f /etc/systemd/system/{shlex.quote(service_name)}", "service"),
            ("systemctl daemon-reload", "daemon-reload"),
        ]
        for cmd, label in steps:
            print(f"Remove: {node_name} -> {label}...", flush=True)
            proc = subprocess.run(
                ["ssh", *SSH_BASE, host, cmd],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode != 0:
                err = f"Step '{label}' failed: {proc.stderr.strip()[:300]}"
                print(f"Remove: ERROR {node_name}: {err}", flush=True)
                return False, err
        print(f"Remove: OK {node_name}", flush=True)
        return True, "Nebula removed"
