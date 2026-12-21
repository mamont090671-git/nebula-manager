"""Одноразовый импорт YAML-хранилища в SQLite.

Запускается в lifespan до приёма запросов под write_lock (flock — при
--workers > 1 воркеры стартуют одновременно). Идемпотентен: guard по
schema_version ВНУТРИ транзакции BEGIN IMMEDIATE (повторный старт — no-op).

Исходные YAML НЕ переименовываются и НЕ удаляются: они станут экспортными
артефактами (пересоздаются при сохранении). Нормализация импортируемых
данных уже выполнена startup-миграциями (они выполняются в lifespan ДО
импортёра), поэтому импортёр — чистый перенос YAML → БД.

Токены: tokens.yaml → таблица tokens (супер-токен в .env не трогается).
Токены импортируются ВСЕ, включая сети, которых нет среди импортируемых
конфигов: токен выдаётся для сети до её создания (штатный поток), FK на
tokens.network нет.

Маппинг сети в строки (cfg → networks/nodes/access_links) — единый источник:
repository.upsert_network (логика маппинга с репозиторием не дублируется).
"""

import contextlib
import sqlite3

import yaml

from api import db
from api.repository import upsert_network


def _as_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _read_yaml(path) -> dict | None:
    """Конфиг из YAML; None = файл отсутствует/не парсится/не mapping."""
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except (OSError, yaml.YAMLError):
        return None
    return data if isinstance(data, dict) else None


def migrate_yaml_to_sqlite(conn: sqlite3.Connection | None = None) -> list[str]:
    """Импорт YAML → SQLite. Возвращает строки лога (пусто = импортировать нечего/уже).

    Пути читаются из api.shared В МОМЕНТ ВЫЗОВА (monkeypatch-совместимо).
    conn=None — соединение создаётся и закрывается внутри (с init_schema);
    conn=... — вызывающий управляет соединением сам (схема уже инициализирована).
    """
    from . import shared  # ленивый импорт: пути читаются в момент вызова

    own_conn = conn is None
    if own_conn:
        conn = db.connect()
        db.init_schema(conn)
    lines: list[str] = []
    try:
        # Быстрая проверка: уже импортировано?
        if conn.execute("SELECT version FROM schema_version LIMIT 1").fetchone() is not None:
            return []

        # Чтение всех сетей + токенов (до транзакции — чтение вне блокировки записи)
        configs: dict[str, dict] = {}
        if shared.CONFIG_PATH.exists():
            cfg = _read_yaml(shared.CONFIG_PATH)
            if cfg is None:
                lines.append("default: конфиг не читается — пропущен")
            else:
                configs["default"] = cfg
        else:
            lines.append("default: config-nebula.yaml отсутствует — сеть не импортирована")
        if shared.NETWORKS_DIR.exists():
            for p in sorted(shared.NETWORKS_DIR.glob("*.yaml")):
                cfg = _read_yaml(p)
                if cfg is None:
                    lines.append(f"{p.stem}: файл не читается — пропущен")
                    continue
                configs[p.stem] = cfg

        from config.security import _load_tokens

        tokens = _load_tokens()

        conn.execute("BEGIN IMMEDIATE")
        # Повторная проверка guard внутри транзакции (корректность при конкурентном старте)
        if conn.execute("SELECT version FROM schema_version LIMIT 1").fetchone() is not None:
            conn.execute("ROLLBACK")
            return []
        for name, cfg in configs.items():
            upsert_network(name, cfg, conn=conn)
        for token_hash, rec in tokens.items():
            rec = rec or {}
            conn.execute(
                "INSERT OR REPLACE INTO tokens (hash, network, expires_at, created) VALUES (?,?,?,?)",
                (
                    token_hash,
                    str(rec.get("network") or "").strip(),
                    _as_int(rec.get("expires_at"), 0),
                    _as_int(rec.get("created"), 0),
                ),
            )
        conn.execute("INSERT INTO schema_version (version) VALUES (1)")
        conn.execute("COMMIT")
        lines.append(f"импорт: networks={len(configs)}, tokens={len(tokens)}")
        return lines
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            conn.execute("ROLLBACK")
        raise
    finally:
        if own_conn:
            conn.close()
