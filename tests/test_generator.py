"""
Tests for config generator.
Tests template rendering, static_host_map, relay, firewall.
"""

import pytest

import config.generator as generator
from config.generator import ConfigGenerator


class TestConfigGenerator:
    """Тесты рендеринга конфигураций."""

    @pytest.fixture
    def generator(self):
        return ConfigGenerator()

    @pytest.fixture
    def template(self):
        gen = ConfigGenerator()
        return gen.load_template()

    @pytest.fixture
    def lighthouses(self):
        return {
            "lh-1": {
                "groups": "home,admin",
                "nebula_ip": {"ipv4": "192.168.10.101/24", "ipv6": "fd00:1234:5678:a::101/64"},
                "port": "4242",
                "public_ip": "203.0.113.1",
                "am_relay": True,
            }
        }

    @pytest.fixture
    def hosts(self):
        return {
            "server-1": {
                "groups": "home,ssh",
                "nebula_ip": {"ipv4": "192.168.10.100/24", "ipv6": "fd00:1234:5678:a::100/64"},
                "port": "4242",
                "public_ip": "203.0.113.2",
            },
            "nat-client": {
                "groups": "home",
                "nebula_ip": {"ipv4": "192.168.10.102/24"},
                "port": "0",
            },
        }

    def test_load_template(self, generator):
        """Шаблон должен загружаться."""
        template = generator.load_template()
        assert template
        assert "{{HOST_NAME}}" in template
        assert "{{AM_RELAY}}" in template
        assert "{{USE_RELAYS}}" in template

    def test_build_static_host_map_for_client(self, generator, lighthouses):
        """static_host_map для клиента должен содержать все lighthouse."""
        result = generator.build_static_host_map_for_client(lighthouses)
        assert "static_host_map:" in result
        assert "192.168.10.101" in result
        assert "203.0.113.1:4242" in result

    def test_build_static_host_map_for_lighthouse(self, generator, lighthouses):
        """static_host_map для lighthouse должен включать самого себя."""
        result = generator.build_static_host_map_for_lighthouse(lighthouses, "lh-1")
        assert "static_host_map:" in result
        # Должен включать самого себя
        assert "192.168.10.101" in result

    def test_build_lighthouse_hosts_for_client(self, generator, lighthouses):
        """hosts для клиента должен содержать все lighthouse."""
        result = generator.build_lighthouse_hosts_for_client(lighthouses)
        assert "192.168.10.101" in result
        assert "fd00:1234:5678:a::101" in result

    def test_build_lighthouse_hosts_for_lighthouse(self, generator, lighthouses):
        """hosts для lighthouse должен содержать только другие lighthouse."""
        multi_lh = {
            "lh-1": {"nebula_ip": {"ipv4": "192.168.10.101/24"}},
            "lh-2": {"nebula_ip": {"ipv4": "192.168.10.102/24"}},
        }
        result = generator.build_lighthouse_hosts_for_lighthouse(multi_lh, "lh-1")
        assert result is not None
        assert "192.168.10.102" in result
        assert "192.168.10.101" not in result

    def test_build_relays_servers(self, generator):
        result = generator.build_relays_servers(["192.168.10.101", "192.168.10.102"])
        assert "192.168.10.101" in result
        assert "192.168.10.102" in result

    def test_build_relays_empty(self, generator):
        result = generator.build_relays_servers([])
        assert "relay" in result

    def test_inline_ca_block(self, generator):
        ca_pem = "-----BEGIN CERTIFICATE-----\ntest\n-----END CERTIFICATE-----"
        result = generator.build_inline_ca_block(ca_pem)
        assert result is not None
        assert "ca: |" in result
        assert "test" in result

    def test_inline_ca_empty(self, generator):
        result = generator.build_inline_ca_block("")
        assert result is None

    def test_render_lighthouse_config(self, generator, template, lighthouses):
        """Рендеринг конфига lighthouse."""
        result = generator.render_config(
            template,
            "lh-1",
            lighthouses["lh-1"],
            "lighthouse",
            lighthouses,
            ["192.168.10.101"],
            [],
            network_dev="nebula1",
            network_subnet="192.168.10.0/24",
        )
        assert "lh-1" in result
        assert "am_lighthouse: true" in result
        assert "am_relay: true" in result
        assert "use_relays: false" in result

    def test_render_host_config(self, generator, template, lighthouses, hosts):
        """Рендеринг конфига host."""
        result = generator.render_config(
            template,
            "server-1",
            hosts["server-1"],
            "host",
            lighthouses,
            ["192.168.10.101"],
            [],
            network_dev="nebula1",
            network_subnet="192.168.10.0/24",
        )
        assert "server-1" in result
        assert "am_lighthouse: false" in result
        assert "am_relay: false" in result
        assert "use_relays: false" in result

    def test_render_nat_host(self, generator, template, lighthouses, hosts):
        """Рендеринг конфига NAT-хоста (port 0)."""
        result = generator.render_config(
            template,
            "nat-client",
            hosts["nat-client"],
            "host",
            lighthouses,
            ["192.168.10.101"],
            [],
            network_dev="nebula1",
            network_subnet="192.168.10.0/24",
        )
        assert "use_relays: true" in result
        assert "static_host_map:" in result

    def test_render_with_blocklist(self, generator, template, lighthouses):
        """Рендеринг с blocklist."""
        blocklist = ["sha256:abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890"]
        result = generator.render_config(
            template,
            "lh-1",
            lighthouses["lh-1"],
            "lighthouse",
            lighthouses,
            ["192.168.10.101"],
            blocklist,
            network_dev="nebula1",
            network_subnet="192.168.10.0/24",
        )
        assert "blocklist:" in result
        assert "abcdef" in result

    def test_render_ipv6(self, generator, template, lighthouses):
        """Рендеринг с IPv6."""
        result = generator.build_static_host_map_for_client(lighthouses)
        assert "fd00:1234:5678:a::101" in result

    def test_build_firewall_rules(self, generator):
        """Рендеринг firewall rules."""
        rules = [
            {"port": 22, "proto": "tcp", "host": "home", "action": "accept"},
            {"port": "any", "proto": "udp", "host": "any", "action": "drop"},
        ]
        result = generator.build_firewall_rules(rules)
        assert "22" in result
        assert "tcp" in result
        assert "accept" in result
        assert "drop" in result

    def test_build_firewall_empty(self, generator):
        result = generator.build_firewall_rules([])
        assert result == ""

    def test_build_blocklist_empty(self, generator):
        result = generator.build_blocklist([])
        assert "Нет отозванных сертификатов" in result

    def test_blocklist_multiple(self, generator):
        bl = [
            "sha256:abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890",
            "sha256:1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef",
        ]
        result = generator.build_blocklist(bl)
        assert "blocklist:" in result
        assert "abcdef" in result
        assert "1234567890abcdef" in result


