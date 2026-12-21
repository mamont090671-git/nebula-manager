"""Одноразовый импорт YAML-хранилища в SQLite.

Запускается в lifespan до приёма запросов под write_lock (flock — при
--workers > 1 воркеры стартуют одновременно). Идемпотентен: guard по
schema_version ВНУТРИ транзакции BEGIN IMMEDIATE (повторный старт — no-op).

Исходные YAML НЕ переименовываются и НЕ удаляются: они станут экспортными
артефактами (пересоздаются при сохранении). Нормализация импортируемых
данных уже выполнена startup-миграциями (они выполняются в lifespan ДО
импортёра), поэтому импортёр — чистый перенос YAML → БД.

Токены: tokens.yaml → таблица tokens (супер-токен в .env не трогается).
Токен-сирота (сети нет в БД) пропускается с предупреждением — иначе FK
уронил бы всю транзакцию импорта.
"""

import contextlib
import json
import logging
import sqlite3
import time

import yaml

from api import db

logger = logging.getLogger(__name__)

# Ключи верхнего уровня конфига сети, которые НЕ попадают в networks.extra:
# известные колонки + секции узлов + список связей.
_KNOWN_KEYS = {
    "net-name",
    "dev",
    "routines",
    "handshakes",
    "relay_servers",
    "blocklist",
    "internet",
    "lighthouse",
    "hosts",
    "access_links",
}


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


def _insert_network(conn: sqlite3.Connection, name: str, cfg: dict, now: int) -> None:
    """Одна сеть: networks + nodes (lighthouse/hosts) + access_links в текущей транзакции."""
    extra = {k: v for k, v in cfg.items() if k not in _KNOWN_KEYS}
    internet = cfg.get("internet")
    conn.execute(
        """INSERT INTO networks (name, net_name, dev, routines, handshakes,
                                 relay_servers, blocklist, internet, extra, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            name,
            str(cfg.get("net-name") or name),
            str(cfg.get("dev") or name),
            _as_int(cfg.get("routines"), 4),
            json.dumps(cfg.get("handshakes") or {}, ensure_ascii=False),
            json.dumps(cfg.get("relay_servers") or [], ensure_ascii=False),
            json.dumps(cfg.get("blocklist") or [], ensure_ascii=False),
            json.dumps(internet, ensure_ascii=False) if internet else None,
            json.dumps(extra, ensure_ascii=False),
            now,
        ),
    )
    for section in ("lighthouse", "hosts"):
        for node_name, node_data in (cfg.get(section) or {}).items():
            if not isinstance(node_data, dict):
                continue
            conn.execute(
                "INSERT INTO nodes (network, name, section, data) VALUES (?,?,?,?)",
                (name, node_name, section, json.dumps(node_data, ensure_ascii=False)),
            )
    for ord_idx, link in enumerate(cfg.get("access_links") or []):
        conn.execute(
            "INSERT INTO access_links (network, ord, data) VALUES (?,?,?)",
            (name, ord_idx, json.dumps(link, ensure_ascii=False)),
        )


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
        now = int(time.time())
        for name, cfg in configs.items():
            _insert_network(conn, name, cfg, now)
        skipped = 0
        for token_hash, rec in tokens.items():
            net = str((rec or {}).get("network") or "").strip()
            if net not in configs:
                skipped += 1
                continue
            conn.execute(
                "INSERT OR REPLACE INTO tokens (hash, network, expires_at, created) VALUES (?,?,?,?)",
                (token_hash, net, _as_int((rec or {}).get("expires_at"), 0), _as_int((rec or {}).get("created"), 0)),
            )
        if skipped:
            lines.append(f"tokens: {skipped} сиротских записей пропущено (нет такой сети)")
        conn.execute("INSERT INTO schema_version (version) VALUES (1)")
        conn.execute("COMMIT")
        lines.append(f"импорт: networks={len(configs)}, tokens={len(tokens) - skipped}")
        return lines
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            conn.execute("ROLLBACK")
        raise
    finally:
        if own_conn:
            conn.close()
