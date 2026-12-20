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

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
import yaml
from fastapi.testclient import TestClient

from api import shared
from main import app


def _pem(body: str) -> str:
    return f"-----BEGIN NEBULA CERTIFICATE-----\n{body}\n-----END NEBULA CERTIFICATE-----\n"


@pytest.fixture
def rotation_env(tmp_path, monkeypatch):
    """Изолированный output-каталог с валидным конфигом; деплой и подпись замоканы."""
    output_dir = tmp_path / "output"
    ca_dir = output_dir / "ca"
    ca_dir.mkdir(parents=True)
    config_path = tmp_path / "config-nebula.yaml"
    config_path.write_text(
        yaml.safe_dump(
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
            }
        )
    )

    monkeypatch.setattr(shared, "CONFIG_PATH", config_path)
    monkeypatch.setattr(shared, "OUTPUT_DIR", output_dir)
    monkeypatch.setattr(shared, "NETWORKS_DIR", tmp_path / "networks")

    # Узлы, на которых мок-деплой «падает» (тест наполняет при необходимости)
    fail_nodes = []

    def fake_deploy(config, lighthouses, hosts, dry_run=False, output_root=None, network_name=None, **kw):
        return {"deployed": [], "failed": fail_nodes, "skipped": [], "waves": []}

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
    monkeypatch.setattr(shared.gen, "generate_host_certs", fake_sign)

    return {"output_dir": output_dir, "ca_dir": ca_dir, "fail_nodes": fail_nodes}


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


def test_deploy_failure_not_marked(rotation_env):
    """Сбой деплоя на узлах → 502 со списком, состояние НЕ пишется (оно врало бы о фазе)."""
    ca_dir = rotation_env["ca_dir"]
    rotation_env["fail_nodes"].append({"node": "lh-1", "error": "ssh: connect failed"})

    client = TestClient(app)
    r = client.post("/api/certs/rotate-deploy", json={"phase": "trust"})
    assert r.status_code == 502
    assert "lh-1" in r.json()["detail"]
    assert not (ca_dir / "rotation-state.json").exists()
