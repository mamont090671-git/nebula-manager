"""services + admin_access: round-trip map/import→export и валидатор.

Сервисная модель доступа: узел открывает сервис-группе конкретные порты
(`services: [{group, ports, proto}]`), флаг `admin_access` управляет админ-
правилом. Покрыты сохранение полей через import→export, нормализация значений
по умолчанию и валидация битых services/admin_access.
"""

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


def _host_node(label, **extra):
    node = {
        "id": label,
        "label": label,
        "type": "server",
        "ip_nebula": "192.168.10.50",
        "ip_suffix": 50,
        "groups": ["user"],
    }
    node.update(extra)
    return node


def _payload(node):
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
            node,
        ],
        "access_links": [],
    }


def _exported(client):
    return {n["label"]: n for n in client.get("/api/map/export").json()["nodes"]}


class TestServicesAdminAccessRoundTrip:
    """services + admin_access сохраняются через import→export."""

    def test_import_export_services(self, client):
        node = _host_node("llm-srv", services=[{"group": "llm", "ports": "11434", "proto": "tcp"}])
        resp = client.post("/api/map/import", json=_payload(node))
        assert resp.status_code == 200
        assert _exported(client)["llm-srv"]["services"] == [{"group": "llm", "ports": "11434", "proto": "tcp"}]

    def test_import_export_admin_access_false(self, client):
        node = _host_node("locked", admin_access=False)
        resp = client.post("/api/map/import", json=_payload(node))
        assert resp.status_code == 200
        assert _exported(client)["locked"]["admin_access"] is False

    def test_export_defaults_without_services(self, client):
        node = _host_node("plain")
        resp = client.post("/api/map/import", json=_payload(node))
        assert resp.status_code == 200
        exported = _exported(client)["plain"]
        assert exported["services"] == []
        assert exported["admin_access"] is True

    def test_services_normalization_defaults(self, client):
        # ports/proto опущены → нормализация в 'any'; group сохраняется
        node = _host_node("svc", services=[{"group": "files"}])
        resp = client.post("/api/map/import", json=_payload(node))
        assert resp.status_code == 200
        assert _exported(client)["svc"]["services"] == [{"group": "files", "ports": "any", "proto": "any"}]

    def test_multiple_services_round_trip(self, client):
        # несколько сервисов на одном узле (несколько портов/групп)
        svcs = [
            {"group": "llm", "ports": "11434", "proto": "tcp"},
            {"group": "files", "ports": "445,139", "proto": "tcp"},
        ]
        node = _host_node("multi", services=svcs)
        resp = client.post("/api/map/import", json=_payload(node))
        assert resp.status_code == 200
        assert _exported(client)["multi"]["services"] == svcs


class TestServicesAdminAccessValidation:
    """валидатор: services + admin_access сервисной модели."""

    def _cfg(self, host_extra):
        cfg = _base_config()
        cfg["hosts"] = {
            "node-b": {
                "groups": "user",
                "nebula_ip": {"ipv4": "192.168.10.2/24"},
                "ip_suffix": 2,
                **host_extra,
            },
        }
        return cfg

    def test_valid_services(self):
        ok, err = ConfigValidator.validate(
            self._cfg({"services": [{"group": "llm", "ports": "11434", "proto": "tcp"}]})
        )
        assert ok, err

    def test_valid_services_multi_ports(self):
        ok, err = ConfigValidator.validate(
            self._cfg({"services": [{"group": "files", "ports": "445,139", "proto": "tcp"}]})
        )
        assert ok, err

    def test_valid_services_any_ports(self):
        ok, err = ConfigValidator.validate(self._cfg({"services": [{"group": "dbg", "ports": "any", "proto": "any"}]}))
        assert ok, err

    def test_valid_admin_access_false(self):
        ok, err = ConfigValidator.validate(self._cfg({"admin_access": False}))
        assert ok, err

    def test_invalid_services_ports(self):
        ok, _err = ConfigValidator.validate(self._cfg({"services": [{"group": "llm", "ports": "abc", "proto": "tcp"}]}))
        assert not ok

    def test_invalid_services_group(self):
        ok, _err = ConfigValidator.validate(
            self._cfg({"services": [{"group": "bad group", "ports": "80", "proto": "tcp"}]})
        )
        assert not ok

    def test_invalid_services_proto(self):
        ok, _err = ConfigValidator.validate(self._cfg({"services": [{"group": "llm", "ports": "80", "proto": "ftp"}]}))
        assert not ok

    def test_invalid_services_not_dict(self):
        ok, _err = ConfigValidator.validate(self._cfg({"services": ["llm"]}))
        assert not ok

    def test_invalid_admin_access_type(self):
        ok, _err = ConfigValidator.validate(self._cfg({"admin_access": "yes"}))
        assert not ok

    def test_services_not_list(self):
        ok, _err = ConfigValidator.validate(self._cfg({"services": "not-a-list"}))
        assert not ok


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
