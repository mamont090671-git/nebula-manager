"""State-machine ротации CA: prepare → trust → certs → finish.

Якорь двух классов багов (api/certs.py):
1. certs_completed никто не писал — rotate-finish недостижим (409);
2. finish брал blocks[1] из split по BEGIN — это ПЕРВЫЙ (v1) блок, не v2.

Деплой и подпись хост-сертификатов мокаются (в тестах нет nebula-cert/SSH):
_Lazy-прокси shared.dep/shared.gen патчатся на инстансе прокси.
"""

import json
import os
import sys
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

from api import shared
from main import app


def _pem(body: str) -> str:
    return f"-----BEGIN NEBULA CERTIFICATE-----\n{body}\n-----END NEBULA CERTIFICATE-----\n"


@pytest.fixture
def rotation_env(tmp_path, monkeypatch):
    """Изолированный output-каталог; конфиг сети default сидируется в БД;
    деплой и подпись замоканы."""
    output_dir = tmp_path / "output"
    ca_dir = output_dir / "test-net" / "ca"
    ca_dir.mkdir(parents=True)

    from api import repository

    repository.upsert_network(
        "default",
        {
            "net-name": "test-net",
            "dev": "nebula1",
            "lighthouse": {
                "lh-1": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "10.0.0.1"},
                    "ip_suffix": 1,
                    "port": "4242",
                    "am_lighthouse": True,
                }
            },
            "hosts": {},
            "blocklist": [],
        },
    )

    monkeypatch.setattr(shared, "OUTPUT_DIR", output_dir)

    # Узлы, на которых мок-деплой «падает» (тест наполняет при необходимости)
    fail_nodes = []
    calls = {"deploy_configs": 0, "deploy_trust_bundle": 0}

    def fake_deploy(config, lighthouses, hosts, dry_run=False, output_root=None, network_name=None, **kw):
        calls["deploy_configs"] += 1
        return {"deployed": [], "failed": fail_nodes, "skipped": [], "waves": []}

    def fake_trust(lighthouses, hosts, bundle_path=None, network_name=None, max_workers=5, **kw):
        calls["deploy_trust_bundle"] += 1
        return {"deployed": [], "failed": fail_nodes, "skipped": []}

    def fake_sign(
        config,
        passphrase="",
        output_dir=None,
        find_nebula_cert=None,
        output_dir_cls=None,
        ca_crt_name="ca.crt",
        ca_key_name="ca.key",
        suffix="",
        **kw,
    ):
        return {"success": ["node-1"], "failed": []}

    monkeypatch.setattr(shared.dep, "deploy_configs", fake_deploy)
    monkeypatch.setattr(shared.dep, "deploy_trust_bundle", fake_trust)
    monkeypatch.setattr(shared.gen, "generate_host_certs", fake_sign)

    return {"output_dir": output_dir, "ca_dir": ca_dir, "fail_nodes": fail_nodes, "calls": calls}


def test_rotation_state_machine_trust_certs_finish(rotation_env):
    """prepare→trust→certs→finish: state пишется на каждой фазе, finish берёт v2-блок."""
    ca_dir = rotation_env["ca_dir"]
    ca_crt = ca_dir / "ca.crt"
    ca_v2_crt = ca_dir / "ca_v2.crt"
    ca_v2_key = ca_dir / "ca_v2.key"
    ca_key = ca_dir / "ca.key"

    ca_crt.write_text(_pem("v1-ca"))
    ca_v2_crt.write_text(_pem("v2-ca"))
    ca_v2_key.write_text("v2-key")
    ca_key.write_text("v1-key")

    client = TestClient(app)

    # prepare: bundle = v1 + v2
    r = client.post("/api/certs/rotate-prepare")
    assert r.status_code == 200, r.text
    assert ca_crt.read_text().count("BEGIN NEBULA CERTIFICATE") == 2

    # trust: trust_completed в state
    r = client.post("/api/certs/rotate-deploy", json={"phase": "trust"})
    assert r.status_code == 200, r.text
    state = json.loads((ca_dir / "rotation-state.json").read_text())
    assert state.get("trust_completed") is True

    # certs: certs_completed в state (merge — trust_completed сохранён)
    r = client.post("/api/certs/rotate-deploy", json={"phase": "certs"})
    assert r.status_code == 200, r.text
    state = json.loads((ca_dir / "rotation-state.json").read_text())
    assert state.get("trust_completed") is True
    assert state.get("certs_completed") is True

    # finish: ca.crt — ОДИН v2-блок (не v1), ключи ротированы
    r = client.post("/api/certs/rotate-finish")
    assert r.status_code == 200, r.text
    final = ca_crt.read_text()
    assert final.count("BEGIN NEBULA CERTIFICATE") == 1
    assert "v2-ca" in final
    assert "v1-ca" not in final
    assert ca_key.read_text() == "v2-key"
    assert (ca_dir / "ca_v1.key.bak").read_text() == "v1-key"

    # Идемпотентность: повторный finish → 409
    r = client.post("/api/certs/rotate-finish")
    assert r.status_code == 409


