"""Global pytest fixtures for nebula-manager tests."""

import os
import pathlib

import pytest

# Disable API auth for all tests
os.environ["NEBULA_MANAGER_TEST_MODE"] = "1"

PROJECT_DIR = pathlib.Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_DIR / "config-nebula.yaml"
ORIG_CONFIG = PROJECT_DIR / "config-nebula.yaml.orig"


def _ensure_config_nebula():
    """Ensure config-nebula.yaml exists (some tests delete/overwrite it)."""
    if not CONFIG_PATH.exists() or CONFIG_PATH.stat().st_size == 0:
        # Создаём минимальный валидный конфиг (не из примера — примера больше нет)
        minimal = {
            "net-name": "test-network",
            "lighthouse": {
                "lh-1": {
                    "groups": "home,admin",
                    "nebula_ip": {"ipv4": "192.168.10.101/24"},
                    "port": "4242",
                    "public_ip": "203.0.113.1",
                    "am_lighthouse": True,
                }
            },
            "hosts": {},
            "blocklist": [],
        }
        import yaml

        with open(CONFIG_PATH, "w") as f:
            yaml.dump(minimal, f)


# Никогда не создаём ORIG_CONFIG — он только стирает конфиг при первом запуске тестов
# CONFIG_PATH НЕ трогаем — пользовательские данные неприкосновенны


@pytest.fixture(autouse=True)
def _hermetic_env(tmp_path, monkeypatch):
    """Изоляция тестов от боевого .env проекта.

    Флаги ALLOW_DEPLOY/ALLOW_NETWORKS и токен читаются из _PROJECT_DIR/.env в
    момент вызова. Без этой фикстуры suite зависит от живого .env: если админ
    выставил флаги в false через админку, RBAC-тесты получают 403 вместо 200.
    Патч на tmp_path / "data" + .env с флагами true → suite герметичен при любом
    .env и при любом дефолте кода (дефолты ALLOW_* = False, fail-closed).
    Отдельный подкаталог "data" — чтобы тесты TestB5DockerEnvResilience, которые
    патчат _get_project_dir на tmp_path напрямую, не конфликтовали с .env фикстуры.
    """
    import config.server_config as sc

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(sc, "_PROJECT_DIR", data_dir)
    (data_dir / ".env").write_text("ALLOW_DEPLOY=true\nALLOW_NETWORKS=true\n")


@pytest.fixture
def test_config_for_integration(tmp_path):
    """Create a minimal valid config for integration tests."""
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
