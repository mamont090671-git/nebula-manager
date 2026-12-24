"""Tests for unsafe_routes / advertised_routes .

Покрыто:
- Валидатор advertised_routes: невалидный CIDR, отсутствие nebula_ip, v6 без ipv6.
- Генератор: build_unsafe_routes (self-exclusion), render_config с all_nodes,
  local_cidr-правила firewall, -unsafe-networks в cmd сертификатов.
- Round-trip import_map → export_map (PyYAML-питфолл с CIDR).
- render_gateway_setup + bash -n синтаксис сгенерированного скрипта.
- Интеграция: /api/config/generate создаёт gateway-setup.sh только у шлюзов,
  tar.gz содержит его только у шлюзов, deploy.sh содержит шаг 6.5.
"""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import api.shared  # noqa: E402
from config.generator import TEMPLATE_PATH, ConfigGenerator  # noqa: E402
from config.validator import ConfigValidator  # noqa: E402
from main import app  # noqa: E402

# ── Фикстуры ──────────────────────────────────────────────────────────────


@pytest.fixture
def client(tmp_path, monkeypatch):
    """TestClient с сетью default в БД (единственное хранилище)."""
    import os

    from api import repository

    os.environ["NEBULA_MANAGER_TEST_MODE"] = "1"

    repository.upsert_network(
        "default",
        {
            "net-name": "test-net",
            "dev": "nebula1",
            "lighthouse": {},
            "hosts": {},
            "blocklist": [],
        },
    )
    monkeypatch.setattr(api.shared, "OUTPUT_DIR", tmp_path / "output")
    yield TestClient(app)
    os.environ.pop("NEBULA_MANAGER_TEST_MODE", None)


@pytest.fixture
def generator():
    return ConfigGenerator()


@pytest.fixture
def template(generator):
    return TEMPLATE_PATH.read_text(encoding="utf-8")


# ── валидатор ────────────────────────────────────────────────────


