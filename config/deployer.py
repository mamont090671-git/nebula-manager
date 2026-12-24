"""
Deployment logic for nebula-manager.
Based on deploy logic from generate_configs.py in nebula-config.

Деплой: fire-and-forget,
архив+скрипт кладутся в /tmp узла, запуск detached, волны 1→2→3.

удалена мёртвая цепочка без боевых вызовов —
parse_ssh_target, detect_arch, get_latest_release, deploy_binaries,
deploy_service, _render_template, TEMPLATE_DIR, dry_run у stage_and_launch.
Production-деплой идёт единственно через stage_and_launch → templates/deploy.sh
на узле (юнит и бинарники создаёт/скачивает сам deploy.sh).
"""

import logging
import shlex
import subprocess
import sys
from pathlib import Path

from config.generator import ADMIN_GROUP, NO_DEPLOY_TYPES, _norm_groups, node_remote_dir

PROJECT_DIR = Path(__file__).resolve().parent.parent
logger = logging.getLogger(__name__)

SSH_BASE = ["-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/tmp/nebula_known_hosts"]


def _wave_of(node_name: str, node_data: dict, is_lighthouse: bool) -> int:
    """Волна деплоя : 1=обычные, 2=маяки, 3=админ-узлы (admin — последний)."""
    groups = _norm_groups(node_data.get("groups", []))
    if ADMIN_GROUP in groups:
        return 3
    if is_lighthouse:
        return 2
    return 1


