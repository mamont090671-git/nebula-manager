"""SQLite-хранилище: соединение, обязательные PRAGMA, инициализация схемы.

БД — единственный источник истины о состоянии сетей.
YAML (config-nebula.yaml, networks/*.yaml) — экспортный артефакт, пересоздаётся
при сохранении, исходным входом больше не является.

Путь БД: data_dir()/nebula.db — тот же NEBULA_MANAGER_DATA_DIR, что уже
используется для Docker (./data:/app/data) и тестов (tmp-каталоги).
"""

import sqlite3
from pathlib import Path

from config.server_config import data_dir

# Обязательные PRAGMA на КАЖДОМ соединении:
# journal_mode=WAL постоянна в файле БД, но foreign_keys и busy_timeout —
# настройки соединения, ставятся при каждом connect().
_PRAGMAS = (
    "PRAGMA journal_mode=WAL",
    "PRAGMA synchronous=NORMAL",
    "PRAGMA foreign_keys=ON",
    "PRAGMA busy_timeout=5000",
)

_SCHEMA_FILE = Path(__file__).resolve().parent / "migrations" / "001_init.sql"
# Кэш текста схемы: init_schema вызывается на каждое соединение репозитория
# (гарантия схемы без lifespan — тесты, прямые вызовы); чтение файла на каждый
# вызов было бы лишним I/O в горячем пути.
_SCHEMA_SQL = _SCHEMA_FILE.read_text(encoding="utf-8")


def db_path() -> Path:
    """Путь к БД: каталог изменяемого состояния (NEBULA_MANAGER_DATA_DIR override)."""
    return data_dir() / "nebula.db"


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
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Создать таблицы/индексы при отсутствии (001_init.sql). Идемпотентно."""
    conn.executescript(_SCHEMA_SQL)
