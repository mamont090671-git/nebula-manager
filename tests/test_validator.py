"""
Tests for config validator.
Based on tests/test_config.py from nebula-config.
"""

import pytest

from config.validator import ConfigValidator, HostConfig, LighthouseConfig, NebulaConfig, NebulaIP


class TestNebulaIPValidation:
    """Тесты валидации NebulaIP (IPv4/IPv6 CIDR)."""

    def test_valid_ipv4(self):
        ip = NebulaIP(ipv4="192.168.10.101/24")
        assert ip.ipv4 == "192.168.10.101/24"

    def test_valid_ipv6(self):
        ip = NebulaIP(ipv6="fd00:1234:5678:a::101/64")
        assert ip.ipv6 == "fd00:1234:5678:a::101/64"

    def test_valid_both(self):
        ip = NebulaIP(ipv4="192.168.10.101/24", ipv6="fd00:1234:5678:a::101/64")
        assert ip.ipv4 and ip.ipv6

    def test_invalid_ipv4(self):
        with pytest.raises(ValueError, match="Невалидный IPv4"):
            NebulaIP(ipv4="invalid-ip")

    def test_invalid_ipv6(self):
        with pytest.raises(ValueError, match="Невалидный IPv6"):
            NebulaIP(ipv6="not-an-ipv6")


class TestHostConfigValidation:
    """Тесты валидации HostConfig (порт, public_ip, nebula_ip)."""

    def test_valid_host(self):
        host = HostConfig(
            groups="home,ssh",
            nebula_ip=NebulaIP(ipv4="192.168.10.100/24"),
            ip_suffix=100,
            port="4242",
            public_ip="203.0.113.2",
        )
        assert host.port == "4242"

    def test_valid_nat_host(self):
        host = HostConfig(
            groups="home",
            nebula_ip=NebulaIP(ipv4="192.168.10.102/24"),
            ip_suffix=102,
            port="0",
        )
        assert host.port == "0"

    def test_port_zero(self):
        host = HostConfig(
            groups="home",
            nebula_ip=NebulaIP(ipv4="192.168.10.100/24"),
            ip_suffix=100,
            port="0",
        )
        assert int(host.port) == 0

    def test_port_too_high(self):
        with pytest.raises(ValueError, match="0-65535"):
            HostConfig(
                groups="home",
                nebula_ip=NebulaIP(ipv4="192.168.10.100/24"),
                ip_suffix=100,
                port="70000",
            )

    def test_invalid_public_ip(self):
        with pytest.raises(ValueError, match="Невалидный публичный IP"):
            HostConfig(
                groups="home",
                nebula_ip=NebulaIP(ipv4="192.168.10.100/24"),
                ip_suffix=100,
                public_ip="not-an-ip",
            )

    def test_ipv6_host(self):
        host = HostConfig(
            groups="home",
            nebula_ip=NebulaIP(ipv4="192.168.10.103/24", ipv6="fd00:1234:5678:a::103/64"),
            ip_suffix=103,
            port="4242",
        )
        assert host.nebula_ip.ipv6

    def test_name_optional(self):
        host = HostConfig(
            groups="home",
            nebula_ip=NebulaIP(ipv4="192.168.10.100/24"),
            ip_suffix=100,
        )
        assert host.name is None


class TestLighthouseConfigValidation:
    """Тесты валидации LighthouseConfig."""

    def test_valid_lighthouse(self):
        lh = LighthouseConfig(
            groups="home,admin",
            nebula_ip=NebulaIP(ipv4="192.168.10.101/24"),
            ip_suffix=101,
            port="4242",
            public_ip="203.0.113.1",
            am_relay=True,
        )
        assert lh.am_relay is True

    def test_am_relay_requires_public_ip(self):
        with pytest.raises(ValueError, match="am_relay: true требует public_ip"):
            LighthouseConfig(
                groups="home",
                nebula_ip=NebulaIP(ipv4="192.168.10.101/24"),
                ip_suffix=101,
                port="4242",
                am_relay=True,
            )


