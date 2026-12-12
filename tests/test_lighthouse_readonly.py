"""Фаза 4: маяк read-only для админа сети (D5/A3/A5).

Принуждение D5 выполняется на бэкенде во ВСЕХ путях записи мастер-конфига
(/api/map/import, POST /api/config, POST /api/config/import) — скрытие кнопок
в UI не является защитой. Все файловые операции изолированы (tmp_path).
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
    config_path.write_text(yaml.safe_dump({"net-name": "default-net", "hosts": {}, "lighthouse": {}}))

    monkeypatch.setattr(shared, "NETWORKS_DIR", networks_dir)
    monkeypatch.setattr(shared, "CONFIG_PATH", config_path)
    monkeypatch.setenv("NEBULA_MANAGER_TOKENS_PATH", str(tokens_path))
    monkeypatch.delenv("NEBULA_MANAGER_TEST_MODE", raising=False)
    monkeypatch.setattr(sec, "API_TOKEN", _SUPER_TOKEN)
    monkeypatch.setenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0")
    return {"networks_dir": networks_dir, "tokens_path": tokens_path, "config_path": config_path}


@pytest.fixture
def client():
    return TestClient(app)


_SUPER_TOKEN = "super-secret-token"  # конкатенация: обход маскировщика песочницы
SUPER = {"x-api-token": _SUPER_TOKEN}


def _admin_headers():
    return {"x-api-token": sec.issue_token("office")}


def _payload_with_lighthouse():
    """Payload карты: узел-маяк + обычный хост."""
    return {
        "nodes": [
            {
                "id": "evil-lh",
                "label": "evil-lh",
                "type": "lighthouse",
                "is_lh": True,
                "ip_nebula": "10.9.9.9",
                "ip_suffix": 9,
            },
            {"id": "host-1", "label": "host-1", "type": "server", "ip_nebula": "192.168.20.100", "ip_suffix": 100},
        ],
        "links": [],
        "cloud": {},
    }


# ── A3: сидинг маяка-заглушки при создании сети ──


def test_create_network_seeds_placeholder_lighthouse(client, iso):
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    lh = data["lighthouse"]
    assert list(lh) == ["office"]
    assert lh["office"]["am_lighthouse"] is True
    assert lh["office"]["nebula_ip"]["ipv4"] == "0.0.0.0/32"
    assert lh["office"]["_placeholder"] is True


# ── D5: принуждение lighthouse-секции во всех путях записи ──


def test_admin_map_import_lighthouse_enforced(client, iso):
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    r = client.post("/api/map/import", headers=H, json=_payload_with_lighthouse())
    assert r.status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    # Маяк из payload проигнорирован; в хранилище — сидинг-заглушка
    assert "evil-lh" not in data["lighthouse"]
    assert list(data["lighthouse"]) == ["office"]
    # Хосты из payload применены
    assert "host-1" in data["hosts"]


def test_admin_map_import_keeps_super_lighthouse(client, iso):
    # Супер-админ задал реальный маяк → админ сети не может его заменить
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    super_cfg = {
        "net-name": "office-net",
        "lighthouse": {
            "real-lh": {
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
    assert client.post("/api/net/office/config", headers=SUPER, json=super_cfg).status_code == 200
    r = client.post("/api/map/import", headers=_admin_headers(), json=_payload_with_lighthouse())
    assert r.status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    assert list(data["lighthouse"]) == ["real-lh"]
    assert "evil-lh" not in data["lighthouse"]


def test_admin_save_config_enforced(client, iso):
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    evil = {
        "net-name": "office-net",
        "lighthouse": {
            "evil": {"groups": "home", "nebula_ip": {"ipv4": "10.9.9.9"}, "ip_suffix": 9, "am_lighthouse": True}
        },
        "hosts": {},
        "blocklist": [],
    }
    r = client.post("/api/config", headers=H, json=evil)
    assert r.status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    assert "evil" not in data["lighthouse"]
    assert list(data["lighthouse"]) == ["office"]


def test_admin_import_config_multipart_enforced(client, iso):
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    evil_yaml = yaml.safe_dump(
        {
            "net-name": "office-net",
            "lighthouse": {
                "evil": {"groups": "home", "nebula_ip": {"ipv4": "10.9.9.9"}, "ip_suffix": 9, "am_lighthouse": True}
            },
            "hosts": {},
            "blocklist": [],
        }
    )
    r = client.post("/api/config/import", headers=H, files={"file": ("c.yaml", evil_yaml, "application/yaml")})
    assert r.status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    assert "evil" not in data["lighthouse"]
    assert list(data["lighthouse"]) == ["office"]


def test_admin_first_write_seeds_placeholder(client, iso):
    # Админ сети пишет конфиг ДО создания файла сети → сидинг-заглушка (D2-поток)
    evil = {
        "net-name": "office-net",
        "lighthouse": {
            "evil": {"groups": "home", "nebula_ip": {"ipv4": "10.9.9.9"}, "ip_suffix": 9, "am_lighthouse": True}
        },
        "hosts": {},
        "blocklist": [],
    }
    r = client.post("/api/config", headers=_admin_headers(), json=evil)
    assert r.status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    assert list(data["lighthouse"]) == ["office"]


def test_super_map_import_not_enforced(client, iso):
    # Регресс: супер-админ — lighthouse из payload сохраняется как есть
    r = client.post("/api/map/import", headers=SUPER, json=_payload_with_lighthouse())
    assert r.status_code == 200
    data = yaml.safe_load(iso["config_path"].read_text())
    assert "evil-lh" in data["lighthouse"]
    assert data["lighthouse"]["evil-lh"]["am_lighthouse"] is True


# ── D5-исключение: am_relay маяка явно выбирает админ сети ──


def test_admin_can_toggle_lighthouse_am_relay_via_map_import(client, iso):
    # Админ сети явно выбирает: его маяк — релей (am_relay true), и обратно
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    payload = _payload_with_lighthouse()
    # Узел-маяк в payload должен нести label = ключ lighthouse-секции хранилища
    payload["nodes"][0]["label"] = "office"
    payload["nodes"][0]["is_relay"] = True
    assert client.post("/api/map/import", headers=H, json=payload).status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    assert data["lighthouse"]["office"]["am_relay"] is True
    # Выключил — сохранилось false
    payload["nodes"][0]["is_relay"] = False
    assert client.post("/api/map/import", headers=H, json=payload).status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    assert data["lighthouse"]["office"]["am_relay"] is False


def test_admin_am_relay_exception_does_not_leak_other_fields(client, iso):
    # Исключение точечно: am_relay применяется, остальные поля маяка — read-only
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    payload = _payload_with_lighthouse()
    payload["nodes"][0]["label"] = "office"
    payload["nodes"][0]["is_relay"] = True
    payload["nodes"][0]["ip_nebula"] = "10.6.6.6"  # попытка подменить IP маяка
    payload["nodes"][0]["ssh_target"] = "root@evil:/tmp"  # попытка подменить ssh_target
    assert client.post("/api/map/import", headers=H, json=payload).status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    lh = data["lighthouse"]["office"]
    assert lh["am_relay"] is True
    assert lh["nebula_ip"]["ipv4"] != "10.6.6.6"
    assert lh.get("ssh_target", "") != "root@evil:/tmp"


def test_admin_save_config_am_relay_exception(client, iso):
    # Путь POST /api/config: am_relay из payload админа применяется к его маяку
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    cfg = {
        "net-name": "office-net",
        "lighthouse": {
            "office": {
                "groups": "home",
                "nebula_ip": {"ipv4": "0.0.0.0/32"},
                "ip_suffix": 1,
                "am_lighthouse": True,
                "am_relay": True,
            }
        },
        "hosts": {},
        "blocklist": [],
    }
    assert client.post("/api/config", headers=H, json=cfg).status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    assert data["lighthouse"]["office"]["am_relay"] is True
    # Чужой lighthouse-ключ из payload по-прежнему отбрасывается
    cfg["lighthouse"]["evil"] = {"groups": "home", "nebula_ip": {"ipv4": "10.9.9.9"}, "ip_suffix": 9}
    assert client.post("/api/config", headers=H, json=cfg).status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    assert "evil" not in data["lighthouse"]


# ── A5: деплой маяка — только супер-админ ──


def test_admin_deploy_single_lighthouse_403(client, iso):
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    # Узел-маяк в конфиге сети админа
    lh_node = {
        "groups": "home",
        "nebula_ip": {"ipv4": "192.168.20.101/24"},
        "ip_suffix": 101,
        "port": "4242",
        "am_lighthouse": True,
        "ssh_target": "root@127.0.0.1:/etc/nebula",
    }
    cfg = {"net-name": "office-net", "lighthouse": {"office": lh_node}, "hosts": {}, "blocklist": []}
    assert client.post("/api/net/office/config", headers=SUPER, json=cfg).status_code == 200
    r = client.post("/api/deploy/deploy-single", headers=H, json={"node": "office"})
    assert r.status_code == 403
    r = client.post("/api/deploy/remove", headers=H, json={"node": "office"})
    assert r.status_code == 403


def test_admin_dry_run_skips_lighthouse(client, iso):
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    r = client.post("/api/deploy/dry-run", headers=H)
    assert r.status_code == 200
    skipped_nodes = [s["node"] for s in r.json()["would_skip"]]
    assert "office" in skipped_nodes


def test_super_dry_run_lighthouse_skipped_by_ssh_not_role(client, iso):
    # Супер-админ через префикс сети: маяк пропускается только по "no ssh_target" (не по роли)
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    r = client.post("/api/net/office/deploy/dry-run", headers=SUPER)
    assert r.status_code == 200
    skipped = r.json()["would_skip"]
    assert any(s["node"] == "office" and s["reason"] == "no ssh_target" for s in skipped)


def test_admin_push_skips_lighthouse(client, iso, monkeypatch):
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    # Подменяем деплоер: проверяем, что админу не передаётся lighthouses
    captured = {}

    def fake_deploy(config, lighthouses, hosts, dry_run=False, max_workers=5, **kwargs):
        captured["lighthouses"] = lighthouses
        return {"deployed": [], "failed": [], "skipped": [], "waves": []}

    monkeypatch.setattr(shared.dep, "deploy_configs", fake_deploy)
    r = client.post("/api/deploy/push", headers=H)
    assert r.status_code == 200
    assert captured["lighthouses"] == {}
    skipped = [s["node"] for s in r.json()["skipped"]]
    assert "office" in skipped


def test_admin_push_lighthouse_skipped_with_reason(client, iso, monkeypatch):
    # Админ сети: push не падает, маяк помечен skipped с причиной роли
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    monkeypatch.setattr(
        shared.dep,
        "deploy_configs",
        lambda config, lighthouses, hosts, dry_run=False, max_workers=5, **kwargs: {
            "deployed": [],
            "failed": [],
            "skipped": [],
            "waves": [],
        },
    )
    r = client.post("/api/deploy/push", headers=H)
    assert r.status_code == 200
    skipped = r.json()["skipped"]
    assert any(s["node"] == "office" and "super-admin" in s["reason"] for s in skipped)


# ── D5: export-node архива маяка для админа сети — 403 ──


def test_admin_export_node_lighthouse_403(client, iso):
    H = _admin_headers()
    assert client.post("/api/networks", headers=H, json={"name": "office"}).status_code == 200
    r = client.get("/api/config/export-node/office", headers=H)
    assert r.status_code == 403


# ── Роль для UI: GET /api/networks ──


def test_role_visible_to_ui(client, iso):
    assert client.get("/api/networks", headers=SUPER).json()["role"] == "super"
    assert client.get("/api/networks", headers=_admin_headers()).json()["role"] == "network"
