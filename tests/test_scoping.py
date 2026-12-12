"""API scoping tests: /api/net/{network}/..., принуждение сети для admin, серверные 403.

Фаза 3 плана Multi-network + RBAC (2026-12-11).
Все файловые операции изолированы через monkeypatch (tmp_path) — боевые каталоги не трогаются.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
import yaml
from fastapi.testclient import TestClient

import config.security as sec
from api import shared
from main import app


@pytest.fixture
def iso(tmp_path, monkeypatch):
    """Изолированное окружение: networks/, tokens.yaml, CONFIG_PATH в tmp; auth включена."""
    networks_dir = tmp_path / "networks"
    tokens_path = tmp_path / "tokens.yaml"
    config_path = tmp_path / "config-nebula.yaml"
    config_path.write_text(yaml.safe_dump({"net-name": "default-net", "hosts": {}, "lighthouse": {}, "blocklist": []}))

    monkeypatch.setattr(shared, "NETWORKS_DIR", networks_dir)
    monkeypatch.setattr(shared, "CONFIG_PATH", config_path)
    monkeypatch.setenv("NEBULA_MANAGER_TOKENS_PATH", str(tokens_path))
    monkeypatch.delenv("NEBULA_MANAGER_TEST_MODE", raising=False)
    monkeypatch.setattr(sec, "API_TOKEN", "super-secret-token")
    monkeypatch.setenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0")
    return {"networks_dir": networks_dir, "tokens_path": tokens_path, "config_path": config_path}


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
    # Записано в networks/office.yaml, а не в config-nebula.yaml
    office_path = iso["networks_dir"] / "office.yaml"
    assert office_path.exists()
    data = yaml.safe_load(office_path.read_text())
    assert data["net-name"] == "office-net"
    # Боевой default-конфиг не тронут
    default_data = yaml.safe_load(iso["config_path"].read_text())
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
    networks_dir = iso["networks_dir"]
    networks_dir.mkdir(parents=True, exist_ok=True)
    (networks_dir / "office.yaml").write_text(yaml.safe_dump(_office_config()))
    r = client.get("/api/net/office/map/export", headers=SUPER)
    assert r.status_code == 200
    body = r.json()
    labels = [n["label"] for n in body["nodes"]]
    assert "lh-office" in labels
    # Старый путь → default (пустая сеть)
    r = client.get("/api/map/export", headers=SUPER)
    assert r.status_code == 200
    assert r.json()["nodes"] == []


# ── Принуждение сети для админа сети (D5) ──


def test_admin_old_paths_forced_to_own_network(client, iso):
    net_token = sec.issue_token("office")
    H = {"x-api-token": net_token}
    # Админ пишет конфиг через старый путь → попадает в networks/office.yaml
    r = client.post("/api/config", headers=H, json=_office_config())
    assert r.status_code == 200
    office_path = iso["networks_dir"] / "office.yaml"
    assert office_path.exists()
    data = yaml.safe_load(office_path.read_text())
    assert data["net-name"] == "office-net"
    # Боевой default-конфиг НЕ тронут
    default_data = yaml.safe_load(iso["config_path"].read_text())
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


# ── Backup per-network ──


def test_backup_per_network(client, iso):
    # Вторая запись конфига сети создаёт <имя>.yaml.bak рядом с конфигом сети
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert client.post("/api/net/office/config", headers=SUPER, json=_office_config()).status_code == 200
    assert client.post("/api/net/office/config", headers=SUPER, json=_office_config("office-net-2")).status_code == 200
    bak = iso["networks_dir"] / "office.yaml.bak"
    assert bak.exists()
    data = yaml.safe_load(bak.read_text())
    assert data["net-name"] == "office-net"
