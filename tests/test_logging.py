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
    """Test client — БД сетей изолирована autouse-фикстурой _hermetic_env
    (NEBULA_MANAGER_DATA_DIR не ставится → data_dir() = tmp_path/data)."""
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
        # Невалидный конфиг: net-name с пробелом (NETWORK_NAME_RE не пропускает).
        # Раньше пример был «без lighthouse», но на НОВОЙ сети save_config теперь
        # сеит маяк-заглушку (см. test_save_config_seeds_lighthouse_fresh), так
        # что отсутствие lighthouse больше не даёт 400.
        response = client.post("/api/config", json={"net-name": "bad name"})
        assert response.status_code == 400

        # Проверить что логирование было вызвано
        mock_logger.warning.assert_called()
        calls = [str(call) for call in mock_logger.warning.call_args_list]
        assert any("Config validation failed" in call for call in calls)


def test_save_config_seeds_lighthouse_fresh(client):
    """Свежая установка (сети нет в БД): первое сохранение конфига без lighthouse
    сеит маяк-заглушку — сеть создаётся и имя из Settings сохраняется. Фикс
    «нельзя назвать/переименовать сеть супер-админа на свежей установке»."""
    response = client.post("/api/config", json={"net-name": "mynet"})
    assert response.status_code == 200
    cfg = client.get("/api/config").json()
    assert cfg["net-name"] == "mynet"
    assert cfg.get("lighthouse"), "маяк-заглушка должен быть посеем"
