"""
Deployment logic for nebula-manager.
Based on deploy logic from generate_configs.py in nebula-config.
"""

import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = PROJECT_DIR / "templates"


class Deployer:
    """Деплой конфигов Nebula на удалённые сервера."""

    @staticmethod
    def parse_ssh_target(ssh_target: str) -> tuple[str, str] | None:
        """Парсит 'user@host:path' -> ('user@host', '/path')."""
        # Формат: user@host:path или user@host
        if ":" not in ssh_target:
            return None
        user_host, path = ssh_target.rsplit(":", 1)
        if "@" not in user_host:
            return None
        return user_host, path

    def detect_arch(self, host: str) -> str | None:
        """Определяет архитекцию удалённой машины через SSH."""
        args = [
            "ssh",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/tmp/nebula_known_hosts",
            "-o",
            "ConnectTimeout=10",
            host,
            "uname -m",
        ]
        result = subprocess.run(args, capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            sys.stderr.write(f"Deploy detect_arch ERROR: {result.stderr.strip()}\n")
            sys.stderr.flush()
            return None
        arch = result.stdout.strip()
        mapping = {
            "x86_64": "amd64",
            "i386": "386",
            "i686": "386",
            "aarch64": "arm64",
            "arm64": "arm64",
            "armv7l": "arm-7",
            "armhf": "arm-7",
            "armv6l": "arm-6",
            "armv5l": "arm-5",
            "riscv64": "riscv64",
            "loongarch64": "loong64",
            "mips": "mips",
            "mipsb": "mips",
            "mipsel": "mipsle",
            "mipsle": "mipsle",
            "mips64": "mips64",
            "mips64b": "mips64",
            "mips64el": "mips64le",
            "mips64le": "mips64le",
            "ppc64le": "ppc64le",
            "ppc64": "ppc64",
        }
        return mapping.get(arch)

    def get_latest_release(self) -> str | None:
        """Получает последний релиз Nebula."""
        try:
            r = subprocess.run(
                [
                    "gh",
                    "release",
                    "list",
                    "--repo",
                    "slackhq/nebula",
                    "--limit",
                    "1",
                    "--json",
                    "tagName",
                    "--jq",
                    ".[0].tagName",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if r.returncode == 0:
                tag = r.stdout.strip()
                if tag and "v" in tag:
                    return tag
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

        try:
            r = subprocess.run(
                ["curl", "-sL", "https://api.github.com/repos/slackhq/nebula/releases/latest"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if r.returncode == 0:
                import json

                data = json.loads(r.stdout)
                return data.get("tag_name", "")
        except (subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
        return None

    def deploy_binaries(self, host: str, remote_path: str) -> tuple[bool, str]:
        """Автоопределяет архитекцию, скачивает и устанавливает бинарники Nebula."""
        arch = self.detect_arch(host)
        if not arch:
            return False, "Не удалось определить архитекцию"

        version = self.get_latest_release()
        if not version:
            return False, "Не удалось получить версию релиза"

        # Проверяем есть ли бинарники
        check_args = [
            "ssh",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/tmp/nebula_known_hosts",
            host,
            f"test -f {remote_path}/nebula && test -f {remote_path}/nebula-cert",
        ]
        r = subprocess.run(check_args, capture_output=True, text=True, timeout=10)
        if r.returncode == 0:
            ver_args = [
                "ssh",
                "-o",
                "StrictHostKeyChecking=no",
                "-o",
                "UserKnownHostsFile=/tmp/nebula_known_hosts",
                host,
                f"{remote_path}/nebula-cert version 2>&1 || {remote_path}/nebula version 2>&1 || echo unknown",
            ]
            vr = subprocess.run(ver_args, capture_output=True, text=True, timeout=10)
            current = vr.stdout.strip().split()[0] if vr.stdout.strip() else "unknown"
            if current == version:
                return True, f"Nebula {current} уже установлена"

        archive = f"nebula-linux-{arch}.tar.gz"
        url = f"https://github.com/slackhq/nebula/releases/download/{version}/{archive}"

        proc = subprocess.Popen(
            ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/tmp/nebula_known_hosts", host],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        script = f"""set -e
mkdir -p {remote_path}
TMPDIR=$(mktemp -d)
trap 'rm -rf "$TMPDIR"' EXIT
curl -fsSL --retry 3 --retry-delay 2 {url} -o "$TMPDIR/{archive}"
tar xzf "$TMPDIR/{archive}" -C "$TMPDIR"
for bin in nebula nebula-cert; do
    src=$(find "$TMPDIR" -name "$bin" -type f ! -name "*_test" 2>/dev/null | head -1)
    if [ -n "$src" ]; then
        dest="{remote_path}/$bin"
        cp -v "$src" "$dest".new
        chmod +x "$dest".new
        mv -f "$dest".new "$dest"
    fi
done
"""
        stdout, stderr = proc.communicate(script, timeout=120)
        if proc.returncode != 0:
            return False, f"Установка бинарников FAILED (rc={proc.returncode}): {stderr.strip()[:300]}"
        return True, f"Установлено {version}"

    def deploy_service(self, host: str, remote_path: str) -> tuple[bool, str]:
        """Создаёт systemd-сервис из единого шаблона."""
        template_path = TEMPLATE_DIR / "nebula.service"
        if not template_path.exists():
            return False, "Шаблон nebula.service не найден"

        with open(template_path) as f:
            template = f.read()

        service_content = template.replace("{{NEBULA_PATH}}", remote_path)

        script = f"""cat > /etc/systemd/system/nebula.service << 'EOF'
{service_content}
EOF
systemctl daemon-reload
systemctl enable nebula
"""
        proc = subprocess.Popen(
            ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/tmp/nebula_known_hosts", host],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        stdout, stderr = proc.communicate(script, timeout=30)
        if proc.returncode != 0:
            return False, f"Создание сервиса FAILED: {stderr[:300]}"
        return True, "Сервис создан"

    def deploy_configs(
        self,
        config: dict,
        lighthouses: dict,
        hosts: dict,
        dry_run: bool = False,
    ) -> dict:
        """Деплой конфигов на удалённые сервера.

        Возвращает: {"deployed": [...], "failed": [...], "skipped": [...]}
        """
        all_nodes = {**lighthouses, **hosts}
        results = {"deployed": [], "failed": [], "skipped": []}

        for node_name, node_data in all_nodes.items():
            sys.stderr.write(f"Deploy: processing node={node_name}\n")
            sys.stderr.flush()
            ssh_target = node_data.get("ssh_target", "")
            if not ssh_target:
                sys.stderr.write(f"Deploy: skip {node_name} (no ssh_target)\n")
                sys.stderr.flush()
                results["skipped"].append({"node": node_name, "reason": "no ssh_target"})
                continue

            parts = ssh_target.split(":", 1)
            if len(parts) != 2:
                err = f"invalid ssh_target: {ssh_target}"
                sys.stderr.write(f"Deploy: ERROR {node_name}: {err}\n")
                sys.stderr.flush()
                results["failed"].append({"node": node_name, "error": err})
                continue

            remote_host, remote_base = parts
            node_dir = PROJECT_DIR / "output" / node_name

            if not node_dir.exists():
                err = f"output dir not found: {node_dir}"
                sys.stderr.write(f"Deploy: ERROR {node_name}: {err}\n")
                sys.stderr.flush()
                results["failed"].append({"node": node_name, "error": err})
                continue

            all_files = [f for f in node_dir.iterdir() if f.is_file()]
            sys.stderr.write(f"Deploy: {node_name} files={[f.name for f in all_files]} ssh_target={ssh_target}\n")
            sys.stderr.flush()

            # Dry run
            if dry_run:
                results["deployed"].append(
                    {
                        "node": node_name,
                        "host": remote_host,
                        "files": [f.name for f in all_files],
                        "remote_path": remote_base,
                        "dry_run": True,
                    }
                )
                continue

            # Deploy binaries
            sys.stderr.write(f"Deploy: {node_name} -> binaries...\n")
            sys.stderr.flush()
            binaries_result = self.deploy_binaries(remote_host, remote_base)
            if not binaries_result[0]:
                sys.stderr.write(f"Deploy: ERROR {node_name} binaries: {binaries_result[1]}\n")
                sys.stderr.flush()
                results["failed"].append({"node": node_name, "error": f"binaries: {binaries_result[1]}"})
                continue

            # Deploy service
            sys.stderr.write(f"Deploy: {node_name} -> service...\n")
            sys.stderr.flush()
            service_result = self.deploy_service(remote_host, remote_base)
            if not service_result[0]:
                sys.stderr.write(f"Deploy: ERROR {node_name} service: {service_result[1]}\n")
                sys.stderr.flush()
                results["failed"].append({"node": node_name, "error": f"service: {service_result[1]}"})
                continue

            # Backup config
            sys.stderr.write(f"Deploy: {node_name} -> backup config...\n")
            sys.stderr.flush()
            subprocess.run(
                [
                    "ssh",
                    "-o",
                    "StrictHostKeyChecking=no",
                    "-o",
                    "UserKnownHostsFile=/tmp/nebula_known_hosts",
                    remote_host,
                    f"cp -f {remote_base}/config.yaml {remote_base}/config.yaml.bak 2>/dev/null || true",
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )

            # SCP files
            sys.stderr.write(f"Deploy: {node_name} -> scp...\n")
            sys.stderr.flush()
            scp_args = (
                ["scp", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/tmp/nebula_known_hosts"]
                + [str(f) for f in all_files]
                + [f"{remote_host}:{remote_base}/"]
            )
            scp_result = subprocess.run(scp_args, capture_output=True, text=True, timeout=120)
            if scp_result.returncode != 0:
                err = f"scp: {scp_result.stderr[:300]}"
                sys.stderr.write(f"Deploy: ERROR {node_name}: {err}\n")
                sys.stderr.flush()
                results["failed"].append({"node": node_name, "error": err})
                continue

            # Test config
            sys.stderr.write(f"Deploy: {node_name} -> test config...\n")
            sys.stderr.flush()
            test_args = [
                "ssh",
                "-o",
                "StrictHostKeyChecking=no",
                "-o",
                "UserKnownHostsFile=/tmp/nebula_known_hosts",
                remote_host,
                f"{remote_base}/nebula -test -config {remote_base}/config.yaml",
            ]
            test_result = subprocess.run(test_args, capture_output=True, text=True, timeout=30)
            if test_result.returncode != 0:
                # Rollback
                subprocess.run(
                    [
                        "ssh",
                        "-o",
                        "StrictHostKeyChecking=no",
                        "-o",
                        "UserKnownHostsFile=/tmp/nebula_known_hosts",
                        remote_host,
                        f"test -f {remote_base}/config.yaml.bak && "
                        f"cp -f {remote_base}/config.yaml.bak {remote_base}/config.yaml",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                err_msg = f"config test failed (rc={test_result.returncode}): "
                stderr_out = test_result.stderr.strip()
                stdout_out = test_result.stdout.strip()
                if stderr_out:
                    err_msg += stderr_out[:500]
                if stdout_out:
                    err_msg += stdout_out[-500:]
                if not (stderr_out or stdout_out):
                    err_msg += "(no output)"
                sys.stderr.write(f"Deploy: ERROR {node_name}: {err_msg}\n")
                sys.stderr.flush()
                results["failed"].append(
                    {
                        "node": node_name,
                        "error": err_msg,
                    }
                )
                continue

            # Restart
            sys.stderr.write(f"Deploy: {node_name} -> restart nebula...\n")
            sys.stderr.flush()
            # Stop first to release TUN device
            stop_cmd = (
                "systemctl stop nebula 2>/dev/null; "
                "sleep 1; systemctl start nebula && "
                "sleep 2 && systemctl status nebula --no-pager | head -5"
            )
            stop = subprocess.run(
                [
                    "ssh",
                    "-o",
                    "StrictHostKeyChecking=no",
                    "-o",
                    "UserKnownHostsFile=/tmp/nebula_known_hosts",
                    remote_host,
                    stop_cmd,
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if stop.returncode == 0:
                sys.stderr.write(f"Deploy: OK {node_name}\n")
                sys.stderr.flush()
                results["deployed"].append({"node": node_name, "output": stop.stdout[:500]})
            else:
                err = f"restart: {stop.stderr[:300]}"
                sys.stderr.write(f"Deploy: ERROR {node_name}: {err}\n")
                sys.stderr.flush()
                results["failed"].append({"node": node_name, "error": err})

        return results

    def remove_nebula(self, host: str, remote_base: str, node_name: str = "unknown") -> tuple[bool, str]:
        """Удаляет Nebula с удалённого сервера."""
        print(f"Remove: node={node_name} host={host} base={remote_base}", flush=True)
        steps = [
            ("systemctl stop nebula 2>/dev/null; systemctl disable nebula 2>/dev/null", "stop"),
            (f"rm -f {remote_base}/nebula {remote_base}/nebula-cert", "binaries"),
            (f"rm -f {remote_base}/config.yaml", "config"),
            (f"rm -f {remote_base}/*.crt", "certs"),
            (f"rm -f {remote_base}/*.key", "keys"),
            (f"rm -f {remote_base}/deploy.sh", "deploy_sh"),
            (f"rm -f {remote_base}/config.yaml.bak", "backup"),
            ("rm -f /etc/systemd/system/nebula.service", "service"),
            ("systemctl daemon-reload", "daemon-reload"),
        ]
        for cmd, label in steps:
            print(f"Remove: {node_name} -> {label}...", flush=True)
            proc = subprocess.run(
                [
                    "ssh",
                    "-o",
                    "StrictHostKeyChecking=no",
                    "-o",
                    "UserKnownHostsFile=/tmp/nebula_known_hosts",
                    host,
                    cmd,
                ],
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

    def deploy_single_node(self, host: str, remote_base: str, node_name: str) -> tuple[bool, str]:
        """Деплой Nebula на один узел. Возвращает (ok, message)."""
        node_dir = PROJECT_DIR / "output" / node_name
        if not node_dir.exists():
            return False, f"output dir not found: {node_dir}"

        all_files = [f for f in node_dir.iterdir() if f.is_file()]

        # 1. Binaries
        ok, msg = self.deploy_binaries(host, remote_base)
        if not ok:
            return False, f"binaries: {msg}"

        # 2. Service
        ok, msg = self.deploy_service(host, remote_base)
        if not ok:
            return False, f"service: {msg}"

        # 3. Backup config
        subprocess.run(
            [
                "ssh",
                "-o",
                "StrictHostKeyChecking=no",
                "-o",
                "UserKnownHostsFile=/tmp/nebula_known_hosts",
                host,
                f"cp -f {remote_base}/config.yaml {remote_base}/config.yaml.bak 2>/dev/null || true",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )

        # 4. SCP
        scp_args = (
            ["scp", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/tmp/nebula_known_hosts"]
            + [str(f) for f in all_files]
            + [f"{host}:{remote_base}/"]
        )
        scp_result = subprocess.run(scp_args, capture_output=True, text=True, timeout=120)
        if scp_result.returncode != 0:
            err = f"scp: {scp_result.stderr[:300]}"
            return False, err

        # 5. Test config
        test_args = [
            "ssh",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=/tmp/nebula_known_hosts",
            host,
            f"{remote_base}/nebula -test -config {remote_base}/config.yaml",
        ]
        test_result = subprocess.run(test_args, capture_output=True, text=True, timeout=30)
        if test_result.returncode != 0:
            # Rollback
            subprocess.run(
                [
                    "ssh",
                    "-o",
                    "StrictHostKeyChecking=no",
                    "-o",
                    "UserKnownHostsFile=/tmp/nebula_known_hosts",
                    host,
                    f"test -f {remote_base}/config.yaml.bak && "
                    f"cp -f {remote_base}/config.yaml.bak {remote_base}/config.yaml",
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            err_msg = f"config test failed (rc={test_result.returncode}): "
            stderr_out = test_result.stderr.strip()
            stdout_out = test_result.stdout.strip()
            if stderr_out:
                err_msg += stderr_out[:500]
            if stdout_out:
                err_msg += stdout_out[-500:]
            if not (stderr_out or stdout_out):
                err_msg += "(no output)"
            return False, err_msg

        # 6. Restart
        stop_cmd = (
            "systemctl stop nebula 2>/dev/null; "
            "sleep 1; systemctl start nebula && "
            "sleep 2 && systemctl status nebula --no-pager | head -5"
        )
        stop = subprocess.run(
            [
                "ssh",
                "-o",
                "StrictHostKeyChecking=no",
                "-o",
                "UserKnownHostsFile=/tmp/nebula_known_hosts",
                host,
                stop_cmd,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if stop.returncode == 0:
            msg = f"Deploy OK: {stop.stdout[:500]}"
            print(f"Deploy: OK {node_name}", flush=True)
            return True, msg
        err = f"restart failed: {stop.stderr[:300]}"
        print(f"Deploy: ERROR {node_name}: {err}", flush=True)
        return False, err
