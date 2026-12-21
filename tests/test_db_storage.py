"""Якоря SQLite-хранилища: идемпотентность импортёра, round-trip конфига
(включая легаси-ключи через extra), каскад при удалении сети и конкурентные
записи без «database is locked» (busy_timeout сериализует писателей).

Изоляция: фикстура storage_env патчит api.shared.CONFIG_PATH/NETWORKS_DIR в tmp
и ставит NEBULA_MANAGER_DATA_DIR/NEBULA_MANAGER_TOKENS_PATH в tmp — боевой
config-nebula.yaml и tokens.yaml не трогаются.
"""

import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
import yaml


@pytest.fixture
def storage_env(tmp_path, monkeypatch):
    """Изолированное хранилище в tmp: конфиг сети, networks/, токены, БД."""
    from api import shared

    cfg = tmp_path / "config-nebula.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "net-name": "rt-net",
                "dev": "rt-net",
                "routines": 4,
                "handshakes": {},
                "relay_servers": [],
                "blocklist": [],
                "lighthouse": {
                    "lh": {
                        "groups": "home,admin",
                        "nebula_ip": {"ipv4": "10.0.0.1/24", "ipv6": "fd00::1/64"},
                        "ip_suffix": 1,
                        "port": "4242",
                        "am_lighthouse": True,
                        "public_ip": "203.0.113.1",
                    }
                },
                "hosts": {},
                "access_links": [],
            }
        ),
        encoding="utf-8",
    )
    networks = tmp_path / "networks"
    networks.mkdir()
    tokens = tmp_path / "tokens.yaml"
    tokens.write_text("{}")
    monkeypatch.setattr(shared, "CONFIG_PATH", cfg)
    monkeypatch.setattr(shared, "NETWORKS_DIR", networks)
    monkeypatch.setenv("NEBULA_MANAGER_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEBULA_MANAGER_TOKENS_PATH", str(tokens))
    shared.set_current_network("default")
    return tmp_path


def _full_config(net_name: str) -> dict:
    """Полный конфиг сети: все известные ключи + легаси (round-trip без потерь)."""
    return {
        "net-name": net_name,
        "dev": net_name,
        "routines": 4,
        "handshakes": {},
        "relay_servers": [],
        "blocklist": [],
        "lighthouse": {
            "lh": {
                "groups": "home,admin",
                "nebula_ip": {"ipv4": "10.0.0.1/24", "ipv6": "fd00::1/64"},
                "ip_suffix": 1,
                "port": "4242",
                "am_lighthouse": True,
                "public_ip": "203.0.113.1",
            }
        },
        "hosts": {
            "h1": {
                "groups": "home",
                "nebula_ip": {"ipv4": "10.0.0.2/24"},
                "ip_suffix": 2,
                "port": "1194",
            }
        },
        "access_links": [{"from": "lh", "to": "h1", "groups": ["home"]}],
        "ca_pem": "-----BEGIN NEBULA CERTIFICATE-----\nabc\n-----END NEBULA CERTIFICATE-----\n",
        "in_pub": "./in_pub.pem",
        "_links": [],
    }


def test_importer_idempotent(storage_env):
    """Импортёр дважды → второй прогон no-op ([]), данные не дублируются."""
    from api import db_import, repository

    lines1 = db_import.migrate_yaml_to_sqlite()
    assert lines1, "первый прогон должен импортировать"
    nets1 = repository.list_networks()
    assert "default" in nets1

    lines2 = db_import.migrate_yaml_to_sqlite()
    assert lines2 == [], "второй прогон — no-op (guard по schema_version)"
    assert repository.list_networks() == nets1, "дубли не появились"


def test_roundtrip_preserves_legacy_keys(storage_env):
    """dict → БД → dict == исходный, включая легаси-ключи (ca_pem/in_pub/_links)."""
    from api import repository

    original = _full_config("rt")
    repository.upsert_network("rt", original)
    restored = repository.get_network_dict("rt")
    assert restored == original, "round-trip должен быть точным (легаси через extra, узлы/связи через JSON)"
    # Явно: легаси-ключи выжили
    assert restored["ca_pem"] == original["ca_pem"]
    assert restored["in_pub"] == original["in_pub"]
    assert restored["_links"] == original["_links"]
    assert restored["lighthouse"]["lh"]["nebula_ip"]["ipv6"] == "fd00::1/64"
    assert restored["access_links"] == original["access_links"]


def test_delete_network_cascades_nodes_and_links(storage_env):
    """delete_network → узлы + связи сети исчезают (FK ON DELETE CASCADE)."""
    from api import db, repository

    repository.upsert_network("cascade", _full_config("cascade"))
    conn = db.connect()
    try:
        nodes_before = conn.execute("SELECT COUNT(*) FROM nodes WHERE network='cascade'").fetchone()[0]
        links_before = conn.execute("SELECT COUNT(*) FROM access_links WHERE network='cascade'").fetchone()[0]
    finally:
        conn.close()
    assert nodes_before == 2  # маяк + хост
    assert links_before == 1

    repository.delete_network("cascade")

    conn = db.connect()
    try:
        nodes_after = conn.execute("SELECT COUNT(*) FROM nodes WHERE network='cascade'").fetchone()[0]
        links_after = conn.execute("SELECT COUNT(*) FROM access_links WHERE network='cascade'").fetchone()[0]
        net_after = conn.execute("SELECT COUNT(*) FROM networks WHERE name='cascade'").fetchone()[0]
    finally:
        conn.close()
    assert nodes_after == 0, "узлы должны исчезнуть по каскаду"
    assert links_after == 0, "связи должны исчезнуть по каскаду"
    assert net_after == 0


def test_concurrent_writes_no_database_locked(storage_env):
    """8 потоков × 10 upsert_network → ни «database is locked» (busy_timeout),
    БД согласована: все сети на месте, каждая читается."""
    from api import repository

    errors = []

    def writer(i: int):
        try:
            for _ in range(10):
                repository.upsert_network(f"net-{i}", _full_config(f"net-{i}"))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"конкурентные записи упали: {errors!r}"
    names = repository.list_networks()
    assert len(names) == 8, f"ожидалось 8 сетей, получено {len(names)}: {names}"
    for i in range(8):
        cfg = repository.get_network_dict(f"net-{i}")
        assert cfg is not None and cfg["net-name"] == f"net-{i}"


def test_db_file_permissions_0600(storage_env):
    """Созданная БД имеет 0600, а не umask-0644: в ней топология сети (узлы,
    IP, ssh_target) + хэши токенов админов — world-readable на хосте недопустим.
    """
    from api import db, repository

    repository.upsert_network("perm", _full_config("perm"))
    db_file = db.db_path()
    assert db_file.exists()
    mode = db_file.stat().st_mode & 0o777
    assert mode == 0o600, f"права БД {oct(mode)}, ожидалось 0600"
