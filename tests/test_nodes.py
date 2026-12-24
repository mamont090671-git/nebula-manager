"""Tests for node system info endpoint."""

import subprocess
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from main import app


@pytest.fixture
def client():
    """Test client for API with TEST_MODE=1 (bypass auth)."""
    import os

    os.environ["NEBULA_MANAGER_TEST_MODE"] = "1"
    client = TestClient(app)
    yield client
    os.environ.pop("NEBULA_MANAGER_TEST_MODE", None)


@pytest.fixture
def config_with_ssh_node():
    """Config with a node that has ssh_target."""
    return {
        "lighthouse": {
            "lh-1": {
                "groups": "home",
                "nebula_ip": {"ipv4": "10.0.0.100"},
                "port": "4242",
                "am_lighthouse": True,
            },
        },
        "hosts": {
            "test-node": {
                "groups": "home",
                "nebula_ip": {"ipv4": "10.0.0.1"},
                "ssh_target": "root@10.0.0.1",
            },
        },
    }


def test_system_info_endpoint_success(client, config_with_ssh_node, monkeypatch):
    """Endpoint /api/node/{name}/system-info returns OS info."""
    from api import repository

    repository.upsert_network("default", config_with_ssh_node)

    # Mock SSH to return system info
    def mock_ssh_run(cmd, **kwargs):
        mock = MagicMock()
        mock.returncode = 0
        mock.stdout = "OS: Ubuntu 22.04.3 LTS\nARCH: x86_64\nINIT: systemd\nROOT: 0"
        mock.stderr = ""
        return mock

    monkeypatch.setattr(subprocess, "run", mock_ssh_run)

    resp = client.get("/api/node/test-node/system-info")
    assert resp.status_code == 200
    data = resp.json()

    assert data["os"] == "Ubuntu 22.04.3 LTS"
    assert data["arch"] == "x86_64"
    assert data["init_system"] == "systemd"
    assert data["supported"] is True
    assert data["has_root"] is True
    assert data["warnings"] == []


def test_system_info_endpoint_unsupported_init(client, config_with_ssh_node, monkeypatch):
    """Endpoint returns warning for unsupported init system."""
    from api import repository

    repository.upsert_network("default", config_with_ssh_node)

    # Mock SSH to return unknown init system
    def mock_ssh_run(cmd, **kwargs):
        mock = MagicMock()
        mock.returncode = 0
        mock.stdout = "OS: Custom Linux\nARCH: x86_64\nINIT: unknown\nROOT: 0"
        mock.stderr = ""
        return mock

    monkeypatch.setattr(subprocess, "run", mock_ssh_run)

    resp = client.get("/api/node/test-node/system-info")
    assert resp.status_code == 200
    data = resp.json()

    assert data["init_system"] == "unknown"
    assert data["supported"] is False
    assert len(data["warnings"]) > 0
    assert any("not supported" in w for w in data["warnings"])


def test_system_info_endpoint_no_root(client, config_with_ssh_node, monkeypatch):
    """Endpoint returns warning when no root access."""
    from api import repository

    repository.upsert_network("default", config_with_ssh_node)

    # Mock SSH to return non-root user
    def mock_ssh_run(cmd, **kwargs):
        mock = MagicMock()
        mock.returncode = 0
        mock.stdout = "OS: Ubuntu 22.04.3 LTS\nARCH: x86_64\nINIT: systemd\nROOT: 1000"
        mock.stderr = ""
        return mock

    monkeypatch.setattr(subprocess, "run", mock_ssh_run)

    resp = client.get("/api/node/test-node/system-info")
    assert resp.status_code == 200
    data = resp.json()

    assert data["has_root"] is False
    assert len(data["warnings"]) > 0
    assert any("No root access" in w for w in data["warnings"])


def test_system_info_endpoint_no_ssh_target(client):
    """Endpoint returns error for node without ssh_target."""
    from api import repository

    config = {
        "lighthouse": {
            "lh-1": {
                "groups": "home",
                "nebula_ip": {"ipv4": "10.0.0.100"},
                "port": "4242",
                "am_lighthouse": True,
            },
        },
        "hosts": {
            "no-ssh-node": {
                "groups": "home",
                "nebula_ip": {"ipv4": "10.0.0.2"},
            },
        },
    }
    repository.upsert_network("default", config)

    resp = client.get("/api/node/no-ssh-node/system-info")
    assert resp.status_code == 200
    data = resp.json()

    assert "error" in data
    assert "no ssh_target" in data["error"]


def test_system_info_endpoint_node_not_found(client):
    """Endpoint returns 404 for non-existent node."""
    from api import repository

    repository.upsert_network("default", {"lighthouse": {}, "hosts": {}})

    resp = client.get("/api/node/nonexistent/system-info")
    assert resp.status_code == 404
