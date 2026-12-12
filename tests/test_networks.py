"""Network registry tests: /api/networks CRUD, per-network storage.

Фаза 2 плана Multi-network + RBAC (2026-12-11).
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
    """Изолированное окружение: networks/ и tokens.yaml в tmp, auth включена."""
    networks_dir = tmp_path / "networks"
    tokens_path = tmp_path / "tokens.yaml"
    config_path = tmp_path / "config-nebula.yaml"
    config_path.write_text(yaml.safe_dump({"net-name": "test", "hosts": {}, "lighthouse": {}}))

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


# ── GET /api/networks ──


def test_list_networks_super_sees_all(client, iso):
    # Создаём две сети
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert client.post("/api/networks", headers=SUPER, json={"name": "guest"}).status_code == 200
    r = client.get("/api/networks", headers=SUPER)
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "super"
    assert set(body["networks"]) == {"default", "office", "guest"}


def test_list_networks_admin_sees_only_own(client, iso):
    net_token = sec.issue_token("office")
    r = client.get("/api/networks", headers={"x-api-token": net_token})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "network"
    assert body["networks"] == ["office"]


def test_list_networks_unauthenticated(client, iso):
    assert client.get("/api/networks").status_code == 401


def test_list_networks_net_names(client, iso):
    """Требование 2026-12-12: net_names = ИМЯ СЕТИ (net-name), а не внутренний идентификатор.

    Кнопки переключения сетей в UI показывают net-name; «default» как надпись — нет.
    """
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    # Меняем net-name созданной сети — вкладки должны показать новое имя
    cfg = iso["networks_dir"] / "office.yaml"
    data = yaml.safe_load(cfg.read_text())
    data["net-name"] = "MyOffice"
    cfg.write_text(yaml.safe_dump(data))
    body = client.get("/api/networks", headers=SUPER).json()
    assert body["net_names"]["default"] == "test"  # net-name из iso-конфига
    assert body["net_names"]["office"] == "MyOffice"
    # Админ сети видит свою сеть с её именем
    net_token = sec.issue_token("office")
    body2 = client.get("/api/networks", headers={"x-api-token": net_token}).json()
    assert body2["net_names"] == {"office": "MyOffice"}


# ── POST /api/networks ──


def test_placeholder_lighthouse_inherits_default_public_ip(client, iso, monkeypatch):
    """Дизайн (2026-12-12): маяк ОДИН — машина приложения. Публичный IP и ssh-хост
    во всех сетях одинаковы (копируются из default); сети отличаются только nebula IP
    и портом. Папка деплоя новой сети на маяке: /etc/nebula-<имя-сети>."""
    # В default-сети есть маяк с public_ip и ssh_target
    monkeypatch.setattr(
        shared,
        "CONFIG_PATH",
        iso["config_path"],
    )
    iso["config_path"].write_text(
        yaml.safe_dump(
            {
                "net-name": "nebula-net",
                "hosts": {},
                "lighthouse": {
                    "RU": {
                        "am_lighthouse": True,
                        "public_ip": "203.0.113.9",
                        "ssh_target": "root@203.0.113.9:/etc/nebula",
                        "nebula_ip": {"ipv4": "192.168.10.101"},
                        "port": "4242",
                    }
                },
            }
        )
    )
    r = client.post("/api/networks", headers=SUPER, json={"name": "office"})
    assert r.status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    lh = data["lighthouse"]["office"]
    # Публичный IP — единый для всех сетей (маяк один)
    assert lh["public_ip"] == "203.0.113.9"
    # ssh_target предзаполнен: тот же хост, папка /etc/nebula-<имя-сети>
    assert lh["ssh_target"] == "root@203.0.113.9:/etc/nebula-office"
    # Тип маяка — всегда "server" (единственный тип маяка; в UI-селекте нет "lighthouse")
    assert lh["_node_type"] == "server"
    # Отличие сети — только nebula IP и порт (заглушка ждёт реальных значений от супер-админа)
    assert lh["nebula_ip"]["ipv4"] == "0.0.0.0/32"
    assert lh["port"] == "4242"


def test_placeholder_lighthouse_empty_default_gives_empty_fields(client, iso):
    """Если в default нет маяка с public_ip — заглушка не выдумывает адрес."""
    # фикстура iso уже пишет lighthouse: {} в default
    r = client.post("/api/networks", headers=SUPER, json={"name": "guest"})
    assert r.status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "guest.yaml").read_text())
    lh = data["lighthouse"]["guest"]
    assert lh["public_ip"] == ""
    assert lh["ssh_target"] == ""


def test_create_network_super(client, iso):
    r = client.post("/api/networks", headers=SUPER, json={"name": "office"})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "name": "office"}
    path = iso["networks_dir"] / "office.yaml"
    assert path.exists()
    data = yaml.safe_load(path.read_text())
    assert data["net-name"] == "office"
    assert data["hosts"] == {}
    # A3: маяк-заглушка появляется автоматически при создании сети
    lh = data["lighthouse"]
    assert list(lh) == ["office"]
    assert lh["office"]["am_lighthouse"] is True
    assert lh["office"]["nebula_ip"]["ipv4"] == "0.0.0.0/32"


def test_create_network_duplicate_409(client, iso):
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    r = client.post("/api/networks", headers=SUPER, json={"name": "office"})
    assert r.status_code == 409


def test_create_network_default_409(client, iso):
    r = client.post("/api/networks", headers=SUPER, json={"name": "default"})
    assert r.status_code == 409


def test_create_network_invalid_name_400(client, iso):
    for bad in ["", "   ", "сеть", "my net", "a.b"]:
        r = client.post("/api/networks", headers=SUPER, json={"name": bad})
        assert r.status_code == 400, f"name={bad!r} → {r.status_code}"


def test_create_network_admin_only_own(client, iso):
    net_token = sec.issue_token("office")
    # Свою сеть создать может
    assert client.post("/api/networks", headers={"x-api-token": net_token}, json={"name": "office"}).status_code == 200
    # Чужую — нет
    r = client.post("/api/networks", headers={"x-api-token": net_token}, json={"name": "guest"})
    assert r.status_code == 403


# ── DELETE /api/networks/{name} ──


def test_delete_network_super(client, iso):
    client.post("/api/networks", headers=SUPER, json={"name": "office"})
    r = client.delete("/api/networks/office", headers=SUPER)
    assert r.status_code == 200
    assert not (iso["networks_dir"] / "office.yaml").exists()
    # Повторное удаление → 404
    assert client.delete("/api/networks/office", headers=SUPER).status_code == 404


def test_delete_network_default_409(client, iso):
    r = client.delete("/api/networks/default", headers=SUPER)
    assert r.status_code == 409
    # Боевой конфиг не тронут
    assert iso["config_path"].exists()


def test_delete_network_admin_forbidden(client, iso):
    net_token = sec.issue_token("office")
    client.post("/api/networks", headers={"x-api-token": net_token}, json={"name": "office"})
    r = client.delete("/api/networks/office", headers={"x-api-token": net_token})
    assert r.status_code == 403


def test_delete_network_invalid_name_400(client, iso):
    r = client.delete("/api/networks/Net.1", headers=SUPER)
    assert r.status_code == 400


# ── get_config_path / list_networks (юнит) ──


def test_get_config_path_default_and_named(iso, monkeypatch):
    assert shared.get_config_path("default") == iso["config_path"]
    assert shared.get_config_path("office") == iso["networks_dir"] / "office.yaml"
    with pytest.raises(ValueError):
        shared.get_config_path("Bad Name")


def test_list_networks_unit(iso):
    assert shared.list_networks() == ["default"]
    (iso["networks_dir"]).mkdir(parents=True, exist_ok=True)
    (iso["networks_dir"] / "zz.yaml").write_text("{}")
    (iso["networks_dir"] / "aa.yaml").write_text("{}")
    assert shared.list_networks() == ["default", "aa", "zz"]
