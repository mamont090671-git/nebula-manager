"""Network registry tests: /api/networks CRUD, per-network storage.

плана Multi-network + RBAC.
Все файловые операции изолированы через monkeypatch (tmp_path) — боевые каталоги не трогаются.
"""

import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
import yaml
from fastapi.testclient import TestClient

import config.security as sec
from api import shared
from main import app


@pytest.fixture
def iso(tmp_path, monkeypatch):
    """Изолированное окружение: networks/ и tokens.yaml в tmp, auth включена."""
    networks_dir = tmp_path / "networks"
    tokens_path = tmp_path / "tokens.yaml"
    config_path = tmp_path / "config-nebula.yaml"
    config_path.write_text(yaml.safe_dump({"net-name": "test", "hosts": {}, "lighthouse": {}}))

    monkeypatch.setattr(shared, "NETWORKS_DIR", networks_dir)
    monkeypatch.setattr(shared, "CONFIG_PATH", config_path)
    monkeypatch.setenv("NEBULA_MANAGER_TOKENS_PATH", str(tokens_path))
    monkeypatch.delenv("NEBULA_MANAGER_TEST_MODE", raising=False)
    monkeypatch.setattr(sec, "API_TOKEN", "super-secret-token")
    monkeypatch.setenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0")
    return {"networks_dir": networks_dir, "tokens_path": tokens_path, "config_path": config_path}


@pytest.fixture
def client():
    return TestClient(app)


SUPER = {"x-api-token": "super-secret-token"}


# ── GET /api/networks ──


def test_list_networks_super_sees_all(client, iso):
    # Создаём две сети
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert client.post("/api/networks", headers=SUPER, json={"name": "guest"}).status_code == 200
    r = client.get("/api/networks", headers=SUPER)
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "super"
    assert set(body["networks"]) == {"default", "office", "guest"}


def test_list_networks_admin_sees_only_own(client, iso):
    net_token = sec.issue_token("office")
    r = client.get("/api/networks", headers={"x-api-token": net_token})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "network"
    assert body["networks"] == ["office"]


def test_list_networks_unauthenticated(client, iso):
    assert client.get("/api/networks").status_code == 401


def test_list_networks_net_names(client, iso):
    """net_names = ИМЯ СЕТИ (net-name), а не внутренний идентификатор.

    Кнопки переключения сетей в UI показывают net-name; «default» как надпись — нет.
    БД — источник истины: переименование через БД (repository), YAML-артефакт —
    зеркало, а не вход (правка YAML на диске на чтение не влияет).
    """
    from api import repository

    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    # Меняем net-name в БД (источник истины) — вкладки должны показать новое имя
    cfg = repository.get_network_dict("office")
    assert cfg is not None  # сеть создана выше — в БД есть
    cfg["net-name"] = "MyOffice"
    repository.upsert_network("office", cfg)
    body = client.get("/api/networks", headers=SUPER).json()
    assert body["net_names"]["default"] == "test"  # net-name из iso-конфига (фолбэк на YAML)
    assert body["net_names"]["office"] == "MyOffice"
    # Админ сети видит свою сеть с её именем
    net_token = sec.issue_token("office")
    body2 = client.get("/api/networks", headers={"x-api-token": net_token}).json()
    assert body2["net_names"] == {"office": "MyOffice"}


# ── Авто-адресация новых сетей (требование пользователя 2026-12-12) ──


def _anchor_config(path, v4="192.168.10.0", v6="fd00:1234:5678:abcd::", suffix=101):
    """Default-конфиг с якорем: base-поля маяка (как в боевом config-nebula.yaml)."""
    path.write_text(
        yaml.safe_dump(
            {
                "net-name": "nebula-net",
                "hosts": {},
                "lighthouse": {
                    "RU": {
                        "am_lighthouse": True,
                        "base_ipv4": v4,
                        "base_ipv6": v6,
                        "nebula_ip": {"ipv4": f"{v4.rsplit('.', 1)[0]}.{suffix}", "ipv6": f"{v6}{suffix}"},
                        "ip_suffix": suffix,
                        "public_ip": "203.0.113.9",
                    }
                },
            }
        )
    )


