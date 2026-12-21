"""Global pytest fixtures for nebula-manager tests."""

import os

import pytest

# Disable API auth for all tests
os.environ["NEBULA_MANAGER_TEST_MODE"] = "1"


@pytest.fixture(autouse=True)
def _hermetic_env(tmp_path, monkeypatch):
    """Изоляция тестов от боевого .env проекта.

    Флаги ALLOW_DEPLOY/ALLOW_NETWORKS и токен читаются из _PROJECT_DIR/.env в
    момент вызова. Без этой фикстуры suite зависит от живого .env: если админ
    выставит флаги в false через админку, RBAC-тесты получают 403 вместо 200.
    Патч на tmp_path / "data" + .env с флагами true → suite герметичен при любом
    .env и при любом дефолте кода (дефолты ALLOW_* = False, fail-closed).
    Отдельный подкаталог "data" — чтобы тесты TestB5DockerEnvResilience, которые
    патчат _get_project_dir на tmp_path напрямую, не конфликтовали с .env фикстуры.

    SQLite-БД сетей (data_dir()/nebula.db) резолвится через data_dir() →
    _PROJECT_DIR (патчится здесь) → БД каждого теста изолирована в tmp_path.
    """
    import config.server_config as sc

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(sc, "_PROJECT_DIR", data_dir)
    (data_dir / ".env").write_text("ALLOW_DEPLOY=true\nALLOW_NETWORKS=true\n")


@pytest.fixture
def test_config_for_integration(tmp_path):
    """Создаёт минимальный валидный конфиг сети для интеграционных тестов.

    YAML-файл больше не является хранилищем — это источник данных для сидинга
    БД (фикстура client в test_api_integration.py читает его и пишет в БД
    через repository.upsert_network).
    """
    config_yaml = """net-name: test-net
dev: nebula1
in_pub: ./in_pub.pem
lighthouse:
  lh-1:
    groups: home,admin
    nebula_ip:
      ipv4: 192.168.10.101/24
    port: "4242"
    public_ip: 203.0.113.1
    am_lighthouse: true
hosts:
  server-1:
    groups: home,ssh
    nebula_ip:
      ipv4: 192.168.10.100/24
    port: "1194"
    public_ip: 203.0.113.2
    ssh_target: root@192.168.1.10:/etc/nebula
blocklist: []
"""
    config_path = tmp_path / "config-nebula.yaml"
    config_path.write_text(config_yaml)
    return config_path
