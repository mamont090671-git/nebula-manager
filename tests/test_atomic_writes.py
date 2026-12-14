"""Якорь атомарной записи конфигов: конкурентные записи не обнуляют файлы,
read-modify-write не теряет обновления, сбой записи оставляет исходный файл целым.

Покрывает: config/server_config.atomic_write_text (tmp + fsync + os.replace),
threading.RLock в RMW-последовательностях (.env, tokens.yaml, мастер-конфиг),
startup-restore из .bak (main.py lifespan).
"""

import asyncio
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import yaml

import config.security as sec
import config.server_config as sc
from api import shared
from config.server_config import atomic_write_text, write_lock


def _valid_config(net_name="test-net"):
    return {
        "net-name": net_name,
        "lighthouse": {
            "lh-1": {
                "groups": "home,admin",
                "nebula_ip": {"ipv4": "192.168.10.101/24"},
                "ip_suffix": 101,
                "port": "4242",
                "public_ip": "203.0.113.1",
                "am_lighthouse": True,
            }
        },
        "hosts": {},
        "blocklist": [],
    }


def test_atomic_write_text_basic(tmp_path):
    p = tmp_path / "f.yaml"
    atomic_write_text(p, "hello: 1\n")
    assert p.read_text() == "hello: 1\n"
    # ни одного .tmp-хвоста
    assert not list(tmp_path.glob("*.tmp.*"))


def test_atomic_write_text_failure_keeps_original(tmp_path, monkeypatch):
    p = tmp_path / "f.yaml"
    p.write_text("original: 1\n")

    # Ломаем os.replace → запись должна упасть, исходный файл остаться целым
    def boom(a, b):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", boom)
    try:
        atomic_write_text(p, "new: 2\n")
        raised = False
    except OSError:
        raised = True
    assert raised
    assert p.read_text() == "original: 1\n"
    # tmp-хвост убран
    assert not list(tmp_path.glob("*.tmp.*"))


def test_concurrent_save_validated_config_stays_valid(tmp_path, monkeypatch):
    """16 потоков × 10 записей мастер-конфига → файл валидный, без .tmp-хвостов."""
    cfg = tmp_path / "config-nebula.yaml"
    networks = tmp_path / "networks"
    monkeypatch.setattr(shared, "CONFIG_PATH", cfg)
    monkeypatch.setattr(shared, "NETWORKS_DIR", networks)
    errors = []

    def writer(i):
        try:
            for n in range(10):
                data = _valid_config(f"net-{i}")
                data["hosts"][f"h-{i}-{n}"] = {
                    "groups": "home",
                    "nebula_ip": {"ipv4": f"10.{i}.0.{n % 250 + 2}/24"},
                    "ip_suffix": n + 2,  # уникален внутри сети (маяк — 101)
                }
                shared.save_validated_config(data)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    # Файл валиден и без .tmp-хвостов
    data = yaml.safe_load(cfg.read_text())
    assert isinstance(data, dict)
    assert not list(tmp_path.glob("*.tmp.*"))


def test_env_rmw_no_lost_update(tmp_path, monkeypatch):
    """Конкурентные _set_env_var разных ключей → все ключи на месте."""
    env = tmp_path / ".env"
    env.write_text("")
    monkeypatch.setattr(shared, "ENV_PATH", env)
    keys = ["ALLOW_DEPLOY", "ALLOW_NETWORKS", "ALLOW_ENV_EDIT", "ALLOW_SHUTDOWN"]
    # сохранить прежнее состояние os.environ (ключи пишут и туда) и вернуть после
    saved = {k: os.environ.get(k) for k in keys}
    errors = []

    def setter(k):
        try:
            for _ in range(5):
                shared._set_env_var(k, "true")
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=setter, args=(k,)) for k in keys]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    assert not errors
    content = env.read_text()
    for k in keys:
        assert f"{k}=true" in content, f"потерян ключ {k}"
    # дублей строк нет (каждый ключ — ровно одна строка)
    for k in keys:
        assert content.count(f"{k}=") == 1


