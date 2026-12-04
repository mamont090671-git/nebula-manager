"""
Security module for nebula-manager.
Handles API authentication and file permission hardening.
"""

import os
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
    """Проверка API токена.

    Если NEBULA_MANAGER_API_TOKEN не установлен → пропускает ВСЁ.
    Если установлен → требует Bearer или X-API-Token.
    Если NEBULA_MANAGER_TEST_MODE=1 → пропускает ВСЁ (для pytest).
    Если токен истёк → возвращает False.
    """
    if os.environ.get("NEBULA_MANAGER_TEST_MODE") == "1":
        return True
    if not API_TOKEN:
        return True

    # Проверка срока действия
    expires_at = get_token_expires_at()
    if expires_at and time.time() > expires_at:
        return False

    # Check Authorization header
    auth = headers.get("authorization", "")
    if auth.startswith("Bearer "):
        token = auth[7:]
        return token == API_TOKEN

    # Check X-API-Token header
    token = headers.get("x-api-token", "")
    if token:
        return token == API_TOKEN

    return False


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
