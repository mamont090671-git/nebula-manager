"""Генерация access_links: явный режим firewall (Фаза 2, P6).

Семантика: эффективный доступ пары (A->B) = (групповой авто-доступ ИЛИ allow-связь)
И НЕ deny-связь; материализуется в per-node правила host:, чтобы deny работал
(Nebula firewall allow-only). Явный режим включается, когда у узла есть входящие связи.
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
        assert gen._auto_reachable(_node("admin"), _node("home"), False) == {"ports": "any", "proto": "any"}

    def test_shared_group_reaches_any(self, gen):
        assert gen._auto_reachable(_node("home,web"), _node("home"), False) == {"ports": "any", "proto": "any"}

    def test_no_shared_group_no_access(self, gen):
        assert gen._auto_reachable(_node("home"), _node("web"), False) is None

    def test_lighthouse_admin_any(self, gen):
        assert gen._auto_reachable(_node("admin"), _node("web"), True) == {"ports": "any", "proto": "any"}

    def test_lighthouse_non_admin_80443(self, gen):
        assert gen._auto_reachable(_node("home"), _node("web"), True) == {"ports": "80,443", "proto": "tcp"}


class TestEffectivePairs:
    def test_reach_any_dominates(self, gen):
        assert gen._effective_pairs({"ports": "any", "proto": "any"}, None) == [("any", "any")]

    def test_reach_and_link_union(self, gen):
        pairs = gen._effective_pairs({"ports": "80,443", "proto": "tcp"}, {"ports": "22", "proto": "tcp"})
        assert ("80", "tcp") in pairs and ("443", "tcp") in pairs and ("22", "tcp") in pairs

    def test_link_any_dominates(self, gen):
        assert gen._effective_pairs({"ports": "80,443", "proto": "tcp"}, {"ports": "any", "proto": "any"}) == [
            ("any", "any")
        ]

    def test_only_link(self, gen):
        assert gen._effective_pairs(None, {"ports": "22", "proto": "udp"}) == [("22", "udp")]

    def test_none_none(self, gen):
        assert gen._effective_pairs(None, None) == []


class TestBuildInboundExplicit:
    def test_allow_link_adds_access(self, gen):
        all_nodes = {"node-a": _node("home"), "node-b": _node("web")}
        links = [{"id": "l1", "from": "node-a", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        # node-a (home) и node-b (web) без общей группы -> доступ только через связь
        assert any(r.get("host") == "node-a" and r.get("port") == "22" and r.get("proto") == "tcp" for r in rules)

    def test_deny_removes_group_access(self, gen):
        all_nodes = {"node-a": _node("home"), "node-b": _node("home")}  # общая группа -> reach any
        links = [{"id": "l1", "from": "node-a", "to": "node-b", "action": "deny", "ports": "any", "proto": "any"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert "node-a" not in {r.get("host") for r in rules}

    def test_materialization_per_node_not_group(self, gen):
        all_nodes = {"node-a": _node("home"), "node-b": _node("home")}
        links = [{"id": "l1", "from": "node-a", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert all("host" in r for r in rules)
        assert not any("group" in r for r in rules)

    def test_lighthouse_explicit_admin_any_others_union(self, gen):
        all_nodes = {"admin-node": _node("admin"), "user-node": _node("home"), "lh": _node("web")}
        links = [{"id": "l1", "from": "user-node", "to": "lh", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("lh", all_nodes["lh"], True, all_nodes, links)
        assert any(r.get("host") == "admin-node" and r.get("port") == "any" for r in rules)
        user_ports = {r.get("port") for r in rules if r.get("host") == "user-node"}
        # reach (80,443 tcp) + link (22 tcp) -> объединение
        assert {"80", "443", "22"} <= user_ports

    def test_dangling_allow_link_uses_source_name(self, gen):
        all_nodes = {"node-b": _node("home")}
        links = [{"id": "l1", "from": "ghost", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert any(r.get("host") == "ghost" and r.get("port") == "22" for r in rules)

    def test_cert_name_override_used_as_host(self, gen):
        all_nodes = {"node-a": _node("home", name="custom-cn"), "node-b": _node("home")}
        links = [{"id": "l1", "from": "node-a", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert any(r.get("host") == "custom-cn" for r in rules)

    def test_advertised_routes_local_cidr_kept(self, gen):
        all_nodes = {"node-a": _node("home"), "node-b": _node("home", advertised_routes=["10.20.0.0/24"])}
        links = [{"id": "l1", "from": "node-a", "to": "node-b", "action": "allow", "ports": "22", "proto": "tcp"}]
        rules = gen.build_inbound_rules_explicit("node-b", all_nodes["node-b"], False, all_nodes, links)
        assert any(r.get("local_cidr") == "10.20.0.0/24" for r in rules)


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

    def test_no_incoming_links_uses_group_logic(self, gen):
        template = gen.load_template()
        lighthouses = self._lh()
        node = {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.2/24"}, "port": "4242"}
        all_nodes = {"lh-1": lighthouses["lh-1"], "node-x": node}
        out = gen.render_config(template, "node-x", node, "host", lighthouses, [], [], all_nodes=all_nodes)
        inbound = yaml.safe_load(out)["firewall"]["inbound"]
        # групповая логика: правила с group: (не host:)
        assert any("group" in r for r in inbound)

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
        # нет широких групповых правил (явный режим их заменяет)
        assert not any("group" in r for r in inbound)
