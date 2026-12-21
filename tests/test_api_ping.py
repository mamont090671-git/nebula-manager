"""Тесты GET /api/ping: парсинг вывода fast_ping, сбор адресов, 503/timeout."""

import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

import api.ping as ping_mod
from main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("api.shared.CONFIG_PATH", tmp_path / "config-nebula.yaml")
    return TestClient(app)


class TestParsePingOutput:
    def test_online_offline_error(self):
        out = (
            "STATUS        IP ADDRESS          | TIME\n"
            "[ ONLINE  ] 192.168.10.101   | 0.5/0.6/0.7/0.1\n"
            "[ OFFLINE ] 203.0.113.1     | -\n"
            "[ ERROR   ] 10.0.0.1         | send: Network is unreachable\n"
        )
        assert ping_mod.parse_ping_output(out) == {
            "192.168.10.101": "up",
            "203.0.113.1": "down",
            "10.0.0.1": "down",
        }

    def test_ipv6_line_parsed(self):
        # fast_ping печатает IPv6-адрес в сжатой форме — ключ результата
        # должен совпадать со значением data-ip из конфига
        out = "[ ONLINE  ] fd00:1234:5678:abcd::110 | RTT (ms): 2.734/2.734/2.734/0.000\n"
        assert ping_mod.parse_ping_output(out) == {"fd00:1234:5678:abcd::110": "up"}

    def test_empty_and_garbage(self):
        assert ping_mod.parse_ping_output("") == {}
        assert ping_mod.parse_ping_output("no status lines here") == {}

    def test_ansi_colors_tolerated(self):
        # fast_ping красит статус, если stdout — tty; regex ищет подстроку
        out = "\033[0;32m[ ONLINE  ]\033[0m 192.168.10.101 | 0.1/0.1/0.1/0.0\n"
        assert ping_mod.parse_ping_output(out) == {"192.168.10.101": "up"}


class TestCollectPingTargets:
    def test_dedup_and_cidr_strip(self):
        config = {
            "lighthouse": {
                "lh-1": {
                    "nebula_ip": {"ipv4": "192.168.10.101/24"},
                    "public_ip": "203.0.113.1",
                    "ip_local": "192.168.1.101",
                }
            },
            "hosts": {
                "h-1": {
                    "nebula_ip": {"ipv4": "192.168.10.100/24"},
                    "public_ip": "203.0.113.1",  # дубль публичного
                    "ip_local": "192.168.1.100",
                }
            },
        }
        targets = ping_mod.collect_ping_targets(config)
        assert targets == [
            "192.168.10.101",
            "203.0.113.1",
            "192.168.1.101",
            "192.168.10.100",
            "192.168.1.100",
        ]

    def test_ipv6_collected(self):
        # IPv6 пингуется наравне с IPv4 (отмена решения D2, 2026-12-21)
        config = {
            "lighthouse": {
                "lh-1": {"nebula_ip": {"ipv4": "192.168.10.101", "ipv6": "fd00:1234:5678:abcd::101/64"}},
            },
            "hosts": {},
        }
        assert ping_mod.collect_ping_targets(config) == [
            "192.168.10.101",
            "fd00:1234:5678:abcd::101",
        ]

    def test_missing_keys_and_string_nebula_ip(self):
        config = {
            "lighthouse": {"lh-1": {"nebula_ip": "192.168.10.1/24", "ip_local": ""}},
            "hosts": {"h-1": {}},
        }
        assert ping_mod.collect_ping_targets(config) == ["192.168.10.1"]

    def test_flag_like_targets_dropped(self):
        # значения-флаги не должны попадать в argv fast_ping
        config = {
            "lighthouse": {"lh-1": {"nebula_ip": {"ipv4": "192.168.10.1"}, "public_ip": "-flagged"}},
            "hosts": {"h-1": {"ip_local": "10.0.0.1"}},
        }
        assert ping_mod.collect_ping_targets(config) == ["192.168.10.1", "10.0.0.1"]

    def test_empty_config(self):
        assert ping_mod.collect_ping_targets({}) == []
        assert ping_mod.collect_ping_targets({"lighthouse": None, "hosts": None}) == []


class TestPingEndpoint:
    def test_503_without_binary(self, client, tmp_path, monkeypatch):
        monkeypatch.setattr(ping_mod, "FAST_PING", tmp_path / "no-such-binary")
        r = client.get("/api/ping")
        assert r.status_code == 503
        assert "fast_ping" in r.json()["detail"]

    def test_200_with_mocked_run(self, client, tmp_path, monkeypatch):
        fake_bin = tmp_path / "fast_ping"
        fake_bin.write_text("#!/bin/sh\nexit 0\n")
        monkeypatch.setattr(ping_mod, "FAST_PING", fake_bin)

        def fake_run(cmd, **kwargs):
            assert cmd[0] == str(fake_bin)
            assert cmd[1] == "-c" and cmd[2] == "1"
            return subprocess.CompletedProcess(cmd, 0, stdout="[ ONLINE  ] 1.2.3.4 | ok\n", stderr="")

        monkeypatch.setattr(ping_mod.subprocess, "run", fake_run)
        monkeypatch.setattr(
            "api.shared.CONFIG_PATH",
            _write_cfg(tmp_path, {"lighthouse": {"lh": {"nebula_ip": {"ipv4": "1.2.3.4/24"}}}, "hosts": {}}),
        )
        r = client.get("/api/ping")
        assert r.status_code == 200
        assert r.json() == {"results": {"1.2.3.4": "up"}}

    def test_timeout_returns_error(self, client, tmp_path, monkeypatch):
        fake_bin = tmp_path / "fast_ping"
        fake_bin.write_text("#!/bin/sh\nexit 0\n")
        monkeypatch.setattr(ping_mod, "FAST_PING", fake_bin)

        def boom(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, 5)

        monkeypatch.setattr(ping_mod.subprocess, "run", boom)
        monkeypatch.setattr(
            "api.shared.CONFIG_PATH",
            _write_cfg(tmp_path, {"lighthouse": {"lh": {"nebula_ip": {"ipv4": "1.2.3.4/24"}}}, "hosts": {}}),
        )
        r = client.get("/api/ping")
        assert r.status_code == 200
        body = r.json()
        assert body["results"] == {}
        assert "timeout" in body["error"]

    def test_no_targets_empty_results(self, client, tmp_path, monkeypatch):
        fake_bin = tmp_path / "fast_ping"
        fake_bin.write_text("#!/bin/sh\nexit 0\n")
        monkeypatch.setattr(ping_mod, "FAST_PING", fake_bin)
        monkeypatch.setattr("api.shared.CONFIG_PATH", _write_cfg(tmp_path, {"lighthouse": {}, "hosts": {}}))
        r = client.get("/api/ping")
        assert r.status_code == 200
        assert r.json() == {"results": {}}


def _write_cfg(tmp_path, config):
    import yaml

    path = tmp_path / "config-nebula.yaml"
    with open(path, "w") as f:
        yaml.dump(config, f)
    return path
