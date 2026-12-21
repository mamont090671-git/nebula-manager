"""Генерация firewall по сервисной модели + access_links.

Семантика: входящие правила генерятся из сервисов узла (group: <сервис-группа>
-> port) плюс админ-правило group: admin -> any (если admin_access не выключен).
Общие группы БОЛЬШЕ не дают доступ — фикс «все ко всем». Явный режим (у узла
есть входящие связи) добавляет per-node правила host: для allow-связей; deny-
связи исключают источник; deny-связь от админ-узла гасит админ-правило.
"""

import pytest
import yaml

from config.generator import ConfigGenerator


@pytest.fixture
def gen():
    return ConfigGenerator()


def _node(groups, name=None, **extra):
    d = {"groups": groups, "nebula_ip": {"ipv4": "192.168.10.1/24"}}
    if name:
        d["name"] = name
    d.update(extra)
    return d


class TestAutoReachable:
    def test_admin_reaches_any(self, gen):
        # админ reaches любой узел (admin_access по умолчанию включён)
        assert gen._auto_reachable(_node("admin"), _node("home"), False) == {"ports": "any", "proto": "any"}

    def test_admin_no_access_if_admin_access_off(self, gen):
        # админ НЕ reaches узел с выключенным admin_access
        assert gen._auto_reachable(_node("admin"), _node("home", admin_access=False), False) is None

    def test_shared_group_no_access(self, gen):
        # фикс «все ко всем»: общая группа без сервиса доступа НЕ даёт
        assert gen._auto_reachable(_node("home,web"), _node("home"), False) is None

    def test_service_group_match_gives_ports(self, gen):
        # у A группа llm, у B сервис llm:11434 -> A reaches 11434
        b = _node("user", services=[{"group": "llm", "ports": "11434", "proto": "tcp"}])
        assert gen._auto_reachable(_node("llm"), b, False) == {"ports": "11434", "proto": "tcp"}

    def test_service_multiple_ports(self, gen):
        b = _node("user", services=[{"group": "files", "ports": "445,139", "proto": "tcp"}])
        assert gen._auto_reachable(_node("files"), b, False) == {"ports": "445,139", "proto": "tcp"}

    def test_no_service_match_no_access(self, gen):
        b = _node("user", services=[{"group": "llm", "ports": "11434", "proto": "tcp"}])
        assert gen._auto_reachable(_node("other"), b, False) is None

    def test_lighthouse_admin_any(self, gen):
        assert gen._auto_reachable(_node("admin"), _node("web"), True) == {"ports": "any", "proto": "any"}

    def test_lighthouse_non_admin_no_access(self, gen):
        # 80/443 — не протокол Nebula: не-админу к маяку доступа нет
        assert gen._auto_reachable(_node("home"), _node("web"), True) is None


class TestEffectivePairs:
    def test_reach_any_dominates(self, gen):
        assert gen._effective_pairs({"ports": "any", "proto": "any"}, None) == [("any", "any")]

    def test_reach_and_link_union(self, gen):
        pairs = gen._effective_pairs({"ports": "8080,8443", "proto": "tcp"}, {"ports": "22", "proto": "tcp"})
        assert ("8080", "tcp") in pairs and ("8443", "tcp") in pairs and ("22", "tcp") in pairs

    def test_link_any_dominates(self, gen):
        assert gen._effective_pairs({"ports": "8080,8443", "proto": "tcp"}, {"ports": "any", "proto": "any"}) == [
            ("any", "any")
        ]

    def test_only_link(self, gen):
        assert gen._effective_pairs(None, {"ports": "22", "proto": "udp"}) == [("22", "udp")]

    def test_none_none(self, gen):
        assert gen._effective_pairs(None, None) == []


class TestBuildInboundForNode:
    def test_service_rule_group_ports(self, gen):
        node = _node("user", services=[{"group": "llm", "ports": "11434", "proto": "tcp"}])
        rules = gen.build_inbound_rules_for_node(node, False)
        assert {"port": "11434", "proto": "tcp", "group": "llm"} in rules

    def test_admin_rule_present_by_default(self, gen):
        rules = gen.build_inbound_rules_for_node(_node("user"), False)
        assert {"port": "any", "proto": "any", "group": "admin"} in rules

    def test_admin_rule_absent_if_flag_off(self, gen):
        rules = gen.build_inbound_rules_for_node(_node("user", admin_access=False), False)
        assert not any(r.get("group") == "admin" for r in rules)

    def test_shared_group_no_longer_grants_any(self, gen):
        # фикс «все ко всем»: группа home не генерит group: home -> any
        rules = gen.build_inbound_rules_for_node(_node("home"), False)
        assert not any(r.get("group") == "home" for r in rules)

    def test_lighthouse_no_web_ports(self, gen):
        # 80/443 — не протокол Nebula: маяк не получает веб-портные правила
        rules = gen.build_inbound_rules_for_node(_node("web"), True)
        assert not any(r.get("port") in ("80", "443") for r in rules)

    def test_local_cidr_per_service_group(self, gen):
        # local_cidr генерится по сервис-группам узла
        node = _node(
            "gw",
            services=[{"group": "llm", "ports": "11434", "proto": "tcp"}],
            advertised_routes=["10.20.0.0/24"],
        )
        rules = gen.build_inbound_rules_for_node(node, False)
        assert any(r.get("local_cidr") == "10.20.0.0/24" and r.get("group") == "llm" for r in rules)


