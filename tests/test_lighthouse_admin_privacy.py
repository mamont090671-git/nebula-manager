"""Якорь: маяк — чёрный ящик для админа сети.

Админ сети: (1) НЕ видит public_ip / ssh_target / ip_local маяка ни в карте
(/api/map/export), ни в конфиге (/api/config), ни в ответах пинга (/api/ping)
— публичный адрес маяка скрыт; (2) может только пинговать маяк по
nebula-адресу. Супер-админ видит все поля маяка.

Ранее дыра: /api/map/export и /api/config отдавали админу ssh_target маяка
(root@<публичный-IP>) и public_ip, а /api/ping раскрывал публичный адрес
маяка ключами результата.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

import config.security as sec
from api import repository
from api.ping import collect_ping_targets
from main import app

# Чувствительные поля маяка, которые админ не должен видеть
_SENSITIVE = ("ssh_target", "public_ip", "ip_local", "ip_public")


@pytest.fixture
def iso(tmp_path, monkeypatch):
    """Изолированная БД + auth; default с маяком RU (все поля), сеть office
    с маяком, у которого заданы ВСЕ чувствительные поля."""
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
                    "public_ip": "203.0.113.10",
                    "ssh_target": "root@203.0.113.10",
                    "ip_local": "192.168.1.50",
                    "port": "4242",
                },
            },
        },
    )
    repository.upsert_network(
        "office",
        {
            "net-name": "office",
            "hosts": {},
            "blocklist": [],
            "lighthouse": {
                "office": {
                    "am_lighthouse": True,
                    "nebula_ip": {"ipv4": "192.168.11.101/24"},
                    "public_ip": "203.0.113.10",
                    "ssh_target": "root@203.0.113.10",
                    "ip_local": "192.168.1.50",
                    "port": "4243",
                },
            },
        },
    )
    return {"data_dir": tmp_path}


@pytest.fixture
def client():
    return TestClient(app)


SUPER = {"x-api-token": "super-secret-token"}


def _admin_headers() -> dict:
    return {"x-api-token": sec.issue_token("office")}


def _lh_node(nodes: list, label: str) -> dict:
    return next(n for n in nodes if n["label"] == label)


# ── /api/map/export: маяк админу пуст, супер-админу полный ──


def test_export_admin_lighthouse_sensitive_blank(client, iso):
    body = client.get("/api/map/export", headers=_admin_headers()).json()
    lh = _lh_node(body["nodes"], "office")
    assert lh["is_lh"] is True
    for key in ("ssh_target", "ip_public", "ip_local"):
        assert lh.get(key, "") == "", f"админ видит {key} маяка"
    # nebula-адрес маяка админу виден (по нему пинг) — не чувствительный
    assert lh["ip_nebula"] == "192.168.11.101/24"


def test_export_super_lighthouse_full(client, iso):
    body = client.get("/api/map/export", headers=SUPER).json()
    lh = _lh_node(body["nodes"], "RU")
    assert lh["ssh_target"] == "root@203.0.113.10"
    assert lh["ip_public"] == "203.0.113.10"
    assert lh["ip_local"] == "192.168.1.50"


# ── /api/config: секция lighthouse админу очищена ──


def test_config_admin_lighthouse_sensitive_blank(client, iso):
    body = client.get("/api/config", headers=_admin_headers()).json()
    entry = body["lighthouse"]["office"]
    for key in ("ssh_target", "public_ip", "ip_local"):
        assert entry.get(key, "") == "", f"админ видит {key} маяка в конфиге"
    # nebula IP и порт сохранены (нужны фронту)
    assert entry["nebula_ip"]["ipv4"] == "192.168.11.101/24"
    assert entry["port"] == "4243"


def test_config_super_lighthouse_full(client, iso):
    body = client.get("/api/config", headers=SUPER).json()
    entry = body["lighthouse"]["RU"]
    assert entry["ssh_target"] == "root@203.0.113.10"
    assert entry["public_ip"] == "203.0.113.10"
    assert entry["ip_local"] == "192.168.1.50"


# ── /api/config/export: YAML админу без чувствительных полей маяка ──


def test_config_export_admin_lighthouse_sensitive_blank(client, iso):
    resp = client.get("/api/config/export", headers=_admin_headers())
    assert resp.status_code == 200
    text = resp.text
    # публичный адрес и SSH-цель машины супер-админа в дампе админа сети отсутствуют
    assert "root@203.0.113.10" not in text
    assert "203.0.113.10" not in text
    assert "192.168.1.50" not in text
    # сам экспорт существует; nebula-адрес маяка виден (по нему пинг)
    assert "192.168.11.101" in text


def test_config_export_super_lighthouse_full(client, iso):
    resp = client.get("/api/config/export", headers=SUPER)
    assert resp.status_code == 200
    text = resp.text
    # супер-админу даётся полный дамп (маскировка только для роли network)
    assert "root@203.0.113.10" in text
    assert "203.0.113.10" in text


# ── /api/ping: цели маяка для админа — только nebula ──


def _ping_config() -> dict:
    return {
        "lighthouse": {
            "office": {
                "nebula_ip": {"ipv4": "192.168.11.101/24", "ipv6": "fd00::101/64"},
                "public_ip": "203.0.113.10",
                "ip_local": "192.168.1.50",
            },
        },
        "hosts": {
            "node-a": {
                "nebula_ip": {"ipv4": "192.168.11.102/24"},
                "public_ip": "203.0.113.99",
                "ip_local": "192.168.1.51",
            },
        },
    }


def test_ping_targets_admin_lighthouse_nebula_only():
    targets = collect_ping_targets(_ping_config(), is_admin=True)
    # маяк: только nebula-адреса
    assert "192.168.11.101" in targets
    assert "fd00::101" in targets
    assert "203.0.113.10" not in targets  # публичный адрес маяка скрыт
    assert "192.168.1.50" not in targets  # локальный адрес маяка скрыт
    # хосты админа — без ограничений
    assert "192.168.11.102" in targets
    assert "203.0.113.99" in targets
    assert "192.168.1.51" in targets


def test_ping_targets_super_all():
    targets = collect_ping_targets(_ping_config(), is_admin=False)
    assert "203.0.113.10" in targets
    assert "192.168.1.50" in targets
    assert "192.168.11.101" in targets
