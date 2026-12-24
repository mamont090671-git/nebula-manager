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
import threading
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


# Кэш инициализации схемы: один раз на путь БД за процесс. _schema_lock —
# double-checked locking: без блокировки первые _conn() нескольких потоков
# попадают в конкурентный executescript (DDL-контеншеншн → «database is
# locked» под нагрузкой). Блокировка сериализует инициализацию; поток,
# держащий _schema_lock, не держит write-lock БД (BEGIN IMMEDIATE — после
# _conn()), поэтому дедлока нет.
_schema_lock = threading.Lock()
_schema_ready: set[str] = set()


def _conn() -> sqlite3.Connection:
    """Соединение с гарантированной схемой.

    init_schema — один раз на путь БД за процесс (кэш _schema_ready + лок
    _schema_lock): читатели на горячем пути (каждое сохранение →
    find_overlay_conflicts → N читателей), повторный executescript на каждый
    коннект был бы лишним DDL-контеншеном.
    """
    conn = db.connect()
    key = str(db.db_path())
    if key not in _schema_ready:
        with _schema_lock:
            if key not in _schema_ready:
                db.init_schema(conn)
                _schema_ready.add(key)
    return conn


def _as_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# Retry на «database is locked»: busy_timeout сериализует писателей, но под
# высокой нагрузкой ожидание может исчерпаться (поток вытеснен ОС) — повтор
# транзакции. Транзакции короткие и невложенные → дедлоков нет, лишь контеншен.
_LOCKED_ATTEMPTS = 6
_LOCKED_BASE_DELAY = 0.02


def _write_txn(body):
    """Запись-транзакция (BEGIN IMMEDIATE...COMMIT) с retry на «database is locked».

    body(conn) выполняет SQL-операторы и возвращает результат. При
    OperationalError «database is locked» — ROLLBACK и повтор (экспоненциальный
    backoff); прочие ошибки — ROLLBACK и проброс. Соединение открывается через
    _conn() (схема гарантирована) и закрывается в finally.
    """
    for attempt in range(_LOCKED_ATTEMPTS):
        conn = None
        try:
            conn = _conn()  # внутри try: сбой PRAGMA при коннекте тоже ловится retry
            conn.execute("BEGIN IMMEDIATE")
            result = body(conn)
            conn.execute("COMMIT")
            return result
        except sqlite3.OperationalError as exc:
            if conn is not None:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
            if "database is locked" in str(exc) and attempt < _LOCKED_ATTEMPTS - 1:
                time.sleep(_LOCKED_BASE_DELAY * (2**attempt))
                continue
            raise
        except BaseException:
            if conn is not None:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
            raise
        finally:
            if conn is not None:
                conn.close()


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


def get_node_names(network: str) -> set[str]:
    """Имена узлов сети из БД.

    Источник «старого» набора узлов для диффа при чистке осиротевших
    каталогов output/<сеть>/<узел>/ (save_validated_config): до upsert_network
    набор в БД — предыдущий, после — новый; разница = удалённые узлы.
    """
    conn = _conn()
    try:
        return {r["name"] for r in conn.execute("SELECT name FROM nodes WHERE network = ?", (network,))}
    finally:
        conn.close()


def upsert_network(name: str, cfg: dict, conn: sqlite3.Connection | None = None) -> None:
    """Записать конфиг сети в БД: networks + nodes + access_links.

    Узлы/связи заменяются полностью (DELETE + INSERT) — семантика сохранения
    конфига. conn=None — собственное соединение + транзакция (с retry на
    «database is locked»); conn=... — транзакция вызывающего (импортёр: guard
    + вставка в одном BEGIN IMMEDIATE, без retry — однопоточный старт).
    """
    now = int(time.time())
    extra = {k: v for k, v in cfg.items() if k not in _KNOWN_KEYS}
    internet = cfg.get("internet")

    def body(c):
        c.execute(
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
        c.execute("DELETE FROM nodes WHERE network = ?", (name,))
        for section in ("lighthouse", "hosts"):
            for node_name, node_data in (cfg.get(section) or {}).items():
                if not isinstance(node_data, dict):
                    continue
                c.execute(
                    "INSERT INTO nodes (network, name, section, data) VALUES (?,?,?,?)",
                    (name, node_name, section, json.dumps(node_data, ensure_ascii=False)),
                )
        c.execute("DELETE FROM access_links WHERE network = ?", (name,))
        for ord_idx, link in enumerate(cfg.get("access_links") or []):
            c.execute(
                "INSERT INTO access_links (network, ord, data) VALUES (?,?,?)",
                (name, ord_idx, json.dumps(link, ensure_ascii=False)),
            )

    if conn is not None:
        body(conn)  # транзакция вызывающего — без управления транзакцией/retry здесь
    else:
        _write_txn(body)


def delete_network(name: str) -> int:
    """Удалить сеть: токены — явно, узлы/связи — FK-каскад. Возвращает число удалённых токенов."""

    def body(conn):
        purged = conn.execute("DELETE FROM tokens WHERE network = ?", (name,)).rowcount
        conn.execute("DELETE FROM networks WHERE name = ?", (name,))
        return purged

    return _write_txn(body)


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
    token_hash = hashlib.sha256(token.encode()).hexdigest()

    def body(conn):
        conn.execute(
            "INSERT INTO tokens (hash, network, expires_at, created) VALUES (?,?,?,?)",
            (token_hash, network, now + ttl_days * 86400, now),
        )

    _write_txn(body)
    return token


def revoke_token(hash8: str) -> bool:
    """Отозвать токен по 8-символьному префиксу хэша. True если удалён ровно один."""
    prefix = str(hash8).lower()

    def body(conn):
        # Префиксный поиск в Python (таблица мала): сохраняет семантику startswith
        # и исключает LIKE-инъекцию из пользовательского hash8.
        hash_rows = conn.execute("SELECT hash FROM tokens").fetchall()
        matches = [r["hash"] for r in hash_rows if r["hash"].startswith(prefix)]
        if len(matches) != 1:
            return False  # COMMIT пустой транзакции — no-op, токен не удалён
        conn.execute("DELETE FROM tokens WHERE hash = ?", (matches[0],))
        return True

    return _write_txn(body)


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


# ── Глобальные настройки (ключ-значение) ──


def get_setting(key: str, default: str = "") -> str:
    """Значение глобальной настройки; default если ключ не задан."""
    conn = _conn()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default
    finally:
        conn.close()


def set_setting(key: str, value: str) -> None:
    """Записать глобальную настройку (insert-or-update)."""

    def body(conn):
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    _write_txn(body)