def detect_init_system(host: str) -> str:
    """Детекция типа init-системы на узле.

    Возвращает: 'systemd' | 'openwrt' | 'windows' | 'unknown'
    """
    cmd = """
    if [ -d /run/systemd/system ]; then
        echo "systemd"
    elif [ -f /etc/openwrt_release ]; then
        echo "openwrt"
    else
        echo "unknown"
    fi
    """
    try:
        r = subprocess.run(
            ["ssh", *SSH_BASE, "-o", "ConnectTimeout=10", host, cmd],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return r.stdout.strip() if r.returncode == 0 else "unknown"
    except (subprocess.TimeoutExpired, OSError):
        return "unknown"


def _stop_service(host: str, node_name: str, init_system: str) -> bool:
    """Остановка сервиса nebula-<node> на узле."""
    if init_system == "systemd":
        cmd = f"systemctl stop nebula-{node_name}.service"
    elif init_system == "openwrt":
        cmd = f"/etc/init.d/nebula-{node_name} stop"
    elif init_system == "windows":
        cmd = f'sc.exe stop "nebula-{node_name}"'
    else:
        return False

    try:
        r = subprocess.run(
            ["ssh", *SSH_BASE, "-o", "ConnectTimeout=10", host, cmd],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return r.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def _start_service(host: str, node_name: str, init_system: str) -> bool:
    """Запуск сервиса nebula-<node> на узле."""
    if init_system == "systemd":
        cmd = f"systemctl start nebula-{node_name}.service"
    elif init_system == "openwrt":
        cmd = f"/etc/init.d/nebula-{node_name} start"
    elif init_system == "windows":
        cmd = f'sc.exe start "nebula-{node_name}"'
    else:
        return False

    try:
        r = subprocess.run(
            ["ssh", *SSH_BASE, "-o", "ConnectTimeout=10", host, cmd],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return r.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def _reload_service(host: str, node_name: str, init_system: str) -> bool:
    """Перезагрузка конфигурации сервиса (для ротации CA)."""
    if init_system == "systemd":
        cmd = f"systemctl reload nebula-{node_name}.service"
    elif init_system == "openwrt":
        cmd = f"/etc/init.d/nebula-{node_name} reload"
    elif init_system == "windows":
        # Windows-сервисы не поддерживают reload → restart
        cmd = f'sc.exe stop "nebula-{node_name}" && sc.exe start "nebula-{node_name}"'
    else:
        return False

    try:
        r = subprocess.run(
            ["ssh", *SSH_BASE, "-o", "ConnectTimeout=10", host, cmd],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return r.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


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
        """Волновой деплой : 1=обычные, 2=маяки, 3=админ-узлы.

        Волны запускаются строго последовательно, внутри волны — параллельно.
        Fire-and-forget: менеджер scp-ит архив+скрипт в /tmp узла,
        запускает detached и забывает.
        Возвращает: {"deployed": [...], "failed": [...], "skipped": [...], "waves": [...]}
        """
        import concurrent.futures

        # корень выходных артефактов per-network (api/deploy.py передаёт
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

            # ЕДИНЫЙ фильтр превью и исполнения — типы без SSH-деплоя
            # (NO_DEPLOY_TYPES = PHYSICAL_TYPES + phone) и узлы без Nebula
            # не деплоятся ни в dry-run, ни в push (ранее фильтр жил только
            # в dry-run эндпоинте, push их деплоил).
            # единый источник истины — config.generator.NO_DEPLOY_TYPES.
            node_type = node_data.get("_node_type", "host")
            if node_type in NO_DEPLOY_TYPES:
                results["skipped"].append({"node": node_name, "reason": "physical device — no nebula agent"})
                continue
            # Прямая проверка nebula_ip вместо устаревшего производного флага
            # _deployable (тот же фильтр, что у генерации — api/config.py):
            # _deployable устаревает до следующего сохранения карты.
            nebula_ip = node_data.get("nebula_ip") or {}
            if not nebula_ip.get("ipv4") and not nebula_ip.get("ipv6"):
                results["skipped"].append({"node": node_name, "reason": "no nebula IP"})
                continue

            # ssh_target = user@host.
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

    def deploy_trust_bundle(
        self,
        lighthouses: dict,
        hosts: dict,
        bundle_path: Path,
        network_name: str,
        max_workers: int = 5,
    ) -> dict:
        """Trust-фаза ротации CA: push нового ca.crt bundle на все узлы + reload (БЕЗ рестарта).

        По официальной инструкции nebula (rotate-ca): после обновления trust bundle
        достаточно `systemctl reload` (юнит имеет ExecReload=/bin/kill -HUP) — nebula
        перечитывает доверие на SIGHUP; полный рестарт нужен только для фазы host certs.
        Фильтр узлов тот же, что у deploy_configs (ssh_target + не NO_DEPLOY_TYPES +
        nebula_ip). Все узлы параллельно (рестарта нет — даунтайма нет, волны не нужны).
        Возвращает структуру как deploy_configs: {"deployed", "failed", "skipped"}.
        """
        import concurrent.futures

        bundle_path = Path(bundle_path)
        all_nodes = {**lighthouses, **hosts}
        remote_base = node_remote_dir(network_name)
        results: dict = {"deployed": [], "failed": [], "skipped": []}

        tasks = []
        for node_name, node_data in all_nodes.items():
            ssh_target = node_data.get("ssh_target", "")
            if not ssh_target:
                results["skipped"].append({"node": node_name, "reason": "no ssh_target"})
                continue
            node_type = node_data.get("_node_type", "host")
            if node_type in NO_DEPLOY_TYPES:
                results["skipped"].append({"node": node_name, "reason": "physical device — no nebula agent"})
                continue
            # Прямая проверка nebula_ip вместо устаревшего производного флага
            # _deployable (тот же фильтр, что у генерации — api/config.py):
            # _deployable устаревает до следующего сохранения карты.
            nebula_ip = node_data.get("nebula_ip") or {}
            if not nebula_ip.get("ipv4") and not nebula_ip.get("ipv6"):
                results["skipped"].append({"node": node_name, "reason": "no nebula IP"})
                continue
            # ssh_target = user@host. Старый формат user@host:/path — берём user@host-часть.
            tasks.append((node_name, ssh_target.split(":", 1)[0]))

        def _trust_one(task):
            node_name, remote_host = task
            # Юнит называется по имени узла (nebula-<node>.service) — как в
            # рендеренном deploy.sh (api/config.py {{SERVICE_NAME}}).
            svc = f"nebula-{node_name}.service"
            remote_crt = f"{remote_base}/ca.crt"
            r = subprocess.run(
                ["scp", *SSH_BASE, str(bundle_path), f"{remote_host}:{remote_crt}"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if r.returncode != 0:
                return {"node": node_name, "ok": False, "error": f"scp {remote_crt}: {r.stderr.strip()[:300]}"}

            # Detect init system and reload service
            init_system = detect_init_system(remote_host)
            if not _reload_service(remote_host, node_name, init_system):
                return {"node": node_name, "ok": False, "error": f"reload {svc}: failed"}

            return {"node": node_name, "ok": True}

        if tasks:
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {pool.submit(_trust_one, t): t[0] for t in tasks}
                for future in concurrent.futures.as_completed(futures):
                    node_name = futures[future]
                    try:
                        res = future.result()
                    except Exception as e:
                        results["failed"].append({"node": node_name, "error": str(e)})
                        continue
                    if res["ok"]:
                        results["deployed"].append({"node": node_name, "reloaded": True})
                    else:
                        results["failed"].append({"node": node_name, "error": res["error"]})

        return results

    def stage_and_launch(self, host: str, remote_base: str, node_name: str, output_root: Path | None = None) -> dict:
        """Fire-and-forget деплой: приватный staging-каталог 0700 на узле, scp, запуск detached.

        Staging: /tmp/nebula-stage-{node}/ — ФИКСИРОВАННОЕ имя, права 0700, создаётся ДО scp.
        /tmp world-readable (1777): приватный ключ в архиве не должен быть доступен другим
        локальным пользователям узла. Каждый деплой перезаписывает тот же каталог —
        накопления нет; prep-команда заодно chmod 0600 старые плоские файлы прошлых деплоев
        (защита, НЕ удаление).

        Возвращает {"node", "launched": bool, "message"}.
        Ошибка prep/scp (узел недоступен) → launched=False.
        Ошибка запуска (тунель умер вместе с командой) → НЕ провал.
        """
        # 0. Детекция типа init-системы
        init_system = detect_init_system(host)
        logger.info(f"Deploy {node_name}: detected init system = {init_system}")

        if init_system == "unknown":
            return {
                "node": node_name,
                "launched": False,
                "message": f"unsupported init system on {host} — manual installation required",
            }

        # Выбор шаблона деплой-скрипта в зависимости от типа системы
        if init_system == "systemd":
            script_name = "deploy.sh"
        elif init_system == "openwrt":
            script_name = "deploy-openwrt.sh"
        elif init_system == "windows":
            script_name = "deploy-windows.ps1"
        else:
            return {
                "node": node_name,
                "launched": False,
                "message": f"unknown init system type: {init_system}",
            }

        node_dir = (Path(output_root) if output_root else PROJECT_DIR / "output") / node_name
        archive = node_dir / f"{node_name}.tar.gz"
        script = node_dir / script_name
        if not archive.is_file() or not script.is_file():
            return {
                "node": node_name,
                "launched": False,
                "message": f"archive or {script_name} not found in {node_dir} — run generate first",
            }

        stage_dir = f"/tmp/nebula-stage-{node_name}"
        remote_archive = f"{stage_dir}/{node_name}.tar.gz"
        remote_script = f"{stage_dir}/{script_name}"
        legacy_files = (f"/tmp/nebula-{node_name}.tar.gz", f"/tmp/nebula-deploy-{node_name}.sh")

        # 0. prep: приватный 0700 staging-каталог + chmod 0600 старых плоских файлов
        #    прошлых деплоев (world-readable ключи в /tmp — защита, не удаление).
        #    root-check ПЕРВЫМ: deploy.sh на узле требует root (id -u == 0); под
        #    обычным пользователем он молча выходит, а менеджер (fire-and-forget)
        #    об этом не узнаёт — ловим не-root здесь и сразу возвращаем внятную
        #    ошибку в ответе деплоя, до scp и запуска.
        legacy_q = " ".join(shlex.quote(p) for p in legacy_files)
        prep_cmd = (
            f'[ "$(id -u)" -eq 0 ] || {{ echo "ssh_target must be root@<ip>: '
            f'deploy.sh requires root on the node" >&2; exit 1; }}; '
            f"mkdir -p {shlex.quote(stage_dir)} && chmod 0700 {shlex.quote(stage_dir)} && "
            f"{{ chmod 0600 {legacy_q} 2>/dev/null || true; }}"
        )
        try:
            r = subprocess.run(
                ["ssh", *SSH_BASE, "-o", "ConnectTimeout=10", host, prep_cmd],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (subprocess.TimeoutExpired, OSError) as e:
            return {"node": node_name, "launched": False, "message": f"prep {host}: {e}"}
        if r.returncode != 0:
            return {"node": node_name, "launched": False, "message": f"prep {host}: {r.stderr.strip()[:300]}"}

        # 1. scp архива и скрипта в staging-каталог узла (пока тунель жив)
        for local, remote in ((archive, remote_archive), (script, remote_script)):
            r = subprocess.run(
                ["scp", *SSH_BASE, str(local), f"{host}:{remote}"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if r.returncode != 0:
                return {"node": node_name, "launched": False, "message": f"scp {remote}: {r.stderr.strip()[:300]}"}

        # 1b. chmod +x на скрипт (scp не сохраняет права исполнения)
        r = subprocess.run(
            ["ssh", *SSH_BASE, "-o", "ConnectTimeout=10", host, f"chmod +x {shlex.quote(remote_script)}"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if r.returncode != 0:
            return {"node": node_name, "launched": False, "message": f"chmod {remote_script}: {r.stderr.strip()[:300]}"}

        # 2. Запуск detached — ошибку запуска (тунель умер) не считаем провалом.
        #    Staging НЕ удаляется (решение пользователя): каталог 0700, перезаписывается
        #    каждым деплоем, накопления нет.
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

        service_name: имя именованного юнита nebula-<имя-узла>.service.
        Legacy-юнит nebula.service намеренно НЕ трогает — его удаляет миграция
        в deploy.sh при следующем деплое (владение legacy-юнитом на машине,
        где живёт несколько сетей, однозначно не определить).
        """
        logger.info(f"Remove: node={node_name} host={host} base={remote_base} service={service_name}")

        # Detect init system
        init_system = detect_init_system(host)

        # Stop service using platform-specific command
        if not _stop_service(host, node_name, init_system):
            logger.warning(f"Remove: failed to stop service on {node_name}")

        steps = [
            (f"rm -f {shlex.quote(remote_base)}/nebula {shlex.quote(remote_base)}/nebula-cert", "binaries"),
            (f"rm -f {shlex.quote(remote_base)}/config.yaml", "config"),
            (f"rm -f {shlex.quote(remote_base)}/*.crt", "certs"),
            (f"rm -f {shlex.quote(remote_base)}/*.key", "keys"),
            (f"rm -f {shlex.quote(remote_base)}/deploy.sh", "deploy_sh"),
            (f"rm -f {shlex.quote(remote_base)}/config.yaml.bak", "backup"),
        ]

        # Platform-specific service removal
        if init_system == "systemd":
            steps.append((f"rm -f /etc/systemd/system/{shlex.quote(service_name)}", "service"))
            steps.append(("systemctl daemon-reload", "daemon-reload"))
        elif init_system == "openwrt":
            steps.append((f"rm -f /etc/init.d/{shlex.quote(service_name)}", "service"))
        # Windows: service already stopped, no file to remove (sc.exe delete in _stop_service)

        for cmd, label in steps:
            logger.info(f"Remove: {node_name} -> {label}...")
            proc = subprocess.run(
                ["ssh", *SSH_BASE, host, cmd],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode != 0:
                err = f"Step '{label}' failed: {proc.stderr.strip()[:300]}"
                logger.error(f"Remove: ERROR {node_name}: {err}")
                return False, err
        logger.info(f"Remove: OK {node_name}")
        return True, "Nebula removed"
