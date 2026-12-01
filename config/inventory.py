"""
Ansible dynamic inventory for nebula-manager.
Based on nebula_inventory.py from nebula-config.
"""

import json
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config-nebula.yaml"


def load_config() -> dict | None:
    if not CONFIG_PATH.exists():
        return None
    import yaml

    with open(CONFIG_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


class InventoryManager:
    """Генератор Ansible dynamic inventory."""

    def build_inventory(self, config: dict) -> dict[str, Any]:
        """Построить inventory из config-nebula.yaml."""
        lighthouses = config.get("lighthouse", {})
        hosts = config.get("hosts", {})

        all_nodes = {}
        for name, data in lighthouses.items():
            all_nodes[name] = {**data, "_type": "lighthouse"}
        for name, data in hosts.items():
            all_nodes[name] = {**data, "_type": "host"}

        inventory = {
            "_meta": {"hostvars": {}},
            "Nebula": {
                "hosts": list(all_nodes.keys()),
                "vars": {"nebula_network": config.get("net-name", "nebula-net")},
            },
            "all": {"children": ["Nebula"]},
        }

        for name, data in all_nodes.items():
            nebula_ip = data.get("nebula_ip", {})
            has_nebula = bool(nebula_ip.get("ipv4") or nebula_ip.get("ipv6"))
            public_ip = data.get("public_ip")
            port = data.get("port", "4242")

            hostvars = {
                "nebula_type": data.get("_type"),
                "nebula_group": data.get("groups", "home"),
                "nebula_port": port,
                "nebula_ipv4": nebula_ip.get("ipv4", ""),
                "nebula_ipv6": nebula_ip.get("ipv6", ""),
                "nebula_enabled": has_nebula,
            }

            # ansible_host: ip_public → ip_local → nebula_ip (для узлов с/без Nebula)
            if public_ip:
                hostvars["ansible_host"] = public_ip
            elif data.get("ip_local"):
                hostvars["ansible_host"] = data["ip_local"]
            elif nebula_ip.get("ipv4"):
                hostvars["ansible_host"] = nebula_ip["ipv4"].split("/")[0]

            # Группы из конфига -> группы Ansible
            for g in str(data.get("groups", "home")).split(","):
                g = g.strip()
                if g and g not in inventory:
                    inventory[g] = {"hosts": [], "vars": {}}
                if name not in inventory[g]["hosts"]:
                    inventory[g]["hosts"].append(name)

            inventory["_meta"]["hostvars"][name] = hostvars

        return inventory

    def to_json(self, config: dict) -> str:
        """Конвертировать в JSON строку."""
        inventory = self.build_inventory(config)
        return json.dumps(inventory, indent=2, ensure_ascii=False)
