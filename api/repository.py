"""Репозиторий SQLite-хранилища: CRUD сетей и токены админов сетей.

БД — единственный источник истины (YAML — экспортный артефакт). Соединение —
db.connect() на каждый вызов (WAL: читатели не блокируют писателей;
busy_timeout=5000 сериализует писателей). Схема гарантируется init_schema на
каждом соединении (идемпотентно, кэшированный SQL) — работает без lifespan
(тесты, прямые вызовы resolve_identity/issue_token).

Слой: config/security.py делегирует сюда токкен-функции (ленивый импорт —
прецедент validator.py: живая config→api зависимость задокументирована).

ponytail: соединение на вызов — для масштаба проекта (single-admin UI) достаточно;
пул/ thread-local — только если профилирование покажет узкое место.
"""

import contextlib
import hashlib
import json
import secrets
import sqlite3
import time

from api import db
from config.security import validate_network_name

# Ключи верхнего уровня конфига сети, которые НЕ попадают в networks.extra:
# известные колонки + секции узлов + список связей. Единый источник для
# импортёра (upsert_network) и экспорта — маппинг не дублируется.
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


# Кэш инициализации схемы: один раз на путь БД за процесс (см. _conn).
_schema_ready: set[str] = set()


def _conn() -> sqlite3.Connection:
    """Соединение с гарантированной схемой.

    init_schema — один раз на путь БД за процесс (кэш _schema_ready):
    читатели теперь на горячем пути (каждое сохранение → find_overlay_conflicts
    → N читателей), повторный executescript на каждый коннект был бы лишним
    DDL-контеншеном. Идемпотентность CREATE TABLE IF NOT EXISTS покрывает
    гонку первого вызова (несколько потоков инициализируют одновременно).
    """
    conn = db.connect()
    key = str(db.db_path())
    if key not in _schema_ready:
        db.init_schema(conn)
        _schema_ready.add(key)
    return conn


def _as_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ── Сети ──


def get_network_dict(name: str) -> dict | None:
    """Конфиг сети из БД (инверсия импорта). None — сети нет."""
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM networks WHERE name = ?", (name,)).fetchone()
        if row is None:
            return None
        cfg = {
            "net-name": row["net_name"],
            "dev": row["dev"],
            "routines": row["routines"],
            "handshakes": json.loads(row["handshakes"]),
            "relay_servers": json.loads(row["relay_servers"]),
            "blocklist": json.loads(row["blocklist"]),
        }
        if row["internet"]:
            cfg["internet"] = json.loads(row["internet"])
        extra = json.loads(row["extra"]) if row["extra"] else {}
        cfg.update(extra)
        for section in ("lighthouse", "hosts"):
            cfg[section] = {
                r["name"]: json.loads(r["data"])
                for r in conn.execute("SELECT name, data FROM nodes WHERE network = ? AND section = ?", (name, section))
            }
        link_rows = conn.execute("SELECT data FROM access_links WHERE network = ? ORDER BY ord", (name,)).fetchall()
        cfg["access_links"] = [json.loads(r["data"]) for r in link_rows]
        return cfg
    finally:
        conn.close()


def list_networks() -> list[str]:
    """Имена всех сетей в БД."""
    conn = _conn()
    try:
        return [r["name"] for r in conn.execute("SELECT name FROM networks ORDER BY name")]
    finally:
        conn.close()


def upsert_network(name: str, cfg: dict, conn: sqlite3.Connection | None = None) -> None:
    """Записать конфиг сети в БД: networks + nodes + access_links.

    Узлы/связи заменяются полностью (DELETE + INSERT) — семантика сохранения
    конфига. conn=None — собственное соединение + транзакция; conn=... —
    транзакция вызывающего (импортёр: guard + вставка в одном BEGIN IMMEDIATE).
    """
    own = conn is None
    if own:
        conn = _conn()
    now = int(time.time())
    extra = {k: v for k, v in cfg.items() if k not in _KNOWN_KEYS}
    internet = cfg.get("internet")
    try:
        if own:
            conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """INSERT INTO networks (name, net_name, dev, routines, handshakes,
                                     relay_servers, blocklist, internet, extra, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(name) DO UPDATE SET
                 net_name=excluded.net_name, dev=excluded.dev, routines=excluded.routines,
                 handshakes=excluded.handshakes, relay_servers=excluded.relay_servers,
                 blocklist=excluded.blocklist, internet=excluded.internet,
                 extra=excluded.extra, updated_at=excluded.updated_at""",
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
        conn.execute("DELETE FROM nodes WHERE network = ?", (name,))
        for section in ("lighthouse", "hosts"):
            for node_name, node_data in (cfg.get(section) or {}).items():
                if not isinstance(node_data, dict):
                    continue
                conn.execute(
                    "INSERT INTO nodes (network, name, section, data) VALUES (?,?,?,?)",
                    (name, node_name, section, json.dumps(node_data, ensure_ascii=False)),
                )
        conn.execute("DELETE FROM access_links WHERE network = ?", (name,))
        for ord_idx, link in enumerate(cfg.get("access_links") or []):
            conn.execute(
                "INSERT INTO access_links (network, ord, data) VALUES (?,?,?)",
                (name, ord_idx, json.dumps(link, ensure_ascii=False)),
            )
        if own:
            conn.execute("COMMIT")
    except BaseException:
        if own:
            with contextlib.suppress(sqlite3.Error):
                conn.execute("ROLLBACK")
        raise
    finally:
        if own:
            conn.close()


