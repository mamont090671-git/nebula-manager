"""SQLite-хранилище: соединение, обязательные PRAGMA, инициализация схемы.

БД — единственный источник истины о состоянии сетей.
YAML (config-nebula.yaml, networks/*.yaml) — экспортный артефакт, пересоздаётся
при сохранении, исходным входом больше не является.

Путь БД: data_dir()/nebula.db — тот же NEBULA_MANAGER_DATA_DIR, что уже
используется для Docker (./data:/app/data) и тестов (tmp-каталоги).
"""

import contextlib
import os
import sqlite3
from pathlib import Path

from config.server_config import data_dir

# Обязательные PRAGMA на КАЖДОМ соединении — только connection-level
# (busy_timeout, synchronous, foreign_keys). journal_mode здесь НЕТ: WAL —
# постоянная настройка БД (хранится в файле, персистентна между соединениями),
# ставится один раз в init_schema; per-connection journal_mode требует lock и
# под контеншеном конкурентных писателей падает «database is locked» даже с
# busy_timeout.
_PRAGMAS = (
    "PRAGMA busy_timeout=5000",
    "PRAGMA synchronous=NORMAL",
    "PRAGMA foreign_keys=ON",
)

_SCHEMA_FILE = Path(__file__).resolve().parent / "migrations" / "001_init.sql"
# Кэш текста схемы: init_schema вызывается на каждое соединение репозитория
# (гарантия схемы без lifespan — тесты, прямые вызовы); чтение файла на каждый
# вызов было бы лишним I/O в горячем пути.
_SCHEMA_SQL = _SCHEMA_FILE.read_text(encoding="utf-8")


def db_path() -> Path:
    """Путь к БД: каталог изменяемого состояния (NEBULA_MANAGER_DATA_DIR override)."""
    return data_dir() / "nebula.db"


def _harden_db_files(path: Path) -> None:
    """Best-effort 0600 на файлы БД (db + wal + shm).

    umask обычно даёт 0644 (world-readable); БД содержит топологию сети
    (узлы, IP, ssh_target) + хэши токенов админов — класс данных уже, чем
    публичные артефакты, но читателям на хосте быть не должно. Паттерн
    _chmod_quiet (config/security.py): bind-монтирования с хоста могут
    принадлежать другому uid — на ошибке chmod не падаем. wal/shm создаются
    SQLite при первой записи и харднятся на последующих соединениях.
    """
    for p in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        with contextlib.suppress(OSError):
            os.chmod(p, 0o600)


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Соединение с обязательными PRAGMA и Row-фабрикой строк.

    isolation_level=None — чистый autocommit: транзакции управляются явно
    (BEGIN IMMEDIATE / COMMIT в репозитории и импортёре), implicit-BEGIN
    модуля sqlite3 не вмешивается в явные транзакции.
    """
    p = Path(path) if path else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), isolation_level=None)
    conn.row_factory = sqlite3.Row
    for pragma in _PRAGMAS:
        conn.execute(pragma)
    _harden_db_files(p)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Создать таблицы/индексы при отсутствии (001_init.sql). Идемпотентно.

    journal_mode=WAL ставится здесь (один раз на путь БД): WAL — постоянная
    настройка БД, а per-connection journal_mode требует lock и падает под
    контеншеном — в per-connection PRAGMA (_PRAGMAS) его нет. init_schema
    вызывается один раз на путь (кэш _schema_ready репозитория под локом;
    импортёр — на старте), поэтому на момент установки контеншена нет.
    """
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(_SCHEMA_SQL)
