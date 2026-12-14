"""Server host/port configuration — loaded from .env with defaults."""

import contextlib
import os
import threading
from pathlib import Path

_PROJECT_DIR = Path(__file__).resolve().parent.parent

_WRITE_LOCK = threading.RLock()


def write_lock():
    """Process-wide write lock for read-modify-write sequences (.env, tokens.yaml, master config).

    Допущение развёртывания: ОДИН процесс uvicorn (run.sh / Dockerfile без --workers).
    threading.Lock покрывает потоки anyio threadpool одного процесса; при переходе
    на --workers > 1 потребуется fcntl.flock (межпроцессная блокировка).
    """
    return _WRITE_LOCK


def atomic_write_text(path, text: str, mode: int | None = None) -> None:
    """Атомарная запись текста: tmp-файл в той же директории → write → fsync → chmod → os.replace.

    os.replace атомарен на POSIX (тот же filesystem): читатель видит либо старый,
    либо новый файл — никогда не обрезанный/смешанный. Краш, ENOSPC или конкурентная
    запись оставляют исходный файл целым (tmp удаляется, replace не состоялся).
    mode задаёт права на tmp ДО replace (иначе os.replace перенёс бы umask-права
    и 0600 для .env/tokens.yaml потерялся бы).
    """
    path = Path(path)
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}.{threading.get_ident()}")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
    # best-effort fsync директории — durability самого rename при power loss
    try:
        dir_fd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass


def load_env_file(env_path: Path | None = None) -> dict[str, str]:
    """ЕДИНСТВЕННЫЙ парсер .env для всего проекта (путь по умолчанию — проектный .env).

    Раньше парсинг дублировался в 4 местах (эта функция, security._load_token,
    инлайн-цикл api/shared.py, инлайн-цикл api/env.py) — схлопнуто в одну точку.
    is_file() + try/except — .env как каталог (docker-монтирование) не роняет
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
    """массовый деплой (POST /api/deploy/push) опционален.

    Дефолт True — текущее поведение сохраняется, пока админ явно не выставит
    ALLOW_DEPLOY=false в .env. Индивидуальный деплой (deploy-single) НЕ гейтится.
    """
    return _load_bool("ALLOW_DEPLOY", True)


def allow_networks() -> bool:
    """создание сетей (POST /api/networks) опционально.

    Дефолт True; ALLOW_NETWORKS=false запрещает СОЗДАНИЕ сетей (удаление и
    токены не гейтятся — по требованию).
    """
    return _load_bool("ALLOW_NETWORKS", True)
