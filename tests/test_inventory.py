"""
Tests for Ansible inventory.
"""

import pytest

from config.inventory import InventoryManager


class TestInventoryManager:
    """Тесты Ansible inventory."""

    @pytest.fixture
    def manager(self):
        return InventoryManager()

    @pytest.fixture
    def config(self):
        return {
            "net-name": "test-network",
            "lighthouse": {
                "lh-1": {
                    "groups": "home,admin",
                    "nebula_ip": {"ipv4": "192.168.10.101/24", "ipv6": "fd00:1234:5678:a::101/64"},
                    "ip_suffix": 101,
                    "port": "4242",
                    "public_ip": "203.0.113.1",
                }
            },
            "hosts": {
                "server-1": {
                    "groups": "home,ssh",
                    "nebula_ip": {"ipv4": "192.168.10.100/24"},
                    "ip_suffix": 100,
                    "port": "4242",
                    "public_ip": "203.0.113.2",
                },
                "nat-client": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.102/24"},
                    "ip_suffix": 102,
                    "port": "0",
                },
            },
        }

    def test_build_inventory_has_nebula_group(self, manager, config):
        inventory = manager.build_inventory(config)
        assert "Nebula" in inventory
        assert "server-1" in inventory["Nebula"]["hosts"]
        assert "nat-client" in inventory["Nebula"]["hosts"]
        assert "lh-1" in inventory["Nebula"]["hosts"]

    def test_build_inventory_has_all_group(self, manager, config):
        inventory = manager.build_inventory(config)
        assert "all" in inventory
        assert "Nebula" in inventory["all"]["children"]

    def test_build_inventory_hostvars(self, manager, config):
        inventory = manager.build_inventory(config)
        hostvars = inventory["_meta"]["hostvars"]
        assert "server-1" in hostvars
        assert hostvars["server-1"]["nebula_type"] == "host"
        assert hostvars["server-1"]["nebula_group"] == "home,ssh"
        assert hostvars["server-1"]["nebula_ipv4"] == "192.168.10.100/24"
        assert hostvars["server-1"]["ansible_host"] == "203.0.113.2"

    def test_build_inventory_nat_client(self, manager, config):
        inventory = manager.build_inventory(config)
        hostvars = inventory["_meta"]["hostvars"]
        assert hostvars["nat-client"]["ansible_host"] == "192.168.10.102"

    def test_build_inventory_groups(self, manager, config):
        inventory = manager.build_inventory(config)
        assert "home" in inventory
        assert "admin" in inventory
        assert "ssh" in inventory
        assert "server-1" in inventory["home"]["hosts"]
        assert "server-1" in inventory["ssh"]["hosts"]

    def test_build_inventory_groups_list_form(self, manager):
        """B1: UI сохраняет groups как массив — str(list) давал мусорные имена групп."""
        config = {
            "net-name": "test-network",
            "lighthouse": {},
            "hosts": {
                "h-1": {"groups": ["home", "web"], "nebula_ip": {"ipv4": "192.168.10.5/24"}},
            },
        }
        inventory = manager.build_inventory(config)
        assert "home" in inventory
        assert "web" in inventory
        assert "h-1" in inventory["home"]["hosts"]
        assert "h-1" in inventory["web"]["hosts"]
        # мусорные имена вида "['home'" отсутствуют
        assert not any("[" in g for g in inventory if g not in ("all", "Nebula"))

    def test_lighthouse_type(self, manager, config):
        inventory = manager.build_inventory(config)
        hostvars = inventory["_meta"]["hostvars"]
        assert hostvars["lh-1"]["nebula_type"] == "lighthouse"


class TestLoadConfig:
    """Тесты загрузки config."""

    def test_minimal_config_validates(self):
        """Минимальная конфигурация должна проходить валидацию."""
        from config.validator import ConfigValidator

        val = ConfigValidator()
        config = {
            "net-name": "test-network",
            "lighthouse": {
                "lh-1": {
                    "groups": "home,admin",
                    "nebula_ip": {"ipv4": "192.168.10.101/24"},
                    "ip_suffix": 101,
                    "port": "4242",
                    "public_ip": "203.0.113.1",
                    "am_lighthouse": True,
                }
            },
            "hosts": {},
        }
        valid, error = val.validate(config)
        assert valid is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
