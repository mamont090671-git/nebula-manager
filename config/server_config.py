"""Server host/port configuration — loaded from .env with defaults."""

from pathlib import Path

_PROJECT_DIR = Path(__file__).resolve().parent.parent


def load_env_file(env_path: Path | None = None) -> dict[str, str]:
    """A7: ЕДИНСТВЕННЫЙ парсер .env для всего проекта (путь по умолчанию — проектный .env).

    Раньше парсинг дублировался в 4 местах (эта функция, security._load_token,
    инлайн-цикл api/shared.py, инлайн-цикл api/env.py) — схлопнуто в одну точку.
    B5: is_file() + try/except — .env как каталог (docker-монтирование) не роняет
    запросы: get_host/get_port/allow_* возвращают дефолты.
    """
    path = env_path if env_path is not None else _PROJECT_DIR / ".env"
    try:
        if not path.is_file():
            return {}
        data: dict[str, str] = {}
        for line in path.read_text().splitlines():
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
    env = load_env_file()
    return env.get("NEBULA_MANAGER_HOST", "127.0.0.1")


def get_port() -> int:
    """Port to bind the server to."""
    env = load_env_file()
    return int(env.get("NEBULA_MANAGER_PORT", "3000"))


def _load_bool(key: str, default: bool = False) -> bool:
    """Load a boolean flag from .env (true/false)."""
    env = load_env_file()
    val = env.get(key, "").lower()
    return val in ("true", "1", "yes") if val else default


def allow_env_edit() -> bool:
    """Check if POST /api/env/set is allowed."""
    return _load_bool("ALLOW_ENV_EDIT", False)


def allow_shutdown() -> bool:
    """Check if POST /api/shutdown is allowed."""
    return _load_bool("ALLOW_SHUTDOWN", False)


def allow_deploy() -> bool:
    """Требование 2026-12-14: массовый деплой (POST /api/deploy/push) опционален.

    Дефолт True — текущее поведение сохраняется, пока админ явно не выставит
    ALLOW_DEPLOY=false в .env. Индивидуальный деплой (deploy-single) НЕ гейтится.
    """
    return _load_bool("ALLOW_DEPLOY", True)


def allow_networks() -> bool:
    """Требование 2026-12-14: создание сетей (POST /api/networks) опционально.

    Дефолт True; ALLOW_NETWORKS=false запрещает СОЗДАНИЕ сетей (удаление и
    токены не гейтятся — по требованию).
    """
    return _load_bool("ALLOW_NETWORKS", True)
