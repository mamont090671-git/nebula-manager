"""
Security module for nebula-manager.
Handles API authentication and file permission hardening.
"""

import os
import stat
from pathlib import Path

# ─────────────────────────────────────────────
# API Authentication
# ─────────────────────────────────────────────

API_TOKEN: str | None = None


# Load from .env if exists
def _load_token(env_dir: Path) -> str | None:
    _env_path = env_dir / ".env"
    if _env_path.exists():
        for line in _env_path.read_text().splitlines():
            if line.startswith("NEBULA_MANAGER_API_TOKEN="):
                return line.split("=", 1)[1]
    return None


def require_auth(headers: dict) -> bool:
    """Проверка API токена.

    Если NEBULA_MANAGER_API_TOKEN не установлен → пропускает ВСЁ.
    Если установлен → требует Bearer или X-API-Token.
    Если NEBULA_MANAGER_TEST_MODE=1 → пропускает ВСЁ (для pytest).
    """
    if os.environ.get("NEBULA_MANAGER_TEST_MODE") == "1":
        return True
    if not API_TOKEN:
        return True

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
