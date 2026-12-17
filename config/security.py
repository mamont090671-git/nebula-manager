"""
Security module for nebula-manager.
Handles API authentication and file permission hardening.
"""

import contextlib
import hashlib
import hmac
import os
import re
import secrets
import stat
import sys
import time
from pathlib import Path

from config.server_config import ENV_FILENAME, TOKENS_FILENAME, atomic_write_text, data_dir, load_env_file, write_lock

# ─────────────────────────────────────────────
# API Authentication
# ─────────────────────────────────────────────

API_TOKEN: str | None = None
API_TOKEN_EXPIRES_AT: int = 0  # Unix timestamp

TOKEN_TTL_SECONDS = 30 * 24 * 3600  # 30 дней


def _refresh_token_vars() -> None:
    """Синхронизировать модульные переменные с os.environ."""
    global API_TOKEN, API_TOKEN_EXPIRES_AT
    API_TOKEN = os.getenv("NEBULA_MANAGER_API_TOKEN") or None
    API_TOKEN_EXPIRES_AT = int(os.getenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0"))


def _load_token(env_dir: Path) -> str | None:
    # единственный парсер .env — server_config.load_env_file (.env как
    # каталог/недоступен best-effort внутри парсера, старт не падает)
    return load_env_file(env_dir / ENV_FILENAME).get("NEBULA_MANAGER_API_TOKEN") or None


def _write_token_to_env(token: str, expires_at: int) -> None:
    """Единая точка записи супер-токена: .env (0600) + os.environ + модульные переменные.

    запись .env — best-effort. При read-only монтировании (.env:ro в compose)
    или когда .env — каталог (docker создаёт каталог при монтировании несуществующего
    файла) OSError не роняет старт: токен живёт в os.environ на время процесса,
    предупреждение идёт в stderr.
    """
    os.environ["NEBULA_MANAGER_API_TOKEN"] = token
    os.environ["NEBULA_MANAGER_TOKEN_EXPIRES_AT"] = str(expires_at)
    env_path = _get_project_dir() / ENV_FILENAME
    with write_lock():
        lines = []
        # is_file() + try/except — если .env заменён каталогом (docker-монтирование)
        # или недоступен на чтение (0600 чужого пользователя в контейнере),
        # read_text бросил бы OSError до best-effort записи
        try:
            if env_path.is_file():
                lines = [
                    line
                    for line in env_path.read_text().splitlines()
                    if not line.startswith(("NEBULA_MANAGER_API_TOKEN=", "NEBULA_MANAGER_TOKEN_EXPIRES_AT="))
                ]
        except OSError:
            lines = []
        lines.append(f"NEBULA_MANAGER_API_TOKEN={token}")
        lines.append(f"NEBULA_MANAGER_TOKEN_EXPIRES_AT={expires_at}")
        try:
            # Атомарно + 0600 на tmp до replace (права .env сохраняются)
            atomic_write_text(env_path, "\n".join(lines) + "\n", mode=0o600)
        except OSError as e:
            sys.stderr.write(
                f"WARNING: cannot write .env ({e}) — token lives only for this process lifetime. "
                "Create .env on the host with NEBULA_MANAGER_API_TOKEN before starting.\n"
            )
            sys.stderr.flush()
    _refresh_token_vars()


def ensure_initial_token() -> None:
    """Создать токен при старте, если его нет. Пишет в .env с правами 0600.

    Check-then-create под write_lock: при --workers > 1 несколько процессов
    стартуют одновременно — без лока все сгенерировали бы РАЗНЫЕ токены и
    перезатёрли бы .env друг друга (осколки аутентификации между воркерами).
    """
    with write_lock():
        # Сначала читаем из .env — токен уже установлен?
        token = _load_token(_get_project_dir())
        if token:
            # Токен есть — только синхронизировать expires_at из .env, не трогаем файл
            # expires_at тоже через единственный парсер load_env_file
            expires_at = int(load_env_file().get("NEBULA_MANAGER_TOKEN_EXPIRES_AT") or 0)
            os.environ["NEBULA_MANAGER_API_TOKEN"] = token
            os.environ["NEBULA_MANAGER_TOKEN_EXPIRES_AT"] = str(expires_at)
            _refresh_token_vars()
            return

        # Только если токена нет — генерим
        _write_token_to_env(secrets.token_urlsafe(32), int(time.time()) + TOKEN_TTL_SECONDS)


def _get_project_dir() -> Path:
    # Каталог изменяемого состояния (.env, tokens.yaml) — через data_dir():
    # NEBULA_MANAGER_DATA_DIR override (Docker directory-mounts), иначе PROJECT_DIR.
    return data_dir()


def get_token_expires_at() -> int:
    """Возвращает timestamp истечения токена."""
    return int(os.getenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0"))


def resolve_identity(headers: dict) -> dict | None:
    """Токен → identity. None = отказать (401).

    Возвращает:
      {"role": "super", "network": None}       — супер-админ (или auth не настроен / TEST_MODE)
      {"role": "network", "network": "<имя>"} — админ сети (токен из tokens.yaml)
    """
    if os.environ.get("NEBULA_MANAGER_TEST_MODE") == "1":
        return {"role": "super", "network": None}

    provided = ""
    auth = headers.get("authorization", "")
    if auth.startswith("Bearer "):
        provided = auth[7:].strip()
    if not provided:
        provided = headers.get("x-api-token", "").strip()

    tokens = _load_tokens()

    # Текущее поведение: аутентификация не настроена вообще → пропускаем всё
    if not API_TOKEN and not tokens:
        return {"role": "super", "network": None}

    if provided:
        # Супер-токен (constant-time сравнение)
        if API_TOKEN and hmac.compare_digest(provided, API_TOKEN):
            expires_at = get_token_expires_at()
            if not expires_at or time.time() <= expires_at:
                return {"role": "super", "network": None}
        # Токен сети (sha256-хэш в tokens.yaml)
        rec = tokens.get(hashlib.sha256(provided.encode()).hexdigest())
        if rec:
            # Токен, привязанный к 'default', = доступ к сети супер-админа.
            # Админ-токены привязываются только к именованным сетям —
            # такие записи отклоняются (401), включая legacy-записи.
            if str(rec.get("network") or "").strip() == "default":
                return None
            exp = int(rec.get("expires_at") or 0)
            if not exp or time.time() <= exp:
                return {"role": "network", "network": rec.get("network")}

    return None


# ─────────────────────────────────────────────
# Network admin tokens (tokens.yaml)
# ─────────────────────────────────────────────

NETWORK_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,15}$")
# Имя узла (ключ lighthouse/hosts) и _map_id: [a-zA-Z0-9_-]+ без лимита длины.
# Единый источник — используется в config/validator.py (ключи + _map_id) и
# api/map.py. _map_id уходит в onclick-атрибуты app.js сырой
# интерполяцией — невалидный id = XSS, поэтому режется на валидации (единая
# точка для всех путей записи: POST /api/config, /import, /map/import).
NODE_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")

# "ca" зарезервировано — output/ca/ является каталогом CA сети default;
# имя сети "ca" collided бы с ним (DELETE сети удалил бы CA боевой сети).
RESERVED_NETWORK_NAMES = frozenset({"ca"})


def _tokens_path() -> Path:
    """Путь к tokens.yaml. Override через NEBULA_MANAGER_TOKENS_PATH (тесты)."""
    p = os.environ.get("NEBULA_MANAGER_TOKENS_PATH")
    return Path(p) if p else _get_project_dir() / TOKENS_FILENAME


def validate_network_name(name: str) -> str:
    """Имя сети: [a-zA-Z0-9_-]+ (латиница в любом регистре, цифры, -, _), 1-15 символов.

    Лимит 15 — IFNAMSIZ=16 (ядро Linux): tun.dev = <net-name> = имя TUN-интерфейса,
    имя сети и есть имя интерфейса, поэтому не длиннее 15 символов.
    ValueError иначе. Резервные имена сверяются регистронезависимо («ca» и «CA» — резерв).
    """
    name = str(name or "").strip()
    if not NETWORK_NAME_RE.match(name):
        raise ValueError("Имя сети должно соответствовать [a-zA-Z0-9_-]+ (латиница, цифры, -, _, 1-15 символов)")
    if name.lower() in RESERVED_NETWORK_NAMES:
        raise ValueError(f"Имя сети '{name}' зарезервировано")
    return name


def _load_tokens() -> dict:
    """{sha256hex: {network, expires_at, created}} — пустой dict если файла нет."""
    path = _tokens_path()
    if not path.exists():
        return {}
    try:
        import yaml

        data = yaml.safe_load(path.read_text()) or {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_tokens(tokens: dict) -> None:
    import yaml

    path = _tokens_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Атомарно + 0600 на tmp до replace (права tokens.yaml сохраняются)
    atomic_write_text(path, yaml.safe_dump(tokens, default_flow_style=False, sort_keys=True), mode=0o600)


def issue_token(network: str, ttl_days: int = 30) -> str:
    """Выдать токен админу сети. Открытый текст возвращается ОДИН раз."""
    network = validate_network_name(network)
    ttl_days = max(1, min(int(ttl_days), 3650))
    token = secrets.token_urlsafe(32)
    with write_lock():
        tokens = _load_tokens()
        tokens[hashlib.sha256(token.encode()).hexdigest()] = {
            "network": network,
            "expires_at": int(time.time()) + ttl_days * 86400,
            "created": int(time.time()),
        }
        _save_tokens(tokens)
    return token


def revoke_token(hash8: str) -> bool:
    """Отозвать токен по 8-символьному префиксу хэша. True если удалён ровно один."""
    with write_lock():
        tokens = _load_tokens()
        matches = [h for h in tokens if h.startswith(str(hash8).lower())]
        if len(matches) != 1:
            return False
        del tokens[matches[0]]
        _save_tokens(tokens)
    return True


def list_tokens() -> list:
    """Список токенов сетей БЕЗ открытого текста."""
    out = []
    for h, rec in _load_tokens().items():
        out.append(
            {
                "hash8": h[:8],
                "network": rec.get("network"),
                "expires_at": rec.get("expires_at", 0),
                "created": rec.get("created", 0),
            }
        )
    out.sort(key=lambda r: r["created"], reverse=True)
    return out


def rotate_token() -> str:
    """Перевыпустить токен. Возвращает новый токен."""
    new_token = secrets.token_urlsafe(32)
    _write_token_to_env(new_token, int(time.time()) + TOKEN_TTL_SECONDS)
    return new_token


def purge_network_tokens(network: str) -> int:
    """удалить все токены, привязанные к сети.

    Вызывается из delete_network — иначе токен бывшего админа сети продолжает
    аутентифицировать (resolve_identity → role=network) и позволяет воскресить
    удалённую сеть через create_network/map-import. Возвращает число удалённых.
    """
    with write_lock():
        tokens = _load_tokens()
        doomed = [h for h, rec in tokens.items() if str(rec.get("network") or "").strip() == network]
        for h in doomed:
            del tokens[h]
        if doomed:
            _save_tokens(tokens)
    return len(doomed)


# ─────────────────────────────────────────────
# File Permission Hardening
# ─────────────────────────────────────────────


def _chmod_quiet(path, mode: int) -> None:
    """chmod — best-effort. Bind-монтирования с хоста принадлежат другому uid
    (host 1000 vs контейнерный nebula 999) → EPERM; усиление прав не должно
    ронять приложение (тот же паттерн, что contextlib.suppress в ensure_networks_dir)."""
    with contextlib.suppress(OSError):
        os.chmod(path, mode)


def secure_directory(path: Path) -> None:
    """Ensure directory has 0700 permissions."""
    if path.exists():
        _chmod_quiet(path, stat.S_IRWXU)  # 0700


def secure_key_file(path: Path) -> None:
    """Ensure a key file has 0600 permissions."""
    if path.exists():
        _chmod_quiet(path, stat.S_IRUSR | stat.S_IWUSR)  # 0600


def secure_output_dir(output_dir: Path) -> None:
    """Secure the entire output directory tree.

    - Directories: 0700
    - Key files (*.key): 0600
    - Other files: 0644
    """
    secure_directory(output_dir)

    for item in output_dir.rglob("*"):
        if item.is_dir():
            secure_directory(item)
        elif item.suffix == ".key":
            secure_key_file(item)
        elif item.suffix == ".sh":
            # Scripts get execute permission
            mode = (
                stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH
            )  # 0755
            _chmod_quiet(item, mode)
        elif item.is_file():
            _chmod_quiet(item, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)  # 0644