def test_new_network_gets_derived_nebula_addresses(client, iso, monkeypatch):
    """Якорь 192.168.10.0/24 + fd00:1234:5678:abcd:: → новая сеть 192.168.11.0/24 + fd00:1234:5678:abce::."""
    _anchor_config(iso["config_path"])
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    lh = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())["lighthouse"]["office"]
    assert lh["nebula_ip"]["ipv4"] == "192.168.11.101"
    assert lh["nebula_ip"]["ipv6"] == "fd00:1234:5678:abce::101"
    assert lh["base_ipv4"] == "192.168.11.0"
    assert lh["base_ipv6"] == "fd00:1234:5678:abce::"
    assert lh["ip_suffix"] == 101


def test_second_network_gets_next_free_subnet(client, iso, monkeypatch):
    """Вторая сеть — следующая свободная подсеть (192.168.12.0/24), без коллизий."""
    _anchor_config(iso["config_path"])
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert client.post("/api/networks", headers=SUPER, json={"name": "guest"}).status_code == 200
    office = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())["lighthouse"]["office"]
    guest = yaml.safe_load((iso["networks_dir"] / "guest.yaml").read_text())["lighthouse"]["guest"]
    assert office["nebula_ip"]["ipv4"] == "192.168.11.101"
    assert guest["nebula_ip"]["ipv4"] == "192.168.12.101"
    assert office["nebula_ip"]["ipv6"] == "fd00:1234:5678:abce::101"
    assert guest["nebula_ip"]["ipv6"] == "fd00:1234:5678:abcf::101"


def test_existing_subnet_collision_is_skipped(client, iso, monkeypatch):
    """Занятая вручную подсеть 192.168.11.0 пропускается: новая сеть получает 192.168.12.0."""
    _anchor_config(iso["config_path"])
    iso["networks_dir"].mkdir(parents=True, exist_ok=True)
    occupied = iso["networks_dir"] / "occupied.yaml"
    occupied.write_text(
        yaml.safe_dump(
            {
                "net-name": "occupied",
                "lighthouse": {
                    "lh": {
                        "am_lighthouse": True,
                        "base_ipv4": "192.168.11.0",
                        "ip_suffix": 101,
                        "nebula_ip": {"ipv4": "192.168.11.101"},
                    }
                },
            }
        )
    )
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    lh = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())["lighthouse"]["office"]
    assert lh["nebula_ip"]["ipv4"] == "192.168.12.101"
    assert lh["base_ipv4"] == "192.168.12.0"


def test_no_anchor_falls_back_to_placeholder(client, iso):
    """Без якоря (пустой lighthouse в default) — фолбэк 0.0.0.0/32, как раньше."""
    # фикстура iso уже пишет lighthouse: {} в default
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    lh = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())["lighthouse"]["office"]
    assert lh["nebula_ip"]["ipv4"] == "0.0.0.0/32"
    assert "base_ipv4" not in lh


# ── Уникальные порты сетей ─────────────────────────


def _lh_port(iso, name):
    cfg = yaml.safe_load((iso["networks_dir"] / f"{name}.yaml").read_text())
    return cfg["lighthouse"][name]["port"]


def test_new_networks_get_unique_ports(client, iso, monkeypatch):
    """default держит 4242; каждая новая сеть получает следующий свободный порт."""
    monkeypatch.setattr(shared, "CONFIG_PATH", iso["config_path"])
    iso["config_path"].write_text(
        yaml.safe_dump(
            {
                "net-name": "n",
                "hosts": {},
                "lighthouse": {
                    "RU": {
                        "am_lighthouse": True,
                        "port": "4242",
                        "nebula_ip": {"ipv4": "192.168.10.101"},
                        "base_ipv4": "192.168.10.0",
                        "ip_suffix": 101,
                    }
                },
            }
        )
    )
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert client.post("/api/networks", headers=SUPER, json={"name": "guest"}).status_code == 200
    assert (_lh_port(iso, "office"), _lh_port(iso, "guest")) == ("4243", "4244")


