"""
Tests for config generator.
Tests template rendering, static_host_map, relay, firewall.
"""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from config.generator import ConfigGenerator, run_ca_cmd


class TestRunCaCmd:
    """CA генерируется ТОЛЬКО -version 2, единственная точка."""

    def test_ca_cmd_always_version_2(self, tmp_path):
        with patch("config.generator.subprocess.run", return_value=MagicMock(returncode=0)) as mrun:
            run_ca_cmd("/bin/true", "net", tmp_path)
        cmd = mrun.call_args[0][0]
        assert cmd[cmd.index("-version") + 1] == "2"

    def test_ca_cmd_encrypt_with_passphrase(self, tmp_path):
        with patch("config.generator.subprocess.run", return_value=MagicMock(returncode=0)) as mrun:
            run_ca_cmd("/bin/true", "net", tmp_path, passphrase="secret")
        cmd = mrun.call_args[0][0]
        assert "-encrypt" in cmd
        assert mrun.call_args.kwargs["env"]["NEBULA_CA_PASSPHRASE"] == "secret"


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
                "am_lighthouse": True,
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
        result = generator.build_static_host_map_for_lighthouse(lighthouses)
        assert "static_host_map:" in result
        # Должен включать самого себя
        assert "192.168.10.101" in result

    def test_static_host_map_two_lighthouses_one_empty_port(self, generator):
        """Тест-якорь: два маяка, один с пустым port — ОБА в static_host_map.

        Requirement: nebula-host-discovery.md:52 «каждый узел должен иметь
        запись для КАЖДОГО lighthouse». Пустой port = дефолтный 4242
        (nebula-overlay-network.md:90,155), а не «пропустить маяк».
        Без fallback'а в generator.py этот тест FAIL (второй маяк выпадает).
        """
        lighthouses = {
            "lh-1": {
                "nebula_ip": {"ipv4": "192.168.10.101/24", "ipv6": "fd00:a::101/64"},
                "port": "4242",
                "public_ip": "203.0.113.1",
            },
            "lh-2": {
                "nebula_ip": {"ipv4": "192.168.10.107/24", "ipv6": "fd00:a::107/64"},
                "port": "",  # пустой порт — якорь дефекта
                "public_ip": "198.51.100.7",
            },
        }
        result = generator.build_static_host_map_for_client(lighthouses)
        # маяк с явным портом
        assert '"203.0.113.1:4242"' in result
        # маяк с ПУСТЫМ портом — fallback на 4242, запись обязательна
        assert '"198.51.100.7:4242"' in result
        assert "192.168.10.107" in result
        assert "fd00:a::107" in result

    def test_static_host_map_lighthouse_without_public_ip_skipped(self, generator):
        """Маяк без public_ip в static_host_map не попадает (до него не достучаться)."""
        lighthouses = {
            "lh-1": {
                "nebula_ip": {"ipv4": "192.168.10.101/24"},
                "port": "4242",
                "public_ip": "",  # нет публичного адреса
            },
        }
        result = generator.build_static_host_map_for_client(lighthouses)
        assert "192.168.10.101" not in result

    def test_render_config_static_host_map_two_lighthouses(self, generator, template):
        """Интеграция: render_config клиента содержит записи ОБЕИХ маяков."""
        import yaml

        lighthouses = {
            "lh-1": {
                "nebula_ip": {"ipv4": "192.168.10.101/24"},
                "port": "4242",
                "public_ip": "203.0.113.1",
            },
            "lh-2": {
                "nebula_ip": {"ipv4": "192.168.10.107/24"},
                "port": "",  # якорь дефекта: пустой порт
                "public_ip": "198.51.100.7",
            },
        }
        node = {"nebula_ip": {"ipv4": "192.168.10.100/24"}, "port": "0"}
        out = generator.render_config(template, "client-1", node, "host", lighthouses, [], [])
        parsed = yaml.safe_load(out)
        shm = parsed["static_host_map"]
        assert shm["192.168.10.101"] == ["203.0.113.1:4242"]
        assert shm["192.168.10.107"] == ["198.51.100.7:4242"]

    def test_build_lighthouse_hosts_for_client(self, generator, lighthouses):
        """hosts для клиента должен содержать все lighthouse."""
        result = generator.build_lighthouse_hosts_for_client(lighthouses)
        assert "192.168.10.101" in result
        assert "fd00:1234:5678:a::101" in result

    def test_build_relays_servers(self, generator):
        result = generator.build_relays_servers(["192.168.10.101", "192.168.10.102"])
        assert "192.168.10.101" in result
        assert "192.168.10.102" in result

    def test_build_relays_empty(self, generator):
        result = generator.build_relays_servers([])
        # Возвращает None когда нет relay-серверов
        assert result is None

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
        """Рендеринг firewall inbound rules (новый формат: port/proto/host/group)."""
        rules = [
            {"port": 22, "proto": "tcp", "host": "home"},
            {"port": "any", "proto": "udp", "group": "admin"},
        ]
        result = generator.build_firewall_rules(rules)
        assert "inbound:" in result
        assert "port: 22" in result
        assert "proto: tcp" in result
        assert "host: home" in result
        assert "group: admin" in result
        # поля action в Nebula нет — не должно эмититься
        assert "action" not in result

    def test_build_firewall_empty(self, generator):
        result = generator.build_firewall_rules([])
        assert result == "  inbound: []"

    def test_norm_groups(self):
        """Нормализация groups: строка, список, None."""
        from config.generator import _norm_groups

        assert _norm_groups("home,admin") == ["home", "admin"]
        assert _norm_groups(["home", " admin "]) == ["home", "admin"]
        assert _norm_groups(None) == []
        assert _norm_groups("") == []

    def test_inbound_rules_regular_node(self, generator):
        """Обычный узел: сервисные правила (group -> port) + универсальное admin."""
        rules = generator.build_inbound_rules_for_node(
            {"groups": "home,ssh", "services": [{"group": "llm", "ports": "11434", "proto": "tcp"}]},
            is_lighthouse=False,
        )
        assert {"port": "11434", "proto": "tcp", "group": "llm"} in rules
        assert {"port": "any", "proto": "any", "group": "admin"} in rules
        # общие группы больше не генерят широких правил group: g -> any
        assert not any(r.get("group") in ("home", "ssh") for r in rules)

    def test_inbound_rules_admin_node(self, generator):
        """Узел с группой admin: admin-правило одно (admin_access по умолчанию вкл),
        группа home широкого правила не даёт."""
        rules = generator.build_inbound_rules_for_node({"groups": ["admin", "home"]}, is_lighthouse=False)
        groups = [r["group"] for r in rules]
        assert groups == ["admin"]

    def test_inbound_rules_no_groups(self, generator):
        """Узел без групп: только универсальное admin."""
        rules = generator.build_inbound_rules_for_node({}, is_lighthouse=False)
        assert [r["group"] for r in rules] == ["admin"]

    def test_inbound_rules_lighthouse(self, generator):
        """Маяк: только admin -> any (80/443 — не протокол Nebula)."""
        rules = generator.build_inbound_rules_for_node({"groups": "home,admin"}, is_lighthouse=True)
        assert rules == [
            {"port": "any", "proto": "any", "group": "admin"},
        ]

    def test_render_config_inbound_acl(self, generator, template, lighthouses, hosts):
        """Интеграция: сгенерированный YAML парсится, firewall.inbound содержит ACL-правила."""
        import yaml

        # обычный узел (без сервисов): только admin-правило — группы больше не
        # дают широкого доступа group: g -> any (фикс «все ко всем»)
        out = generator.render_config(template, "server-1", hosts["server-1"], "host", lighthouses, [], [])
        parsed = yaml.safe_load(out)
        inbound = [{**r, "port": str(r["port"])} for r in parsed["firewall"]["inbound"]]
        assert {"port": "any", "proto": "any", "group": "admin"} in inbound
        assert not any(r.get("group") in ("home", "ssh") for r in inbound)
        # outbound не тронут (allow-any)
        assert parsed["firewall"]["outbound"] == [{"port": "any", "proto": "any", "host": "any"}]

        # маяк
        out = generator.render_config(template, "lh-1", lighthouses["lh-1"], "lighthouse", lighthouses, [], [])
        parsed = yaml.safe_load(out)
        inbound = [{**r, "port": str(r["port"])} for r in parsed["firewall"]["inbound"]]
        assert {"port": "any", "proto": "any", "group": "admin"} in inbound
        # 80/443 — не протокол Nebula: маяк не получает веб-портные правила
        assert not any(r.get("port") in ("80", "443") for r in inbound)
        # групп маяка в inbound нет (строгая портовая модель)
        assert not any("group" in r and r["group"] == "home" for r in inbound)

    def test_admin_network_lighthouse_no_admin_rule(self, generator, template, lighthouses, hosts):
        """Маяк СЕТИ АДМИНА (is_admin_network=True): в firewall нет админ-правила
        group: admin → any (маяк — машина супер-админа, доступ сети админа запрещён,
        только пинг). Сеть default (is_admin_network=False) и хосты НЕ затрагиваются."""
        import yaml

        def inbound_of(out):
            parsed = yaml.safe_load(out)
            return [{**r, "port": str(r["port"])} for r in parsed["firewall"]["inbound"]]

        # Маяк сети админа: админ-правила НЕТ (доступ к машине супер-админа запрещён),
        # но ICMP-правило ЕСТЬ — пинг разрешён (дока Nebula: минимум inbound-правил
        # для проверки связности — ICMP)
        out = generator.render_config(
            template, "lh-1", lighthouses["lh-1"], "lighthouse", lighthouses, [], [], is_admin_network=True
        )
        inbound = inbound_of(out)
        assert not any(r.get("group") == "admin" for r in inbound)
        assert {"port": "any", "proto": "icmp", "host": "any"} in inbound
        # правил полного доступа (proto: any) нет — только пинг, доступа к портам нет
        assert not any(r.get("proto") == "any" for r in inbound)

        # Тот же маяк в сети default (is_admin_network=False): админ-правило сохранено
        out = generator.render_config(
            template, "lh-1", lighthouses["lh-1"], "lighthouse", lighthouses, [], [], is_admin_network=False
        )
        assert {"port": "any", "proto": "any", "group": "admin"} in inbound_of(out)

        # Хост сети админа: админ-правило сохранено (хосты не затрагиваются)
        out = generator.render_config(
            template, "server-1", hosts["server-1"], "host", lighthouses, [], [], is_admin_network=True
        )
        assert {"port": "any", "proto": "any", "group": "admin"} in inbound_of(out)

    def test_admin_network_lighthouse_no_per_node_rules_from_user(self, generator):
        """Маяк СЕТИ АДМИНА (admin_net_lh=True) не материализует per-node allow-связи
        от user-узлов (без группы admin) — чёрный ящик: только ICMP-правило, никаких
        host-правил. Иначе связь стала бы host: <user>, port: any, proto: any на машине
        супер-админа. Сеть default (admin_net_lh=False) связку материализует как прежде —
        гейт стоит строго под admin_net_lh (легитимные связи не блокируются)."""
        all_nodes = {
            "lh-1": {"groups": "home", "am_lighthouse": True},
            "pc-user": {"groups": "user"},  # user-узел — без группы admin
        }
        access_links = [
            {"from": "pc-user", "to": "lh-1", "action": "allow", "ports": "any", "proto": "any"},
        ]
        node_data = {"groups": "home", "am_lighthouse": True}
        # Маяк сети админа: связь user-узла НЕ материализуется — только ICMP-правило
        rules = generator.build_inbound_rules_explicit(
            "lh-1", node_data, True, all_nodes, access_links, admin_net_lh=True
        )
        assert rules == [{"port": "any", "proto": "icmp", "host": "any"}]
        # Сеть default: та же связь материализуется per-node (регрессия — легитимный доступ)
        rules_def = generator.build_inbound_rules_explicit(
            "lh-1", node_data, True, all_nodes, access_links, admin_net_lh=False
        )
        assert {"port": "any", "proto": "any", "host": "pc-user"} in rules_def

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
                "am_lighthouse": True,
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
        assert "{{REMOTE_DIR}}" not in result
        assert "{{AM_RELAY}}" not in result
        assert "{{AM_AWARE}}" not in result
        assert "{{USE_RELAYS}}" not in result
        assert "{{LISTEN_HOST}}" not in result
        assert "{{LISTEN_PORT}}" not in result
        assert "{{NETWORK_DEV}}" not in result
        assert "{{NETWORK_SUBNET}}" not in result


