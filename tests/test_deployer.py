"""
Tests for deployer (mock SSH).

якоря мёртвой цепочки удалены вместе с кодом —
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
        """физические типы и узлы без Nebula IP фильтруются В deploy_configs —
        единый фильтр для dry-run и push (ранее жил только в dry-run эндпоинте).
        Фильтр проверяет nebula_ip напрямую (тот же, что у генерации —
        api/config.py), а не производный флаг _deployable: узел с IP и
        устаревшим _deployable=false деплоится."""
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
                    # есть Nebula IP, но устаревший _deployable=false → деплоится
                    "groups": "home",
                    "_deployable": False,
                    "nebula_ip": {"ipv4": "10.0.0.7"},
                    "ssh_target": "root@10.0.0.7",
                },
                "no-ip-1": {
                    "groups": "home",
                    "ssh_target": "root@10.0.0.9",
                },
                "ok-1": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "10.0.0.8"},
                    "ssh_target": "root@10.0.0.8",
                },
            },
        }
        with patch("pathlib.Path.exists", return_value=True), patch("pathlib.Path.iterdir", return_value=[]):
            result = deployer.deploy_configs(config_mixed, {}, config_mixed["hosts"], dry_run=True)
        skipped = {s["node"] for s in result["skipped"]}
        assert skipped == {"printer-1", "storage-1", "no-ip-1"}
        assert {d["node"] for d in result["deployed"]} == {"router-1", "ok-1"}

    def test_trust_bundle_filter_nebula_ip_not_deployable(self, deployer, tmp_path):
        """trust-фаза ротации CA — тот же фильтр, что у deploy_configs: проверяет
        nebula_ip, а не производный флаг _deployable. Узел с IP и устаревшим
        _deployable=false получает bundle (иначе рассинхрон ротации); узел без
        IP и физический тип — пропускаются."""
        bundle = tmp_path / "ca.crt"
        bundle.write_text("-----BEGIN NEBULA CERTIFICATE-----\nx\n-----END NEBULA CERTIFICATE-----\n")
        hosts = {
            "router-1": {
                "groups": "home",
                "_deployable": False,  # устаревший флаг — узел с IP деплоится
                "nebula_ip": {"ipv4": "10.0.0.7"},
                "ssh_target": "root@10.0.0.7",
            },
            "no-ip-1": {
                "groups": "home",
                "ssh_target": "root@10.0.0.9",
            },
            "printer-1": {
                "groups": "home",
                "_node_type": "printer",
                "nebula_ip": {"ipv4": "10.0.0.5"},
                "ssh_target": "root@10.0.0.5",
            },
        }
        with patch("subprocess.run") as mock_run:
            # scp + detect_init_system + reload (filter phase doesn't call subprocess)
            mock_run.side_effect = [
                MagicMock(returncode=0, stderr=""),  # scp
                MagicMock(returncode=0, stdout="systemd\n"),  # detect_init_system
                MagicMock(returncode=0, stderr=""),  # reload service
            ]
            result = deployer.deploy_trust_bundle({}, hosts, bundle, "test-net")
        assert {d["node"] for d in result["deployed"]} == {"router-1"}
        assert {s["node"] for s in result["skipped"]} == {"no-ip-1", "printer-1"}


class TestStageAndLaunch:
    """Тесты fire-and-forget деплоя."""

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
            # detect_init_system проходит, prep ssh проходит, scp архива падает
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout="systemd\n"),  # detect_init_system
                MagicMock(returncode=0),  # prep ssh (mkdir 0700 + chmod legacy)
                MagicMock(returncode=1, stderr="Connection refused"),  # scp archive
            ]
            res = deployer.stage_and_launch("root@h", "/etc/nebula", "n1")
            assert res["launched"] is False
            assert "scp" in res["message"].lower()

    def test_prep_fail_not_launched(self, deployer, node_files):
        """Ошибка prep ssh (узел недоступен) → launched=False, scp не вызывается."""
        with (
            patch("config.deployer.PROJECT_DIR", node_files),
            patch("subprocess.run") as mock_run,
        ):
            # detect_init_system проходит, prep ssh падает
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout="systemd\n"),  # detect_init_system
                MagicMock(returncode=255, stderr="Connection refused"),  # prep ssh
            ]
            res = deployer.stage_and_launch("root@h", "/etc/nebula", "n1")
            assert res["launched"] is False
            assert "prep" in res["message"].lower()
            assert mock_run.call_count == 2  # detect + prep, без scp

    def test_prep_root_check_is_first(self, deployer, node_files):
        """prep-команда начинается с root-check (id -u == 0) ПЕРЕД mkdir/scp:
        под не-root ssh_target деплой прерывается внятной ошибкой сразу, а не
        «запускается» молча — deploy.sh на узле под не-root выходит, но менеджер
        (fire-and-forget) об этом не узнаёт."""
        with (
            patch("config.deployer.PROJECT_DIR", node_files),
            patch("subprocess.run") as mock_run,
        ):
            # detect_init_system + prep ssh + scp archive + scp script + chmod + launch
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout="systemd\n"),  # detect_init_system
                MagicMock(returncode=0),  # prep ssh
                MagicMock(returncode=0),  # scp archive
                MagicMock(returncode=0),  # scp script
                MagicMock(returncode=0),  # chmod +x
                MagicMock(returncode=0),  # launch
            ]
            res = deployer.stage_and_launch("root@h", "/etc/nebula", "n1")
            assert res["launched"] is True
            # prep — это ВТОРОЙ вызов (после detect_init_system)
            prep = " ".join(mock_run.call_args_list[1].args[0])
            assert "id -u" in prep
            assert prep.index("id -u") < prep.index("mkdir -p")
            assert "requires root" in prep

    def test_launch_timeout_still_launched(self, deployer, node_files):
        """обрыв тунеля при запуске НЕ провал → launched=True."""
        with (
            patch("config.deployer.PROJECT_DIR", node_files),
            patch("subprocess.run") as mock_run,
        ):
            # detect + prep + scp archive + scp script + chmod + launch (timeout)
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout="systemd\n"),  # detect_init_system
                MagicMock(returncode=0),  # prep ssh
                MagicMock(returncode=0),  # scp archive
                MagicMock(returncode=0),  # scp script
                MagicMock(returncode=0),  # chmod +x
                subprocess.TimeoutExpired(cmd="ssh", timeout=15),  # launch
            ]
            res = deployer.stage_and_launch("root@h", "/etc/nebula", "n1")
            assert res["launched"] is True

    def test_openwrt_uses_sh_not_bash(self, deployer, tmp_path):
        """OpenWrt: запуск через sh (busybox ash), не bash."""
        node_dir = tmp_path / "output" / "n1"
        node_dir.mkdir(parents=True)
        (node_dir / "n1.tar.gz").write_text("fake")
        (node_dir / "deploy-openwrt.sh").write_text("fake")

        with (
            patch("config.deployer.PROJECT_DIR", tmp_path),
            patch("subprocess.run") as mock_run,
        ):
            # detect (openwrt) + prep + scp archive + scp script + chmod + launch
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout="openwrt\n"),  # detect_init_system
                MagicMock(returncode=0),  # prep ssh
                MagicMock(returncode=0),  # scp archive
                MagicMock(returncode=0),  # scp script
                MagicMock(returncode=0),  # chmod +x
                MagicMock(returncode=0),  # launch
            ]
            res = deployer.stage_and_launch("root@h", "/etc/nebula", "n1")
            assert res["launched"] is True

            # Проверка: launch-команда использует sh, не bash
            launch_call = mock_run.call_args_list[-1]
            launch_cmd = launch_call[0][0][-1]  # последняя строка — команда
            assert "sh " in launch_cmd
            assert "bash " not in launch_cmd

    def test_staging_dir_0700_created_before_scp(self, deployer, node_files):
        """Staging-каталог /tmp/nebula-stage-{node}/ (0700) создаётся prep-командой ДО scp;
        архив и скрипт едут внутрь него, а не в плоский /tmp."""
        with (
            patch("config.deployer.PROJECT_DIR", node_files),
            patch("subprocess.run") as mock_run,
        ):
            # detect + prep + scp archive + scp script + chmod + launch
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout="systemd\n"),  # detect_init_system
                MagicMock(returncode=0),  # prep ssh
                MagicMock(returncode=0),  # scp archive
                MagicMock(returncode=0),  # scp script
                MagicMock(returncode=0),  # chmod +x
                MagicMock(returncode=0),  # launch
            ]
            res = deployer.stage_and_launch("root@h", "/etc/nebula", "n1")
            assert res["launched"] is True
            calls = mock_run.call_args_list
            # 0-й вызов: detect_init_system
            assert calls[0].args[0][0] == "ssh"
            assert "openwrt_release" in " ".join(calls[0].args[0])
            # 1-й вызов: prep ssh с mkdir -p + chmod 0700 staging-каталога
            prep = " ".join(calls[1].args[0])
            assert calls[1].args[0][0] == "ssh"
            assert "mkdir -p /tmp/nebula-stage-n1" in prep
            assert "chmod 0700 /tmp/nebula-stage-n1" in prep
            # prep чинит СТАРЫЕ плоские файлы прошлых деплоев (chmod 0600, не удаление)
            assert "chmod 0600 /tmp/nebula-n1.tar.gz /tmp/nebula-deploy-n1.sh" in prep
            # 2-3-й вызовы: scp архива и скрипта ВНУТРИ staging-каталога
            scp_arch = " ".join(calls[2].args[0])
            scp_script = " ".join(calls[3].args[0])
            assert calls[2].args[0][0] == "scp"
            assert "h:/tmp/nebula-stage-n1/n1.tar.gz" in scp_arch
            assert calls[3].args[0][0] == "scp"
            assert "h:/tmp/nebula-stage-n1/deploy.sh" in scp_script
            # архив НЕ в плоском /tmp/nebula-n1.tar.gz
            assert "h:/tmp/nebula-n1.tar.gz" not in scp_arch
            # 4-й вызов: chmod +x на скрипт
            chmod = " ".join(calls[4].args[0])
            assert calls[4].args[0][0] == "ssh"
            assert "chmod +x" in chmod
            assert "/tmp/nebula-stage-n1/deploy.sh" in chmod
            # 5-й вызов: launch из staging-каталога, БЕЗ удаления (решение пользователя D2)
            launch = " ".join(calls[5].args[0])
            assert calls[5].args[0][0] == "ssh"
            assert "bash /tmp/nebula-stage-n1/deploy.sh" in launch
            assert "rm -rf" not in launch
            assert "rm -f" not in launch

    def test_missing_archive_not_launched(self, deployer, tmp_path):
        """Нет архива/скрипта → launched=False без вызова ssh/scp."""
        empty = tmp_path / "output" / "n1"
        empty.mkdir(parents=True)
        with patch("config.deployer.PROJECT_DIR", tmp_path), patch("subprocess.run") as mock_run:
            # detect_init_system вызывается, но archive/script не найдены
            mock_run.return_value = MagicMock(returncode=0, stdout="systemd\n")
            res = deployer.stage_and_launch("root@h", "/etc/nebula", "n1")
            assert res["launched"] is False
            # detect_init_system вызван (1 раз), но prep/scp не вызваны
            assert mock_run.call_count == 1


class TestWaveOrder:
    """Тесты порядка волн: 1=обычные, 2=маяки, 3=admin."""

    def test_waves_run_in_order(self, tmp_path):
        deployer = Deployer()
        for name in ("plain", "lh", "admin-node"):
            (tmp_path / "output" / name).mkdir(parents=True)

        calls: list[str] = []

        def fake_stage(host, remote_base, node_name, output_root=None):
            calls.append(node_name)
            return {"node": node_name, "launched": True, "message": "ok"}

        config = {
            # nebula_ip у каждого узла — фильтр деплоя проверяет его напрямую
            # (единый фильтр с генерацией; производный флаг _deployable не читается)
            "lighthouse": {
                "lh": {"groups": "home", "nebula_ip": {"ipv4": "10.0.0.1"}, "ssh_target": "root@lh-h:/etc/nebula"}
            },
            "hosts": {
                "plain": {
                    "groups": "home",
                    "nebula_ip": {"ipv4": "10.0.0.2"},
                    "ssh_target": "root@plain-h:/etc/nebula",
                },
                "admin-node": {
                    "groups": "home,admin",
                    "nebula_ip": {"ipv4": "10.0.0.3"},
                    "ssh_target": "root@admin-h:/etc/nebula",
                },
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
            # detect_init_system + stop_service + 6 rm steps + service removal + daemon-reload
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout="systemd\n"),  # detect_init_system
                MagicMock(returncode=0, stdout="ok"),  # _stop_service
                MagicMock(returncode=0, stdout="ok"),  # rm binaries
                MagicMock(returncode=0, stdout="ok"),  # rm config
                MagicMock(returncode=0, stdout="ok"),  # rm certs
                MagicMock(returncode=0, stdout="ok"),  # rm keys
                MagicMock(returncode=0, stdout="ok"),  # rm deploy_sh
                MagicMock(returncode=0, stdout="ok"),  # rm backup
                MagicMock(returncode=0, stdout="ok"),  # rm service file
                MagicMock(returncode=0, stdout="ok"),  # daemon-reload
            ]
            ok, msg = deployer.remove_nebula("admin@203.0.113.1", "/etc/nebula")
            assert ok is True
            assert "Nebula removed" in msg
            assert mock_run.call_count == 10

    def test_step_fails(self, deployer):
        with patch.object(subprocess, "run") as mock_run:
            # detect_init_system + stop_service + rm binaries (fails)
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout="systemd\n"),  # detect_init_system
                MagicMock(returncode=0, stdout=""),  # _stop_service
                MagicMock(returncode=1, stderr="rm: failed"),  # rm binaries (fails)
            ]
            ok, msg = deployer.remove_nebula("admin@203.0.113.1", "/etc/nebula")
            assert ok is False
            assert "failed" in msg

    def test_openwrt_disable_and_rc_d_symlinks(self, deployer):
        """OpenWrt: remove_nebula выполняет disable + rm rc.d симлинков."""
        with patch.object(subprocess, "run") as mock_run:
            # detect(openwrt) + stop_service + rm binaries + rm config + rm certs +
            # rm keys + rm deploy_scripts + rm backup + disable + rm service + rm rc.d
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout="openwrt\n"),  # detect_init_system
                MagicMock(returncode=0, stdout="ok"),  # _stop_service
                MagicMock(returncode=0, stdout="ok"),  # rm binaries
                MagicMock(returncode=0, stdout="ok"),  # rm config
                MagicMock(returncode=0, stdout="ok"),  # rm certs
                MagicMock(returncode=0, stdout="ok"),  # rm keys
                MagicMock(returncode=0, stdout="ok"),  # rm deploy_scripts
                MagicMock(returncode=0, stdout="ok"),  # rm backup
                MagicMock(returncode=0, stdout="ok"),  # disable
                MagicMock(returncode=0, stdout="ok"),  # rm service file
                MagicMock(returncode=0, stdout="ok"),  # rm rc.d symlinks
            ]
            # Реалистичное имя сервиса с суффиксом .service (как передаёт api/deploy.py)
            ok, msg = deployer.remove_nebula(
                "admin@203.0.113.1", "/etc/nebula", node_name="n1", service_name="nebula-n1.service"
            )
            assert ok is True
            assert mock_run.call_count == 11

            # Проверка: disable и rm rc.d вызываются с именем БЕЗ .service
            calls = mock_run.call_args_list
            disable_call = calls[8][0][0][-1]  # 9-й вызов (индекс 8)
            rm_service_call = calls[9][0][0][-1]  # 10-й вызов (индекс 9)
            rc_d_call = calls[10][0][0][-1]  # 11-й вызов (индекс 10)

            # Имя init-скрипта должно быть nebula-n1 (без .service)
            assert "/etc/init.d/nebula-n1" in disable_call
            assert ".service" not in disable_call
            assert "/etc/init.d/nebula-n1" in rm_service_call
            assert ".service" not in rm_service_call
            assert "rc.d" in rc_d_call
            assert "nebula-n1" in rc_d_call
            assert ".service" not in rc_d_call


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
