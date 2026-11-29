"""
Integration tests for certificates and deploy APIs with mocks.
"""

import pathlib
import subprocess
import sys
import os
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
import yaml
from fastapi.testclient import TestClient

from main import app

TEST_DIR = pathlib.Path(__file__).resolve().parent


@pytest.fixture
def valid_config(tmp_path):
    """Создаём валидный config-nebula.yaml в tmp_path."""
    config = {
        "net-name": "test-net",
        "dev": "nebula1",
        "in_pub": "203.0.113.1",
        "lighthouse": {
            "lh-1": {
                "groups": "home,admin",
                "nebula_ip": {"ipv4": "192.168.10.101/24"},
                "port": "4242",
                "public_ip": "203.0.113.1",
                "am_lighthouse": True,
            }
        },
        "hosts": {
            "server-1": {
                "groups": "home,ssh",
                "nebula_ip": {"ipv4": "192.168.10.100/24"},
                "port": "1194",
                "public_ip": "203.0.113.2",
                "ssh_target": "root@192.168.1.10:/etc/nebula",
            }
        },
        "blocklist": [],
    }
    config_path = tmp_path / "config-nebula.yaml"
    with open(config_path, "w") as f:
        yaml.dump(config, f)
    return config_path


@pytest.fixture
def client(valid_config):
    """Копируем конфиг в PROJECT_DIR и создаём клиент."""
    proj_dir = TEST_DIR.parent
    import shutil

    shutil.copy(valid_config, proj_dir / "config-nebula.yaml")
    yield TestClient(app)
    (proj_dir / "config-nebula.yaml").unlink(missing_ok=True)


class TestCertsGenerateCA:
    """Тесты генерации CA с mock nebula-cert."""

    def test_generate_ca_success(self, client, tmp_path):
        """CA генерируется успешно."""
        mock_result = MagicMock()
        mock_result.returncode = 0

        ca_dir = tmp_path / "output" / "ca"
        ca_dir.mkdir(parents=True)

        def side_effect(cmd, **kwargs):
            if cmd[0] == "which":
                r = MagicMock()
                r.returncode = 0
                r.stdout = "/usr/local/bin/nebula-cert"
                return r
            return mock_result

        with patch("subprocess.run", side_effect=side_effect) as mock_run, patch("main.OUTPUT_DIR", ca_dir):
            resp = client.post("/api/certs/generate-ca")
            assert resp.status_code == 200
            assert resp.json()["ok"] is True
            assert mock_run.call_count >= 2  # which + ca generate

    def test_generate_ca_failed(self, client, tmp_path):
        """Ошибка генерации CA возвращается."""
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stderr = "error: permission denied"

        ca_dir = tmp_path / "output" / "ca"
        ca_dir.mkdir(parents=True)

        def side_effect(cmd, **kwargs):
            if cmd[0] == "which":
                r = MagicMock()
                r.returncode = 0
                r.stdout = "/usr/local/bin/nebula-cert"
                return r
            return mock_result

        with patch("subprocess.run", side_effect=side_effect) as mock_run, patch("main.OUTPUT_DIR", ca_dir):
            resp = client.post("/api/certs/generate-ca")
            assert resp.status_code == 500
            assert "CA generation failed" in resp.json()["detail"]

    def test_generate_ca_timeout(self, client, tmp_path):
        """Таймаут генерации CA возвращается."""
        ca_dir = tmp_path / "output" / "ca"
        ca_dir.mkdir(parents=True)

        call_count = [0]

        def side_effect(cmd, **kwargs):
            call_count[0] += 1
            if cmd[0] == "which":
                r = MagicMock()
                r.returncode = 0
                r.stdout = "/usr/local/bin/nebula-cert"
                return r
            if call_count[0] == 2:
                raise subprocess.TimeoutExpired(cmd, 30)
            r = MagicMock()
            r.returncode = 0
            return r

        with patch("subprocess.run", side_effect=side_effect), patch("main.OUTPUT_DIR", ca_dir):
            resp = client.post("/api/certs/generate-ca")
            assert resp.status_code == 500
            assert "timed out" in resp.json()["detail"]