def delete_network(name: str) -> int:
    """Удалить сеть: токены — явно, узлы/связи — FK-каскад. Возвращает число удалённых токенов."""
    conn = _conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        purged = conn.execute("DELETE FROM tokens WHERE network = ?", (name,)).rowcount
        conn.execute("DELETE FROM networks WHERE name = ?", (name,))
        conn.execute("COMMIT")
        return purged
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


# ── Токены админов сетей ──
# Супер-токен живёт в .env (config/security.py) — здесь только токены сетей.


def verify_token(token_hash: str) -> dict | None:
    """Запись токена по sha256-хэшу: {network, expires_at, created} или None."""
    conn = _conn()
    try:
        row = conn.execute("SELECT network, expires_at, created FROM tokens WHERE hash = ?", (token_hash,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return {"network": row["network"], "expires_at": row["expires_at"], "created": row["created"]}


def has_network_tokens() -> bool:
    """Есть ли в хранилище токены сетей (проверка «аутентификация не настроена»)."""
    conn = _conn()
    try:
        return conn.execute("SELECT 1 FROM tokens LIMIT 1").fetchone() is not None
    finally:
        conn.close()


def issue_token(network: str, ttl_days: int = 30) -> str:
    """Выдать токен админу сети. Открытый текст возвращается ОДИН раз (хранится sha256-хэш).

    Сеть не обязана существовать: токен выдаётся для сети ДО её создания
    (штатный поток — админ сети создаёт свою сеть по полученному токену).
    """
    network = validate_network_name(network)
    ttl_days = max(1, min(int(ttl_days), 3650))
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    conn = _conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO tokens (hash, network, expires_at, created) VALUES (?,?,?,?)",
            (hashlib.sha256(token.encode()).hexdigest(), network, now + ttl_days * 86400, now),
        )
        conn.execute("COMMIT")
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return token


def revoke_token(hash8: str) -> bool:
    """Отозвать токен по 8-символьному префиксу хэша. True если удалён ровно один."""
    prefix = str(hash8).lower()
    conn = _conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        # Префиксный поиск в Python (таблица мала): сохраняет семантику startswith
        # и исключает LIKE-инъекцию из пользовательского hash8.
        hash_rows = conn.execute("SELECT hash FROM tokens").fetchall()
        matches = [r["hash"] for r in hash_rows if r["hash"].startswith(prefix)]
        if len(matches) != 1:
            conn.execute("ROLLBACK")
            return False
        conn.execute("DELETE FROM tokens WHERE hash = ?", (matches[0],))
        conn.execute("COMMIT")
        return True
    finally:
        conn.close()


def list_tokens() -> list:
    """Список токенов сетей БЕЗ открытого текста."""
    conn = _conn()
    try:
        rows = conn.execute("SELECT hash, network, expires_at, created FROM tokens").fetchall()
    finally:
        conn.close()
    out = [
        {"hash8": r["hash"][:8], "network": r["network"], "expires_at": r["expires_at"], "created": r["created"]}
        for r in rows
    ]
    out.sort(key=lambda r: r["created"], reverse=True)
    return out


def purge_network_tokens(network: str) -> int:
    """Удалить все токены, привязанные к сети. Возвращает число удалённых."""
    conn = _conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        count = conn.execute("DELETE FROM tokens WHERE network = ?", (network,)).rowcount
        conn.execute("COMMIT")
        return count
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