class TestValidatorAdvertisedRoutes:
    def _base(self, node):
        node = dict(node)
        node.setdefault("ip_suffix", 102)
        return {
            "net-name": "test",
            "lighthouse": {"lh-1": {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.101/24"}, "ip_suffix": 1}},
            "hosts": {"gw-1": node},
        }

    def test_valid_list_passes(self):
        node = {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.102/24"}, "advertised_routes": ["192.168.1.0/24"]}
        is_valid, error = ConfigValidator.validate(self._base(node))
        assert is_valid is True, error

    def test_invalid_cidr_rejected(self):
        node = {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.102/24"}, "advertised_routes": ["not-a-cidr"]}
        is_valid, error = ConfigValidator.validate(self._base(node))
        assert is_valid is False
        assert "advertised_routes" in error

    def test_v4_route_without_nebula_ipv4_rejected(self):
        """advertised_routes (v4) требует nebula_ip.ipv4."""
        node = {"groups": "home", "nebula_ip": {"ipv6": "fd00::102/64"}, "advertised_routes": ["192.168.1.0/24"]}
        is_valid, error = ConfigValidator.validate(self._base(node))
        assert is_valid is False
        assert "nebula_ip.ipv4" in error

    def test_v6_route_without_nebula_ipv6_rejected(self):
        """v6 route требует nebula_ip.ipv6."""
        node = {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.102/24"}, "advertised_routes": ["fd00:1234::/64"]}
        is_valid, error = ConfigValidator.validate(self._base(node))
        assert is_valid is False
        assert "nebula_ip.ipv6" in error

    def test_non_list_rejected(self):
        node = {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.102/24"}, "advertised_routes": "192.168.1.0/24"}
        is_valid, error = ConfigValidator.validate(self._base(node))
        assert is_valid is False
        assert "списком" in error

    def test_no_advertised_routes_passes(self):
        """Старые конфиги без advertised_routes проходят как раньше."""
        is_valid, error = ConfigValidator.validate(
            self._base({"groups": "home", "nebula_ip": {"ipv4": "192.168.10.102/24"}})
        )
        assert is_valid is True, error


# ── build_unsafe_routes ─────────────────────────────────────


class TestBuildUnsafeRoutes:
    def test_two_gateways_self_exclusion(self, generator):
        """узел получает маршруты ДРУГИХ шлюзов, но не свои."""
        all_nodes = {
            "gw-a": {"nebula_ip": {"ipv4": "192.168.10.101/24"}, "advertised_routes": ["192.168.1.0/24"]},
            "gw-b": {"nebula_ip": {"ipv4": "192.168.10.102/24"}, "advertised_routes": ["10.0.0.0/8"]},
            "client": {"nebula_ip": {"ipv4": "192.168.10.103/24"}},
        }
        out_a = generator.build_unsafe_routes(all_nodes, "gw-a")
        assert out_a is not None
        assert 'route: "10.0.0.0/8"' in out_a
        assert "192.168.1.0/24" not in out_a  # self-exclusion
        assert "via: 192.168.10.102" in out_a

        out_client = generator.build_unsafe_routes(all_nodes, "client")
        assert out_client is not None
        assert 'route: "192.168.1.0/24"' in out_client
        assert 'route: "10.0.0.0/8"' in out_client
        assert "via: 192.168.10.101" in out_client
        assert "via: 192.168.10.102" in out_client

    def test_empty_returns_none(self, generator):
        assert generator.build_unsafe_routes({"a": {"nebula_ip": {"ipv4": "1.1.1.1/24"}}}, "a") is None

    def test_v6_via_uses_ipv6(self, generator):
        all_nodes = {
            "gw-a": {"nebula_ip": {"ipv6": "fd00::101/64"}, "advertised_routes": ["fd00:abcd::/64"]},
        }
        out = generator.build_unsafe_routes(all_nodes, "other")
        assert out is not None
        assert 'route: "fd00:abcd::/64"' in out
        assert "via: fd00::101" in out

    def test_render_config_with_all_nodes(self, generator, template):
        all_nodes = {
            "gw-a": {
                "nebula_ip": {"ipv4": "192.168.10.101/24"},
                "advertised_routes": ["192.168.1.0/24"],
                "am_lighthouse": True,
            },
            "client": {"nebula_ip": {"ipv4": "192.168.10.103/24"}, "port": "0"},
        }
        rendered = generator.render_config(
            template,
            "client",
            all_nodes["client"],
            "host",
            {"gw-a": all_nodes["gw-a"]},
            [],
            [],
            all_nodes=all_nodes,
        )
        assert "  unsafe_routes:" in rendered
        assert '    - route: "192.168.1.0/24"' in rendered
        assert "      via: 192.168.10.101" in rendered

    def test_render_config_without_all_nodes(self, generator, template):
        """Обратная совместимость: без all_nodes ключ закомментирован."""
        node = {"nebula_ip": {"ipv4": "192.168.10.103/24"}, "port": "0"}
        rendered = generator.render_config(template, "client", node, "host", {}, [], [])
        assert "#unsafe_routes:" in rendered
        assert "  unsafe_routes:\n" not in rendered


# ── firewall local_cidr ─────────────────────────────────────


class TestFirewallLocalCidr:
    def test_service_groups_do_not_get_local_cidr(self, generator):
        # сервис-группи больше НЕ получают local_cidr автоматически —
        # доступ к подсети даёт только явно заданная subnet_access_group
        node = {
            "groups": "home,ssh",
            "services": [
                {"group": "llm", "ports": "11434", "proto": "tcp"},
                {"group": "files", "ports": "445", "proto": "tcp"},
            ],
            "advertised_routes": ["192.168.1.0/24"],
        }
        rules = generator.build_inbound_rules_for_node(node, is_lighthouse=False)
        assert not any(r.get("local_cidr") for r in rules)

    def test_subnet_access_group_grants_full_access(self, generator):
        # subnet_access_group: группа получает полный доступ (any port) к объявленной подсети
        node = {
            "groups": "home",
            "advertised_routes": ["192.168.8.0/24"],
            "subnet_access_group": "home-lan",
        }
        rules = generator.build_inbound_rules_for_node(node, is_lighthouse=False)
        assert {
            "port": "any",
            "proto": "any",
            "group": "home-lan",
            "local_cidr": "192.168.8.0/24",
        } in rules

    def test_subnet_access_group_explicit_branch(self, generator):
        # explicit-ветка (build_inbound_rules_explicit) тоже генерит local_cidr для группы
        node = {
            "groups": "home",
            "advertised_routes": ["192.168.8.0/24"],
            "subnet_access_group": "home-lan",
        }
        rules = generator.build_inbound_rules_explicit("gw-1", node, False, {}, [])
        assert {
            "port": "any",
            "proto": "any",
            "group": "home-lan",
            "local_cidr": "192.168.8.0/24",
        } in rules

    def test_subnet_access_group_without_advertised_routes_no_rule(self, generator):
        # нет объявленных подсетей → нет правил для группы (цикл идёт по маршрутам)
        node = {"groups": "home", "subnet_access_group": "home-lan"}
        rules = generator.build_inbound_rules_for_node(node, is_lighthouse=False)
        assert not any(r.get("group") == "home-lan" for r in rules)

    def test_no_advertised_routes_no_local_cidr(self, generator):
        rules = generator.build_inbound_rules_for_node({"groups": "home"}, is_lighthouse=False)
        assert not any(r.get("local_cidr") for r in rules)

    def test_build_firewall_rules_renders_local_cidr(self, generator):
        rules = [{"port": "any", "proto": "any", "group": "home", "local_cidr": "192.168.1.0/24"}]
        out = generator.build_firewall_rules(rules)
        assert '      local_cidr: "192.168.1.0/24"' in out

    def test_render_config_firewall_block_has_local_cidr(self, generator, template):
        node = {
            "groups": "home",
            "services": [{"group": "llm", "ports": "11434", "proto": "tcp"}],
            "nebula_ip": {"ipv4": "192.168.10.102/24"},
            "port": "0",
            "advertised_routes": ["192.168.1.0/24"],
            "subnet_access_group": "home-lan",
        }
        rendered = generator.render_config(template, "gw-1", node, "host", {}, [], [])
        assert 'local_cidr: "192.168.1.0/24"' in rendered


# ── сертификаты -unsafe-networks ────────────────────────────


class TestCertsUnsafeNetworks:
    def _setup(self, tmp_path):
        ca_dir = tmp_path / "ca"
        ca_dir.mkdir(parents=True)
        (ca_dir / "ca.crt").write_text("FAKE CA")
        (ca_dir / "ca.key").write_text("FAKE KEY\nsecond line\n")
        return tmp_path

    def test_unsafe_networks_flag_added(self, tmp_path):
        out = self._setup(tmp_path)
        config = {
            "lighthouse": {},
            "hosts": {
                "gw-1": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.102/24"},
                    "advertised_routes": ["192.168.1.0/24", "10.0.0.0/8"],
                }
            },
        }
        gen = ConfigGenerator()
        mock_result = MagicMock(returncode=0)
        with patch("subprocess.run", return_value=mock_result) as mrun:
            gen.generate_host_certs(
                config, output_dir=out, find_nebula_cert=lambda: "/usr/bin/true", output_dir_cls=type(out)
            )
        assert mrun.called
        cmd = mrun.call_args[0][0]
        assert "-unsafe-networks" in cmd
        idx = cmd.index("-unsafe-networks")
        assert cmd[idx + 1] == "192.168.1.0/24,10.0.0.0/8"

    def test_no_flag_without_advertised_routes(self, tmp_path):
        out = self._setup(tmp_path)
        config = {"lighthouse": {}, "hosts": {"n-1": {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.102/24"}}}}
        gen = ConfigGenerator()
        with patch("subprocess.run", return_value=MagicMock(returncode=0)) as mrun:
            gen.generate_host_certs(
                config, output_dir=out, find_nebula_cert=lambda: "/usr/bin/true", output_dir_cls=type(out)
            )
        cmd = mrun.call_args[0][0]
        assert "-unsafe-networks" not in cmd


# ── round-trip import → export ─────────────────────────────────


class TestRoundTrip:
    def test_import_export_roundtrip(self, client):
        nodes = [
            {
                "id": "lh-1",
                "label": "lh-1",
                "type": "lighthouse",
                "ip_nebula": "192.168.10.101/24",
                "groups": ["home"],
                "ip_suffix": 101,
                "is_lh": True,
            },
            {
                "id": "gw-1",
                "label": "gw-1",
                "type": "server",
                "ip_nebula": "192.168.10.102/24",
                "groups": ["home"],
                "ip_suffix": 102,
                "advertised_routes": ["192.168.1.5/24"],
            },
            {
                "id": "cli-1",
                "label": "cli-1",
                "type": "server",
                "ip_nebula": "192.168.10.103/24",
                "groups": ["home"],
                "ip_suffix": 103,
            },
        ]
        r = client.post("/api/map/import", json={"nodes": nodes, "links": []})
        assert r.status_code == 200, r.text
        r = client.get("/api/map/export")
        assert r.status_code == 200
        exported = {n["label"]: n for n in r.json()["nodes"]}
        # нормализация host-адреса в сеть (192.168.1.5/24 → 192.168.1.0/24)
        assert exported["gw-1"]["advertised_routes"] == ["192.168.1.0/24"]
        assert exported["cli-1"]["advertised_routes"] == []

    def test_subnet_access_group_roundtrip(self, client):
        # subnet_access_group переживает round-trip карты (import → export)
        nodes = [
            {
                "id": "lh-1",
                "label": "lh-1",
                "type": "lighthouse",
                "ip_nebula": "192.168.10.101/24",
                "groups": ["home"],
                "ip_suffix": 101,
                "is_lh": True,
            },
            {
                "id": "gw-1",
                "label": "gw-1",
                "type": "server",
                "ip_nebula": "192.168.10.102/24",
                "groups": ["home"],
                "ip_suffix": 102,
                "advertised_routes": ["192.168.8.0/24"],
                "subnet_access_group": "home-lan",
            },
        ]
        r = client.post("/api/map/import", json={"nodes": nodes, "links": []})
        assert r.status_code == 200, r.text
        r = client.get("/api/map/export")
        assert r.status_code == 200
        exported = {n["label"]: n for n in r.json()["nodes"]}
        assert exported["gw-1"]["subnet_access_group"] == "home-lan"

    def test_yaml_file_roundtrip(self, client, tmp_path, monkeypatch):
        """PyYAML dump/load сохраняет CIDR-строки (питфолл 10.0.0.1/24 → float).

        YAML больше не хранилище — round-trip идёт через БД: map/import пишет
        в SQLite, GET /api/config/export рендерит YAML из БД на лету.
        """
        nodes = [
            {
                "id": "lh-1",
                "label": "lh-1",
                "type": "lighthouse",
                "ip_nebula": "192.168.10.101/24",
                "groups": "home",
                "ip_suffix": 101,
                "is_lh": True,
            },
            {
                "id": "gw-1",
                "label": "gw-1",
                "type": "server",
                "ip_nebula": "192.168.10.102/24",
                "groups": "home",
                "ip_suffix": 102,
                "advertised_routes": ["192.168.1.0/24", "10.0.0.0/8"],
            },
        ]
        r = client.post("/api/map/import", json={"nodes": nodes, "links": []})
        assert r.status_code == 200
        r = client.get("/api/config/export")
        assert r.status_code == 200
        data = yaml.safe_load(r.text)
        stored = data["hosts"]["gw-1"]["advertised_routes"]
        assert stored == ["192.168.1.0/24", "10.0.0.0/8"]
        assert all(isinstance(s, str) for s in stored)


# ── render_gateway_setup + bash -n ───────────────────────────────


class TestRenderGatewaySetup:
    TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "gateway-setup.sh"

    def test_template_exists(self):
        assert self.TEMPLATE.exists()

    def test_render_replaces_placeholders(self):
        from api.config import render_gateway_setup

        template = self.TEMPLATE.read_text(encoding="utf-8")
        node = {"advertised_routes": ["192.168.1.5/24", "10.0.0.0/8"]}
        out = render_gateway_setup(template, "gw-1", node, "nebula1", "192.168.10.0/24")
        assert out is not None
        assert "{{" not in out and "}}" not in out
        assert '"192.168.1.0/24"' in out  # нормализация
        assert '"10.0.0.0/8"' in out
        assert 'NEBULA_DEV="nebula1"' in out
        assert 'OVERLAY_SUBNET="192.168.10.0/24"' in out
        assert "gw-1" in out

    def test_render_none_without_routes(self):
        from api.config import render_gateway_setup

        template = self.TEMPLATE.read_text(encoding="utf-8")
        assert render_gateway_setup(template, "n", {"groups": "home"}, "nebula1", "x") is None
        assert render_gateway_setup(None, "n", {"advertised_routes": ["1.0.0.0/8"]}, "d", "s") is None

    def test_rendered_script_bash_syntax(self, tmp_path):
        """Сгенерированный скрипт проходит bash -n (синтаксис)."""
        from api.config import render_gateway_setup

        template = self.TEMPLATE.read_text(encoding="utf-8")
        node = {"advertised_routes": ["192.168.1.0/24", "10.0.0.0/8", "fd00:abcd::/64"]}
        out = render_gateway_setup(template, "gw-1", node, "nebula1", "192.168.10.0/24")
        script = tmp_path / "gateway-setup.sh"
        script.write_text(out, encoding="utf-8")
        r = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    def test_deploy_sh_template_has_step_65(self):
        deploy = (Path(__file__).resolve().parent.parent / "templates" / "deploy.sh").read_text(encoding="utf-8")
        assert "gateway-setup.sh" in deploy
        assert "6.5" in deploy

    def test_deploy_openwrt_template_paths_and_cp(self):
        """OpenWrt шаблон: бинарники в /usr/sbin, cp+chmod вместо install, init-скрипт от root."""
        tmpl = (Path(__file__).resolve().parent.parent / "templates" / "deploy-openwrt.sh").read_text(encoding="utf-8")
        # Бинарники в /usr/sbin
        assert 'NEBULA_DIR="/usr/sbin"' in tmpl
        assert "/usr/sbin/nebula -config" in tmpl
        # cp+chmod вместо install (install недоступен на busybox/OpenWrt)
        assert "install " not in tmpl
        assert "cp " in tmpl
        assert "chmod " in tmpl
        # procd-инстанс от root (нет procd_set_param user в init-скрипте)
        # (ищем вHEREDOC-блоке init-скрипта, не в комментариях шаблона)
        init_block = tmpl.split("<<'INITEOF'")[1].split("INITEOF")[0] if "<<'INITEOF'" in tmpl else ""
        assert "procd_set_param user" not in init_block

    def test_template_has_firewalld_branch(self):
        """firewalld (RHEL-семейство): детект через systemctl is-active + нативные direct-правила."""
        tmpl = self.TEMPLATE.read_text(encoding="utf-8")
        assert "systemctl is-active firewalld" in tmpl
        assert "firewalld)" in tmpl  # ветка case
        assert "--direct --passthrough" in tmpl  # нативный механизм firewalld, не сырой nft -f
        # порядок детекта: firewalld раньше nft/iptables (иначе nft list ruleset
        # проходил бы на RHEL из-за nft-бэкенда firewalld)
        assert tmpl.index("systemctl is-active firewalld") < tmpl.index("command -v nft")

    def test_firewalld_branch_rendered_bash_syntax(self, tmp_path):
        """Отрендеренный скрипт с firewalld-веткой проходит bash -n."""
        from api.config import render_gateway_setup

        template = self.TEMPLATE.read_text(encoding="utf-8")
        node = {"advertised_routes": ["192.168.1.0/24"]}
        out = render_gateway_setup(template, "gw-1", node, "nebula1", "192.168.10.0/24")
        script = tmp_path / "gateway-setup.sh"
        script.write_text(out, encoding="utf-8")
        r = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


# ── интеграция /api/config/generate ────────────────────────────


class TestGenerateIntegration:
    def _config(self, tmp_path):
        """Сидирует конфиг сети default в БД (единственное хранилище)."""
        from api import repository

        repository.upsert_network(
            "default",
            {
                "net-name": "test-net",
                "dev": "nebula1",
                "lighthouse": {
                    "lh-1": {
                        "groups": "home,admin",
                        "nebula_ip": {"ipv4": "192.168.10.101/24"},
                        "port": "4242",
                        "am_lighthouse": True,
                        "ip_suffix": 101,
                        "advertised_routes": ["192.168.1.0/24"],
                    }
                },
                "hosts": {
                    "server-1": {
                        "groups": "home",
                        "nebula_ip": {"ipv4": "192.168.10.102/24"},
                        "port": "1194",
                        "ip_suffix": 102,
                    }
                },
                "blocklist": [],
            },
        )

    def test_generate_creates_gateway_setup_only_for_gateways(self, client, tmp_path, monkeypatch):
        self._config(tmp_path)
        monkeypatch.setattr(api.shared, "find_nebula_cert", lambda: "/bin/true")
        monkeypatch.setattr(api.shared, "OUTPUT_DIR", tmp_path / "output")
        out = tmp_path / "output" / "test-net"

        with patch("subprocess.run", return_value=MagicMock(returncode=0)):
            r = client.post("/api/config/generate", content=b"")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("gateway_setup") == ["lh-1"]

        # gateway-setup.sh есть только у шлюза
        assert (out / "lh-1" / "gateway-setup.sh").exists()
        assert not (out / "server-1" / "gateway-setup.sh").exists()

        # содержимое: CIDR в кавычках, без плейсхолдеров
        content = (out / "lh-1" / "gateway-setup.sh").read_text(encoding="utf-8")
        assert '"192.168.1.0/24"' in content
        assert "{{" not in content

        # конфиг клиента получил unsafe_routes на подсеть шлюза
        client_cfg = (out / "server-1" / "config.yaml").read_text(encoding="utf-8")
        assert "  unsafe_routes:" in client_cfg
        assert 'route: "192.168.1.0/24"' in client_cfg
        assert "via: 192.168.10.101" in client_cfg
        # шлюз свои маршруты не дублирует (self-exclusion)
        gw_cfg = (out / "lh-1" / "config.yaml").read_text(encoding="utf-8")
        assert "#unsafe_routes:" in gw_cfg

    def test_tar_gz_contains_gateway_setup_only_for_gateways(self, client, tmp_path, monkeypatch):
        import tarfile

        self._config(tmp_path)
        monkeypatch.setattr(api.shared, "find_nebula_cert", lambda: "/bin/true")
        monkeypatch.setattr(api.shared, "OUTPUT_DIR", tmp_path / "output")
        out = tmp_path / "output" / "test-net"

        with patch("subprocess.run", return_value=MagicMock(returncode=0)):
            r = client.post("/api/config/generate", content=b"")
        assert r.status_code == 200

        def members(node):
            arc = out / node / f"{node}.tar.gz"
            assert arc.exists(), f"archive missing for {node}"
            with tarfile.open(arc) as tf:
                return set(tf.getnames())

        assert "gateway-setup.sh" in members("lh-1")
        assert "gateway-setup.sh" not in members("server-1")


# ── deploy.sh для узлов без ssh_target ─────────────


class TestDeployShGeneration:
    """NEBULA_DIR = /etc/nebula-<имя_сети> (путь из имени сети,
    одинаков для всех узлов); ssh_target = user@IP (путь убран); deploy.sh в архиве
    только у узлов без ssh_target; device-типы (printer/phone/...) deploy.sh не получают."""

    def _config(self, tmp_path):
        """Сидирует конфиг сети default в БД (единственное хранилище)."""
        from api import repository

        repository.upsert_network(
            "default",
            {
                "net-name": "test-net",
                "dev": "nebula1",
                "lighthouse": {
                    "lh-1": {
                        "groups": "home",
                        "nebula_ip": {"ipv4": "192.168.10.100/24"},
                        "port": "4242",
                        "am_lighthouse": True,
                        "ip_suffix": 100,
                    }
                },
                "hosts": {
                    "no-ssh": {
                        "groups": "home",
                        "nebula_ip": {"ipv4": "192.168.10.101/24"},
                        "port": "1194",
                        "ip_suffix": 101,
                    },
                    "with-ssh": {
                        "groups": "home",
                        "nebula_ip": {"ipv4": "192.168.10.102/24"},
                        "port": "1195",
                        "ip_suffix": 102,
                        "ssh_target": "root@10.0.0.5",
                    },
                    "phone-no-ssh": {
                        "groups": "home",
                        "_deployable": True,
                        "nebula_ip": {"ipv4": "192.168.10.103/24"},
                        "port": "1196",
                        "ip_suffix": 103,
                        "_node_type": "phone",
                    },
                },
                "blocklist": [],
            },
        )

    def _generate(self, client, tmp_path, monkeypatch):
        self._config(tmp_path)
        monkeypatch.setattr(api.shared, "find_nebula_cert", lambda: "/bin/true")
        monkeypatch.setattr(api.shared, "OUTPUT_DIR", tmp_path / "output")

        def _fake_cert_tool(cmd, **kwargs):
            # Эмуляция nebula-cert: создаём файлы, указанные в -out-crt / -out-key
            # (иначе тест не видит .crt/.key — реальный бинарник тут не запускается).
            cmd = [str(c) for c in cmd]
            for i, arg in enumerate(cmd):
                if arg in ("-out-crt", "-out-key") and i + 1 < len(cmd):
                    p = Path(cmd[i + 1])
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text("FAKE CERT MATERIAL\n", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=_fake_cert_tool):
            r = client.post("/api/config/generate", content=b"")
        assert r.status_code == 200, r.text
        return tmp_path / "output" / "test-net"

    def test_deploy_sh_for_node_without_ssh(self, client, tmp_path, monkeypatch):
        import tarfile

        out = self._generate(client, tmp_path, monkeypatch)

        # deploy.sh сгенерирован для узла, отрендерен,
        # NEBULA_DIR = /etc/nebula-<net-name> (путь из ОТОБРАЖАЕМОГО имени сети;
        # здесь net-name фикстуры = "test-net").
        d = (out / "no-ssh" / "deploy.sh").read_text(encoding="utf-8")
        assert 'NODE_NAME="no-ssh"' in d
        assert 'NEBULA_DIR="/etc/nebula-test-net"' in d
        assert "{{" not in d

        def members(node):
            arc = out / node / f"{node}.tar.gz"
            assert arc.exists(), f"archive missing for {node}"
            with tarfile.open(arc) as tf:
                return set(tf.getnames())

        # deploy.sh в архиве только у узла без ssh_target
        assert "deploy.sh" in members("no-ssh")
        assert "deploy.sh" not in members("with-ssh")
        # у узла с ssh_target deploy.sh есть в папке (едет через деплоер scp)
        assert (out / "with-ssh" / "deploy.sh").exists()

        # Телефон — клиент Nebula (требование пользователя 2026-12-13): в папке
        # ОБЯЗАНЫ лежать <узел>.crt, <узел>.key, <узел>.tar.gz, ca.crt, config.yaml;
        # deploy.sh НЕ генерируется (фильтр NO_DEPLOY_TYPES).
        pdir = out / "phone-no-ssh"
        assert (pdir / "phone-no-ssh.crt").exists(), "phone: .crt missing"
        assert (pdir / "phone-no-ssh.key").exists(), "phone: .key missing"
        assert (pdir / "phone-no-ssh.tar.gz").exists(), "phone: tar.gz missing"
        assert (pdir / "ca.crt").exists(), "phone: ca.crt missing"
        assert (pdir / "config.yaml").exists(), "phone: config.yaml missing"
        assert not (pdir / "deploy.sh").exists(), "phone: deploy.sh must NOT exist"
        assert "config.yaml" in members("phone-no-ssh")
        assert "deploy.sh" not in members("phone-no-ssh")

    def test_rendered_deploy_sh_syntax_and_root_check(self, client, tmp_path, monkeypatch):
        out = self._generate(client, tmp_path, monkeypatch)
        script = out / "no-ssh" / "deploy.sh"

        # bash -n: синтаксис валиден
        r = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

        # root-check: запуск от непривилегированного пользователя → exit 1,
        # сообщение в stderr (до редиректа вывода в лог)
        if os.geteuid() != 0:
            r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=30)
            assert r.returncode == 1
            assert "root" in r.stderr.lower()
