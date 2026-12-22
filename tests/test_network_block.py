"""Якорь блокировки/разблокировки сетей админов (P3 плана сводной карты).

Проверяет: RBAC (только супер-админ; default — 409; неизвестная сеть — 404),
команду управления сервисом на маяке (systemctl stop/start nebula-<имя>.service
по ssh при заданном ssh_target, локально иначе), флаг blocked в конфиге сети
(переживает «рестарт» — лежит в БД), список blocked в GET /api/networks и
обработку ошибок сервиса (502 при сбое, not-found: block — флаг ставим,
unblock — 409 «сначала задеплойте»).

Auth включена (TEST_MODE выключен) — RBAC проверяется настоящим токеном сети.
subprocess.run мокается: реальные systemctl/ssh в тестах НЕ выполняются.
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
    """Изолированная БД + auth включена; default с маяком RU (ssh_target задан)."""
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


def _mk_office(client) -> None:
    """Создать сеть office (маяк-заглушка наследует ssh_target маяка RU)."""
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200


class FakeRun:
    """Записывает команды subprocess.run и отдаёт заданный (rc, stderr)."""

    def __init__(self, rc=0, stderr=""):
        self.rc = rc
        self.stderr = stderr
        self.cmds = []

    def __call__(self, cmd, **kwargs):
        self.cmds.append(list(cmd))

        class R:
            returncode = self.rc
            stderr = self.stderr

        return R()


# ── команда управления сервисом ──


def test_block_stops_service_via_ssh(client, iso):
    _mk_office(client)
    fake = FakeRun(rc=0)
    with patch("subprocess.run", side_effect=fake):
        r = client.post("/api/networks/office/block", headers=SUPER)
    assert r.status_code == 200
    body = r.json()
    assert body == {"ok": True, "name": "office", "blocked": True, "service": "stopped"}
    # ssh на маяк сети (ssh_target унаследован от RU) + systemctl stop
    assert len(fake.cmds) == 1
    cmd = fake.cmds[0]
    assert cmd[0] == "ssh"
    assert "root@203.0.113.10" in cmd
    assert cmd[-1] == "systemctl stop nebula-office.service"


def test_block_local_when_no_ssh_target(client, iso):
    # маяк в default БЕЗ public_ip/ssh_target → у новой сети ssh_target пуст →
    # systemctl выполняется ЛОКАЛЬНО (маяк = машина менеджера)
    cfg = repository.get_network_dict("default")
    del cfg["lighthouse"]["RU"]["public_ip"]
    del cfg["lighthouse"]["RU"]["ssh_target"]
    repository.upsert_network("default", cfg)
    _mk_office(client)
    fake = FakeRun(rc=0)
    with patch("subprocess.run", side_effect=fake):
        r = client.post("/api/networks/office/block", headers=SUPER)
    assert r.status_code == 200
    assert fake.cmds == [["systemctl", "stop", "nebula-office.service"]]


def test_unblock_starts_service_and_clears_flag(client, iso):
    _mk_office(client)
    ok = FakeRun(rc=0)
    with patch("subprocess.run", side_effect=ok):
        assert client.post("/api/networks/office/block", headers=SUPER).status_code == 200
    start = FakeRun(rc=0)
    with patch("subprocess.run", side_effect=start):
        r = client.post("/api/networks/office/unblock", headers=SUPER)
    assert r.status_code == 200
    assert r.json() == {"ok": True, "name": "office", "blocked": False, "service": "started"}
    assert start.cmds[0][-1] == "systemctl start nebula-office.service"
    assert not repository.get_network_dict("office").get("blocked")


# ── RBAC и коды ошибок ──


def test_block_network_admin_403(client, iso):
    _mk_office(client)
    net_token = sec.issue_token("office")
    r = client.post("/api/networks/office/block", headers={"x-api-token": net_token})
    assert r.status_code == 403
    r = client.post("/api/networks/office/unblock", headers={"x-api-token": net_token})
    assert r.status_code == 403


def test_block_unauthenticated_401(client, iso):
    assert client.post("/api/networks/office/block").status_code == 401


def test_block_default_409(client, iso):
    r = client.post("/api/networks/default/block", headers=SUPER)
    assert r.status_code == 409
    r = client.post("/api/networks/default/unblock", headers=SUPER)
    assert r.status_code == 409


def test_block_unknown_network_404(client, iso):
    r = client.post("/api/networks/no-such/block", headers=SUPER)
    assert r.status_code == 404
    r = client.post("/api/networks/no-such/unblock", headers=SUPER)
    assert r.status_code == 404


# ── сбои сервиса ──


def test_block_service_failure_502_flag_not_set(client, iso):
    _mk_office(client)
    fail = FakeRun(rc=1, stderr="access denied")
    with patch("subprocess.run", side_effect=fail):
        r = client.post("/api/networks/office/block", headers=SUPER)
    assert r.status_code == 502
    assert not repository.get_network_dict("office").get("blocked")


def test_block_unit_not_found_still_marks_blocked(client, iso):
    # сервиса нет = сеть уже не работает: блокировка достигнута, флаг ставим
    _mk_office(client)
    nf = FakeRun(rc=1, stderr="Unit nebula-office.service not found.")
    with patch("subprocess.run", side_effect=nf):
        r = client.post("/api/networks/office/block", headers=SUPER)
    assert r.status_code == 200
    assert r.json()["service"] == "absent"
    assert repository.get_network_dict("office").get("blocked") is True


def test_unblock_unit_not_found_409(client, iso):
    _mk_office(client)
    nf = FakeRun(rc=1, stderr="Unit nebula-office.service not found.")
    with patch("subprocess.run", side_effect=nf):
        r = client.post("/api/networks/office/unblock", headers=SUPER)
    assert r.status_code == 409
    assert not repository.get_network_dict("office").get("blocked")


# ── флаг blocked: БД + список в GET /api/networks ──


def test_blocked_flag_persists_in_db(client, iso):
    _mk_office(client)
    ok = FakeRun(rc=0)
    with patch("subprocess.run", side_effect=ok):
        assert client.post("/api/networks/office/block", headers=SUPER).status_code == 200
    # флаг лежит в конфиге сети (БД) — «рестарт» процесса его не теряет
    assert repository.get_network_dict("office")["blocked"] is True


def test_get_networks_lists_blocked(client, iso):
    _mk_office(client)
    ok = FakeRun(rc=0)
    with patch("subprocess.run", side_effect=ok):
        assert client.post("/api/networks/office/block", headers=SUPER).status_code == 200
    d = client.get("/api/networks", headers=SUPER).json()
    assert d["blocked"] == ["office"]
    # net_names по-прежнему работает (конфиг читается в том же цикле)
    assert d["net_names"]["office"] == "office"


# ── UI-обвязка (якорь скриптов) ──


def test_block_ui_wiring():
    from pathlib import Path

    js = (Path(__file__).resolve().parent.parent / "public" / "app.js").read_text(encoding="utf-8")
    assert "async function blockNetwork(" in js
    assert "async function unblockNetwork(" in js
    assert "BLOCKED_NETS" in js
    assert "/block'" in js and "/unblock'" in js
    # кнопки строк модалки Networks стилизованы (без нативных стилей браузера)
    html = (Path(__file__).resolve().parent.parent / "public" / "index.html").read_text(encoding="utf-8")
    assert "#net-modal-list button" in html
