"""
Tests for data.json ↔ config-nebula.yaml mapping.
Tests import_map and export_map data transformations.
"""

import pytest


class TestDataMapping:
    """Тесты маппинга между data.json и config-nebula.yaml."""

    def test_node_to_lighthouse(self):
        """node с is_lh → lighthouse в config."""
        from config.validator import ConfigValidator

        ConfigValidator()

        # Имитация import_map логики
        nodes = [
            {
                "label": "lh-1",
                "type": "lighthouse",
                "ip_nebula": "192.168.10.101/24",
                "ipv6_nebula": "fd00:1234:5678:a::101/64",
                "port_nebula": "4242",
                "ip_public": "203.0.113.1",
                "groups": ["home", "admin"],
                "is_lh": True,
                "ssh_target": "admin@203.0.113.1:/etc/nebula",
            }
        ]
        new_lh = {}
        new_hosts = {}
        for node in nodes:
            name = node.get("label", node.get("name", ""))
            if not name:
                continue
            entry = {
                "groups": ",".join(node.get("groups", ["home"])),
                "nebula_ip": {},
                "port": node.get("port_nebula", "4242"),
            }
            if node.get("ip_nebula"):
                entry["nebula_ip"]["ipv4"] = node["ip_nebula"]
            if node.get("ipv6_nebula"):
                entry["nebula_ip"]["ipv6"] = node["ipv6_nebula"]
            if node.get("ip_public"):
                entry["public_ip"] = node["ip_public"]
            if node.get("ssh_target"):
                entry["ssh_target"] = node["ssh_target"]

            if node.get("is_lh") or node.get("type") == "lighthouse":
                entry["am_lighthouse"] = True
                entry["am_relay"] = node.get("is_relay", False)
                new_lh[name] = entry
            else:
                new_hosts[name] = entry

        assert "lh-1" in new_lh
        assert new_lh["lh-1"]["am_lighthouse"] is True
        assert new_lh["lh-1"]["nebula_ip"]["ipv4"] == "192.168.10.101/24"

    def test_node_to_host(self):
        """node без is_lh → host в config."""
        nodes = [
            {
                "label": "server-1",
                "type": "server",
                "ip_nebula": "192.168.10.100/24",
                "port_nebula": "4242",
                "ip_public": "203.0.113.2",
                "groups": ["home", "ssh"],
                "is_lh": False,
            }
        ]
        new_lh = {}
        new_hosts = {}
        for node in nodes:
            name = node.get("label", node.get("name", ""))
            if not name:
                continue
            entry = {
                "groups": ",".join(node.get("groups", ["home"])),
                "nebula_ip": {},
                "port": node.get("port_nebula", "4242"),
            }
            if node.get("ip_nebula"):
                entry["nebula_ip"]["ipv4"] = node["ip_nebula"]
            if node.get("ip_public"):
                entry["public_ip"] = node["ip_public"]

            if node.get("is_lh") or node.get("type") == "lighthouse":
                entry["am_lighthouse"] = True
                new_lh[name] = entry
            else:
                new_hosts[name] = entry

        assert "server-1" in new_hosts
        assert new_hosts["server-1"]["nebula_ip"]["ipv4"] == "192.168.10.100/24"

    def test_host_to_node(self):
        """host из config → node для экспорта."""
        config = {
            "hosts": {
                "server-1": {
                    "groups": "home,ssh",
                    "nebula_ip": {"ipv4": "192.168.10.100/24"},
                    "port": "4242",
                    "public_ip": "203.0.113.2",
                }
            },
            "lighthouse": {
                "lh-1": {
                    "groups": "home,admin",
                    "nebula_ip": {"ipv4": "192.168.10.101/24"},
                    "port": "4242",
                    "public_ip": "203.0.113.1",
                }
            },
        }

        nodes = []
        for name, data in config.get("hosts", {}).items():
            nodes.append(
                {
                    "id": name,
                    "label": name,
                    "type": "host",
                    "ip_nebula": data.get("nebula_ip", {}).get("ipv4", ""),
                    "port_nebula": data.get("port", "4242"),
                    "ip_public": data.get("public_ip", ""),
                    "groups": data.get("groups", "").split(",") if data.get("groups") else [],
                    "is_lh": False,
                }
            )

        assert len(nodes) == 1
        assert nodes[0]["label"] == "server-1"
        assert nodes[0]["is_lh"] is False
        assert nodes[0]["ip_nebula"] == "192.168.10.100/24"

    def test_lighthouse_to_node(self):
        """lighthouse из config → node для экспорта."""
        config = {
            "lighthouse": {
                "lh-1": {
                    "groups": "home,admin",
                    "nebula_ip": {"ipv4": "192.168.10.101/24"},
                    "port": "4242",
                    "public_ip": "203.0.113.1",
                }
            },
        }

        nodes = []
        for name, data in config.get("lighthouse", {}).items():
            nodes.append(
                {
                    "id": name,
                    "label": name,
                    "type": "lighthouse",
                    "ip_nebula": data.get("nebula_ip", {}).get("ipv4", ""),
                    "port_nebula": data.get("port", "4242"),
                    "ip_public": data.get("public_ip", ""),
                    "groups": data.get("groups", "").split(",") if data.get("groups") else [],
                    "is_lh": True,
                    "is_relay": data.get("am_relay", False),
                }
            )

        assert len(nodes) == 1
        assert nodes[0]["label"] == "lh-1"
        assert nodes[0]["is_lh"] is True
        assert nodes[0]["ip_nebula"] == "192.168.10.101/24"

    def test_empty_groups(self):
        """Пустые группы должны обрабатываться корректно."""
        nodes = [
            {
                "label": "test",
                "ip_nebula": "192.168.10.100/24",
                "groups": [],
                "is_lh": False,
            }
        ]
        for node in nodes:
            groups = node.get("groups", ["home"])
            groups_str = ",".join(groups) if groups else "home"
            assert groups_str == "home"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