def test_generate_ca_v2_idempotent_guard(rotation_env, monkeypatch):
    """generate-ca-v2 — нулевой шаг ротации CA: первый вызов создаёт ca_v2.crt/key,
    повтор — exists:true (идемпотентный гард). Якорь логики эндпоинта: state-machine
    тесты создают ca_v2 фикстурами напрямую, эндпоинт не трогали — регрессия гарда
    или ответа краснела бы только в бою (поток ротации встанет на первом шаге)."""
    monkeypatch.setattr(shared, "find_nebula_cert", lambda: "/bin/true")

    def fake_run_ca_cmd(nebula_cert, network_name, ca_dir, passphrase="", crt_name="ca.crt", key_name="ca.key"):
        (ca_dir / crt_name).write_text(_pem("v2-ca"))
        (ca_dir / key_name).write_text("v2-key")
        return MagicMock(returncode=0, stderr="")

    monkeypatch.setattr("api.certs.run_ca_cmd", fake_run_ca_cmd)
    shared.set_current_network("default")

    client = TestClient(app)
    r1 = client.post("/api/certs/generate-ca-v2")
    assert r1.status_code == 200, r1.text
    body1 = r1.json()
    assert body1["ok"] is True
    assert "exists" not in body1  # первый вызов — файлы создаются, не exists
    assert (rotation_env["ca_dir"] / "ca_v2.crt").exists()
    assert (rotation_env["ca_dir"] / "ca_v2.key").exists()

    r2 = client.post("/api/certs/generate-ca-v2")
    assert r2.status_code == 200, r2.text
    assert r2.json()["exists"] is True  # повтор — идемпотентный гард


def test_deploy_failure_not_marked(rotation_env):
    """Сбой деплоя на узлах → 502 со списком, состояние НЕ пишется (оно врало бы о фазе)."""
    ca_dir = rotation_env["ca_dir"]
    (ca_dir / "ca.crt").write_text(_pem("v1-ca") + _pem("v2-ca"))  # bundle готов (иначе trust-гард 404)
    rotation_env["fail_nodes"].append({"node": "lh-1", "error": "ssh: connect failed"})

    client = TestClient(app)
    r = client.post("/api/certs/rotate-deploy", json={"phase": "trust"})
    assert r.status_code == 502
    assert "lh-1" in r.json()["detail"]
    assert not (ca_dir / "rotation-state.json").exists()


def test_trust_phase_uses_reload_not_full_deploy(rotation_env):
    """trust-фаза зовёт deploy_trust_bundle (scp+reload), НЕ deploy_configs (полный деплой с рестартом)."""
    ca_dir = rotation_env["ca_dir"]
    (ca_dir / "ca.crt").write_text(_pem("v1-ca") + _pem("v2-ca"))  # bundle готов (prepare)
    calls = rotation_env["calls"]

    client = TestClient(app)
    r = client.post("/api/certs/rotate-deploy", json={"phase": "trust"})
    assert r.status_code == 200, r.text
    assert calls["deploy_trust_bundle"] == 1
    assert calls["deploy_configs"] == 0

    # certs-фаза — наоборот: полный деплой (рестарт), не trust-ветка
    r = client.post("/api/certs/rotate-deploy", json={"phase": "certs"})
    assert r.status_code == 200, r.text
    assert calls["deploy_configs"] == 1


