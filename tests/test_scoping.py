"""API scoping tests: /api/net/{network}/..., принуждение сети для admin, серверные 403.

плана Multi-network + RBAC.
Хранилище — SQLite (единственное): изоляция через NEBULA_MANAGER_DATA_DIR в tmp.
Фикстура iso сидирует default-сеть в БД (net-name "default-net") — как раньше
её создавал YAML-артефакт конфиг-пути; боевые данные не трогаются.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

import config.security as sec
from api import repository
from main import app


@pytest.fixture
def iso(tmp_path, monkeypatch):
    """Изолированное окружение: БД сетей в tmp, auth включена; default-сеть сидируется."""
    monkeypatch.setenv("NEBULA_MANAGER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("NEBULA_MANAGER_TEST_MODE", raising=False)
    monkeypatch.setattr(sec, "API_TOKEN", "super-secret-token")
    monkeypatch.setenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0")
    repository.upsert_network("default", {"net-name": "default-net", "hosts": {}, "lighthouse": {}, "blocklist": []})
    return {"data_dir": tmp_path}


@pytest.fixture
def client():
    return TestClient(app)


SUPER = {"x-api-token": "super-secret-token"}


def _office_config(net_name="office-net"):
    return {
        "net-name": net_name,
        "dev": "nebula1",
        "lighthouse": {
            "lh-office": {
                "groups": "home",
                "nebula_ip": {"ipv4": "192.168.20.101/24"},
                "ip_suffix": 101,
                "port": "4242",
                "am_lighthouse": True,
            }
        },
        "hosts": {},
        "blocklist": [],
    }


# ── /api/net/{network}/... — скоупинг для супер-админа ──


def test_net_prefix_super_scoped_config(client, iso):
    # Супер-админ создаёт сеть office и пишет в неё через /api/net/office/config
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    r = client.post("/api/net/office/config", headers=SUPER, json=_office_config())
    assert r.status_code == 200
    # Записано в БД под именем сети office, а не в default
    data = repository.get_network_dict("office")
    assert data is not None
    assert data["net-name"] == "office-net"
    # Боевой default-конфиг не тронут
    default_data = repository.get_network_dict("default")
    assert default_data["net-name"] == "default-net"
    # Чтение через префикс отдаёт конфиг сети
    r = client.get("/api/net/office/config", headers=SUPER)
    assert r.status_code == 200
    assert r.json()["net-name"] == "office-net"
    # Старый путь у супер-админа → default
    r = client.get("/api/config", headers=SUPER)
    assert r.status_code == 200
    assert r.json()["net-name"] == "default-net"


def test_net_prefix_invalid_name_400(client, iso):
    r = client.get("/api/net/BAD.NET/config", headers=SUPER)
    assert r.status_code == 400
    r = client.get("/api/net/" + "x" * 65 + "/config", headers=SUPER)
    assert r.status_code == 400


def test_net_prefix_sync_handler_threadpool_scoping(client, iso):
    # GET /api/map/export — синхронный хендлер (threadpool): ContextVar должен дойти
    repository.upsert_network("office", _office_config())
    r = client.get("/api/net/office/map/export", headers=SUPER)
    assert r.status_code == 200
    body = r.json()
    labels = [n["label"] for n in body["nodes"]]
    assert "lh-office" in labels
    # Старый путь → default (пустая сеть: lighthouse {} → load_config None → пустая карта)
    r = client.get("/api/map/export", headers=SUPER)
    assert r.status_code == 200
    assert r.json()["nodes"] == []


def test_admin_old_paths_forced_to_own_network(client, iso):
    net_token = sec.issue_token("office")
    H = {"x-api-token": net_token}
    # Админ пишет конфиг через старый путь → попадает в БД под сетью office
    r = client.post("/api/config", headers=H, json=_office_config())
    assert r.status_code == 200
    data = repository.get_network_dict("office")
    assert data is not None
    assert data["net-name"] == "office-net"
    # Боевой default-конфиг НЕ тронут
    default_data = repository.get_network_dict("default")
    assert default_data["net-name"] == "default-net"
    # Чтение старого пути → его сеть
    r = client.get("/api/config", headers=H)
    assert r.status_code == 200
    assert r.json()["net-name"] == "office-net"


def test_admin_foreign_network_path_403(client, iso):
    client.post("/api/networks", headers=SUPER, json={"name": "office"})
    client.post("/api/networks", headers=SUPER, json={"name": "guest"})
    net_token = sec.issue_token("office")
    H = {"x-api-token": net_token}
    # Своя сеть через префикс — доступна
    assert client.get("/api/net/office/config", headers=H).status_code == 200
    # Чужая сеть — 403
    assert client.get("/api/net/guest/config", headers=H).status_code == 403
    # default чужая админу сети — 403
    assert client.get("/api/net/default/config", headers=H).status_code == 403


def test_admin_server_endpoints_403(client, iso):
    net_token = sec.issue_token("office")
    H = {"x-api-token": net_token}
    server_endpoints = [
        ("post", "/api/env/set", {"key": "ALLOW_SHUTDOWN", "value": "true"}),
        ("post", "/api/backup/create", None),
        ("get", "/api/ansible-inventory", None),
        ("get", "/api/ansible-inventory/download", None),
        ("post", "/api/shutdown", None),
        ("get", "/api/shutdown-status", None),
        ("post", "/api/auth/rotate", None),
        ("get", "/api/tokens", None),
        ("post", "/api/tokens", {"network": "office"}),
        ("delete", "/api/tokens/deadbeef", None),
    ]
    for method, path, body in server_endpoints:
        if method == "get":
            r = client.get(path, headers=H)
        elif method == "post":
            r = client.post(path, headers=H, json=body)
        else:
            r = client.delete(path, headers=H)
        assert r.status_code == 403, f"{method} {path} → {r.status_code}"


def test_admin_env_set_403_even_with_allow_edit(client, iso, monkeypatch):
    # ALLOW_ENV_EDIT=true не даёт админу сети прав на серверный /api/env/set
    monkeypatch.setenv("ALLOW_ENV_EDIT", "true")
    net_token = sec.issue_token("office")
    r = client.post("/api/env/set", headers={"x-api-token": net_token}, json={"key": "ALLOW_SHUTDOWN", "value": "true"})
    assert r.status_code == 403


# ── Backward compatibility ──


def test_super_old_paths_unchanged(client, iso):
    # Супер-админ со старыми путями работает как раньше (сеть default)
    assert client.get("/api/config", headers=SUPER).status_code == 200
    assert client.get("/api/networks", headers=SUPER).status_code == 200
    assert client.get("/api/map/export", headers=SUPER).status_code == 200


def test_unauthenticated_401(client, iso):
    assert client.get("/api/config").status_code == 401
    assert client.get("/api/net/office/config").status_code == 401
