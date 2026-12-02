"""Global pytest fixtures for nebula-manager tests."""

import os
import pathlib
import shutil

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
