"""access_links: round-trip map/import→export + валидатор."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

from config.validator import ConfigValidator
from main import app


def _base_config():
    return {
        "net-name": "test-net",
        "dev": "test-net",
        "lighthouse": {
            "lh-1": {
                "groups": "home",
                "nebula_ip": {"ipv4": "192.168.10.1/24"},
                "ip_suffix": 1,
                "port": "4242",
                "am_lighthouse": True,
            },
        },
        "hosts": {},
        "blocklist": [],
    }


@pytest.fixture
def client(tmp_path, monkeypatch):
    from api import repository

    repository.upsert_network("default", _base_config())
    return TestClient(app)


def _write_cfg(tmp_path, monkeypatch, cfg):
    """Сидирует конфиг сети default в БД (единственное хранилище)."""
    from api import repository

    repository.upsert_network("default", cfg)
    return cfg


class TestAccessLinksExport:
    def test_export_returns_access_links(self, client, tmp_path, monkeypatch):
        cfg = _base_config()
        cfg["access_links"] = [
            {"id": "l1", "from": "lh-1", "to": "node-b", "action": "allow", "ports": "80", "proto": "tcp"},
        ]
        _write_cfg(tmp_path, monkeypatch, cfg)
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        assert resp.json()["access_links"] == cfg["access_links"]

    def test_export_empty_without_access_links(self, client):
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        assert resp.json()["access_links"] == []


class TestAccessLinksImport:
    def _payload(self, access_links):
        return {
            "nodes": [
                {
                    "id": "lh",
                    "label": "lh-1",
                    "type": "lighthouse",
                    "is_lh": True,
                    "ip_nebula": "192.168.10.1",
                    "ip_suffix": 1,
                    "port_nebula": "4242",
                    "groups": ["home"],
                },
                {
                    "id": "n2",
                    "label": "node-b",
                    "type": "server",
                    "ip_nebula": "192.168.10.2",
                    "ip_suffix": 2,
                    "groups": ["home"],
                },
            ],
            "access_links": access_links,
        }

    def test_import_stores_access_links(self, client):
        links = [{"id": "l1", "from": "lh-1", "to": "node-b", "action": "allow", "ports": "80,443", "proto": "tcp"}]
        resp = client.post("/api/map/import", json=self._payload(links))
        assert resp.status_code == 200
        assert client.get("/api/map/export").json()["access_links"] == links

    def test_import_deny_link(self, client):
        links = [{"id": "l1", "from": "lh-1", "to": "node-b", "action": "deny", "ports": "any", "proto": "any"}]
        resp = client.post("/api/map/import", json=self._payload(links))
        assert resp.status_code == 200
        assert client.get("/api/map/export").json()["access_links"] == links

    def test_import_without_access_links_ok(self, client):
        resp = client.post("/api/map/import", json=self._payload([]))
        assert resp.status_code == 200
        assert client.get("/api/map/export").json()["access_links"] == []


class TestAccessLinksValidation:
    def _cfg(self, access_links):
        cfg = _base_config()
        cfg["hosts"] = {
            "node-b": {
                "groups": "home",
                "nebula_ip": {"ipv4": "192.168.10.2/24"},
                "ip_suffix": 2,
            },
        }
        cfg["access_links"] = access_links
        return cfg

    def test_valid_access_links(self):
        ok, err = ConfigValidator.validate(
            self._cfg(
                [
                    {"id": "l1", "from": "lh-1", "to": "node-b", "action": "allow", "ports": "80,443", "proto": "tcp"},
                ]
            )
        )
        assert ok, err

    def test_no_access_links_ok(self):
        ok, err = ConfigValidator.validate(self._cfg([]))
        assert ok, err

    def test_config_without_access_links_key_ok(self):
        cfg = _base_config()
        cfg["hosts"] = {"node-b": {"groups": "home", "nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 2}}
        ok, err = ConfigValidator.validate(cfg)
        assert ok, err

    @pytest.mark.parametrize(
        "link",
        [
            {"id": "l1", "from": "lh-1", "to": "node-b", "action": "maybe", "ports": "any", "proto": "any"},
            {"id": "l1", "from": "lh-1", "to": "node-b", "action": "allow", "ports": "abc", "proto": "any"},
            {"id": "l1", "from": "lh-1", "to": "node-b", "action": "allow", "ports": "any", "proto": "ftp"},
            {"id": "l1", "from": "node a", "to": "node-b", "action": "allow", "ports": "any", "proto": "any"},
            {"id": "l1", "from": "lh-1", "to": "", "action": "allow", "ports": "any", "proto": "any"},
        ],
    )
    def test_invalid_access_links(self, link):
        ok, _err = ConfigValidator.validate(self._cfg([link]))
        assert not ok

    def test_access_links_not_list(self):
        cfg = _base_config()
        cfg["access_links"] = "not-a-list"
        ok, _err = ConfigValidator.validate(cfg)
        assert not ok


class TestAdminNetworkLighthouseLinkRejection:
    """Отказ записи связи-доступа (allow) к маяку СЕТИ АДМИНА — чёрный ящик
    (только пинг). Зеркало генератора (admin_net_lh: только ICMP, без host-правил)
    и UI-гейта (mouseup). Сеть default (супер-админ) НЕ затрагивается — там связь
    к маяку легитимна. Отказ в save_validated_config (единая точка записи: все пути
    save_config/import_config/import_map)."""

    @pytest.fixture(autouse=True)
    def _reset_network(self):
        from api import shared

        yield
        shared.set_current_network("default")  # ContextVar не течёт в другие тесты

    def _cfg(self, net, lh_key, octet, to):
        return {
            "net-name": net,
            "dev": net,
            "lighthouse": {
                lh_key: {
                    "groups": "home",
                    "nebula_ip": {"ipv4": f"192.168.{octet}.1/24"},
                    "ip_suffix": 1,
                    "port": "4242",
                    "am_lighthouse": True,
                }
            },
            "hosts": {
                "pc-1": {
                    "groups": "user",
                    "nebula_ip": {"ipv4": f"192.168.{octet}.2/24"},
                    "ip_suffix": 2,
                }
            },
            "access_links": [{"id": "l1", "from": "pc-1", "to": to, "action": "allow", "ports": "any", "proto": "any"}],
        }

    def test_admin_network_lighthouse_allow_link_rejected(self, tmp_path, monkeypatch):
        from api import shared

        monkeypatch.setenv("NEBULA_MANAGER_DATA_DIR", str(tmp_path / "data"))
        shared.set_current_network("office")
        cfg = self._cfg("office", "office", 11, "office")  # связь pc-1 → маяк "office"
        with pytest.raises(ValueError, match="чёрный ящик"):
            shared.save_validated_config(cfg)

    def test_default_network_lighthouse_allow_link_ok(self, tmp_path, monkeypatch):
        from api import shared

        monkeypatch.setenv("NEBULA_MANAGER_DATA_DIR", str(tmp_path / "data"))
        shared.set_current_network("default")
        cfg = self._cfg("nebula-net", "RU", 10, "RU")  # связь pc-1 → маяк "RU" в сети супер-админа
        shared.save_validated_config(cfg)  # не бросает: в default связь к маяку легитимна
