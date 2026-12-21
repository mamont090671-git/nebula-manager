"""Тесты флага is_local в GET /api/map/export (скрытие D/R у узлов без SSH target)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
import yaml
from fastapi.testclient import TestClient

from main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    """TestClient с конфигом в tmp_path и подменённым множеством локальных IP."""
    config = {
        "net-name": "test-net",
        "dev": "nebula1",
        "lighthouse": {
            # Локальный узел: IP машины менеджера, БЕЗ ssh_target
            "local-node": {
                "groups": "home",
                "nebula_ip": {"ipv4": "192.168.10.111/24"},
                "port": "4242",
                "am_lighthouse": True,
                "am_relay": False,
            },
            # Удалённый узел С ssh_target
            "remote-with-ssh": {
                "groups": "home",
                "nebula_ip": {"ipv4": "192.168.10.101/24"},
                "port": "4242",
                "ssh_target": "root@192.168.1.10:/etc/nebula",
                "am_lighthouse": True,
                "am_relay": False,
            },
        },
        "hosts": {
            # Удалённый узел БЕЗ ssh_target
            "remote-no-ssh": {
                "groups": "home",
                "nebula_ip": {"ipv4": "192.168.10.102/24"},
                "port": "1194",
                "am_relay": False,
            },
        },
        "blocklist": [],
    }
    test_cfg = tmp_path / "config-nebula.yaml"
    with open(test_cfg, "w") as f:
        yaml.dump(config, f)
    monkeypatch.setattr("api.shared.CONFIG_PATH", test_cfg)
    # Машина менеджера имеет IP 192.168.10.111
    monkeypatch.setattr("api.map._local_ipv4_set", lambda: {"192.168.10.111"})
    return TestClient(app)


class TestMapExportIsLocal:
    """is_local в экспорте карты: только узел с IP машины менеджера."""

    def test_local_node_detected_by_nebula_ip(self, client):
        """Локальный узел (nebula_ip = IP менеджера) → is_local=true, даже без ssh_target."""
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        nodes = {n["label"]: n for n in resp.json()["nodes"]}
        assert nodes["local-node"]["is_local"] is True
        assert nodes["local-node"]["ssh_target"] == ""

    def test_remote_nodes_not_local(self, client):
        """Удалённые узлы (другие IP) → is_local=false, независимо от ssh_target."""
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        nodes = {n["label"]: n for n in resp.json()["nodes"]}
        assert nodes["remote-with-ssh"]["is_local"] is False
        assert nodes["remote-no-ssh"]["is_local"] is False

    def test_cidr_prefix_stripped(self, client, tmp_path, monkeypatch):
        """nebula_ip с CIDR-префиксом ('192.168.10.111/24') матчится как '192.168.10.111'."""
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        nodes = {n["label"]: n for n in resp.json()["nodes"]}
        # Конфиг выше уже содержит /24 у local-node — проверяем, что срезка сработала
        assert nodes["local-node"]["is_local"] is True

    def test_local_detected_via_public_ip(self, client, tmp_path, monkeypatch):
        """Локальность определяется и по public_ip / ip_local."""
        config = {
            "net-name": "test-net",
            "dev": "nebula1",
            "lighthouse": {
                # Валидатор требует хотя бы один lighthouse с nebula_ip
                "lh-1": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.199/24"},
                    "port": "4242",
                    "am_lighthouse": True,
                    "am_relay": False,
                },
            },
            "hosts": {
                "h-pub": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.200/24"},
                    "ip_suffix": 200,
                    "public_ip": "192.168.10.111",
                },
                "h-lan": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.201/24"},
                    "ip_suffix": 201,
                    "ip_local": "192.168.10.111/24",
                },
            },
            "blocklist": [],
        }
        test_cfg = tmp_path / "config-nebula.yaml"
        with open(test_cfg, "w") as f:
            yaml.dump(config, f)
        monkeypatch.setattr("api.shared.CONFIG_PATH", test_cfg)
        monkeypatch.setattr("api.map._local_ipv4_set", lambda: {"192.168.10.111"})
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        nodes = {n["label"]: n for n in resp.json()["nodes"]}
        assert nodes["h-pub"]["is_local"] is True
        assert nodes["h-lan"]["is_local"] is True

    def test_empty_local_set_degrades_safely(self, client, tmp_path, monkeypatch):
        """Пустое множество локальных IP → is_local=false у всех, карта не ломается."""
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        # Меняем поведение на живом ответе нельзя — проверяем через новый клиент
        monkeypatch.setattr("api.map._local_ipv4_set", lambda: set())
        resp2 = client.get("/api/map/export")
        assert resp2.status_code == 200
        nodes = resp2.json()["nodes"]
        assert all(n["is_local"] is False for n in nodes)
        assert len(nodes) == 3

    def test_groups_string_normalized_via_norm_groups(self, client, tmp_path, monkeypatch):
        """groups-строка 'home, admin' → ['home', 'admin'] (strip).

        Инлайн-копия в map.py давала ['home', ' admin'] (пробел после запятой);
        _norm_groups — единый нормализатор проекта.
        """
        config = {
            "net-name": "test-net",
            "dev": "test-net",
            "lighthouse": {
                "lh-1": {
                    "groups": "home, admin",
                    "nebula_ip": {"ipv4": "192.168.10.1/24"},
                    "ip_suffix": 1,
                    "am_lighthouse": True,
                },
            },
            "hosts": {},
            "blocklist": [],
        }
        test_cfg = tmp_path / "config-nebula.yaml"
        with open(test_cfg, "w") as f:
            yaml.dump(config, f)
        monkeypatch.setattr("api.shared.CONFIG_PATH", test_cfg)
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        nodes = {n["label"]: n for n in resp.json()["nodes"]}
        assert nodes["lh-1"]["groups"] == ["home", "admin"]


class TestMapExportNodeIdFallback:
    """id карты-узла: пустой _map_id → фолбэк на имя узла (иначе id='' ломает драг)."""

    def test_empty_map_id_falls_back_to_node_name(self, client, tmp_path, monkeypatch):
        """Маяк с _map_id: '' (заведён мимо UI) → id == имя узла, а не пустая строка.

        Якорь дефекта: .get("_map_id", name) при существующем ключе со значением ''
        возвращает '' — узел с пустым id нельзя потянуть драгом (targetId falsy в
        mouseup), связь с таким узлом не создаётся. Фолбэк `or name` это чинит.
        """
        config = {
            "net-name": "test-net",
            "lighthouse": {
                "RU": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.101/24"},
                    "ip_suffix": 101,
                    "_map_id": "",  # пустой _map_id — якорь дефекта
                    "am_lighthouse": True,
                },
            },
            "hosts": {},
            "blocklist": [],
        }
        test_cfg = tmp_path / "config-nebula.yaml"
        with open(test_cfg, "w") as f:
            yaml.dump(config, f)
        monkeypatch.setattr("api.shared.CONFIG_PATH", test_cfg)
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        nodes = {n["label"]: n for n in resp.json()["nodes"]}
        assert nodes["RU"]["id"] == "RU"  # фолбэк на имя, не ''

    def test_nonempty_map_id_preserved(self, client, tmp_path, monkeypatch):
        """Непустой _map_id (UUID) сохраняется как есть — регрессия фолбэка."""
        config = {
            "net-name": "test-net",
            "lighthouse": {
                "FL-new": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.107/24"},
                    "ip_suffix": 107,
                    "_map_id": "de578665-8200-45ac-bc94-697dfe56c658",
                    "am_lighthouse": True,
                },
            },
            "hosts": {},
            "blocklist": [],
        }
        test_cfg = tmp_path / "config-nebula.yaml"
        with open(test_cfg, "w") as f:
            yaml.dump(config, f)
        monkeypatch.setattr("api.shared.CONFIG_PATH", test_cfg)
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        nodes = {n["label"]: n for n in resp.json()["nodes"]}
        assert nodes["FL-new"]["id"] == "de578665-8200-45ac-bc94-697dfe56c658"