def test_manual_port_respected_by_allocator(client, iso, monkeypatch):
    """Ручной порт существующей сети уважается: новая сеть его не занимает."""
    monkeypatch.setattr(shared, "CONFIG_PATH", iso["config_path"])
    iso["config_path"].write_text(
        yaml.safe_dump(
            {
                "net-name": "n",
                "hosts": {},
                "lighthouse": {"RU": {"am_lighthouse": True, "port": "4242"}},
            }
        )
    )
    iso["networks_dir"].mkdir(parents=True, exist_ok=True)
    (iso["networks_dir"] / "manual.yaml").write_text(
        yaml.safe_dump(
            {
                "net-name": "manual",
                "hosts": {},
                "lighthouse": {"manual": {"am_lighthouse": True, "port": "4243"}},
            }
        )
    )
    assert client.post("/api/networks", headers=SUPER, json={"name": "newnet"}).status_code == 200
    # 4242 занят default, 4243 — ручной сетью → новая сеть получает 4244
    assert _lh_port(iso, "newnet") == "4244"


def test_no_anchor_port_fallback_4242(client, iso):
    """Без якоря (пустой lighthouse в default) порт новой сети = 4242 (конвенция)."""
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert _lh_port(iso, "office") == "4242"


def test_migrate_duplicate_network_ports(client, iso, monkeypatch):
    """Миграция дублей портов: default не трогается, дубли расходятся,
    бэкапы создаются, повторный запуск — no-op."""
    monkeypatch.setattr(shared, "CONFIG_PATH", iso["config_path"])
    iso["config_path"].write_text(
        yaml.safe_dump(
            {
                "net-name": "d",
                "hosts": {},
                "lighthouse": {"RU": {"am_lighthouse": True, "port": "4242"}},
            }
        )
    )
    iso["networks_dir"].mkdir(parents=True, exist_ok=True)
    for name in ("office", "guest"):
        (iso["networks_dir"] / f"{name}.yaml").write_text(
            yaml.safe_dump(
                {
                    "net-name": name,
                    "hosts": {},
                    "lighthouse": {name: {"am_lighthouse": True, "port": "4242"}},
                }
            )
        )
    lines = shared.migrate_duplicate_network_ports()
    assert len(lines) == 2
    # Порт сети супер-админа не тронут
    default_cfg = yaml.safe_load(iso["config_path"].read_text())
    assert default_cfg["lighthouse"]["RU"]["port"] == "4242"
    # Дубли между сетями разошлись
    assert {_lh_port(iso, "office"), _lh_port(iso, "guest")} == {"4243", "4244"}
    # Бэкапы созданы
    assert (iso["networks_dir"] / "office.yaml.bak").exists()
    assert (iso["networks_dir"] / "guest.yaml.bak").exists()
    # Идемпотентно: повторный запуск ничего не меняет
    assert shared.migrate_duplicate_network_ports() == []


# ── dev = <net-name> ─────────────────────────────


def test_new_network_gets_dev_name(client, iso):
    """У новой сети dev = <net-name> (= имени сети; у новой net-name == внутреннему имени)."""
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    cfg = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    assert cfg["dev"] == "office"


def test_save_config_forces_dev_name(client, iso):
    """POST /api/config принуждает dev = <net-name> независимо от payload."""
    iso["config_path"].write_text(yaml.safe_dump({"net-name": "n", "hosts": {}, "lighthouse": {}}))
    payload = {
        "net-name": "n",
        "dev": "nebula1",
        "hosts": {},
        "lighthouse": {
            "lh-1": {"am_lighthouse": True, "nebula_ip": {"ipv4": "192.168.10.101"}, "ip_suffix": 101, "port": "4242"}
        },
        "blocklist": [],
    }
    assert client.post("/api/config", headers=SUPER, json=payload).status_code == 200
    saved = yaml.safe_load(iso["config_path"].read_text())
    assert saved["dev"] == "n"