class TestPkiRemoteDir:
    """пути pki в конфиге = деплой-каталог узла (путь из ssh_target)."""

    @pytest.fixture
    def generator(self):
        return ConfigGenerator()

    @pytest.fixture
    def template(self):
        return ConfigGenerator().load_template()

    def test_node_remote_dir_helper(self):
        from config.generator import node_remote_dir

        # путь выводится из ИМЕНИ СЕТИ, одинаков для всех узлов.
        assert node_remote_dir("net-z") == "/etc/nebula-net-z"
        assert node_remote_dir("net-x") == "/etc/nebula-net-x"
        assert node_remote_dir("default") == "/etc/nebula-default"

    def test_pki_paths_follow_network_name(self, generator, template):
        import yaml

        node = {
            "nebula_ip": {"ipv4": "192.168.10.100/24"},
            "port": "4242",
        }
        # пути pki = /etc/nebula-<имя_сети>/ (из имени сети).
        out = generator.render_config(template, "comp-1", node, "host", {}, [], [], network_name="net-z")
        parsed = yaml.safe_load(out)
        assert parsed["pki"]["ca"] == "/etc/nebula-net-z/ca.crt"
        assert parsed["pki"]["cert"] == "/etc/nebula-net-z/comp-1.crt"
        assert parsed["pki"]["key"] == "/etc/nebula-net-z/comp-1.key"

    def test_pki_paths_default_network(self, generator, template):
        import yaml

        node = {"nebula_ip": {"ipv4": "192.168.10.100/24"}, "port": "4242"}
        # Сеть по умолчанию (network_name="default") → /etc/nebula-default/
        out = generator.render_config(template, "comp-1", node, "host", {}, [], [])
        parsed = yaml.safe_load(out)
        assert parsed["pki"]["ca"] == "/etc/nebula-default/ca.crt"
        assert parsed["pki"]["cert"] == "/etc/nebula-default/comp-1.crt"
        assert parsed["pki"]["key"] == "/etc/nebula-default/comp-1.key"

    def test_render_config_routines_default(self, generator, template):
        """routines по умолчанию = 4."""
        result = generator.render_config(template, "test-node", {}, "host", {}, [], [])
        assert "routines: 4" in result

    def test_render_config_routines_custom(self, generator, template):
        """routines=6 -> в конфиге routines: 6."""
        result = generator.render_config(template, "test-node", {}, "host", {}, [], [], routines=6)
        assert "routines: 6" in result

    def test_render_config_routines_invalid_zero(self, generator, template):
        """routines=0 -> ValueError."""
        with pytest.raises(ValueError, match="routines должен быть целым числом 1-8"):
            generator.render_config(template, "test-node", {}, "host", {}, [], [], routines=0)

    def test_render_config_routines_invalid_too_high(self, generator, template):
        """routines=9 -> ValueError (максимум 8)."""
        with pytest.raises(ValueError, match="routines должен быть целым числом 1-8"):
            generator.render_config(template, "test-node", {}, "host", {}, [], [], routines=9)

    def test_render_config_routines_invalid_string(self, generator, template):
        """routines='abc' -> ValueError."""
        with pytest.raises(ValueError, match="routines должен быть целым числом 1-8"):
            generator.render_config(template, "test-node", {}, "host", {}, [], [], routines="abc")

    def test_render_config_handshakes_default(self, generator, template):
        """handshakes дефолты в конфиге."""
        result = generator.render_config(template, "test-node", {}, "host", {}, [], [])
        assert "try_interval: 100ms" in result
        assert "retries: 10" in result
        assert "trigger_buffer: 64" in result
        assert "query_buffer: 1024" in result

    def test_render_config_handshakes_custom(self, generator, template):
        """handshakes custom -> в конфиге значения."""
        result = generator.render_config(
            template,
            "test-node",
            {},
            "host",
            {},
            [],
            [],
            hs_try_interval="200ms",
            hs_retries=20,
            hs_trigger_buffer=128,
            hs_query_buffer=2048,
        )
        assert "try_interval: 200ms" in result
        assert "retries: 20" in result
        assert "trigger_buffer: 128" in result
        assert "query_buffer: 2048" in result

    def test_render_config_handshakes_invalid_retries(self, generator, template):
        """handshakes.retries=0 -> ValueError."""
        with pytest.raises(ValueError, match="handshakes.retries"):
            generator.render_config(template, "test-node", {}, "host", {}, [], [], hs_retries=0)

    def test_render_config_handshakes_invalid_try_interval(self, generator, template):
        """handshakes.try_interval='abc' -> ValueError."""
        with pytest.raises(ValueError, match="handshakes.try_interval"):
            generator.render_config(template, "test-node", {}, "host", {}, [], [], hs_try_interval="abc")

    def test_render_config_handshakes_invalid_buffer(self, generator, template):
        """handshakes.trigger_buffer=0 -> ValueError."""
        with pytest.raises(ValueError, match="handshakes.trigger_buffer"):
            generator.render_config(template, "test-node", {}, "host", {}, [], [], hs_trigger_buffer=0)

    def test_build_advertise_addrs_empty(self, generator):
        """build_advertise_addrs пустой список -> None."""
        result = generator.build_advertise_addrs({})
        assert result is None

    def test_build_advertise_addrs_list(self, generator):
        """build_advertise_addrs список -> yaml блок."""
        node_data = {"advertise_addrs": ["203.0.113.42:5555", "198.51.100.1:0"]}
        result = generator.build_advertise_addrs(node_data)
        assert result is not None
        assert "advertise_addrs:" in result
        assert "203.0.113.42:5555" in result
        assert "198.51.100.1:0" in result

    def test_render_config_advertise_addrs(self, generator, template):
        """render_config с advertise_addrs -> в конфиге блок."""
        import yaml

        node = {
            "nebula_ip": {"ipv4": "192.168.10.100/24"},
            "port": "4242",
            "advertise_addrs": ["203.0.113.42:5555"],
        }
        out = generator.render_config(template, "test-node", node, "host", {}, [], [])
        parsed = yaml.safe_load(out)
        # advertise_addrs в секции lighthouse
        assert "lighthouse" in parsed
        assert "advertise_addrs" in parsed["lighthouse"]
        assert "203.0.113.42:5555" in parsed["lighthouse"]["advertise_addrs"]