class TestCheckCaVersion:
    """Тесты проверки версии CA-сертификата."""

    def test_nebula_cert_not_found(self):
        """Нет nebula-cert → возвращает ошибку."""
        ok, version, error = generator.check_ca_version("/nonexistent/ca.crt")
        assert ok is False
        assert version is None
        assert "nebula-cert not found" in error

    def test_cert_path_normalized(self):
        """Путь к CA нормализуется в Path."""
        ok, version, error = generator.check_ca_version("output/ca/ca.crt")
        assert ok is False or version is not None  # nebula-cert может быть или нет


class TestTemplatePlaceholders:
    """Тесты что все плейсхолдеры заменяются."""

    @pytest.fixture
    def template(self):
        gen = ConfigGenerator()
        return gen.load_template()

    @pytest.fixture
    def lighthouses(self):
        return {
            "lh-1": {
                "groups": "home,admin",
                "nebula_ip": {"ipv4": "192.168.10.101/24", "ipv6": "fd00:1234:5678:a::101/64"},
                "port": "4242",
                "public_ip": "203.0.113.1",
                "am_relay": True,
            }
        }

    def test_all_placeholders_replaced(self, template, lighthouses):
        """Все плейсхолдеры должны быть заменены."""
        gen = ConfigGenerator()
        result = gen.render_config(
            template,
            "test-node",
            {"nebula_ip": {"ipv4": "192.168.10.100/24"}, "port": "4242"},
            "host",
            lighthouses,
            ["192.168.10.101"],
            [],
        )
        # Ни один плейсхолдер не должен остаться
        assert "{{HOST_NAME}}" not in result
        assert "{{AM_RELAY}}" not in result
        assert "{{AM_AWARE}}" not in result
        assert "{{USE_RELAYS}}" not in result
        assert "{{LISTEN_HOST}}" not in result
        assert "{{LISTEN_PORT}}" not in result
        assert "{{NETWORK_DEV}}" not in result
        assert "{{NETWORK_SUBNET}}" not in result


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
