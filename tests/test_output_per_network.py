"""output per-network (output/<имя-сети>/<узел>/, свой CA на сеть).

ВСЕ сети (включая "default") получают изолированный каталог output/<имя>/.
Плоского корня output/<узел>/ больше нет.

Хранилище — SQLite (единственное): изоляция через NEBULA_MANAGER_DATA_DIR в tmp.
"""

import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

import config.security as sec
from api import repository, shared
from main import app


@pytest.fixture
def iso(tmp_path, monkeypatch):
    """Изолированное окружение: БД сетей в tmp, output в tmp, auth включена."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    monkeypatch.setenv("NEBULA_MANAGER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(shared, "OUTPUT_DIR", output_dir)
    monkeypatch.delenv("NEBULA_MANAGER_TEST_MODE", raising=False)
    monkeypatch.setattr(sec, "API_TOKEN", "super-secret-token")
    monkeypatch.setenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0")
    return {
        "output_dir": output_dir,
        "data_dir": tmp_path,
    }


@pytest.fixture
def client():
    return TestClient(app)


SUPER = {"x-api-token": "super-secret-token"}


def _net_config(net_name="office-net", lh_name="lh-office"):
    return {
        "net-name": net_name,
        "dev": "nebula1",
        "lighthouse": {
            lh_name: {
                "groups": "home",
                "nebula_ip": {"ipv4": "192.168.20.101/24"},
                "ip_suffix": 101,
                "port": "4242",
                "am_lighthouse": True,
            }
        },
        "hosts": {},
        "blocklist": [],
    }


# ── active_output_dir ──


def test_active_output_dir_default_gets_folder(iso):
    shared.set_current_network("default")
    assert shared.active_output_dir() == iso["output_dir"] / "default"


def test_active_output_dir_named_network(iso):
    shared.set_current_network("office")
    try:
        assert shared.active_output_dir() == iso["output_dir"] / "office"
    finally:
        shared.set_current_network("default")


def test_active_output_dir_uses_net_name(iso):
    """Папка output строится по net-name (отображаемому имени), а не по внутреннему
    идентификатору: у сети default внутреннее имя «default», но папка — по net-name
    («net-homelab»). «default» в output быть не должно."""
    repository.upsert_network("default", _net_config("net-homelab", "lh-homelab"))
    shared.set_current_network("default")
    try:
        assert shared.active_output_dir() == iso["output_dir"] / "net-homelab"
    finally:
        shared.set_current_network("default")


def test_rename_output_dir_on_net_name_change(client, iso):
    """Смена net-name переносит выходную папку вместе с CA — иначе старая папка
    осиротела бы, и следующий generate создал бы НОВЫЙ CA, убив сертификаты узлов."""
    repository.upsert_network("default", _net_config("old-name", "lh-old"))
    (iso["output_dir"] / "old-name" / "ca").mkdir(parents=True)
    (iso["output_dir"] / "old-name" / "ca" / "ca.crt").write_text("x")
    cfg = _net_config("new-name", "lh-old")
    assert client.post("/api/config", headers=SUPER, json=cfg).status_code == 200
    assert (iso["output_dir"] / "new-name" / "ca" / "ca.crt").exists()
    assert not (iso["output_dir"] / "old-name").exists()


def test_delete_network_removes_net_name_folder(client, iso):
    """Удаление сети сносит её выходную папку output/<net-name>/ (по отображаемому
    имени, а не по внутреннему идентификатору)."""
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert (
        client.post("/api/net/office/config", headers=SUPER, json=_net_config("office-display", "lh-o")).status_code
        == 200
    )
    (iso["output_dir"] / "office-display" / "n1").mkdir(parents=True)
    assert client.delete("/api/networks/office", headers=SUPER).status_code == 200
    assert not (iso["output_dir"] / "office-display").exists()


def test_delete_node_purges_its_output_dir(client, iso):
    """Удаление узла из конфига сносит его каталог output/<сеть>/<узел>/;
    ca/ и оставшийся узел не трогаются (дифф старого и нового наборов узлов)."""
    cfg = _net_config("purge-net", "n1")
    cfg["hosts"]["n2"] = {
        "groups": "home",
        "nebula_ip": {"ipv4": "192.168.20.100/24"},
        "ip_suffix": 100,
        "port": "1194",
        "public_ip": "203.0.113.2",
    }
    assert client.post("/api/config", headers=SUPER, json=cfg).status_code == 200

    # Каталоги узлов создаём вручную: в тестах generate_scaffold заглушён,
    # POST /api/config их не плодит.
    net_dir = iso["output_dir"] / "purge-net"
    for d in ("n1", "n2", "ca"):
        (net_dir / d).mkdir(parents=True)
    (net_dir / "ca" / "ca.crt").write_text("x")

    # То же сохранение без узла n2 — n2 удалён из конфига
    assert client.post("/api/config", headers=SUPER, json=_net_config("purge-net", "n1")).status_code == 200

    assert not (net_dir / "n2").exists()  # осиротевший каталог снесён
    assert (net_dir / "n1").exists()  # живой узел цел
    assert (net_dir / "ca" / "ca.crt").exists()  # ca/ не тронут


# ── reserved name "ca" ──


def test_network_name_ca_reserved_400(client, iso):
    r = client.post("/api/networks", headers=SUPER, json={"name": "ca"})
    assert r.status_code == 400


def test_network_name_ca_reserved_via_token(client, iso):
    # Выдача токена для зарезервированного имени — 400 (validate_network_name)
    r = client.post("/api/tokens", headers=SUPER, json={"network": "ca"})
    assert r.status_code == 400


# ── коллизия имени сети с каталогом output/<узел> ──


def test_network_name_collides_with_output_dir_409(client, iso):
    (iso["output_dir"] / "asus").mkdir()
    r = client.post("/api/networks", headers=SUPER, json={"name": "asus"})
    assert r.status_code == 409


# ── генерация per-network ──


def test_generate_ipv6_only_network_uses_own_subnet(client, iso):
    """фолбэк network_subnet — СВОЯ подсеть сети, а не чужая константа 192.168.10.0/24.
    IPv6-only сеть (lighthouse только с ipv6) → preferred_ranges получает свою fd00:9999::/64."""
    assert client.post("/api/networks", headers=SUPER, json={"name": "v6net"}).status_code == 200
    cfg = _net_config("v6-only-net", "lh-v6")
    cfg["lighthouse"]["lh-v6"]["nebula_ip"] = {"ipv6": "fd00:9999::1"}
    assert client.post("/api/net/v6net/config", headers=SUPER, json=cfg).status_code == 200
    with (
        patch("api.shared.find_nebula_cert", lambda: "/bin/true"),
        patch("subprocess.run", return_value=MagicMock(returncode=0)),
    ):
        r = client.post("/api/net/v6net/config/generate", headers=SUPER, content=b"")
    assert r.status_code == 200, r.text
    text = (iso["output_dir"] / "v6-only-net" / "lh-v6" / "config.yaml").read_text()
    assert "fd00:9999::/64" in text  # preferred_ranges — своя v6-подсеть сети
    assert "192.168.10.0/24" not in text  # чужая константа вытеснена


def test_generate_writes_per_network_output(client, iso):
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert client.post("/api/net/office/config", headers=SUPER, json=_net_config()).status_code == 200
    with (
        patch("api.shared.find_nebula_cert", lambda: "/bin/true"),
        patch("subprocess.run", return_value=MagicMock(returncode=0)),
    ):
        r = client.post("/api/net/office/config/generate", headers=SUPER, content=b"")
    assert r.status_code == 200, r.text
    # Артефакты сети office — в output/<net-name>/<узел>/ (папка по net-name)
    node_dir = iso["output_dir"] / "office-net" / "lh-office"
    assert (node_dir / "config.yaml").exists()
    # Плоский output/<узел> для именованной сети НЕ создаётся
    assert not (iso["output_dir"] / "lh-office").exists()


def test_generate_default_uses_own_folder(client, iso):
    # default-сеть пишет в output/<net-name>/<узел>/ (папка по net-name, не по внутреннему «default»)
    repository.upsert_network("default", _net_config("default-net", "lh-default"))
    with (
        patch("api.shared.find_nebula_cert", lambda: "/bin/true"),
        patch("subprocess.run", return_value=MagicMock(returncode=0)),
    ):
        r = client.post("/api/config/generate", headers=SUPER, content=b"")
    assert r.status_code == 200, r.text
    assert (iso["output_dir"] / "default-net" / "lh-default" / "config.yaml").exists()
    assert not (iso["output_dir"] / "lh-default").exists()


def test_generate_ca_crt_filter_nebula_ip_not_stale_deployable(client, iso):
    """ca.crt копируется по исходным данным (nebula_ip + не физический тип),
    а не по устаревшему производному флагу _deployable: узел с IP и
    _deployable=false получает ca.crt (конфиг для него генерируется).
    Фильтр единый с генерацией конфигов.

    Подпись сертификата узла «падает» (мок rc=1) — до фикса цикл копирования
    ca.crt читал _deployable, а мутация генерации обновляла его только при
    успешной подписи, поэтому узел оставался без ca.crt.
    """
    cfg = _net_config()
    cfg["hosts"]["stale-host"] = {
        "groups": "home",
        "_deployable": False,  # устаревший производный флаг — не должен блокировать ca.crt
        "nebula_ip": {"ipv4": "192.168.20.102/24"},
        "ip_suffix": 102,
        "port": "1194",
    }
    assert client.post("/api/config", headers=SUPER, json=cfg).status_code == 200
    # CA предсоздан: generate пропустит генерацию CA, циклу копирования есть источник
    ca_dir = iso["output_dir"] / "office-net" / "ca"
    ca_dir.mkdir(parents=True)
    (ca_dir / "ca.crt").write_text("-----BEGIN NEBULA CERTIFICATE-----\nx\n-----END NEBULA CERTIFICATE-----\n")

    def _side_effect(cmd, **kwargs):
        # подпись stale-host «падает» (rc=1) — флаг _deployable не обновляется
        if "stale-host" in [str(c) for c in cmd]:
            return MagicMock(returncode=1, stderr="mock: sign failed")
        return MagicMock(returncode=0, stderr="")

    with (
        patch("api.shared.find_nebula_cert", lambda: "/bin/true"),
        patch("subprocess.run", side_effect=_side_effect),
    ):
        r = client.post("/api/config/generate", headers=SUPER, content=b"")
    assert r.status_code == 200, r.text
    node_dir = iso["output_dir"] / "office-net" / "stale-host"
    assert (node_dir / "config.yaml").exists()
    assert (node_dir / "ca.crt").exists(), "устаревший _deployable=false не должен блокировать ca.crt"


def test_generate_garbage_ip_suffix_warning_not_500(client, iso):
    """Мусор в хранилище (ip_suffix: abc) → generate 200 с warning,
    а не 500 (необработанный ValueError в IPAllocator.allocate /
    _check_suffix_collision). БД — хранилище, которое проект поддерживает
    для правки в обход валидатора (прямой запис через repository, правка через
    SSH/sqlite); валидатор ловит мусор на путях записи UI/API, но не на прямой
    записи в БД — этот якорь закрывает путь генерации."""
    cfg = _net_config("default-net", "lh-default")
    cfg["hosts"]["bad-host"] = {
        "nebula_ip": {"ipv4": "192.168.20.50/24"},
        "ip_suffix": "abc",
    }
    repository.upsert_network("default", cfg)
    with (
        patch("api.shared.find_nebula_cert", lambda: "/bin/true"),
        patch("subprocess.run", return_value=MagicMock(returncode=0)),
    ):
        r = client.post("/api/config/generate", headers=SUPER, content=b"")
    assert r.status_code == 200, r.text
    warnings = r.json().get("warnings", [])
    assert any("abc" in w for w in warnings), warnings


def test_deploy_sh_service_name_per_host(client, iso):
    """Имя systemd-сервиса = nebula-<имя-узла>.service: юнит называется по имени
    УЗЛА (маяк lh-office → nebula-lh-office.service), а не по имени сети."""
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert client.post("/api/net/office/config", headers=SUPER, json=_net_config()).status_code == 200
    with (
        patch("api.shared.find_nebula_cert", lambda: "/bin/true"),
        patch("subprocess.run", return_value=MagicMock(returncode=0)),
    ):
        r = client.post("/api/net/office/config/generate", headers=SUPER, content=b"")
    assert r.status_code == 200, r.text
    script = (iso["output_dir"] / "office-net" / "lh-office" / "deploy.sh").read_text()
    assert "/etc/systemd/system/nebula-lh-office.service" in script
    assert 'systemctl enable "nebula-lh-office.service"' in script
    assert "{{SERVICE_NAME}}" not in script
    # Миграция старого per-network юнита nebula-<внутреннее-имя-сети> отрендерена
    assert "{{OLD_SERVICE_NAME}}" not in script
    assert "old unit nebula-office.service removed" in script
    # Миграция legacy-юнита на месте
    assert "legacy nebula.service removed" in script


def test_deploy_sh_non_root_layout(client, iso):
    """Юнит в рендеренном deploy.sh — non-root: User=nebula + capabilities, без root и CAP_NET_RAW."""
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert client.post("/api/net/office/config", headers=SUPER, json=_net_config()).status_code == 200
    with (
        patch("api.shared.find_nebula_cert", lambda: "/bin/true"),
        patch("subprocess.run", return_value=MagicMock(returncode=0)),
    ):
        r = client.post("/api/net/office/config/generate", headers=SUPER, content=b"")
    assert r.status_code == 200, r.text
    script = (iso["output_dir"] / "office-net" / "lh-office" / "deploy.sh").read_text()
    assert "User=nebula" in script
    assert "Group=nebula" in script
    assert "CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_BIND_SERVICE" in script
    assert "AmbientCapabilities=CAP_NET_ADMIN CAP_NET_BIND_SERVICE" in script
    assert "useradd --system" in script
    assert "chown -R nebula:nebula" in script
    # root-расклад вытеснен
    assert "User=root" not in script
    assert "CAP_NET_RAW" not in script


def test_export_node_archive_per_network(client, iso):
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    # Кладём архив в per-network каталог и скачиваем через префикс сети
    node_dir = iso["output_dir"] / "office" / "n1"
    node_dir.mkdir(parents=True)
    (node_dir / "n1.tar.gz").write_bytes(b"fake-archive")
    r = client.get("/api/net/office/config/export-node/n1", headers=SUPER)
    assert r.status_code == 200
    assert r.content == b"fake-archive"
    # Старый путь (default) — архива там нет → 404
    r = client.get("/api/config/export-node/n1", headers=SUPER)
    assert r.status_code == 404


@pytest.mark.parametrize("bad_name", ["%2E%2E", "n1!", "n.1"])
def test_export_node_garbage_name_400(client, iso, bad_name):
    """Whitelist на входе: мусор node_name → 400, а не 404 и не path traversal.

    export-node был единственным эндпоинтом, строящим файловый путь из сырого
    URL-идентификатора без whitelist (node_name из пути → archive_path). Литеральный
    '..' нормализуется httpx в /api/config (до эндпоинта не доходит), поэтому
    traversal-кейс проверяется percent-кодированным %2E%2E — Starlette декодирует
    его в '..' → гард NODE_NAME_RE → 400.
    """
    r = client.get(f"/api/config/export-node/{bad_name}", headers=SUPER)
    assert r.status_code == 400
    assert "Invalid node name" in r.json()["detail"]


def test_generate_reads_net_name_once(client, iso, monkeypatch):
    """current_net_name() вызывается ОДИН раз на generate (вынесен из циклов), а не на каждый узел."""
    calls = {"n": 0}
    orig = shared.current_net_name

    def counting():
        calls["n"] += 1
        return orig()

    monkeypatch.setattr(shared, "current_net_name", counting)
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    cfg = _net_config()
    cfg["hosts"] = {
        f"h{i}": {
            "groups": "home",
            "nebula_ip": {"ipv4": f"192.168.20.{100 + i}/24"},
            # suffix уникален внутри сети — 110+i не коллидирует с lighthouse (101)
            "ip_suffix": 110 + i,
            "port": "0",
        }
        for i in range(5)
    }
    assert client.post("/api/net/office/config", headers=SUPER, json=cfg).status_code == 200
    calls["n"] = 0  # save_config выше тоже зовёт current_net_name — считаем только окно generate
    with (
        patch("api.shared.find_nebula_cert", lambda: "/bin/true"),
        patch("subprocess.run", return_value=MagicMock(returncode=0)),
    ):
        r = client.post("/api/net/office/config/generate", headers=SUPER, content=b"")
    assert r.status_code == 200, r.text
    assert calls["n"] == 1, f"current_net_name вызван {calls['n']} раз (ожидался 1)"


def test_ansible_inventory_download_per_network(client, iso):
    """inventory именованной сети пишется в output/<сеть>/, не в плоский output/."""
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert client.post("/api/net/office/config", headers=SUPER, json=_net_config()).status_code == 200
    r = client.get("/api/net/office/ansible-inventory/download", headers=SUPER)
    assert r.status_code == 200
    assert (iso["output_dir"] / "office-net" / "ansible_inventory.json").exists()
    # Плоский output/ansible_inventory.json для именованной сети НЕ создаётся
    assert not (iso["output_dir"] / "ansible_inventory.json").exists()
    # default-сеть пишет в свой каталог output/<net-name>/, не в плоский корень
    repository.upsert_network("default", _net_config("default-net", "lh-default"))
    r = client.get("/api/ansible-inventory/download", headers=SUPER)
    assert r.status_code == 200
    assert (iso["output_dir"] / "default-net" / "ansible_inventory.json").exists()
    assert not (iso["output_dir"] / "ansible_inventory.json").exists()


def test_certs_status_per_network(client, iso):
    # CA-каталог сети office изолирован от default
    ca_dir = iso["output_dir"] / "office" / "ca"
    ca_dir.mkdir(parents=True)
    (ca_dir / "ca.crt").write_text("-----BEGIN CERTIFICATE-----\nfake\n-----END CERTIFICATE-----\n")
    with patch("api.certs.subprocess.run", return_value=MagicMock(returncode=1, stdout="")):
        r = client.get("/api/net/office/certs/status", headers=SUPER)
    assert r.status_code == 200
    # default: CA нет → 404
    r = client.get("/api/certs/status", headers=SUPER)
    assert r.status_code == 404


def test_parallel_packing_matches_sequential(client, iso, monkeypatch):
    """Параллельная упаковка архивов эквивалентна последовательной: тот же
    набор архивов и тот же состав участников у каждого узла."""
    import tarfile
    from pathlib import Path

    import api.config as api_config

    cfg = _net_config("default-net", "lh-default")
    cfg["hosts"] = {
        "h-no-ssh": {"groups": "home", "nebula_ip": {"ipv4": "192.168.20.102/24"}, "ip_suffix": 102, "port": "1194"},
        "h-with-ssh": {
            "groups": "home",
            "nebula_ip": {"ipv4": "192.168.20.103/24"},
            "ip_suffix": 103,
            "port": "1195",
            "ssh_target": "root@10.0.0.5",
        },
        "gw": {
            "groups": "home",
            "nebula_ip": {"ipv4": "192.168.20.104/24"},
            "ip_suffix": 104,
            "port": "1196",
            "advertised_routes": ["192.168.1.0/24"],
        },
    }
    repository.upsert_network("default", cfg)

    def _fake_cert_tool(cmd, **kwargs):
        # Эмуляция nebula-cert: создаёт файлы из -out-crt / -out-key
        cmd = [str(c) for c in cmd]
        for i, arg in enumerate(cmd):
            if arg in ("-out-crt", "-out-key") and i + 1 < len(cmd):
                p = Path(cmd[i + 1])
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("FAKE CERT\n", encoding="utf-8")
        return MagicMock(returncode=0, stderr="")

    def _archives(out_dir):
        result = {}
        for node_dir in sorted(out_dir.iterdir()):
            if not node_dir.is_dir():
                continue
            arc = node_dir / f"{node_dir.name}.tar.gz"
            if arc.is_file():
                with tarfile.open(arc) as tf:
                    result[node_dir.name] = set(tf.getnames())
        return result

    runs = {}
    for workers, tag in ((1, "seq"), (8, "par")):
        out_dir = iso["output_dir"].parent / f"out-{tag}"
        out_dir.mkdir()
        (out_dir / "default-net" / "ca").mkdir(parents=True)
        ca_crt_text = "-----BEGIN CERTIFICATE-----\nx\n-----END CERTIFICATE-----\n"
        (out_dir / "default-net" / "ca" / "ca.crt").write_text(ca_crt_text)
        monkeypatch.setattr(shared, "OUTPUT_DIR", out_dir)
        monkeypatch.setattr(api_config, "GENERATE_MAX_WORKERS", workers)
        with (
            patch("api.shared.find_nebula_cert", lambda: "/bin/true"),
            patch("subprocess.run", side_effect=_fake_cert_tool),
        ):
            r = client.post("/api/config/generate", headers=SUPER, content=b"")
        assert r.status_code == 200, r.text
        runs[tag] = _archives(out_dir / "default-net")

    # Параллельная (workers=8) и последовательная (workers=1) упаковка дают
    # идентичный набор архивов и состав участников
    assert runs["seq"] == runs["par"]
    assert {"lh-default", "h-no-ssh", "h-with-ssh", "gw"} <= set(runs["par"])
    assert "deploy.sh" in runs["par"]["h-no-ssh"]
    assert "deploy.sh" not in runs["par"]["h-with-ssh"]
    assert "ca.crt" in runs["par"]["gw"]


def test_generate_inline_node_config_only(client, iso):
    """inline-узел: config.yaml самодостаточен (инлайн PEM ca/cert/key), отдельных
    .crt/.key/ca.crt нет, deploy.sh с INLINE_CERTS=true, архив = config + deploy.sh.
    Обычный узел не затронут: пути pki + отдельные файлы + INLINE_CERTS=false."""
    import tarfile
    from pathlib import Path

    cfg = _net_config("default-net", "lh-default")
    cfg["hosts"] = {
        "inline-host": {
            "groups": "home",
            "nebula_ip": {"ipv4": "192.168.20.102/24"},
            "ip_suffix": 102,
            "port": "1194",
            "inline_certs": True,
        },
        "plain-host": {
            "groups": "home",
            "nebula_ip": {"ipv4": "192.168.20.103/24"},
            "ip_suffix": 103,
            "port": "1195",
        },
    }
    repository.upsert_network("default", cfg)
    # CA предсоздан: generate пропустит его генерацию, инлайн-рендер читает ca.crt
    ca_dir = iso["output_dir"] / "default-net" / "ca"
    ca_dir.mkdir(parents=True)
    (ca_dir / "ca.crt").write_text(
        "-----BEGIN NEBULA CERTIFICATE-----\nCA\n-----END NEBULA CERTIFICATE-----\n", encoding="utf-8"
    )

    def _fake_cert_tool(cmd, **kwargs):
        # Эмуляция nebula-cert: создаёт PEM из -out-crt / -out-key
        cmd = [str(c) for c in cmd]
        for i, arg in enumerate(cmd):
            if arg in ("-out-crt", "-out-key") and i + 1 < len(cmd):
                p = Path(cmd[i + 1])
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(
                    "-----BEGIN NEBULA CERTIFICATE-----\nHOST\n-----END NEBULA CERTIFICATE-----\n",
                    encoding="utf-8",
                )
        return MagicMock(returncode=0, stderr="")

    with (
        patch("api.shared.find_nebula_cert", lambda: "/bin/true"),
        patch("subprocess.run", side_effect=_fake_cert_tool),
    ):
        r = client.post("/api/config/generate", headers=SUPER, content=b"")
    assert r.status_code == 200, r.text

    out = iso["output_dir"] / "default-net"
    # инлайн-узел: config.yaml с инлайн PEM, отдельных сертификатов нет
    inline_cfg = (out / "inline-host" / "config.yaml").read_text()
    assert "ca: |" in inline_cfg
    assert "cert: |" in inline_cfg
    assert "key: |" in inline_cfg
    assert "BEGIN NEBULA CERTIFICATE" in inline_cfg
    assert not (out / "inline-host" / "inline-host.crt").exists()
    assert not (out / "inline-host" / "inline-host.key").exists()
    assert not (out / "inline-host" / "ca.crt").exists()
    # deploy.sh инлайн-узла: флаг true
    assert "INLINE_CERTS=true" in (out / "inline-host" / "deploy.sh").read_text()
    # архив инлайн-узла: config + deploy.sh, без сертификатов
    with tarfile.open(out / "inline-host" / "inline-host.tar.gz") as tf:
        names = set(tf.getnames())
    assert "config.yaml" in names
    assert "deploy.sh" in names
    assert "inline-host.crt" not in names
    assert "inline-host.key" not in names
    assert "ca.crt" not in names
    # обычный узел: пути pki + отдельные файлы + флаг false
    plain_cfg = (out / "plain-host" / "config.yaml").read_text()
    assert "ca: |" not in plain_cfg
    assert (out / "plain-host" / "plain-host.crt").exists()
    assert (out / "plain-host" / "plain-host.key").exists()
    assert (out / "plain-host" / "ca.crt").exists()
    assert "INLINE_CERTS=false" in (out / "plain-host" / "deploy.sh").read_text()
    # права config.yaml: инлайн-узел (ключ внутри) — 0600, обычный — 0644
    assert oct(os.stat(out / "inline-host" / "config.yaml").st_mode)[-3:] == "600"
    assert oct(os.stat(out / "plain-host" / "config.yaml").st_mode)[-3:] == "644"
