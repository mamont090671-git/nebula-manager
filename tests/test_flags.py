"""опциональные кнопки тулбара Deploy и Networks.

Флаги .env ALLOW_DEPLOY / ALLOW_NETWORKS по аналогии с ALLOW_SHUTDOWN:
- ALLOW_DEPLOY=false → POST /api/deploy/push (массовый деплой) = 403;
  индивидуальный POST /api/deploy/deploy-single НЕ гейтится.
- ALLOW_NETWORKS=false → POST /api/networks (создание сети) = 403;
  DELETE /api/networks/{name} НЕ гейтится.
- GET /api/flags-status отдаёт состояние обоих флагов (по образцу /shutdown-status).
- Дефолт обоих флагов — False (fail-closed): ключа в .env нет → выключено.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

import config.server_config as sc
from main import app


@pytest.fixture
def env_dir(tmp_path, monkeypatch):
    """Изолированный .env: monkeypatch _PROJECT_DIR server_config → tmp_path.

    load_env_file читает модульный глобал _PROJECT_DIR в момент вызова, поэтому
    патч работает (ср. test_rbac.py::test_set_env_var_survives_env_readonly).
    """
    monkeypatch.setattr(sc, "_PROJECT_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def client(env_dir):
    return TestClient(app)


def _write_env(tmp_path, **flags):
    lines = [f"{k}={v}" for k, v in flags.items()]
    (tmp_path / ".env").write_text("\n".join(lines) + "\n")


def test_flags_default_false(client, env_dir):
    """Дефолт: ключей в .env нет → оба флага False (fail-closed)."""
    _write_env(env_dir)  # пустой .env
    r = client.get("/api/flags-status")
    assert r.status_code == 200
    assert r.json() == {"allow_deploy": False, "allow_networks": False}


def test_flags_status_endpoint(client, env_dir):
    """GET /api/flags-status отражает .env в момент вызова (живой toggle)."""
    _write_env(env_dir, ALLOW_DEPLOY="false", ALLOW_NETWORKS="false")
    r = client.get("/api/flags-status")
    assert r.json() == {"allow_deploy": False, "allow_networks": False}
    # Живой toggle без рестарта: меняем .env → следующий запрос видит новое
    _write_env(env_dir, ALLOW_DEPLOY="true", ALLOW_NETWORKS="true")
    r = client.get("/api/flags-status")
    assert r.json() == {"allow_deploy": True, "allow_networks": True}


def test_bulk_deploy_403_when_flag_off(client, env_dir):
    """ALLOW_DEPLOY=false → массовый деплой (POST /api/deploy/push) = 403."""
    _write_env(env_dir, ALLOW_DEPLOY="false")
    r = client.post("/api/deploy/push")
    assert r.status_code == 403
    assert "ALLOW_DEPLOY" in r.json()["detail"]


def test_rotate_deploy_403_when_flag_off(client, env_dir):
    """F8: ALLOW_DEPLOY=false → деплой ротации CA (POST /api/certs/rotate-deploy) = 403.

    Ротация деплоит на все узлы (trust bundle + host certs) — та же fail-closed
    семантика, что у /api/deploy/push: при выключенном массовом деплое ротация
    заблокирована. Якорь обхода гейта: без гейта ротация шла бы дальше и дала
    404 (нет bundle) вместо 403.
    """
    _write_env(env_dir, ALLOW_DEPLOY="false")
    r = client.post("/api/certs/rotate-deploy", json={"phase": "trust"})
    assert r.status_code == 403
    assert "ALLOW_DEPLOY" in r.json()["detail"]


def test_deploy_single_not_gated_when_flag_off(client, env_dir):
    """ALLOW_DEPLOY=false НЕ блокирует индивидуальный деплой с карточки узла.

    Эндпоинт не должен отдавать 403-флага;
    его ответ (404/400/500 — зависит от наличия узла и артефактов) не важен,
    важно отсутствие именно флага-гейта.
    """
    _write_env(env_dir, ALLOW_DEPLOY="false")
    r = client.post("/api/deploy/deploy-single", json={"node": "nosuchnode"})
    assert r.status_code != 403
    assert "ALLOW_DEPLOY" not in str(r.json().get("detail", ""))


def test_create_network_403_when_flag_off(client, env_dir):
    """ALLOW_NETWORKS=false → создание сети (POST /api/networks) = 403."""
    _write_env(env_dir, ALLOW_NETWORKS="false")
    r = client.post("/api/networks", json={"name": "flagtest"})
    assert r.status_code == 403
    assert "ALLOW_NETWORKS" in r.json()["detail"]


def test_delete_network_not_gated_when_flag_off(client, env_dir):
    """ALLOW_NETWORKS=false НЕ блокирует удаление сети (запрещено только
    создание дополнительных сетей)."""
    _write_env(env_dir, ALLOW_NETWORKS="false")
    r = client.delete("/api/networks/nosuchnet")
    # Не 403-флаг; 404 (нет такой сети) — ожидаемый ответ
    assert r.status_code != 403 or "ALLOW_NETWORKS" not in str(r.json().get("detail", ""))


def test_flags_keys_whitelisted_for_env_set(env_dir, monkeypatch):
    """ALLOW_DEPLOY/ALLOW_NETWORKS в ALLOWED_ENV_KEYS → меняются через
    POST /api/env/set при ALLOW_ENV_EDIT=true."""
    from api import shared

    monkeypatch.setattr(shared, "ENV_PATH", env_dir / ".env")
    assert "ALLOW_DEPLOY" in shared.ALLOWED_ENV_KEYS
    assert "ALLOW_NETWORKS" in shared.ALLOWED_ENV_KEYS
    _write_env(env_dir, ALLOW_ENV_EDIT="true")
    client = TestClient(app)
    r = client.post("/api/env/set", json={"key": "ALLOW_DEPLOY", "value": "false"})
    assert r.status_code == 200
    r = client.get("/api/flags-status")
    assert r.json()["allow_deploy"] is False
    # _set_env_var пишет и в os.environ — чистим, чтобы не протечь в другие тесты
    os.environ.pop("ALLOW_DEPLOY", None)


def test_allow_defaults_sync_across_sources(tmp_path, monkeypatch):
    """ALLOW_* дефолты совпадают во всех источниках.

    Генерируемый .env (entrypoint.sh, .env.example, install.sh) несёт явные
    значения: ENV_EDIT/SHUTDOWN=true (безопасные операции), DEPLOY/NETWORKS=
    false (опасные операции — выключены). Фолбэк кода (_load_bool) — False
    для всех флагов: ключа в .env нет → операция заблокирована (fail-closed).
    """
    import re

    project = os.path.dirname(os.path.dirname(__file__))
    expected = {
        "ALLOW_ENV_EDIT": "true",
        "ALLOW_SHUTDOWN": "true",
        "ALLOW_DEPLOY": "false",
        "ALLOW_NETWORKS": "false",
    }
    for fname in ("entrypoint.sh", ".env.example", "install.sh"):
        with open(os.path.join(project, fname), encoding="utf-8") as f:
            text = f.read()
        found = re.findall(r"(ALLOW_(?:ENV_EDIT|SHUTDOWN|DEPLOY|NETWORKS))=(\w+)", text)
        assert found, f"{fname}: строки ALLOW_* не найдены"
        for key, val in found:
            assert val == expected[key], f"{fname}: {key}={val} — расхождение с {expected[key]}"

    # Таблицы доков (architecture.md / architecture-EN.md): колонка дефолтов == expected.
    # Якорил класс «доки забыли обновить» — рассинхрон пережил фикс 347e941, потому
    # что якорь проверял только скрипты + код, но не доки.
    for fname in ("docs/architecture.md", "docs/architecture-EN.md"):
        with open(os.path.join(project, fname), encoding="utf-8") as f:
            text = f.read()
        found = re.findall(
            r"\|\s*`ALLOW_(ENV_EDIT|SHUTDOWN|DEPLOY|NETWORKS)`\s*\|\s*`(true|false)`\s*\|",
            text,
        )
        assert found, f"{fname}: строки ALLOW_* в таблице не найдены"
        for key, val in found:
            assert val == expected[f"ALLOW_{key}"], (
                f"{fname}: ALLOW_{key} default={val} — расхождение с {expected['ALLOW_' + key]}"
            )

    # Фолбэк кода — fail-closed (False), когда ключа в .env нет
    monkeypatch.setattr(sc, "_PROJECT_DIR", tmp_path)
    (tmp_path / ".env").write_text("")
    assert sc.allow_env_edit() is False
    assert sc.allow_shutdown() is False
    assert sc.allow_deploy() is False
    assert sc.allow_networks() is False
