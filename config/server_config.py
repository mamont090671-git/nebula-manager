"""Server host/port configuration — loaded from .env with defaults."""

from pathlib import Path

_PROJECT_DIR = Path(__file__).resolve().parent.parent


def _load_env_file() -> dict[str, str]:
    """Read .env file into a dict."""
    env_path = _PROJECT_DIR / ".env"
    # B5: is_file() + try/except — .env как каталог (docker-монтирование) не роняет
    # запросы: get_host/get_port/allow_* возвращают дефолты
    try:
        if not env_path.is_file():
            return {}
        data: dict[str, str] = {}
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                key, value = line.split("=", 1)
                data[key.strip()] = value.strip()
        return data
    except OSError:
        return {}


def get_host() -> str:
    """Host to bind the server to."""
    env = _load_env_file()
    return env.get("NEBULA_MANAGER_HOST", "127.0.0.1")


def get_port() -> int:
    """Port to bind the server to."""
    env = _load_env_file()
    return int(env.get("NEBULA_MANAGER_PORT", "3000"))


def _load_bool(key: str, default: bool = False) -> bool:
    """Load a boolean flag from .env (true/false)."""
    env = _load_env_file()
    val = env.get(key, "").lower()
    return val in ("true", "1", "yes") if val else default


def allow_env_edit() -> bool:
    """Check if POST /api/env/set is allowed."""
    return _load_bool("ALLOW_ENV_EDIT", False)


def allow_shutdown() -> bool:
    """Check if POST /api/shutdown is allowed."""
    return _load_bool("ALLOW_SHUTDOWN", False)