def test_save_config_dev_follows_incoming_net_name(client, iso):
    """dev выводится из net-name ТЕЛА запроса.

    Без фикса dev брался из current_net_name() (СОХРАНЁННЫЙ файл) → при
    переименовании сети в этом же POST dev оставался старым до рестарта.
    """
    iso["config_path"].write_text(yaml.safe_dump({"net-name": "old", "hosts": {}, "lighthouse": {}}))
    payload = {
        "net-name": "renamed",
        "dev": "whatever",
        "hosts": {},
        "lighthouse": {
            "lh-1": {"am_lighthouse": True, "nebula_ip": {"ipv4": "192.168.10.101"}, "ip_suffix": 101, "port": "4242"}
        },
        "blocklist": [],
    }
    assert client.post("/api/config", headers=SUPER, json=payload).status_code == 200
    saved = yaml.safe_load(iso["config_path"].read_text())
    assert saved["dev"] == "renamed", "dev должен следовать за incoming net-name, а не за сохранённым файлом"
    assert saved["net-name"] == "renamed"


def test_map_import_boot_dev_no_prefix(client, iso, monkeypatch, tmp_path):
    """boot-конфиг map/import пишет dev = <net-name> БЕЗ префикса "nebula-"."""
    missing = tmp_path / "missing-config.yaml"
    monkeypatch.setattr(shared, "CONFIG_PATH", missing)
    payload = {
        "nodes": [
            {
                "label": "lh-1",
                "type": "lighthouse",
                "is_lh": True,
                "ip_nebula": "192.168.10.101",
                "ip_suffix": 101,
                "port_nebula": "4242",
            }
        ],
        "links": [],
    }
    assert client.post("/api/map/import", headers=SUPER, json=payload).status_code == 200
    data = yaml.safe_load(missing.read_text())
    # dev == net-name (у default net-name = "nebula-net"), НЕ "nebula-default"
    assert data["dev"] == data["net-name"] == "nebula-net"


def test_map_import_boot_named_network_dev(client, iso, monkeypatch):
    """boot именованной сети (админский токен, файла ещё нет) → dev = <имя-сети>."""
    monkeypatch.setattr(shared, "CONFIG_PATH", iso["networks_dir"] / "nonexistent-default.yaml")
    admin_token = sec.issue_token("office")
    payload = {"nodes": [], "links": []}
    client.post("/api/map/import", headers={"x-api-token": admin_token}, json=payload)
    # Валидация может отказать (пустая сеть без валидного маяка → 400), но boot-файл уже записан
    office = iso["networks_dir"] / "office.yaml"
    assert office.exists(), "boot-файл сети не создан"
    data = yaml.safe_load(office.read_text())
    assert data["dev"] == "office"
    assert data["net-name"] == "office"


def test_long_network_name_rejected_400(client, iso):
    """Имя сети длиннее 15 символов → tun.dev = <имя> > 15 (IFNAMSIZ=16) → 400."""
    r = client.post("/api/networks", headers=SUPER, json={"name": "verylongnetworkname"})
    assert r.status_code == 400
    assert "15 символов" in r.json()["detail"]


