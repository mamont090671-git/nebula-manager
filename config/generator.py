"""
Config generator for nebula-manager.
Wraps generate_configs.py logic from nebula-config.
"""

import json
import subprocess
from pathlib import Path

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
TEMPLATE_PATH = TEMPLATE_DIR / "config.yaml"


def check_ca_version(ca_path: str | Path) -> tuple[bool, int | None, str]:
    """Проверить версию CA-сертификата.

    Returns:
        (ok, version, error_msg) — ok=False если ошибка чтения или версия != 2
    """
    # Find nebula-cert
    ca_path = Path(ca_path)
    candidates = [
        ca_path.parent.parent / "for-all" / "nebula-cert",
        Path("/usr/local/bin/nebula-cert"),
        Path("/usr/bin/nebula-cert"),
    ]
    nebula_cert = None
    for c in candidates:
        if c.exists():
            nebula_cert = str(c)
            break
    if not nebula_cert:
        r = subprocess.run(["which", "nebula-cert"], capture_output=True, text=True)
        if r.returncode == 0:
            nebula_cert = r.stdout.strip()

    if not nebula_cert:
        return (False, None, "nebula-cert not found")

    try:
        result = subprocess.run(
            [nebula_cert, "print", "-path", str(ca_path)], capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0:
            return (False, None, f"nebula-cert print failed: {result.stderr[:200]}")

        data = json.loads(result.stdout)
        version = data.get("version")
        if version is None:
            return (False, None, "certificate version field missing")
        if version != 2:
            return (False, version, f"CA cert is version {version}, expected 2 — regenerate with -version 2")
        return (True, version, "")
    except subprocess.TimeoutExpired:
        return (False, None, "nebula-cert print timed out")
    except json.JSONDecodeError as e:
        return (False, None, f"invalid JSON from nebula-cert print: {e}")
    except Exception as e:
        return (False, None, f"error reading cert: {e}")


class ConfigGenerator:
    """Генератор конфигов Nebula из templates/config.yaml."""

    def load_template(self) -> str:
        """Загрузить шаблон конфига."""
        if not TEMPLATE_PATH.exists():
            raise FileNotFoundError(f"Template not found: {TEMPLATE_PATH}")
        with open(TEMPLATE_PATH, encoding="utf-8") as f:
            return f.read()

    def build_static_host_map_for_client(self, lighthouses: dict) -> str:
        """Строит static_host_map для клиента."""
        lines = ["static_host_map:"]
        lines.append("  # Внутренний IPv4 маяка: [Публичный_IP:Порт]")
        lines.append("  # Внутренний IPv6 маяка: [Публичный_IP:Порт]")

        for lh_data in lighthouses.values():
            ipv4_raw = lh_data.get("nebula_ip", {}).get("ipv4", "")
            ipv6_raw = lh_data.get("nebula_ip", {}).get("ipv6", "")
            # Сохраняем CIDR-префикс (ip_interface strip-ит его!)
            ipv4 = ipv4_raw.split("/")[0] if ipv4_raw else ""
            ipv6 = ipv6_raw.split("/")[0] if ipv6_raw else ""
            public_ip = lh_data.get("public_ip", "")
            port = lh_data.get("port", "")

            if ipv4 and public_ip and port:
                lines.append(f'  "{ipv4}": ["{public_ip}:{port}"]')
            if ipv6 and public_ip and port:
                lines.append(f'  "{ipv6}": ["{public_ip}:{port}"]')

        return "\n".join(lines)

    def build_static_host_map_for_lighthouse(self, lighthouses: dict, current_name: str) -> str:
        """Строит static_host_map для маяка."""
        lines = ["static_host_map:"]

        # Добавляем самого себя
        current = lighthouses[current_name]
        ipv4_raw = current.get("nebula_ip", {}).get("ipv4", "")
        ipv6_raw = current.get("nebula_ip", {}).get("ipv6", "")
        public_ip = current.get("public_ip", "")
        port = current.get("port", "")

        if ipv4_raw and public_ip and port:
            ipv4 = ipv4_raw.split("/")[0]
            lines.append(f'  "{ipv4}": ["{public_ip}:{port}"]')
        if ipv6_raw and public_ip and port:
            ipv6 = ipv6_raw.split("/")[0]
            lines.append(f'  "{ipv6}": ["{public_ip}:{port}"]')

        # Добавляем другие маяки
        for lh_name, lh_data in lighthouses.items():
            if lh_name != current_name:
                ipv4_raw = lh_data.get("nebula_ip", {}).get("ipv4", "")
                ipv6_raw = lh_data.get("nebula_ip", {}).get("ipv6", "")
                public_ip = lh_data.get("public_ip", "")
                port = lh_data.get("port", "")

                if ipv4_raw and public_ip and port:
                    ipv4 = ipv4_raw.split("/")[0]
                    lines.append(f'  "{ipv4}": ["{public_ip}:{port}"]')
                if ipv6_raw and public_ip and port:
                    ipv6 = ipv6_raw.split("/")[0]
                    lines.append(f'  "{ipv6}": ["{public_ip}:{port}"]')

        return "\n".join(lines)

    def build_lighthouse_hosts_for_client(self, lighthouses: dict) -> str:
        """Строит hosts для клиента (список всех маяков)."""
        lines = []
        for lh_data in lighthouses.values():
            ipv6 = lh_data.get("nebula_ip", {}).get("ipv6", "").split("/")[0]
            ipv4 = lh_data.get("nebula_ip", {}).get("ipv4", "").split("/")[0]
            if ipv6:
                lines.append(f'    - "{ipv6}"')
            if ipv4:
                lines.append(f'    - "{ipv4}"')
        return "\n".join(lines)

    def build_lighthouse_hosts_for_lighthouse(self, lighthouses: dict, current_name: str) -> str | None:
        """Строит hosts для маяка (только другие маяки)."""
        lines = []
        for lh_name, lh_data in lighthouses.items():
            if lh_name != current_name:
                ipv6 = lh_data.get("nebula_ip", {}).get("ipv6", "").split("/")[0]
                ipv4 = lh_data.get("nebula_ip", {}).get("ipv4", "").split("/")[0]
                if ipv6:
                    lines.append(f'    - "{ipv6}"')
                if ipv4:
                    lines.append(f'    - "{ipv4}"')
        return "\n".join(lines) if lines else None

    def build_relays_servers(self, relay_servers_list: list) -> str:
        """Строит relay.relays: секцию из списка relay-серверов."""
        if not relay_servers_list:
            return "    # Нет relay-серверов"
        lines = []
        for ip in relay_servers_list:
            lines.append(f'    - "{ip}"')
        return "\n".join(lines)

    def build_inline_ca_block(self, ca_pem: str) -> str | None:
        """Строит pki.ca секцию с inline PEM."""
        if not ca_pem:
            return None
        lines = ["ca: |"]
        for line in ca_pem.split("\n"):
            lines.append(f"  {line}")
        return "\n".join(lines)

    def build_firewall_rules(self, firewall_inbound: list) -> str:
        """Строит firewall inbound rules из конфига."""
        if not firewall_inbound:
            return ""
        lines = []
        for rule in firewall_inbound:
            port = rule.get("port", "any")
            proto = rule.get("proto", "any")
            host = rule.get("host", "any")
            action = rule.get("action", "accept")
            lines.append(f"    - port: {port}")
            lines.append(f"      proto: {proto}")
            lines.append(f"      host: {host}")
            lines.append(f"      action: {action}")
        return "\n".join(lines)

    def build_blocklist(self, blocklist: list) -> str:
        """Строит blocklist из конфига (внутри pki:)."""
        if not blocklist:
            return "    # Нет отозванных сертификатов\n"
        lines = ["    blocklist:"]
        for fp in blocklist:
            lines.append(f'      - "{fp}"')
        return "\n".join(lines) + "\n"

    def render_config(
        self,
        template: str,
        node_name: str,
        node_data: dict,
        node_type: str,
        lighthouses: dict,
        relay_servers: list,
        blocklist: list,
        network_dev: str = "nebula1",
        network_subnet: str = "192.168.10.0/24",
    ) -> str:
        """Единственная функция рендеринга для любого типа узла."""
        is_lighthouse = node_type == "lighthouse"
        is_relay = is_lighthouse and node_data.get("am_relay", False)

        # Строим секции
        if is_lighthouse:
            static_map = self.build_static_host_map_for_lighthouse(lighthouses, node_name)
            lh_hosts = self.build_lighthouse_hosts_for_lighthouse(lighthouses, node_name)
            am_relay_val = str(node_data.get("am_relay", False)).lower()
            am_aware_val = "true"
            use_relays_val = "false" if is_relay else "true"
        else:
            static_map = self.build_static_host_map_for_client(lighthouses)
            lh_hosts = self.build_lighthouse_hosts_for_client(lighthouses)
            am_relay_val = "false"
            am_aware_val = "false"
            port_val = str(node_data.get("port", "4242"))
            # use_relays из данных узла, fallback на port==0
            if "use_relays" in node_data:
                use_relays_val = str(node_data["use_relays"]).lower()
            else:
                use_relays_val = "true" if port_val == "0" else "false"

        relays_val = self.build_relays_servers(relay_servers) if not is_relay else "    # Нет relay-серверов"
        listen_host = "::"
        listen_port = str(node_data.get("port", "4242"))

        # Inline CA
        if isinstance(node_data, dict):
            # Look for ca_pem in root config (not node_data)
            pass

        # Заменяем плейсхолдеры
        result = template
        result = result.replace("{{HOST_NAME}}", node_name)
        result = result.replace("# STATIC_HOST_MAP", static_map or "# Нет static_host_map")
        result = result.replace("      # LHM", lh_hosts or "      # Нет других маяков")
        result = result.replace("{{AM_RELAY}}", am_relay_val)
        result = result.replace("{{AM_AWARE}}", am_aware_val)
        result = result.replace("{{USE_RELAYS}}", use_relays_val)
        result = result.replace("    # RELAYS", relays_val)
        result = result.replace("{{LISTEN_HOST}}", listen_host)
        result = result.replace("{{LISTEN_PORT}}", listen_port)
        result = result.replace("  # FIREWALL", self.build_firewall_rules([]))
        result = result.replace("{{NETWORK_DEV}}", network_dev)
        result = result.replace("{{NETWORK_SUBNET}}", network_subnet)
        result = result.replace("# {{INITIATING_VERSION}}", "initiating_version: 2")

        # Blocklist
        blocklist_text = self.build_blocklist(blocklist)
        result = result.replace("  # blocklist-placeholder:\n", blocklist_text)

        return result