def test_tokens_rmw_no_lost_update(tmp_path, monkeypatch):
    """Конкурентная выдача токенов → tokens.yaml валиден, все токены на месте."""
    tokens_path = tmp_path / "tokens.yaml"
    monkeypatch.setenv("NEBULA_MANAGER_TOKENS_PATH", str(tokens_path))
    errors = []
    issued = []
    lock = threading.Lock()

    def issuer():
        try:
            for _ in range(5):
                tok = sec.issue_token("office")
                with lock:
                    issued.append(tok)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=issuer) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(issued) == 40
    data = yaml.safe_load(tokens_path.read_text())
    assert isinstance(data, dict)
    assert len(data) == 40
    # права 0600 сохранены (chmod до replace)
    assert oct(tokens_path.stat().st_mode & 0o777) == "0o600"


def test_write_lock_nested_rlock():
    """write_lock — вложенный захват в том же потоке не дедлокится."""
    with write_lock(), write_lock():
        pass


def test_write_lock_flock_interprocess(tmp_path, monkeypatch):
    """flock даёт межпроцессную исключительность: пока родитель держит
    write_lock, дочерний процесс не может захватить лок (LOCK_NB → ошибка);
    после выхода — может. Якорь --workers > 1 / двух экземпляров менеджера."""
    import subprocess
    import sys

    monkeypatch.setattr(sc, "_PROJECT_DIR", tmp_path)
    lock_path = tmp_path / ".write.lock"
    child = (
        "import fcntl, os\n"
        f"fd = os.open({str(lock_path)!r}, os.O_RDWR)\n"
        "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
    )
    with write_lock():
        assert lock_path.exists()
        r = subprocess.run([sys.executable, "-c", child], capture_output=True)
        assert r.returncode != 0, "дочерний процесс должен получить EWOULDBLOCK"
    r = subprocess.run([sys.executable, "-c", child], capture_output=True)
    assert r.returncode == 0, f"после освобождения лок должен браться: {r.stderr.decode()[:200]}"


def test_startup_restore_from_bak(tmp_path, monkeypatch):
    """Битый мастер-конфиг + валидный .bak → настоящий lifespan main.py восстанавливает."""
    import main

    cfg = tmp_path / "config-nebula.yaml"
    bak = tmp_path / "config-nebula.yaml.bak"
    good = _valid_config("restored-net")
    bak.write_text(yaml.safe_dump(good))
    cfg.write_text("net-name: [broken")  # битый YAML

    monkeypatch.setattr(shared, "CONFIG_PATH", cfg)
    networks = tmp_path / "networks"
    monkeypatch.setattr(shared, "NETWORKS_DIR", networks)
    output = tmp_path / "output"
    monkeypatch.setattr(shared, "OUTPUT_DIR", output)
    monkeypatch.setenv("NEBULA_MANAGER_TOKENS_PATH", str(tmp_path / "tokens.yaml"))
    # вся токен-логика (ensure_initial_token → .env) изолируется в tmp
    monkeypatch.setattr(sec, "_get_project_dir", lambda: tmp_path)
    saved_env = {k: os.environ.get(k) for k in ("NEBULA_MANAGER_API_TOKEN", "NEBULA_MANAGER_TOKEN_EXPIRES_AT")}

    async def run():
        async with main.lifespan(main.app):
            pass

    asyncio.run(run())

    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    data = yaml.safe_load(cfg.read_text())
    assert data["net-name"] == "restored-net"