def test_migrate_network_dev_names(client, iso, monkeypatch):
    """Миграция dev-имён: nebula1 → <net-name> у всех сетей; повторный запуск — no-op."""
    monkeypatch.setattr(shared, "CONFIG_PATH", iso["config_path"])
    iso["config_path"].write_text(yaml.safe_dump({"net-name": "d", "dev": "nebula1", "hosts": {}, "lighthouse": {}}))
    iso["networks_dir"].mkdir(parents=True, exist_ok=True)
    for name in ("office", "guest"):
        (iso["networks_dir"] / f"{name}.yaml").write_text(
            yaml.safe_dump({"net-name": name, "dev": "nebula1", "hosts": {}, "lighthouse": {}})
        )
    lines = shared.migrate_network_dev_names()
    assert len(lines) == 3
    assert yaml.safe_load(iso["config_path"].read_text())["dev"] == "d"
    assert yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())["dev"] == "office"
    assert yaml.safe_load((iso["networks_dir"] / "guest.yaml").read_text())["dev"] == "guest"
    # Идемпотентно
    assert shared.migrate_network_dev_names() == []


# ── POST /api/networks ──


def test_placeholder_lighthouse_inherits_default_public_ip(client, iso, monkeypatch):
    """Дизайн: маяк ОДИН — машина приложения. Публичный IP и ssh-хост
    во всех сетях одинаковы (копируются из default); сети отличаются только nebula IP
    и портом. Папка деплоя новой сети на маяке: /etc/nebula-<имя-сети>."""
    # В default-сети есть маяк с public_ip и ssh_target
    monkeypatch.setattr(
        shared,
        "CONFIG_PATH",
        iso["config_path"],
    )
    iso["config_path"].write_text(
        yaml.safe_dump(
            {
                "net-name": "nebula-net",
                "hosts": {},
                "lighthouse": {
                    "RU": {
                        "am_lighthouse": True,
                        "public_ip": "203.0.113.9",
                        "ssh_target": "root@203.0.113.9",
                        "nebula_ip": {"ipv4": "192.168.10.101"},
                        "port": "4242",
                    }
                },
            }
        )
    )
    r = client.post("/api/networks", headers=SUPER, json={"name": "office"})
    assert r.status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "office.yaml").read_text())
    lh = data["lighthouse"]["office"]
    # Публичный IP — единый для всех сетей (маяк один)
    assert lh["public_ip"] == "203.0.113.9"
    # ssh_target предзаполнен: тот же хост, только user@IP (путь убран по требованию
    # 2026-12-13; путь деплоя выводится из имени сети: /etc/nebula-<имя-сети>/)
    assert lh["ssh_target"] == "root@203.0.113.9"
    # Тип маяка — всегда "server" (единственный тип маяка; в UI-селекте нет "lighthouse")
    assert lh["_node_type"] == "server"
    # Авто-адресация: новая сеть получает следующую
    # свободную подсеть от якоря default: 192.168.10.0/24 → 192.168.11.0/24,
    # хост маяка = base + ip_suffix якоря (нет suffix → 1)
    assert lh["nebula_ip"]["ipv4"] == "192.168.11.1"
    assert lh["base_ipv4"] == "192.168.11.0"
    # Уникальные порты сетей: default держит 4242,
    # новая сеть получает первый свободный — 4243
    assert lh["port"] == "4243"


def test_placeholder_lighthouse_empty_default_gives_empty_fields(client, iso):
    """Если в default нет маяка с public_ip — заглушка не выдумывает адрес."""
    # фикстура iso уже пишет lighthouse: {} в default
    r = client.post("/api/networks", headers=SUPER, json={"name": "guest"})
    assert r.status_code == 200
    data = yaml.safe_load((iso["networks_dir"] / "guest.yaml").read_text())
    lh = data["lighthouse"]["guest"]
    assert lh["public_ip"] == ""
    assert lh["ssh_target"] == ""


def test_create_network_super(client, iso):
    r = client.post("/api/networks", headers=SUPER, json={"name": "office"})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "name": "office"}
    path = iso["networks_dir"] / "office.yaml"
    assert path.exists()
    data = yaml.safe_load(path.read_text())
    assert data["net-name"] == "office"
    assert data["hosts"] == {}
    # маяк-заглушка появляется автоматически при создании сети
    lh = data["lighthouse"]
    assert list(lh) == ["office"]
    assert lh["office"]["am_lighthouse"] is True
    assert lh["office"]["nebula_ip"]["ipv4"] == "0.0.0.0/32"


