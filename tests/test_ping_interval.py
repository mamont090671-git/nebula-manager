"""Тесты настройки «интервал пинга» (ping_interval).

Проверяет: RBAC /api/settings (супер-админ / 403 админу сети), валидацию
диапазона (5000-300000 мс), дефолт 30000 при пустом значении.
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
    """Изолированная БД + auth включена."""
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
            },
        },
    )
    return {"data_dir": tmp_path}


@pytest.fixture
def client():
    return TestClient(app)


SUPER = {"x-api-token": "super-secret-token"}


# ── RBAC /api/settings ──


def test_ping_interval_get_super_ok(client, iso):
    """GET /api/settings — супер-админ получает ping_interval (дефолт 30000)."""
    r = client.get("/api/settings", headers=SUPER)
    assert r.status_code == 200
    body = r.json()
    assert body["ping_interval"] == "30000"


def test_ping_interval_network_admin_403(client, iso):
    """GET /api/settings — админ сети получает 403."""
    net_token = sec.issue_token("office")
    r = client.get("/api/settings", headers={"x-api-token": net_token})
    assert r.status_code == 403


# ── Валидация ping_interval ──


def test_ping_interval_save_valid(client, iso):
    """POST /api/settings — валидное значение сохраняется."""
    r = client.post(
        "/api/settings",
        headers=SUPER,
        json={"ping_interval": "60000"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ping_interval"] == "60000"

    # Проверяем чтение
    r2 = client.get("/api/settings", headers=SUPER)
    assert r2.json()["ping_interval"] == "60000"


def test_ping_interval_save_min_boundary(client, iso):
    """POST /api/settings — минимальная граница (5000) принимается."""
    r = client.post(
        "/api/settings",
        headers=SUPER,
        json={"ping_interval": "5000"},
    )
    assert r.status_code == 200
    assert r.json()["ping_interval"] == "5000"


def test_ping_interval_save_max_boundary(client, iso):
    """POST /api/settings — максимальная граница (300000) принимается."""
    r = client.post(
        "/api/settings",
        headers=SUPER,
        json={"ping_interval": "300000"},
    )
    assert r.status_code == 200
    assert r.json()["ping_interval"] == "300000"


def test_ping_interval_save_below_min(client, iso):
    """POST /api/settings — значение меньше 5000 отклоняется."""
    r = client.post(
        "/api/settings",
        headers=SUPER,
        json={"ping_interval": "4999"},
    )
    assert r.status_code == 400
    assert "5000-300000" in r.json()["detail"]


def test_ping_interval_save_above_max(client, iso):
    """POST /api/settings — значение больше 300000 отклоняется."""
    r = client.post(
        "/api/settings",
        headers=SUPER,
        json={"ping_interval": "300001"},
    )
    assert r.status_code == 400
    assert "5000-300000" in r.json()["detail"]


def test_ping_interval_save_not_a_number(client, iso):
    """POST /api/settings — нечисловое значение отклоняется."""
    r = client.post(
        "/api/settings",
        headers=SUPER,
        json={"ping_interval": "abc"},
    )
    assert r.status_code == 400
    assert "числом" in r.json()["detail"]


def test_ping_interval_save_empty_resets_to_default(client, iso):
    """POST /api/settings — пустая строка сбрасывает к дефолту 30000."""
    # Сначала сохраняем валидное значение
    client.post(
        "/api/settings",
        headers=SUPER,
        json={"ping_interval": "60000"},
    )
    # Затем сбрасываем
    r = client.post(
        "/api/settings",
        headers=SUPER,
        json={"ping_interval": ""},
    )
    assert r.status_code == 200
    assert r.json()["ping_interval"] == "30000"

    # Проверяем чтение
    r2 = client.get("/api/settings", headers=SUPER)
    assert r2.json()["ping_interval"] == "30000"


def test_ping_interval_save_with_lighthouse(client, iso):
    """POST /api/settings — simultaneous save of ping_interval and new_net_lighthouse."""
    r = client.post(
        "/api/settings",
        headers=SUPER,
        json={
            "new_net_lighthouse": "RU",
            "ping_interval": "45000",
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["new_net_lighthouse"] == "RU"
    assert body["ping_interval"] == "45000"

    # Проверяем чтение
    r2 = client.get("/api/settings", headers=SUPER)
    assert r2.json()["new_net_lighthouse"] == "RU"
    assert r2.json()["ping_interval"] == "45000"
