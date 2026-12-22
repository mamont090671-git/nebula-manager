"""Якорь настройки «маяк для новых сетей» (P2 плана сводной карты).

Проверяет: RBAC /api/settings (супер-админ / 403 админу сети), валидацию
имени маяка, привязку НОВЫХ сетей к выбранному маяку (public_ip/ssh из
него + bound_lighthouse в конфиге), фолбэк на авто-деривацию при пустой
настройке или удалённом маяке, НЕПЕРЕПРИВЯЗКУ существующих сетей.

Auth включена (TEST_MODE выключен в фикстуре) — RBAC-путь проверяется
настоящим токеном сети, а не super-веткой TEST_MODE.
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
    """Изолированная БД + auth включена; default с ДВУМЯ маяками на разных IP."""
    monkeypatch.setenv("NEBULA_MANAGER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("NEBULA_MANAGER_TEST_MODE", raising=False)
    monkeypatch.setattr(sec, "API_TOKEN", "super-secret-token")
    monkeypatch.setenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0")
    repository.upsert_network(
        "default",
        {
            "net-name": "test",
            "hosts": {},
            "blocklist": [],
            "lighthouse": {
                "RU": {
                    "am_lighthouse": True,
                    "nebula_ip": {"ipv4": "192.168.10.101/24"},
                    "base_ipv4": "192.168.10.0",
                    "public_ip": "203.0.113.10",
                    "ssh_target": "root@203.0.113.10",
                    "port": "4242",
                    "ip_suffix": 101,
                },
                "lh-2": {
                    "am_lighthouse": True,
                    "nebula_ip": {"ipv4": "192.168.10.102/24"},
                    "public_ip": "203.0.113.11",
                    "ssh_target": "admin@203.0.113.11",
                    "port": "4243",
                    "ip_suffix": 102,
                },
            },
        },
    )
    return {"data_dir": tmp_path}


@pytest.fixture
def client():
    return TestClient(app)


SUPER = {"x-api-token": "super-secret-token"}


# ── RBAC /api/settings ──


def test_settings_get_super_ok(client, iso):
    r = client.get("/api/settings", headers=SUPER)
    assert r.status_code == 200
    body = r.json()
    assert body["new_net_lighthouse"] == ""
    names = [lh["name"] for lh in body["lighthouses"]]
    assert names == ["RU", "lh-2"]
    ru = next(lh for lh in body["lighthouses"] if lh["name"] == "RU")
    assert ru["public_ip"] == "203.0.113.10"


def test_settings_network_admin_403(client, iso):
    net_token = sec.issue_token("office")
    r = client.get("/api/settings", headers={"x-api-token": net_token})
    assert r.status_code == 403
    r = client.post("/api/settings", headers={"x-api-token": net_token}, json={"new_net_lighthouse": "RU"})
    assert r.status_code == 403


def test_settings_unauthenticated_401(client, iso):
    assert client.get("/api/settings").status_code == 401


# ── валидация POST /api/settings ──


def test_settings_post_unknown_lighthouse_400(client, iso):
    r = client.post("/api/settings", headers=SUPER, json={"new_net_lighthouse": "no-such-lh"})
    assert r.status_code == 400


def test_settings_post_unknown_key_rejected(client, iso):
    # Whitelist SETTING_KEYS: неизвестные ключи тела отклоняются, настройка не применяется
    r = client.post("/api/settings", headers=SUPER, json={"new_net_lighthouse": "lh-2", "bogus": "x"})
    assert r.status_code == 400
    assert client.get("/api/settings", headers=SUPER).json()["new_net_lighthouse"] == ""


def test_settings_post_roundtrip_and_reset(client, iso):
    r = client.post("/api/settings", headers=SUPER, json={"new_net_lighthouse": "lh-2"})
    assert r.status_code == 200
    assert client.get("/api/settings", headers=SUPER).json()["new_net_lighthouse"] == "lh-2"
    # Пустая строка — сброс настройки
    r = client.post("/api/settings", headers=SUPER, json={"new_net_lighthouse": ""})
    assert r.status_code == 200
    assert client.get("/api/settings", headers=SUPER).json()["new_net_lighthouse"] == ""


# ── привязка НОВЫХ сетей к выбранному маяку ──


def test_create_network_binds_to_selected_lighthouse(client, iso):
    assert client.post("/api/settings", headers=SUPER, json={"new_net_lighthouse": "lh-2"}).status_code == 200
    assert client.post("/api/networks", headers=SUPER, json={"name": "net-a"}).status_code == 200
    cfg = repository.get_network_dict("net-a")
    lh = cfg["lighthouse"]["net-a"]
    # public_ip и ssh — ИЗ выбранного маяка (lh-2), не из первого (RU)
    assert lh["public_ip"] == "203.0.113.11"
    assert lh["ssh_target"] == "admin@203.0.113.11"
    assert cfg["bound_lighthouse"] == "lh-2"


def test_create_network_without_setting_auto_derives(client, iso):
    # Настройка не задана — прежнее поведение: маяк из первого public_ip в default
    assert client.post("/api/networks", headers=SUPER, json={"name": "net-b"}).status_code == 200
    cfg = repository.get_network_dict("net-b")
    lh = cfg["lighthouse"]["net-b"]
    assert lh["public_ip"] == "203.0.113.10"
    assert lh["ssh_target"] == "root@203.0.113.10"
    assert cfg["bound_lighthouse"] == "RU"


def test_existing_networks_not_rebound(client, iso):
    assert client.post("/api/settings", headers=SUPER, json={"new_net_lighthouse": "lh-2"}).status_code == 200
    assert client.post("/api/networks", headers=SUPER, json={"name": "net-a"}).status_code == 200
    # Смена настройки действует ТОЛЬКО на новые сети: net-c привяжется к RU,
    # а уже созданная net-a остаётся привязанной к lh-2 (перепривязки НЕТ)
    assert client.post("/api/settings", headers=SUPER, json={"new_net_lighthouse": "RU"}).status_code == 200
    assert client.post("/api/networks", headers=SUPER, json={"name": "net-c"}).status_code == 200
    assert repository.get_network_dict("net-a")["bound_lighthouse"] == "lh-2"
    assert repository.get_network_dict("net-c")["bound_lighthouse"] == "RU"


def test_deleted_lighthouse_setting_falls_back_to_auto(client, iso):
    assert client.post("/api/settings", headers=SUPER, json={"new_net_lighthouse": "lh-2"}).status_code == 200
    # маяк lh-2 удалён из сети супер-админа — настройка устарела
    cfg = repository.get_network_dict("default")
    del cfg["lighthouse"]["lh-2"]
    repository.upsert_network("default", cfg)
    assert client.post("/api/networks", headers=SUPER, json={"name": "net-d"}).status_code == 200
    new_cfg = repository.get_network_dict("net-d")
    lh = new_cfg["lighthouse"]["net-d"]
    # фолбэк: авто-деривация (первый маяк с public_ip = RU)
    assert lh["public_ip"] == "203.0.113.10"
    assert new_cfg["bound_lighthouse"] == "RU"


# ── UI-обвязка (якорь разметки/скриптов) ──


def test_lh_field_ui_wiring():
    from pathlib import Path

    public = Path(__file__).resolve().parent.parent / "public"
    html = (public / "index.html").read_text(encoding="utf-8")
    js = (public / "app.js").read_text(encoding="utf-8")
    # поле в модалке настроек (английская подпись, скрыто по дефолту)
    assert 'id="ns-lh-field"' in html
    assert 'id="ns-lh-new"' in html
    assert "Lighthouse for new networks" in html
    # app.js: серверный префикс (без /api/net/ скоупинга) + чтение/запись настройки
    assert "'/api/settings'" in js
    assert "new_net_lighthouse" in js
