"""Якорь сводной карты супер-админа (P1 плана сводной карты).

Проверяет: GET /api/map/export-all — RBAC (супер-админ / 403 админу сети /
401 без токена), форму ответа (полноценная карта СВОЕЙ сети default + список
сетей админов), данные карточки (отображаемое имя, диапазон адресов из
собственного маяка-заглушки, привязанный маяк bound_lighthouse — авто и
выбранный в настройке, число узлов, флаг blocked) и UI-обвязку карточек.
"""

import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

import config.security as sec
from api import repository
from main import app


@pytest.fixture
def iso(tmp_path, monkeypatch):
    """Изолированная БД + auth; default с ДВУМЯ маяками (RU, lh-2)."""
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


def _mk_office(client) -> None:
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200


# ── RBAC ──


def test_export_all_super_ok(client, iso):
    _mk_office(client)
    r = client.get("/api/map/export-all", headers=SUPER)
    assert r.status_code == 200


def test_export_all_network_admin_403(client, iso):
    _mk_office(client)
    net_token = sec.issue_token("office")
    assert client.get("/api/map/export-all", headers={"x-api-token": net_token}).status_code == 403


def test_export_all_unauthenticated_401(client, iso):
    assert client.get("/api/map/export-all").status_code == 401


# ── форма ответа и данные карточки ──


def test_export_all_shape_and_card_fields(client, iso):
    _mk_office(client)
    body = client.get("/api/map/export-all", headers=SUPER).json()
    # своя сеть — полноценная карта (узлы default: маяк RU)
    own_labels = [n["label"] for n in body["network"]["nodes"]]
    assert "RU" in own_labels
    assert any(n["is_lh"] for n in body["network"]["nodes"])
    # сети админов — карточки
    assert len(body["admin_networks"]) == 1
    card = body["admin_networks"][0]
    assert card["name"] == "office"
    assert card["net_name"] == "office"
    # диапазон адресов — из собственного маяка-заглушки (авто-деривация от якоря RU)
    assert card["subnet"] == "192.168.11.0/24"
    # привязанный маяк (авто-деривация → первый маяк с public_ip в default)
    assert card["lighthouse"] == "RU"
    assert card["nodes"] == 0
    assert card["blocked"] is False


def test_export_all_card_selected_lighthouse(client, iso):
    # настройка «маяк для новых сетей» → карточка показывает ВЫБРАННЫЙ маяк
    assert client.post("/api/settings", headers=SUPER, json={"new_net_lighthouse": "lh-2"}).status_code == 200
    _mk_office(client)
    card = client.get("/api/map/export-all", headers=SUPER).json()["admin_networks"][0]
    assert card["lighthouse"] == "lh-2"
    # диапазон адресов — по-прежнему авто-деривация от якоря (не зависит от выбора маяка)
    assert card["subnet"] == "192.168.11.0/24"


def test_export_all_card_blocked_flag(client, iso):
    _mk_office(client)

    class OkRun:
        def __call__(self, cmd, **kwargs):
            class R:
                returncode = 0
                stderr = ""

            return R()

    with patch("subprocess.run", side_effect=OkRun()):
        assert client.post("/api/networks/office/block", headers=SUPER).status_code == 200
    card = client.get("/api/map/export-all", headers=SUPER).json()["admin_networks"][0]
    assert card["blocked"] is True


def test_export_all_excludes_default(client, iso):
    body = client.get("/api/map/export-all", headers=SUPER).json()
    names = [c["name"] for c in body["admin_networks"]]
    assert "default" not in names
    assert names == []


# ── UI-обвязка (якорь разметки/скриптов) ──


def test_summary_map_ui_wiring():
    from pathlib import Path

    public = Path(__file__).resolve().parent.parent / "public"
    html = (public / "index.html").read_text(encoding="utf-8")
    js = (public / "app.js").read_text(encoding="utf-8")
    # CSS карточек сети
    assert ".net-card" in html
    assert "nc-blocked-mark" in html
    # app.js: сводный режим, карточки, позиции в localStorage
    assert "/api/map/export-all" in js
    assert "function renderNetCards(" in js
    assert "nm-net-card-pos" in js
    assert "SUMMARY_NETS" in js
    # на карточке — кнопка Delete (существующая deleteNetwork с confirm-модалкой)
    assert "nc-del" in js
    assert "deleteNetwork(" in js


def test_create_network_refreshes_map():
    """Карточка новой сети появляется на карте СРАЗУ: createNetwork после
    успеха перезагружает карту (loadMap), а не только модалку/вкладки."""
    from pathlib import Path

    js = (Path(__file__).resolve().parent.parent / "public" / "app.js").read_text(encoding="utf-8")
    start = js.index("async function createNetwork(")
    end = js.index("async function deleteNetwork(")
    assert "loadMap()" in js[start:end]