def test_deploy_trust_bundle_scp_and_reload(tmp_path, monkeypatch):
    """deploy_trust_bundle: scp bundle → удалённый ca.crt + reload <service>; сбойные узлы в failed."""
    import config.deployer as dep_mod

    bundle = tmp_path / "ca.crt"
    bundle.write_text("BUNDLE")

    commands = []

    class FakeProc:
        def __init__(self, rc=0, stderr="", stdout=""):
            self.returncode = rc
            self.stderr = stderr
            self.stdout = stdout

    def fake_run(cmd, **kw):
        commands.append(cmd)
        cmd_str = " ".join(cmd)
        if "bad-host" in cmd_str:  # узел bad-host падает на scp
            return FakeProc(rc=1, stderr="scp: connect failed")
        # detect_init_system returns "systemd"
        if "openwrt_release" in cmd_str:
            return FakeProc(rc=0, stdout="systemd\n")
        return FakeProc(rc=0)

    monkeypatch.setattr(dep_mod.subprocess, "run", fake_run)

    dep = dep_mod.Deployer()
    lighthouses = {
        "lh-1": {"ssh_target": "root@good-host", "nebula_ip": {"ipv4": "10.0.0.1"}},
        "lh-2": {"ssh_target": "root@bad-host", "nebula_ip": {"ipv4": "10.0.0.2"}},
    }
    result = dep.deploy_trust_bundle(lighthouses, {}, bundle_path=bundle, network_name="mynet")

    assert {d["node"] for d in result["deployed"]} == {"lh-1"}
    assert {f["node"] for f in result["failed"]} == {"lh-2"}

    # scp bundle на правильный удалённый путь + reload правильного сервиса (по имени узла)
    joined = [" ".join(c) for c in commands]
    assert any(c.startswith("scp") and "/etc/nebula-mynet/ca.crt" in c for c in joined)
    assert any(c.startswith("ssh") and "systemctl reload nebula-lh-1.service" in c for c in joined)


def test_reload_service_returns_stderr_on_failure(monkeypatch):
    """_reload_service: при ненулевом returncode возвращает (False, stderr)."""
    import config.deployer as dep_mod

    class FakeProc:
        def __init__(self, rc=0, stderr="", stdout=""):
            self.returncode = rc
            self.stderr = stderr
            self.stdout = stdout

    def fake_run(cmd, **kw):
        return FakeProc(rc=1, stderr="reload failed: service not found")

    monkeypatch.setattr(dep_mod.subprocess, "run", fake_run)

    ok, err = dep_mod._reload_service("root@host", "test-node", "systemd")
    assert ok is False
    assert "reload failed" in err
    assert "service not found" in err


def test_reload_service_returns_true_on_success(monkeypatch):
    """_reload_service: при returncode=0 возвращает (True, '')."""
    import config.deployer as dep_mod

    class FakeProc:
        def __init__(self, rc=0, stderr="", stdout=""):
            self.returncode = rc
            self.stderr = stderr
            self.stdout = stdout

    def fake_run(cmd, **kw):
        return FakeProc(rc=0)

    monkeypatch.setattr(dep_mod.subprocess, "run", fake_run)

    ok, err = dep_mod._reload_service("root@host", "test-node", "systemd")
    assert ok is True
    assert err == ""


def test_reload_service_openwrt_uses_init_d(monkeypatch):
    """_reload_service openwrt: вызывает /etc/init.d/nebula-<node> reload."""
    import config.deployer as dep_mod

    class FakeProc:
        def __init__(self, rc=0, stderr="", stdout=""):
            self.returncode = rc
            self.stderr = stderr
            self.stdout = stdout

    commands = []

    def fake_run(cmd, **kw):
        commands.append(" ".join(cmd))
        return FakeProc(rc=0)

    monkeypatch.setattr(dep_mod.subprocess, "run", fake_run)

    ok, err = dep_mod._reload_service("root@host", "my-node", "openwrt")
    assert ok is True
    assert err == ""
    # Проверяем что вызван правильный init-скрипт
    assert any("/etc/init.d/nebula-my-node reload" in c for c in commands)
