"""Тесты логирования API эндпоинтов."""

import os
import sys
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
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

    monkeypatch.setenv("NEBULA_CONFIG_PATH", str(test_cfg))
    monkeypatch.setenv("NEBULA_MANAGER_TOKENS_PATH", str(tmp_path / "tokens.yaml"))
    monkeypatch.setenv("NEBULA_MANAGER_NETWORKS_DIR", str(tmp_path / "networks"))

    # Создаём директории
    (tmp_path / "networks").mkdir(exist_ok=True)

    # Перегружаем модули с новыми путями
    import importlib

    import api.shared
    import config.validator

    importlib.reload(api.shared)
    importlib.reload(config.validator)

    return TestClient(app)


def test_network_creation_logging(client):
    """Проверить что создание сети логируется."""
    with patch("api.networks.logger") as mock_logger:
        # Создать сеть
        response = client.post("/api/networks", json={"name": "test-net"})
        assert response.status_code == 200

        # Проверить что логирование было вызвано
        mock_logger.info.assert_called()
        # Проверить что в логе есть упоминание создания сети
        calls = [str(call) for call in mock_logger.info.call_args_list]
        assert any("Creating network" in call for call in calls)


def test_network_deletion_logging(client):
    """Проверить что удаление сети логируется."""
    with patch("api.networks.logger") as mock_logger:
        # Создать сеть
        client.post("/api/networks", json={"name": "test-del"})

        # Удалить сеть
        response = client.delete("/api/networks/test-del")
        assert response.status_code == 200

        # Проверить что логирование было вызвано
        mock_logger.info.assert_called()
        calls = [str(call) for call in mock_logger.info.call_args_list]
        assert any("Deleting network" in call for call in calls)


def test_token_creation_logging(client):
    """Проверить что создание токена логируется."""
    with patch("api.tokens.logger") as mock_logger:
        # Создать токен
        response = client.post("/api/tokens", json={"network": "test-net", "ttl_days": 30})
        assert response.status_code == 200

        # Проверить что логирование было вызвано
        mock_logger.info.assert_called()
        calls = [str(call) for call in mock_logger.info.call_args_list]
        assert any("Token creation request" in call for call in calls)


def test_validation_error_logging():
    """Проверить что ошибки валидации логируются."""
    with patch("config.validator.logger") as mock_logger:
        from config.validator import ConfigValidator

        # Валидировать пустой конфиг (без lighthouse)
        is_valid, error = ConfigValidator.validate({})
        assert not is_valid

        # Проверить что логирование было вызвано
        mock_logger.warning.assert_called()
        calls = [str(call) for call in mock_logger.warning.call_args_list]
        assert any("Validation failed" in call for call in calls)


def test_save_validated_config_logging(client):
    """Проверить что ошибки сохранения конфигурации логируются."""
    with patch("api.shared.logger") as mock_logger:
        # Сохранить невалидный конфиг (без lighthouse)
        response = client.post("/api/config", json={"net-name": "test"})
        assert response.status_code == 400

        # Проверить что логирование было вызвано
        mock_logger.warning.assert_called()
        calls = [str(call) for call in mock_logger.warning.call_args_list]
        assert any("Config validation failed" in call for call in calls)
