"""
Tests for deployer (mock SSH).
"""

import subprocess
from unittest.mock import MagicMock, patch

import pytest

from config.deployer import Deployer


class TestDeployerArchDetect:
    """Тесты автоопределения архитектуры."""

    @pytest.fixture
    def deployer(self):
        return Deployer()

    def test_x86_64(self, deployer):
        with patch.object(subprocess, "run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="x86_64\n")
            result = deployer.detect_arch("user@host:/path")
            assert result == "amd64"

    def test_aarch64(self, deployer):
        with patch.object(subprocess, "run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="aarch64\n")
            result = deployer.detect_arch("user@host:/path")
            assert result == "arm64"

    def test_armv7l(self, deployer):
        with patch.object(subprocess, "run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="armv7l\n")
            result = deployer.detect_arch("user@host:/path")
            assert result == "arm-7"

    def test_failed_ssh(self, deployer):
        with patch.object(subprocess, "run") as mock_run:
            mock_run.return_value = MagicMock(returncode=1, stdout="")
            result = deployer.detect_arch("user@host:/path")
            assert result is None


class TestDeployerLatestRelease:
    """Тесты получения версии релиза."""

    @pytest.fixture
    def deployer(self):
        return Deployer()

    def test_gh_cli_works(self, deployer):
        with patch.object(subprocess, "run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="v1.8.0\n")
            result = deployer.get_latest_release()
            assert result == "v1.8.0"

    def test_gh_fails_curl_works(self, deployer):
        with patch.object(subprocess, "run") as mock_run:
            # gh fails
            mock_run.side_effect = [
                MagicMock(returncode=1, stdout=""),
                MagicMock(returncode=0, stdout='{"tag_name": "v1.8.0"}'),
            ]
            result = deployer.get_latest_release()
            assert result == "v1.8.0"

    def test_both_fail(self, deployer):
        with patch.object(subprocess, "run") as mock_run:
            mock_run.side_effect = [
                MagicMock(returncode=1, stdout=""),
                MagicMock(returncode=1, stdout=""),
            ]
            result = deployer.get_latest_release()
            assert result is None


class TestDeployerDeployConfigs:
    """Тесты деплоя конфигов."""

    @pytest.fixture
    def deployer(self):
        return Deployer()

    @pytest.fixture
    def config(self):
        return {
            "lighthouse": {
                "lh-1": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.101/24"},
                    "port": "4242",
                    "public_ip": "203.0.113.1",
                    "ssh_target": "admin@203.0.113.1:/etc/nebula",
                }
            },
            "hosts": {
                "server-1": {
                    "groups": "home,ssh",
                    "nebula_ip": {"ipv4": "192.168.10.100/24"},
                    "port": "4242",
                    "public_ip": "203.0.113.2",
                    "ssh_target": "admin@203.0.113.2:/etc/nebula",
                }
            },
        }

    def test_dry_run(self, deployer, config):
        """Dry-run должен показать что будет сделано."""
        with (
            patch.object(Deployer, "deploy_binaries") as mock_bin,
            patch.object(Deployer, "deploy_service") as mock_svc,
            patch("config.deployer.PROJECT_DIR"),
            patch("pathlib.Path.exists", return_value=True),
            patch("pathlib.Path.iterdir", return_value=[]),
        ):
            mock_bin.return_value = (True, "v1.8.0")
            mock_svc.return_value = (True, "ok")

            result = deployer.deploy_configs(config, config["lighthouse"], config["hosts"], dry_run=True)
            assert len(result["deployed"]) == 2
            assert all(e.get("dry_run") for e in result["deployed"])

    def test_skip_no_ssh_target(self, deployer, config):
        """Узлы без ssh_target должны быть пропущены."""
        config_no_ssh = {
            "hosts": {
                "no-ssh": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.100/24"},
                    "port": "4242",
                }
            },
        }
        with patch.object(Deployer, "deploy_binaries"):
            result = deployer.deploy_configs(config_no_ssh, {}, config_no_ssh["hosts"], dry_run=True)
            assert len(result["skipped"]) == 1

    def test_invalid_ssh_target(self, deployer, config):
        """Невалидный ssh_target должен быть ошибкой."""
        config_bad = {
            "hosts": {
                "bad-ssh": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "192.168.10.100/24"},
                    "port": "4242",
                    "ssh_target": "invalid-format",
                }
            },
        }
        with patch.object(Deployer, "deploy_binaries"):
            result = deployer.deploy_configs(config_bad, {}, config_bad["hosts"], dry_run=True)
            assert len(result["failed"]) == 1


class TestDeployerRemoveNebula:
    """Тесты удаления Nebula."""

    @pytest.fixture
    def deployer(self):
        return Deployer()

    def test_success(self, deployer):
        with patch.object(subprocess, "run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="ok")
            ok, msg = deployer.remove_nebula("admin@203.0.113.1", "/etc/nebula")
            assert ok is True
            assert "Nebula removed" in msg
            assert mock_run.call_count == 4

    def test_step_fails(self, deployer):
        with patch.object(subprocess, "run") as mock_run:
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout=""),
                MagicMock(returncode=0, stdout=""),
                MagicMock(returncode=1, stderr="rm: failed"),
                MagicMock(returncode=0, stdout=""),
            ]
            ok, msg = deployer.remove_nebula("admin@203.0.113.1", "/etc/nebula")
            assert ok is False
            assert "failed" in msg


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
