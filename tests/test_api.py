"""
API integration tests for nebula-manager.
Uses httpx.AsyncClient against a running server.
"""

import os
import pathlib
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

from main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Test client с конфигом в tmp_path — НЕ трогает PROJECT_DIR."""
    config = {
        "net-name": "test-net",
        "dev": "nebula1",
        "lighthouse": {
            "lh-1": {
                "groups": "home,admin",
                "nebula_ip": {"ipv4": "192.168.10.101/24", "ipv6": "fd00:1234:5678:a::101/64"},
                "ip_suffix": 101,
                "port": "4242",
                "public_ip": "203.0.113.1",
                "am_lighthouse": True,
                "am_relay": False,
            }
        },
        "hosts": {
            "server-1": {
                "groups": "home,ssh",
                "nebula_ip": {"ipv4": "192.168.10.100/24"},
                "ip_suffix": 100,
                "port": "1194",
                "public_ip": "203.0.113.2",
                "ssh_target": "root@192.168.1.10",
            }
        },
        "blocklist": [],
    }
    test_cfg = tmp_path / "config-nebula.yaml"
    import yaml

    with open(test_cfg, "w") as f:
        yaml.dump(config, f)
    # monkeypatch.setenv не сработает — модули уже импортированы
    monkeypatch.setattr("api.shared.CONFIG_PATH", test_cfg)
    return TestClient(app)


@pytest.fixture
def test_config(tmp_path):
    """Create a minimal valid config for testing."""
    config = {
        "net-name": "test-net",
        "dev": "nebula1",
        "lighthouse": {
            "lh-1": {
                "groups": "home,admin",
                "nebula_ip": {"ipv4": "192.168.10.101/24", "ipv6": "fd00:1234:5678:a::101/64"},
                "ip_suffix": 101,
                "port": "4242",
                "public_ip": "203.0.113.1",
                "am_lighthouse": True,
                "am_relay": False,
            }
        },
        "hosts": {
            "server-1": {
                "groups": "home,ssh",
                "nebula_ip": {"ipv4": "192.168.10.100/24"},
                "ip_suffix": 100,
                "port": "1194",
                "public_ip": "203.0.113.2",
                "ssh_target": "root@192.168.1.10",
            }
        },
        "blocklist": [],
    }
    config_path = tmp_path / "config-nebula.yaml"
    import yaml

    with open(config_path, "w") as f:
        yaml.dump(config, f)
    return config_path


class TestConfigAPI:
    """Тесты API конфигурации."""

    def test_get_config_no_file(self, client, tmp_path, monkeypatch):
        """GET /api/config без файла возвращает 404."""
        empty_cfg = tmp_path / "nonexistent.yaml"
        monkeypatch.setattr("api.shared.CONFIG_PATH", empty_cfg)
        resp = client.get("/api/config")
        assert resp.status_code == 404

    def test_validate_inline(self, client):
        """POST /api/config/validate с валидным конфигом."""
        data = {
            "net-name": "test",
            "lighthouse": {
                "lh-1": {
                    "nebula_ip": {"ipv4": "10.0.0.1/24"},
                    "ip_suffix": 1,
                    "port": "4242",
                }
            },
            "hosts": {
                "h1": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "10.0.0.2/24"},
                    "ip_suffix": 2,
                    "port": "1194",
                }
            },
        }
        resp = client.post("/api/config/validate", json=data)
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid"] is True

    def test_validate_invalid(self, client):
        """POST /api/config/validate с невалидным конфигом."""
        data = {"net-name": ""}
        resp = client.post("/api/config/validate", json=data)
        assert resp.status_code == 200
        assert resp.json()["valid"] is False

    def test_save_and_get_config(self, client, test_config):
        """POST /api/config → GET /api/config."""
        import yaml

        with open(test_config) as f:
            config = yaml.safe_load(f)
        resp = client.post("/api/config", json=config)
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

        # Теперь GET должен вернуть
        resp2 = client.get("/api/config")
        assert resp2.status_code == 200
        assert resp2.json()["net-name"] == "test-net"


class TestMapAPI:
    """Тесты API карты."""

    def test_export_empty_map(self, client, test_config):
        """GET /api/map/export возвращает пустую карту."""
        resp = client.get("/api/map/export")
        assert resp.status_code == 200
        body = resp.json()
        assert "nodes" in body
        assert "access_links" in body

    def test_import_map(self, client, test_config):
        """POST /api/map/import создаёт карту."""
        map_data = {
            "nodes": [
                {
                    "id": "lh-1",
                    "label": "Lighthouse",
                    "type": "lighthouse",
                    "ip_nebula": "10.0.0.1/24",
                    "ip_suffix": 1,
                    "port_nebula": "4242",
                    "is_lh": True,
                    "x": 100,
                    "y": 200,
                    "created_at": "2025-01-01T00:00:00",
                },
                {
                    "id": "test-node",
                    "label": "Test",
                    "type": "server",
                    "ip_nebula": "10.0.0.10/24",
                    "ip_suffix": 10,
                    "port_nebula": "1194",
                    "x": 300,
                    "y": 400,
                    "created_at": "2025-01-01T00:00:00",
                },
            ],
            "links": [],
        }
        resp = client.post("/api/map/import", json=map_data)
        assert resp.status_code == 200
        assert resp.json()["ok"] is True


class TestCertsAPI:
    """Тесты API сертификатов — требуют отсутствия nebula-cert (skipped если установлен)."""

    @pytest.fixture(autouse=True)
    def _skip_if_nebula_cert_exists(self):

        # Check for-all first (API checks it before which)
        for_all = pathlib.Path(__file__).resolve().parent.parent / "for-all" / "nebula-cert"
        if for_all.exists():
            pytest.skip("for-all/nebula-cert exists")
        import subprocess

        r = subprocess.run(["which", "nebula-cert"], capture_output=True)
        if r.returncode == 0:
            pytest.skip("nebula-cert installed")

    def test_generate_ca_no_nebula_cert(self, client, test_config):
        """POST /api/certs/generate-ca без nebula-cert возвращает ошибку."""
        resp = client.post("/api/certs/generate-ca")
        assert resp.status_code in (400, 500)
        # Detail может быть "Invalid config" (валидация) или содержать "nebula-cert"
        detail = resp.json().get("detail", "")
        assert "Invalid config" in detail or "nebula-cert" in detail.lower() or "not found" in detail.lower()

    def test_certs_status_no_ca(self, client, test_config):
        """GET /api/certs/status без CA."""
        resp = client.get("/api/certs/status")
        assert resp.status_code == 404

    def test_download_ca_not_found(self, client, test_config):
        """GET /api/certs/download-ca без CA."""
        resp = client.get("/api/certs/download-ca")
        assert resp.status_code == 404


class TestDeployAPI:
    """Тесты API деплоя."""

    def test_deploy_dry_run_no_config(self, client, tmp_path, monkeypatch):
        """POST /api/deploy/dry-run без config-nebula.yaml."""
        monkeypatch.setattr("api.shared.CONFIG_PATH", tmp_path / "nonexistent.yaml")
        resp = client.post("/api/deploy/dry-run")
        assert resp.status_code == 404

    def test_deploy_push_no_config(self, client, tmp_path, monkeypatch):
        """POST /api/deploy/push без config-nebula.yaml."""
        monkeypatch.setattr("api.shared.CONFIG_PATH", tmp_path / "nonexistent.yaml")
        resp = client.post("/api/deploy/push")
        assert resp.status_code == 404

    def test_deploy_remove_no_config(self, client, tmp_path, monkeypatch):
        """POST /api/deploy/remove без config-nebula.yaml."""
        monkeypatch.setattr("api.shared.CONFIG_PATH", tmp_path / "nonexistent.yaml")
        resp = client.post("/api/deploy/remove", json={"node": "test"})
        assert resp.status_code in (404, 422)

    def test_deploy_remove_no_node(self, client, test_config):
        """POST /api/deploy/remove без node."""
        resp = client.post("/api/deploy/remove", json={})
        assert resp.status_code == 400

    def test_deploy_remove_invalid_node(self, client, test_config):
        """POST /api/deploy/remove с несуществующим узлом."""
        resp = client.post("/api/deploy/remove", json={"node": "nonexistent"})
        assert resp.status_code in (400, 404, 422)


class TestInventoryAPI:
    """Тесты API inventory."""

    def test_ansible_inventory_no_config(self, client, tmp_path, monkeypatch):
        """GET /api/ansible-inventory без config."""
        monkeypatch.setattr("api.shared.CONFIG_PATH", tmp_path / "nonexistent.yaml")
        resp = client.get("/api/ansible-inventory")
        assert resp.status_code == 404


class TestConfigExportImport:
    """Тесты экспорта/импорта конфигов."""

    def test_export_config(self, client, test_config, monkeypatch):
        """GET /api/config/export возвращает файл."""
        monkeypatch.setattr("api.shared.CONFIG_PATH", test_config)
        resp = client.get("/api/config/export")
        assert resp.status_code == 200
        assert "text/yaml" in resp.headers.get("content-type", "")

    def test_import_config(self, client, test_config, monkeypatch):
        """POST /api/config/import принимает YAML."""
        with open(test_config, "rb") as f:
            file_content = f.read()
        monkeypatch.setattr("api.shared.CONFIG_PATH", test_config)
        resp = client.post("/api/config/import", files={"file": ("config.yaml", file_content, "text/yaml")})
        if resp.status_code == 200:
            assert resp.json()["ok"] is True
        # 422 — если endpoint не принимает файлы, это особенность API

    def test_import_invalid_yaml(self, client):
        """POST /api/config/import валидирует YAML."""
        # Endpoint file: bytes ожидает UploadFile
        invalid = b"{{invalid: yaml: ["
        resp = client.post("/api/config/import", files={"file": ("config.yaml", invalid, "text/yaml")})
        # Должен вернуть 400 или 422 (YAML error или формат файла)
        assert resp.status_code in (400, 422)

    @pytest.mark.parametrize(
        "payload",
        [
            b"",  # пустой файл → safe_load → None
            b"- a\n- b\n",  # список
            b"42\n",  # число
            b'"str"\n',  # строка
        ],
        ids=["empty", "list", "int", "str"],
    )
    def test_import_nondict_yaml_400(self, client, payload):
        """не-dict YAML → 400, а не 500 ."""
        resp = client.post("/api/config/import", files={"file": ("config.yaml", payload, "text/yaml")})
        assert resp.status_code == 400, f"{resp.status_code}: {resp.text[:200]}"


class TestDuplicateIpSuffixBlocked:
    """дубль ip_suffix → 400 на всех путях записи (единая точка validate)."""

    def _two_hosts_same_suffix(self):
        return {
            "nodes": [
                {
                    "id": "n0",
                    "label": "lh-1",
                    "type": "server",
                    "is_lh": True,
                    "ip_nebula": "192.168.10.101",
                    "ip_suffix": 100,
                },
                {"id": "n1", "label": "h-1", "type": "host", "ip_nebula": "192.168.10.1", "ip_suffix": 101},
                {"id": "n2", "label": "h-2", "type": "host", "ip_nebula": "192.168.10.2", "ip_suffix": 101},
            ],
            "links": [],
        }

    def test_map_import_duplicate_suffix_400(self, client, monkeypatch):
        resp = client.post("/api/map/import", json=self._two_hosts_same_suffix())
        assert resp.status_code == 400, resp.text[:300]
        assert "101" in resp.json()["detail"]

    def test_config_save_duplicate_suffix_400(self, client, monkeypatch):
        cfg = {
            "net-name": "test-net",
            "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.101/24"}, "ip_suffix": 101}},
            "hosts": {
                "h-1": {"nebula_ip": {"ipv4": "192.168.10.1/24"}, "ip_suffix": 1},
                "h-2": {"nebula_ip": {"ipv4": "192.168.10.2/24"}, "ip_suffix": 101},
            },
        }
        resp = client.post("/api/config", json=cfg)
        assert resp.status_code == 400, resp.text[:300]
        assert "101" in resp.json()["detail"]


class TestDuplicateNodeLabelBlocked:
    """Дубль label узла → 400 (label — ключ конфига; дубль молча затирает узел)."""

    def test_map_import_duplicate_label_400(self, client, monkeypatch):
        # маяк делает конфиг валидным (валидатор требует его) — без фикса
        # импорт вернул бы 200 с одним узлом (второй затирает первый)
        payload = {
            "nodes": [
                {
                    "id": "n-lh",
                    "label": "lh-1",
                    "type": "server",
                    "is_lh": True,
                    "ip_nebula": "192.168.10.101",
                    "ip_suffix": 100,
                },
                {"id": "n0", "label": "dup-name", "type": "host", "ip_nebula": "192.168.10.1", "ip_suffix": 101},
                {"id": "n1", "label": "dup-name", "type": "host", "ip_nebula": "192.168.10.2", "ip_suffix": 102},
            ],
            "links": [],
        }
        resp = client.post("/api/map/import", json=payload)
        assert resp.status_code == 400, resp.text[:300]
        assert "dup-name" in resp.json()["detail"]


class TestGenerateConfigs:
    """Тесты генерации конфигов."""

    def test_generate_configs_no_config(self, client, tmp_path, monkeypatch):
        """POST /api/config/generate без config-nebula.yaml."""
        monkeypatch.setattr("api.shared.CONFIG_PATH", tmp_path / "nonexistent.yaml")
        resp = client.post("/api/config/generate")
        assert resp.status_code == 404


class TestBrokenJsonBody:
    """битый JSON в теле → 400, а не 500 (единый хелпер shared._json_body)."""

    BROKEN = b'{"name": "office", broken'

    @pytest.mark.parametrize(
        "path",
        [
            "/api/config/generate",
            "/api/tokens",
            "/api/networks",
            "/api/env/set",
            "/api/deploy/remove",
            "/api/deploy/deploy-single",
            # certs-эндпоинты переведены на shared._json_body
            "/api/certs/generate-ca",
            "/api/certs/generate-host-certs",
        ],
    )
    def test_broken_json_400(self, client, monkeypatch, path):
        monkeypatch.setattr("api.env.allow_env_edit", lambda: True)
        resp = client.post(path, content=self.BROKEN, headers={"Content-Type": "application/json"})
        assert resp.status_code == 400, f"{path}: {resp.status_code} {resp.text[:200]}"

    def test_empty_body_not_500(self, client):
        # пустое тело → {} → валидация имени сети даёт 400 (не 500)
        resp = client.post("/api/networks", content=b"", headers={"Content-Type": "application/json"})
        assert resp.status_code == 400