def test_create_network_duplicate_409(client, iso):
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    r = client.post("/api/networks", headers=SUPER, json={"name": "office"})
    assert r.status_code == 409


def test_create_network_default_409(client, iso):
    r = client.post("/api/networks", headers=SUPER, json={"name": "default"})
    assert r.status_code == 409


def test_create_network_invalid_name_400(client, iso):
    for bad in ["", "   ", "сеть", "my net", "a.b"]:
        r = client.post("/api/networks", headers=SUPER, json={"name": bad})
        assert r.status_code == 400, f"name={bad!r} → {r.status_code}"


def test_create_network_admin_only_own(client, iso):
    net_token = sec.issue_token("office")
    # Свою сеть создать может
    assert client.post("/api/networks", headers={"x-api-token": net_token}, json={"name": "office"}).status_code == 200
    # Чужую — нет
    r = client.post("/api/networks", headers={"x-api-token": net_token}, json={"name": "guest"})
    assert r.status_code == 403


# ── ЖЁСТКИЙ ЗАПРЕТ: дубли имён и пересечение overlay-подсетей ──


def test_create_network_duplicate_case_insensitive_409(client, iso):
    """ЖЁСТКИЙ ЗАПРЕТ: двух сетей с одинаковым именем не быть (без учёта регистра)."""
    assert client.post("/api/networks", headers=SUPER, json={"name": "office"}).status_code == 200
    assert client.post("/api/networks", headers=SUPER, json={"name": "OFFICE"}).status_code == 409
    assert client.post("/api/networks", headers=SUPER, json={"name": "Office"}).status_code == 409
    assert sorted(p.stem for p in iso["networks_dir"].glob("*.yaml")) == ["office"]


