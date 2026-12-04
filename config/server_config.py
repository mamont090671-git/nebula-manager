"""Server host/port configuration — loaded from .env with defaults."""

from pathlib import Path

_PROJECT_DIR = Path(__file__).resolve().parent.parent


def _load_env_file() -> dict[str, str]:
    """Read .env file into a dict."""
    env_path = _PROJECT_DIR / ".env"
    if not env_path.exists():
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


def get_host() -> str:
    """Host to bind the server to."""
    env = _load_env_file()
    return env.get("NEBULA_MANAGER_HOST", "127.0.0.1")


def get_port() -> int:
    """Port to bind the server to."""
    env = _load_env_file()
    return int(env.get("NEBULA_MANAGER_PORT", "3000"))
