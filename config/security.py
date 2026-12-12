"""
Security module for nebula-manager.
Handles API authentication and file permission hardening.
"""

import hashlib
import hmac
import os
import re
import secrets
import stat
import time
from pathlib import Path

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
    _env_path = env_dir / ".env"
    if _env_path.exists():
        for line in _env_path.read_text().splitlines():
            if line.startswith("NEBULA_MANAGER_API_TOKEN="):
                return line.split("=", 1)[1]
    return None


def ensure_initial_token() -> None:
    """Создать токен при старте, если его нет. Пишет в .env с правами 0600."""
    # Сначала читаем из .env — токен уже установлен?
    env_dir = _get_project_dir()
    token = _load_token(env_dir)
    if token:
        # Читаем expires_at из .env
        env_path = env_dir / ".env"
        expires_at = 0
        for line in env_path.read_text().splitlines():
            if line.startswith("NEBULA_MANAGER_TOKEN_EXPIRES_AT="):
                expires_at = int(line.split("=", 1)[1])
                break
        os.environ["NEBULA_MANAGER_API_TOKEN"] = token
        os.environ["NEBULA_MANAGER_TOKEN_EXPIRES_AT"] = str(expires_at)
        _refresh_token_vars()
        return  # Токен есть, не трогаем

    # Только если токена нет — генерим
    new_token = secrets.token_urlsafe(32)
    expires_at = int(time.time()) + TOKEN_TTL_SECONDS

    os.environ["NEBULA_MANAGER_API_TOKEN"] = new_token
    os.environ["NEBULA_MANAGER_TOKEN_EXPIRES_AT"] = str(expires_at)

    env_path = _get_project_dir() / ".env"
    # Определяем PROJECT_DIR здесь, чтобы избежать circular import
    lines = []
    if env_path.exists():
        lines = [
            line
            for line in env_path.read_text().splitlines()
            if not line.startswith(("NEBULA_MANAGER_API_TOKEN=", "NEBULA_MANAGER_TOKEN_EXPIRES_AT="))
        ]
    lines.append(f"NEBULA_MANAGER_API_TOKEN={new_token}")
    lines.append(f"NEBULA_MANAGER_TOKEN_EXPIRES_AT={expires_at}")
    env_path.write_text("\n".join(lines) + "\n")
    os.chmod(env_path, 0o600)
    _refresh_token_vars()


def _get_project_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def get_token_expires_at() -> int:
    """Возвращает timestamp истечения токена."""
    return int(os.getenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0"))


def require_auth(headers: dict) -> bool:
    """Проверка API токена (обёртка над resolve_identity).

    Если NEBULA_MANAGER_TEST_MODE=1 → пропускает ВСЁ (для pytest).
    Если аутентификация вообще не настроена (нет супер-токена и tokens.yaml пуст) → пропускает ВСЁ.
    Иначе требует Bearer или X-API-Token (супер- или токен сети).
    """
    return resolve_identity(headers) is not None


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

NETWORK_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

# A6 (Фаза 5): "ca" зарезервировано — output/ca/ является каталогом CA сети default;
# имя сети "ca" collided бы с ним (DELETE сети удалил бы CA боевой сети).
RESERVED_NETWORK_NAMES = frozenset({"ca"})


def _tokens_path() -> Path:
    """Путь к tokens.yaml. Override через NEBULA_MANAGER_TOKENS_PATH (тесты)."""
    p = os.environ.get("NEBULA_MANAGER_TOKENS_PATH")
    return Path(p) if p else _get_project_dir() / "tokens.yaml"


def validate_network_name(name: str) -> str:
    """Имя сети: [a-zA-Z0-9_-]+ (латиница в любом регистре, цифры, -, _), 1-64 символа.

    ValueError иначе. Резервные имена сверяются регистронезависимо («ca» и «CA» — резерв).
    """
    name = str(name or "").strip()
    if not NETWORK_NAME_RE.match(name):
        raise ValueError("Имя сети должно соответствовать [a-zA-Z0-9_-]+ (латиница, цифры, -, _, 1-64 символа)")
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
    path.write_text(yaml.safe_dump(tokens, default_flow_style=False, sort_keys=True))
    os.chmod(path, 0o600)


def issue_token(network: str, ttl_days: int = 30) -> str:
    """Выдать токен админу сети. Открытый текст возвращается ОДИН раз."""
    network = validate_network_name(network)
    ttl_days = max(1, min(int(ttl_days), 3650))
    token = secrets.token_urlsafe(32)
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
    expires_at = int(time.time()) + TOKEN_TTL_SECONDS

    os.environ["NEBULA_MANAGER_API_TOKEN"] = new_token
    os.environ["NEBULA_MANAGER_TOKEN_EXPIRES_AT"] = str(expires_at)

    env_path = _get_project_dir() / ".env"
    lines = []
    if env_path.exists():
        lines = [
            line
            for line in env_path.read_text().splitlines()
            if not line.startswith(("NEBULA_MANAGER_API_TOKEN=", "NEBULA_MANAGER_TOKEN_EXPIRES_AT="))
        ]
    lines.append(f"NEBULA_MANAGER_API_TOKEN={new_token}")
    lines.append(f"NEBULA_MANAGER_TOKEN_EXPIRES_AT={expires_at}")
    env_path.write_text("\n".join(lines) + "\n")
    os.chmod(env_path, 0o600)
    _refresh_token_vars()

    return new_token


# ─────────────────────────────────────────────
# File Permission Hardening
# ─────────────────────────────────────────────


def secure_directory(path: Path) -> None:
    """Ensure directory has 0700 permissions."""
    if path.exists():
        os.chmod(path, stat.S_IRWXU)  # 0700


def secure_key_file(path: Path) -> None:
    """Ensure a key file has 0600 permissions."""
    if path.exists():
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)  # 0600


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
            os.chmod(item, mode)
        elif item.is_file():
            os.chmod(item, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)  # 0644