class TestNebulaConfigValidation:
    """Тесты валидации NebulaConfig (мастер-конфиг)."""

    def test_valid_config(self):
        config = NebulaConfig(
            net_name="test-network",
            relay_servers=["192.168.10.101"],
            lighthouse={
                "lh-1": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.101/24"},
                    "ip_suffix": 101,
                    "port": "4242",
                    "public_ip": "203.0.113.1",
                    "am_relay": True,
                }
            },
            hosts={
                "server-1": {
                    "groups": "home,ssh",
                    "nebula_ip": {"ipv4": "192.168.10.100/24"},
                    "ip_suffix": 100,
                    "port": "4242",
                    "public_ip": "203.0.113.2",
                }
            },
        )
        assert config.net_name == "test-network"

    def test_empty_net_name(self):
        with pytest.raises(ValueError, match="net-name не может быть пустым"):
            NebulaConfig(net_name="")

    def test_duplicate_relay(self):
        with pytest.raises(ValueError, match="Дублирующийся relay_server"):
            NebulaConfig(
                net_name="test",
                relay_servers=["192.168.10.101", "192.168.10.101"],
            )

    def test_invalid_relay_ip(self):
        with pytest.raises(ValueError, match="Невалидный relay_server"):
            NebulaConfig(
                net_name="test",
                relay_servers=["not-an-ip"],
            )

    def test_missing_nebula_ip(self):
        """Placeholder-узлы без nebula_ip допустимы (map editor)."""
        config = NebulaConfig(
            net_name="test",
            hosts={"host-1": {"groups": "home", "nebula_ip": {}}},
        )
        assert config.net_name == "test"

    def test_invalid_ssh_target(self):
        with pytest.raises(ValueError, match="ssh_target"):
            NebulaConfig(
                net_name="test",
                hosts={
                    "host-1": {
                        "groups": "home",
                        "nebula_ip": {"ipv4": "192.168.10.100/24"},
                        "ip_suffix": 100,
                        "ssh_target": "invalid-format",
                    }
                },
            )

    def test_invalid_blocklist(self):
        with pytest.raises(ValueError, match="blocklist"):
            NebulaConfig(
                net_name="test",
                blocklist=["not-a-fingerprint"],
            )

    def test_valid_blocklist(self):
        config = NebulaConfig(
            net_name="test",
            blocklist=["sha256:abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890"],
        )
        assert len(config.blocklist) == 1


class TestValidateConfigSafe:
    """Тесты безопасной валидации (не бросает исключение)."""

    def test_valid_config_returns_true(self):
        config = ConfigValidator.validate(
            {
                "net-name": "test",
                "lighthouse": {
                    "lh-1": {
                        "groups": "home",
                        "nebula_ip": {"ipv4": "192.168.10.101/24"},
                        "ip_suffix": 101,
                        "port": "4242",
                        "public_ip": "203.0.113.1",
                        "am_relay": True,
                    }
                },
                "hosts": {
                    "server-1": {
                        "groups": "home,ssh",
                        "nebula_ip": {"ipv4": "192.168.10.100/24"},
                        "ip_suffix": 100,
                        "port": "4242",
                        "public_ip": "203.0.113.2",
                    }
                },
            }
        )
        assert config == (True, "")

    def test_invalid_config_returns_false(self):
        is_valid, error = ConfigValidator.validate(
            {
                "net-name": "",
                "hosts": {},
            }
        )
        assert is_valid is False
        assert "net-name" in error

    def test_missing_net_name(self):
        config = ConfigValidator.validate(
            {
                "hosts": {},
            }
        )
        assert config[0] is False
        assert "net-name" in config[1]


class TestRealConfigValidation:
    """Тесты на реальном config-nebula.yaml."""

    def test_example_config_is_valid(self):
        """Валидировать минимальный валидный конфиг (пример удалён)."""
        config = {
            "net-name": "test-network",
            "lighthouse": {
                "lh-1": {
                    "groups": "home,admin,ssh",
                    "nebula_ip": {"ipv4": "192.168.10.101/24", "ipv6": "fd00::1/64"},
                    "ip_suffix": 101,
                    "port": "4242",
                    "public_ip": "203.0.113.1",
                    "am_lighthouse": True,
                    "am_relay": True,
                }
            },
            "hosts": {
                "server-1": {
                    "groups": "home,ssh",
                    "nebula_ip": {"ipv4": "192.168.10.100/24"},
                    "ip_suffix": 100,
                    "port": "4242",
                    "public_ip": "203.0.113.2",
                    "ssh_target": "root@203.0.113.2:/etc/nebula",
                }
            },
            "relay_servers": ["192.168.10.101"],
            "blocklist": [],
        }
        is_valid, error = ConfigValidator.validate(config)
        assert is_valid is True, f"Config should be valid: {error}"

    def test_nat_hosts_need_relay(self):
        """NAT-хосты (port 0) должны иметь relay_servers."""
        is_valid, _ = ConfigValidator.validate(
            {
                "net-name": "test",
                "relay_servers": ["192.168.10.101"],
                "hosts": {
                    "nat-client": {
                        "groups": "home",
                        "nebula_ip": {"ipv4": "192.168.10.102/24"},
                        "ip_suffix": 102,
                        "port": "0",
                    }
                },
            }
        )
        assert is_valid is True  # relay_servers указан, всё ОК


class TestCheckCertsParsing:
    """Тесты парсинга nebula-cert print вывод."""

    def test_fingerprint_format(self):
        """Проверить формат SHA-256 отпечатка."""
        valid_fp = "sha256:abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890"
        assert ConfigValidator.validate({"net-name": "test", "blocklist": [valid_fp]}) == (True, "")

    def test_invalid_fingerprint_format(self):
        """Проверить что невалидный формат отпечатка отклоняется."""
        invalid_fps = [
            "sha256:short",
            "md5:abcdef",
            "abcdef1234567890",
            "sha256:GGGG1234567890abcdef1234567890abcdef1234567890abcdef1234567890",
        ]
        for fp in invalid_fps:
            is_valid, _ = ConfigValidator.validate(
                {
                    "net-name": "test",
                    "blocklist": [fp],
                }
            )
            assert is_valid is False, f"Should reject: {fp}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