class TestCertsGenerateHostCerts:
    """Тесты генерации сертификатов узлов с mock."""

    def test_generate_host_certs_success(self, client, tmp_path):
        """Сертификаты узлов генерируются."""
        mock_result = MagicMock()
        mock_result.returncode = 0

        ca_dir = tmp_path / "output" / "ca"
        ca_dir.mkdir(parents=True)
        ca_crt = ca_dir / "ca.crt"
        ca_crt.write_text("FAKE CA CERT")

        with (
            patch("subprocess.run", return_value=mock_result) as mock_run,
            patch("main.OUTPUT_DIR", tmp_path / "output"),
        ):
            resp = client.post("/api/certs/generate-host-certs")
            assert resp.status_code == 200
            body = resp.json()
            assert "success" in body
            assert "failed" in body
            assert "lh-1" in body["success"]
            assert "server-1" in body["success"]


class TestDeployDryRun:
    """Тесты dry-run деплоя."""

    def test_dry_run_with_nodes(self, client, tmp_path):
        """Dry-run показывает узлы для деплоя."""
        output_dir = tmp_path / "output"
        lh_dir = output_dir / "lh-1"
        lh_dir.mkdir(parents=True)
        (lh_dir / "config.yaml").write_text("fake")
        (lh_dir / "lh-1.crt").write_text("fake")

        server_dir = output_dir / "server-1"
        server_dir.mkdir(parents=True)
        (server_dir / "config.yaml").write_text("fake")

        with patch("main.OUTPUT_DIR", output_dir):
            resp = client.post("/api/deploy/dry-run")
            assert resp.status_code == 200
            body = resp.json()
            assert "would_deploy" in body
            # Только server-1 имеет ssh_target, lh-1 без него
            assert len(body["would_deploy"]) == 1
            assert body["would_deploy"][0]["node"] == "server-1"

    def test_dry_run_skip_no_ssh(self, client, tmp_path):
        """Узел без ssh_target пропускается."""
        output_dir = tmp_path / "output"
        lh_dir = output_dir / "lh-1"
        lh_dir.mkdir(parents=True)
        (lh_dir / "config.yaml").write_text("fake")

        with patch("main.OUTPUT_DIR", output_dir):
            resp = client.post("/api/deploy/dry-run")
            assert resp.status_code == 200
            body = resp.json()
            assert "would_skip" in body
            assert any(s.get("node") == "lh-1" for s in body["would_skip"])


class TestDeployPush:
    """Тесты push деплоя с mock SSH."""

    def test_push_success(self, client, tmp_path):
        """Успешный деплой."""
        output_dir = tmp_path / "output"
        lh_dir = output_dir / "lh-1"
        lh_dir.mkdir(parents=True)
        for f in ["config.yaml", "lh-1.crt", "lh-1.key"]:
            (lh_dir / f).write_text("fake")

        server_dir = output_dir / "server-1"
        server_dir.mkdir(parents=True)
        for f in ["config.yaml", "server-1.crt", "server-1.key"]:
            (server_dir / f).write_text("fake")

        call_count = [0]

        def side_effect(cmd, **kwargs):
            call_count[0] += 1
            r = MagicMock()
            r.returncode = 0
            r.stdout = "nebula is running"
            r.stderr = ""
            if call_count[0] == 1:
                # which nebula-cert
                r.returncode = 0
                r.stdout = "/usr/local/bin/nebula-cert"
            return r

        service_template = pathlib.Path(__file__).resolve().parent.parent / "templates" / "nebula.service"

        with (
            patch("subprocess.run", side_effect=side_effect) as mock_run,
            patch("main.OUTPUT_DIR", output_dir),
            patch("main.TEMPLATE_PATH", service_template),
        ):
            resp = client.post("/api/deploy/push")
            assert resp.status_code == 200
            body = resp.json()
            assert "deployed" in body
            assert len(body["deployed"]) >= 1


class TestAnsibleInventory:
    """Тесты Ansible inventory."""

    def test_inventory_json(self, client, tmp_path):
        """Inventory возвращает JSON."""
        output_dir = tmp_path / "output"
        output_dir.mkdir(parents=True)

        with patch("main.OUTPUT_DIR", output_dir):
            resp = client.get("/api/ansible-inventory")
            assert resp.status_code == 200
            body = resp.json()
            assert "all" in body
            assert "children" in body["all"]

    def test_inventory_download(self, client, tmp_path):
        """Скачивание inventory."""
        output_dir = tmp_path / "output"
        output_dir.mkdir(parents=True)

        with patch("main.OUTPUT_DIR", output_dir):
            resp = client.get("/api/ansible-inventory/download")
            assert resp.status_code == 200
            assert "application/json" in resp.headers.get("content-type", "")
            body = resp.json()
            assert "all" in body
            assert "children" in body["all"]