def test_create_network_concurrent_same_name_single_winner(client, iso):
    """Конкурентное создание ОДНОЙ сети → ровно один 200, остальные 409, файл один.

    Якорь write_lock в create_network (check-then-write: glob дублей → запись).
    """
    results = []
    rlock = threading.Lock()

    def creator():
        r = client.post("/api/networks", headers=SUPER, json={"name": "race"})
        with rlock:
            results.append(r.status_code)

    threads = [threading.Thread(target=creator) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(200) == 1, results
    assert all(c == 409 for c in results if c != 200), results
    assert sorted(p.stem for p in iso["networks_dir"].glob("*.yaml")) == ["race"]


def test_save_config_overlay_overlap_400(client, iso):
    """ЖЁСТКИЙ ЗАПРЕТ: сохранение конфига с overlay-подсетью, пересекающей чужую сеть → 400 + рекомендация."""
    _anchor_config(iso["config_path"])  # default: 192.168.10.0/24
    assert client.post("/api/networks", headers=SUPER, json={"name": "netq"}).status_code == 200  # → 192.168.11.0/24
    evil = {
        "net-name": "nebula-net",
        "lighthouse": {
            "RU": {
                "base_ipv4": "192.168.11.0",
                "nebula_ip": {"ipv4": "192.168.11.101"},
                "ip_suffix": 101,
                "port": "4242",
                "am_lighthouse": True,
            }
        },
        "hosts": {},
    }
    r = client.post("/api/config", headers=SUPER, json=evil)
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "192.168.11.0" in detail
    assert "netq" in detail
    assert "Рекомендация" in detail


def test_save_config_overlay_overlap_admin_400(client, iso):
    """ЖЁСТКИЙ ЗАПРЕТ: админ сети не сохранит конфиг с пересекающей подсетью (host base_ipv4 = подсеть default)."""
    _anchor_config(iso["config_path"])  # default: 192.168.10.0/24
    assert client.post("/api/networks", headers=SUPER, json={"name": "netq"}).status_code == 200
    token = sec.issue_token("netq")
    evil = {
        "net-name": "netq",
        "lighthouse": {},
        "hosts": {
            "h1": {
                "base_ipv4": "192.168.10.0",
                "nebula_ip": {"ipv4": "192.168.10.1"},
                "ip_suffix": 1,
                "port": "1194",
                "ssh_target": "root@1.2.3.4",
            }
        },
    }
    r = client.post("/api/config", headers={"x-api-token": token}, json=evil)
    assert r.status_code == 400
    assert "192.168.10.0" in r.json()["detail"]


def test_save_config_overlay_partial_overlap_400(client, iso):
    """Частичное пересечение (192.168.11.128/25 внутри 192.168.11.0/24) — тоже ЖЁСТКИЙ ЗАПРЕТ."""
    _anchor_config(iso["config_path"])
    assert client.post("/api/networks", headers=SUPER, json={"name": "netq"}).status_code == 200  # 192.168.11.0/24
    evil = {
        "net-name": "n",
        "lighthouse": {
            "L": {
                "base_ipv4": "192.168.11.128/25",
                "nebula_ip": {"ipv4": "192.168.11.200"},
                "ip_suffix": 200,
                "port": "4242",
                "am_lighthouse": True,
            }
        },
        "hosts": {},
    }
    assert client.post("/api/config", headers=SUPER, json=evil).status_code == 400


def test_save_config_overlay_no_overlap_200(client, iso):
    """Нет пересечения → сохранение успешно (ЖЁСТКИЙ ЗАПРЕТ не блокирует законную подсеть)."""
    _anchor_config(iso["config_path"])
    assert client.post("/api/networks", headers=SUPER, json={"name": "netq"}).status_code == 200
    good = {
        "net-name": "nebula-net",
        "lighthouse": {
            "RU": {
                "base_ipv4": "192.168.20.0",
                "nebula_ip": {"ipv4": "192.168.20.101"},
                "ip_suffix": 101,
                "port": "4242",
                "am_lighthouse": True,
            }
        },
        "hosts": {},
    }
    assert client.post("/api/config", headers=SUPER, json=good).status_code == 200


# ── DELETE /api/networks/{name} ──


def test_delete_network_super(client, iso):
    client.post("/api/networks", headers=SUPER, json={"name": "office"})
    # сирота .bak (как создаёт migrate_duplicate_network_ports) удаляется вместе с сетью
    (iso["networks_dir"] / "office.yaml.bak").write_text("stale")
    r = client.delete("/api/networks/office", headers=SUPER)
    assert r.status_code == 200
    assert not (iso["networks_dir"] / "office.yaml").exists()
    assert not (iso["networks_dir"] / "office.yaml.bak").exists()
    # Повторное удаление → 404
    assert client.delete("/api/networks/office", headers=SUPER).status_code == 404


def test_delete_network_default_409(client, iso):
    r = client.delete("/api/networks/default", headers=SUPER)
    assert r.status_code == 409
    # Боевой конфиг не тронут
    assert iso["config_path"].exists()


def test_delete_network_admin_forbidden(client, iso):
    net_token = sec.issue_token("office")
    client.post("/api/networks", headers={"x-api-token": net_token}, json={"name": "office"})
    r = client.delete("/api/networks/office", headers={"x-api-token": net_token})
    assert r.status_code == 403


def test_delete_network_purges_its_tokens(client, iso):
    """удаление сети вычищает её токены из хранилища токенов (SQLite).

    Без фикса токен бывшего админа сети продолжает аутентифицировать
    (resolve_identity → role=network) и позволяет воскресить сеть.
    """
    net_token = sec.issue_token("office")
    client.post("/api/networks", headers={"x-api-token": net_token}, json={"name": "office"})
    # Токен работает до удаления
    assert client.get("/api/networks", headers={"x-api-token": net_token}).status_code == 200
    r = client.delete("/api/networks/office", headers=SUPER)
    assert r.status_code == 200
    assert r.json()["tokens_purged"] == 1
    # Токен мёртв: 401 на аутентифицированный эндпоинт
    assert client.get("/api/networks", headers={"x-api-token": net_token}).status_code == 401
    # В хранилище токенов (SQLite) записи сети нет
    from api import db

    conn = db.connect()
    try:
        rows = conn.execute("SELECT network FROM tokens").fetchall()
    finally:
        conn.close()
    assert not any(r["network"] == "office" for r in rows)


def test_delete_network_missing_artifact_still_deletes_db(client, iso):
    """Артефакт сети потерян (ручное удаление файла) — сеть в БД остаётся
    удаляемой, а не сетью-зомби.

    Без фикса гейт удаления проверял наличие YAML-артефакта: при потерянном
    артефакте delete давал 404, хотя строка БД видна в list_networks
    (БД-приоритет) — строка БД и токены сети оставались бы вечными.
    """
    client.post("/api/networks", headers=SUPER, json={"name": "office"})
    sec.issue_token("office")
    # ручная потеря артефакта — строка в БД и токен остались
    (iso["networks_dir"] / "office.yaml").unlink()
    r = client.delete("/api/networks/office", headers=SUPER)
    assert r.status_code == 200, f"ожидалось 200 (сеть в БД), получен {r.status_code}"
    assert r.json()["tokens_purged"] == 1
    # строка сети в БД удалена
    from api import repository

    assert repository.get_network_dict("office") is None


def test_endpoints_serve_db_when_yaml_artifact_lost(client, iso):
    """Сеть в БД, YAML-артефакт потерян (ручное удаление файла) — читающие
    эндпоинты (map export, ansible inventory, deploy dry-run) отдают данные
    из БД, а не 404.

    Без фикса гейт артефакта проверял наличие YAML-файла ПЕРЕД load_config()
    (БД-приоритет): при потерянном артефакте сеть видна в списке, но
    export/inventory/dry-run → 404 — сеть нерабочая в UI.
    """
    valid_cfg = {
        "net-name": "test",
        "dev": "test",
        "lighthouse": {
            "lh-1": {
                "groups": "home",
                "nebula_ip": {"ipv4": "10.0.0.1/24"},
                "ip_suffix": 1,
                "port": "4242",
                "am_lighthouse": True,
            }
        },
        "hosts": {},
        "blocklist": [],
    }
    assert client.post("/api/config", headers=SUPER, json=valid_cfg).status_code == 200
    # ручная потеря артефакта — строка в БД осталась
    iso["config_path"].unlink()
    # эндпоинты отдают из БД, а не 404
    r = client.get("/api/map/export", headers=SUPER)
    assert r.status_code == 200, f"ожидалось 200 (сеть в БД), получен {r.status_code}"
    assert any(n["label"] == "lh-1" for n in r.json()["nodes"])
    assert client.get("/api/ansible-inventory", headers=SUPER).status_code == 200
    assert client.post("/api/deploy/dry-run", headers=SUPER).status_code == 200


def test_delete_network_invalid_name_400(client, iso):
    r = client.delete("/api/networks/Net.1", headers=SUPER)
    assert r.status_code == 400


# ── get_config_path / list_networks (юнит) ──


def test_get_config_path_default_and_named(iso, monkeypatch):
    assert shared.get_config_path("default") == iso["config_path"]
    assert shared.get_config_path("office") == iso["networks_dir"] / "office.yaml"
    with pytest.raises(ValueError):
        shared.get_config_path("Bad Name")


def test_list_networks_unit(iso):
    assert shared.list_networks() == ["default"]
    (iso["networks_dir"]).mkdir(parents=True, exist_ok=True)
    (iso["networks_dir"] / "zz.yaml").write_text("{}")
    (iso["networks_dir"] / "aa.yaml").write_text("{}")
    assert shared.list_networks() == ["default", "aa", "zz"]
