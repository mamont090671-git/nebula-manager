"""Global pytest fixtures for nebula-manager tests."""

import os
import pathlib
import shutil
import subprocess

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


def _ensure_clean_output():
    """Ensure output/ca/ doesn't exist (tests need it missing)."""
    ca_dir = PROJECT_DIR / "output" / "ca"
    if ca_dir.exists():
        shutil.rmtree(ca_dir)


# Create ORIG_CONFIG if it doesn't exist
if not ORIG_CONFIG.exists() and CONFIG_PATH.exists():
    shutil.copy2(CONFIG_PATH, ORIG_CONFIG)

# Clean output before tests
_ensure_clean_output()


@pytest.fixture(autouse=True)
def _restore_config():
    """Restore config-nebula.yaml before each test."""
    _ensure_config_nebula()
    _ensure_clean_output()
    yield
    # Restore after tests
    if ORIG_CONFIG.exists():
        shutil.copy2(ORIG_CONFIG, CONFIG_PATH)
    _ensure_clean_output()


@pytest.fixture
def test_config_for_integration(tmp_path):
    """Create a minimal valid config for integration tests."""
    config_yaml = """net-name: test-net
dev: nebula1
in_pub: 203.0.113.1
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
