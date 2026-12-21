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


def db_path() -> Path:
    """Путь к БД: каталог изменяемого состояния (NEBULA_MANAGER_DATA_DIR override)."""
    return data_dir() / "nebula.db"


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Соединение с обязательными PRAGMA и Row-фабрикой строк."""
    p = Path(path) if path else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    for pragma in _PRAGMAS:
        conn.execute(pragma)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Создать таблицы/индексы при отсутствии (001_init.sql). Идемпотентно."""
    conn.executescript(_SCHEMA_FILE.read_text(encoding="utf-8"))