class TestBuildInboundExplicit:
    def test_service_and_admin_rules_present(self, gen):
        all_nodes = {
            "node-a": _node("home"),
            "node-b": _node("web", services=[{"group": "llm", "ports": "11434", "proto": "tcp"}]),
        }
        links = [{"id": "l1", "from": "node-a", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        # сервисное правило + админ-правило (group)
        assert any(r.get("group") == "llm" and str(r.get("port")) == "11434" for r in rules)
        assert any(r.get("group") == "admin" for r in rules)
        # allow-связь -> per-node правило
        assert any(r.get("host") == "node-a" and str(r.get("port")) == "22" for r in rules)

    def test_deny_link_excludes_source_per_node(self, gen):
        all_nodes = {"node-a": _node("home"), "node-b": _node("web")}
        links = [
            {"id": "l1", "from": "node-a", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"},
            {"id": "l2", "from": "node-a", "to": "node-b", "action": "deny", "ports": "any", "proto": "any"},
        ]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert "node-a" not in {r.get("host") for r in rules}

    def test_admin_deny_link_suppresses_admin_rule(self, gen):
        # deny-связь от админ-узла гасит админ-правило (отмена админ-доступа)
        all_nodes = {"admin-node": _node("admin"), "node-b": _node("web")}
        links = [{"id": "l1", "from": "admin-node", "to": "node-b", "action": "deny", "ports": "any", "proto": "any"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert not any(r.get("group") == "admin" for r in rules)

    def test_admin_allow_link_not_materialized_per_node(self, gen):
        # allow-связь от админ-узла покрыта групповым правилом group: admin —
        # per-node дубль не генерится
        all_nodes = {"admin-node": _node("admin"), "node-b": _node("web")}
        links = [{"id": "l1", "from": "admin-node", "to": "node-b", "action": "allow", "ports": "any", "proto": "any"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert not any(r.get("host") == "admin-node" for r in rules)
        assert any(r.get("group") == "admin" for r in rules)

    def test_admin_access_off_no_admin_rule(self, gen):
        all_nodes = {"node-a": _node("home"), "node-b": _node("web", admin_access=False)}
        links = [{"id": "l1", "from": "node-a", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert not any(r.get("group") == "admin" for r in rules)

    def test_dangling_allow_link_uses_source_name(self, gen):
        all_nodes = {"node-b": _node("home")}
        links = [{"id": "l1", "from": "ghost", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert any(r.get("host") == "ghost" and str(r.get("port")) == "22" for r in rules)

    def test_cert_name_override_used_as_host(self, gen):
        all_nodes = {"node-a": _node("home", name="custom-cn"), "node-b": _node("web")}
        links = [{"id": "l1", "from": "node-a", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert any(r.get("host") == "custom-cn" for r in rules)

    def test_advertised_routes_local_cidr_per_service(self, gen):
        all_nodes = {
            "node-a": _node("home"),
            "node-b": _node(
                "web",
                services=[{"group": "llm", "ports": "11434", "proto": "tcp"}],
                advertised_routes=["10.20.0.0/24"],
            ),
        }
        links = [{"id": "l1", "from": "node-a", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert any(r.get("local_cidr") == "10.20.0.0/24" and r.get("group") == "llm" for r in rules)


class TestRenderConfigAccessLinks:
    def _lh(self):
        return {
            "lh-1": {
                "groups": "home",
                "nebula_ip": {"ipv4": "192.168.10.1/24"},
                "port": "4242",
                "public_ip": "203.0.113.1",
                "am_lighthouse": True,
            }
        }

    def test_no_incoming_links_service_mode(self, gen):
        template = gen.load_template()
        lighthouses = self._lh()
        node = {
            "groups": "user",
            "nebula_ip": {"ipv4": "192.168.10.2/24"},
            "port": "4242",
            "services": [{"group": "llm", "ports": "11434", "proto": "tcp"}],
        }
        all_nodes = {"lh-1": lighthouses["lh-1"], "node-x": node}
        out = gen.render_config(template, "node-x", node, "host", lighthouses, [], [], all_nodes=all_nodes)
        inbound = yaml.safe_load(out)["firewall"]["inbound"]
        # сервисное правило group: llm -> 11434 + админ-правило
        assert any(r.get("group") == "llm" and str(r.get("port")) == "11434" for r in inbound)
        assert any(r.get("group") == "admin" for r in inbound)

    def test_incoming_links_switch_to_explicit_mode(self, gen):
        template = gen.load_template()
        lighthouses = self._lh()
        node_b = {"groups": "web", "nebula_ip": {"ipv4": "192.168.10.2/24"}, "port": "4242"}
        node_a = {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.3/24"}, "port": "4242"}
        all_nodes = {"lh-1": lighthouses["lh-1"], "node-a": node_a, "node-b": node_b}
        links = [{"id": "l1", "from": "node-a", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        out = gen.render_config(
            template, "node-b", node_b, "host", lighthouses, [], [], all_nodes=all_nodes, access_links=links
        )
        inbound = yaml.safe_load(out)["firewall"]["inbound"]
        # явный режим: per-node host: правило, node-a порт 22 (yaml парсит port: 22 как int)
        assert any(r.get("host") == "node-a" and str(r.get("port")) == "22" for r in inbound)
        # админ-правило присутствует (group)
        assert any(r.get("group") == "admin" for r in inbound)
