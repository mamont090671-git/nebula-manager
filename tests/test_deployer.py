"""
Tests for deployer (mock SSH).

D1 (2026-12-13): якоря мёртвой цепочки удалены вместе с кодом —
TestRenderTemplate, TestDeployerArchDetect, TestDeployerLatestRelease,
патчи deploy_binaries/deploy_service. Production-деплой: stage_and_launch
→ templates/deploy.sh на узле (юнит и бинарники ставит сам deploy.sh).
"""

import subprocess
from unittest.mock import MagicMock, patch

import pytest

from config.deployer import Deployer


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
        with patch("config.deployer.PROJECT_DIR"), patch("pathlib.Path.exists", return_value=True):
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
        result = deployer.deploy_configs(config_bad, {}, config_bad["hosts"], dry_run=True)
        assert len(result["failed"]) == 1

    def test_b4_physical_types_skipped_in_deploy_configs(self, deployer):
        """B4: физические типы и _deployable=False фильтруются В deploy_configs —
        единый фильтр для dry-run и push (ранее жил только в dry-run эндпоинте)."""
        config_mixed = {
            "hosts": {
                "printer-1": {
                    "groups": "home",
                    "_node_type": "printer",
                    "ssh_target": "root@10.0.0.5",
                },
                "storage-1": {
                    "groups": "home",
                    "_node_type": "storage",
                    "ssh_target": "root@10.0.0.6",
                },
                "router-1": {
                    "groups": "home",
                    "_deployable": False,
                    "ssh_target": "root@10.0.0.7",
                },
                "ok-1": {
                    "groups": "home",
                    "ssh_target": "root@10.0.0.8",
                },
            },
        }
        with patch("pathlib.Path.exists", return_value=True), patch("pathlib.Path.iterdir", return_value=[]):
            result = deployer.deploy_configs(config_mixed, {}, config_mixed["hosts"], dry_run=True)
        skipped = {s["node"] for s in result["skipped"]}
        assert skipped == {"printer-1", "storage-1", "router-1"}
        assert [d["node"] for d in result["deployed"]] == ["ok-1"]


class TestStageAndLaunch:
    """Тесты fire-and-forget деплоя (D4/D5)."""

    @pytest.fixture
    def deployer(self):
        return Deployer()

    @pytest.fixture
    def node_files(self, tmp_path):
        node_dir = tmp_path / "output" / "n1"
        node_dir.mkdir(parents=True)
        (node_dir / "n1.tar.gz").write_text("fake")
        (node_dir / "deploy.sh").write_text("fake")
        return tmp_path

    def test_scp_fail_not_launched(self, deployer, node_files):
        """Ошибка scp (узел недоступен) → launched=False."""
        with (
            patch("config.deployer.PROJECT_DIR", node_files),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value = MagicMock(returncode=1, stderr="Connection refused")
            res = deployer.stage_and_launch("root@h", "/etc/nebula", "n1")
            assert res["launched"] is False
            assert "scp" in res["message"].lower()

    def test_launch_timeout_still_launched(self, deployer, node_files):
        """D4: обрыв тунеля при запуске НЕ провал → launched=True."""
        with (
            patch("config.deployer.PROJECT_DIR", node_files),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.side_effect = [
                MagicMock(returncode=0),  # scp archive
                MagicMock(returncode=0),  # scp script
                subprocess.TimeoutExpired(cmd="ssh", timeout=15),  # launch
            ]
            res = deployer.stage_and_launch("root@h", "/etc/nebula", "n1")
            assert res["launched"] is True

    def test_missing_archive_not_launched(self, deployer, tmp_path):
        """Нет архива/скрипта → launched=False без вызова ssh/scp."""
        empty = tmp_path / "output" / "n1"
        empty.mkdir(parents=True)
        with patch("config.deployer.PROJECT_DIR", tmp_path), patch("subprocess.run") as mock_run:
            res = deployer.stage_and_launch("root@h", "/etc/nebula", "n1")
            assert res["launched"] is False
            mock_run.assert_not_called()


class TestWaveOrder:
    """Тесты порядка волн: 1=обычные, 2=маяки, 3=admin (D1)."""

    def test_waves_run_in_order(self, tmp_path):
        deployer = Deployer()
        for name in ("plain", "lh", "admin-node"):
            (tmp_path / "output" / name).mkdir(parents=True)

        calls: list[str] = []

        def fake_stage(host, remote_base, node_name, output_root=None):
            calls.append(node_name)
            return {"node": node_name, "launched": True, "message": "ok"}

        config = {
            "lighthouse": {"lh": {"groups": "home", "ssh_target": "root@lh-h:/etc/nebula"}},
            "hosts": {
                "plain": {"groups": "home", "ssh_target": "root@plain-h:/etc/nebula"},
                "admin-node": {"groups": "home,admin", "ssh_target": "root@admin-h:/etc/nebula"},
            },
        }
        with (
            patch("config.deployer.PROJECT_DIR", tmp_path),
            patch.object(Deployer, "stage_and_launch", side_effect=fake_stage),
        ):
            result = deployer.deploy_configs(config, config["lighthouse"], config["hosts"])

        assert [w["wave"] for w in result["waves"]] == [1, 2, 3]
        assert calls == ["plain", "lh", "admin-node"]
        assert len(result["deployed"]) == 3
        assert not result["failed"]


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
            assert mock_run.call_count == 9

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