def test_startup_removes_orphaned_tmp(tmp_path, monkeypatch):
    """Осиротевшие .tmp-хвосты после краша убираются на старте (main.py lifespan)."""
    import main

    cfg = tmp_path / "config-nebula.yaml"
    networks = tmp_path / "networks"
    networks.mkdir()
    cfg.write_text(yaml.safe_dump(_valid_config("cleanup-net")))
    # хвосты: в директории конфига и в networks/
    (tmp_path / "config-nebula.yaml.tmp.999.1").write_text("junk")
    (tmp_path / "networks" / "office.yaml.tmp.999.2").write_text("junk")
    # не .tmp-файлы не трогаем
    (tmp_path / "keep.yaml").write_text("keep: 1")

    monkeypatch.setattr(shared, "CONFIG_PATH", cfg)
    monkeypatch.setattr(shared, "NETWORKS_DIR", networks)
    monkeypatch.setattr(shared, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setenv("NEBULA_MANAGER_TOKENS_PATH", str(tmp_path / "tokens.yaml"))
    monkeypatch.setattr(sec, "_get_project_dir", lambda: tmp_path)
    saved_env = {k: os.environ.get(k) for k in ("NEBULA_MANAGER_API_TOKEN", "NEBULA_MANAGER_TOKEN_EXPIRES_AT")}

    async def run():
        async with main.lifespan(main.app):
            pass

    asyncio.run(run())

    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    assert not list(tmp_path.glob("*.tmp.*"))
    assert not list(networks.glob("*.tmp.*"))
    assert (tmp_path / "keep.yaml").exists()


# ── РАУНД 6: EBUSY-fallback + NEBULA_MANAGER_DATA_DIR ──


def test_ebusy_fallback_truncate_in_place(tmp_path, monkeypatch):
    """os.replace поверх bind-mount ОДИНОЧНОГО файла даёт EBUSY → fallback
    truncate-in-place пишет содержимое (иначе Docker с file-mounts не работал)."""
    import errno

    target = tmp_path / "state.yaml"
    target.write_text("old")

    def fake_replace(src, dst):
        raise OSError(errno.EBUSY, "Device or resource busy")

    monkeypatch.setattr(sc.os, "replace", fake_replace)
    monkeypatch.setattr(sc, "_ebusy_warned", False)
    atomic_write_text(target, "new-content", mode=0o600)
    assert target.read_text() == "new-content"
    assert oct(target.stat().st_mode)[-3:] == "600"
    # tmp-хвост не остался
    assert not list(tmp_path.glob("*.tmp.*"))


def test_ebusy_fallback_only_ebusy(tmp_path, monkeypatch):
    """Не-EBUSY OSError (напр. EROFS) пробрасывается, не глотается."""
    import errno

    target = tmp_path / "state.yaml"

    def fake_replace(src, dst):
        raise OSError(errno.EROFS, "Read-only file system")

    monkeypatch.setattr(sc.os, "replace", fake_replace)
    import pytest

    with pytest.raises(OSError):
        atomic_write_text(target, "x")


def test_data_dir_env_override(tmp_path, monkeypatch):
    """NEBULA_MANAGER_DATA_DIR перенаправляет весь резолв состояния:
    data_dir(), .write.lock, load_env_file()-дефолт, _get_project_dir(), _tokens_path()."""
    monkeypatch.setenv("NEBULA_MANAGER_DATA_DIR", str(tmp_path))
    assert sc.data_dir() == tmp_path
    assert sc._lock_file_path() == str(tmp_path / ".write.lock")
    assert sec._get_project_dir() == tmp_path
    assert sec._tokens_path() == tmp_path / "tokens.yaml"
    # load_env_file()-дефолт читает .env из data_dir (нейтральный ключ —
    # secret-паттерны в литералах тестов маскируются окружением)
    (tmp_path / ".env").write_text("TEST_DATA_DIR_KEY=abc123\n")
    assert sc.load_env_file().get("TEST_DATA_DIR_KEY") == "abc123"


def test_data_dir_default_is_project_dir(monkeypatch):
    """Без env data_dir() == PROJECT_DIR (native-расклад не изменился)."""
    monkeypatch.delenv("NEBULA_MANAGER_DATA_DIR", raising=False)
    assert sc.data_dir() == sc._PROJECT_DIR