class TestInlineCerts:
    """inline_certs: pki.ca/cert/key инлайн PEM-блоками вместо путей."""

    @pytest.fixture
    def generator(self):
        return ConfigGenerator()

    @pytest.fixture
    def template(self):
        return ConfigGenerator().load_template()

    @pytest.fixture
    def pem_dir(self, tmp_path):
        """output_dir с PEM-сертификатами: ca/ca.crt, <node>/<node>.crt, <node>/<node>.key."""
        (tmp_path / "ca").mkdir()
        (tmp_path / "ca" / "ca.crt").write_text(
            "-----BEGIN NEBULA CERTIFICATE-----\nCABODY\n-----END NEBULA CERTIFICATE-----\n", encoding="utf-8"
        )
        node_dir = tmp_path / "comp-1"
        node_dir.mkdir()
        (node_dir / "comp-1.crt").write_text(
            "-----BEGIN NEBULA CERTIFICATE-----\nCERTBODY\n-----END NEBULA CERTIFICATE-----\n", encoding="utf-8"
        )
        (node_dir / "comp-1.key").write_text(
            "-----BEGIN NEBULA CERTIFICATE-----\nKEYBODY\n-----END NEBULA CERTIFICATE-----\n", encoding="utf-8"
        )
        return tmp_path

    def test_inline_certs_renders_pem_blocks(self, generator, template, pem_dir):
        import yaml

        node = {"nebula_ip": {"ipv4": "192.168.10.100/24"}, "port": "4242", "inline_certs": True}
        out = generator.render_config(
            template, "comp-1", node, "host", {}, [], [], network_name="net-z", output_dir=pem_dir
        )
        parsed = yaml.safe_load(out)
        # pki.ca/cert/key — инлайн PEM (не пути)
        assert "BEGIN NEBULA CERTIFICATE" in parsed["pki"]["ca"]
        assert "CABODY" in parsed["pki"]["ca"]
        assert "CERTBODY" in parsed["pki"]["cert"]
        assert "KEYBODY" in parsed["pki"]["key"]
        # путей в pki больше нет
        assert "/etc/nebula-net-z/ca.crt" not in out
        # конфиг валидный YAML + соседние поля pki целы
        assert parsed["pki"]["disconnect_invalid"] is True

    def test_inline_certs_without_output_dir_raises(self, generator, template):
        node = {"nebula_ip": {"ipv4": "192.168.10.100/24"}, "port": "4242", "inline_certs": True}
        with pytest.raises(ValueError, match="output_dir"):
            generator.render_config(template, "comp-1", node, "host", {}, [], [], network_name="net-z")

    def test_inline_certs_missing_pem_raises(self, generator, template, tmp_path):
        # output_dir задан, но сертификатов в нём нет
        node = {"nebula_ip": {"ipv4": "192.168.10.100/24"}, "port": "4242", "inline_certs": True}
        with pytest.raises(ValueError, match="нет файла сертификата"):
            generator.render_config(
                template, "comp-1", node, "host", {}, [], [], network_name="net-z", output_dir=tmp_path
            )

    def test_no_inline_certs_keeps_paths(self, generator, template, pem_dir):
        """Без флага inline_certs — пути как раньше (output_dir не мешает)."""
        import yaml

        node = {"nebula_ip": {"ipv4": "192.168.10.100/24"}, "port": "4242"}
        out = generator.render_config(
            template, "comp-1", node, "host", {}, [], [], network_name="net-z", output_dir=pem_dir
        )
        parsed = yaml.safe_load(out)
        assert parsed["pki"]["ca"] == "/etc/nebula-net-z/ca.crt"
        assert parsed["pki"]["cert"] == "/etc/nebula-net-z/comp-1.crt"
        assert parsed["pki"]["key"] == "/etc/nebula-net-z/comp-1.key"


