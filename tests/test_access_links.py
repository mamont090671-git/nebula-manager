"""access_links: round-trip map/import→export + валидатор (Фаза 1, P2)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
import yaml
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
    test_cfg = tmp_path / "config-nebula.yaml"
    with open(test_cfg, "w") as f:
        yaml.dump(_base_config(), f)
    monkeypatch.setattr("api.shared.CONFIG_PATH", test_cfg)
    return TestClient(app)


def _write_cfg(tmp_path, monkeypatch, cfg):
    p = tmp_path / "cfg.yaml"
    with open(p, "w") as f:
        yaml.dump(cfg, f)
    monkeypatch.setattr("api.shared.CONFIG_PATH", p)
    return p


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