class TestParallelSigning:
    """Параллельная подпись сертификатов эквивалентна последовательной."""

    def _config(self):
        return {
            "lighthouse": {
                "lh-1": {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.101/24"}},
                "lh-2": {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.102/24"}},
            },
            "hosts": {
                "h-1": {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.103/24"}},
                "h-2": {"groups": "home", "nebula_ip": {"ipv6": "fd00::104/64"}},
                "printer-1": {"_node_type": "printer", "nebula_ip": {"ipv4": "192.168.10.105/24"}},
                "no-ip": {"groups": "home"},
            },
        }

    @staticmethod
    def _fake_cert_tool(cmd, **kwargs):
        # Эмуляция nebula-cert: создаём файлы из -out-crt / -out-key
        cmd = [str(c) for c in cmd]
        for i, arg in enumerate(cmd):
            if arg in ("-out-crt", "-out-key") and i + 1 < len(cmd):
                p = Path(cmd[i + 1])
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("FAKE CERT\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    def test_parallel_signing_matches_sequential(self, tmp_path, monkeypatch):
        import config.generator as gen_mod

        gen = ConfigGenerator()
        results = {}
        for workers in (1, 8):
            run_out = tmp_path / f"out-{workers}"
            (run_out / "ca").mkdir(parents=True)
            (run_out / "ca" / "ca.crt").write_text("FAKE CA", encoding="utf-8")
            (run_out / "ca" / "ca.key").write_text("FAKE KEY\n", encoding="utf-8")
            monkeypatch.setattr(gen_mod, "GENERATE_MAX_WORKERS", workers)
            with patch("subprocess.run", side_effect=self._fake_cert_tool):
                res = gen.generate_host_certs(
                    self._config(),
                    output_dir=run_out,
                    find_nebula_cert=lambda: "/bin/true",
                    output_dir_cls=type(run_out),
                )
            results[workers] = res
        # последовательная (workers=1) и параллельная (workers=8) подпись дают
        # идентичный результат: тот же порядок success, тот же failed
        assert results[1] == results[8]
        assert results[8]["success"] == ["lh-1", "lh-2", "h-1", "h-2"]
        assert results[8]["failed"] == [("no-ip", "no nebula_ip")]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
