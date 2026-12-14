"""Server host/port configuration — loaded from .env with defaults."""

import contextlib
import os
import sys
import threading
from pathlib import Path

try:  # Linux/macOS; на Windows fcntl отсутствует → только потоковый уровень
    import fcntl

    _HAVE_FCNTL = True
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]
    _HAVE_FCNTL = False

_PROJECT_DIR = Path(__file__).resolve().parent.parent

_WRITE_LOCK = threading.RLock()
_local = threading.local()
_lock_fd: int | None = None
_lock_fd_path: str | None = None
_flock_warned = False


def _lock_file_path() -> str:
    return str(_PROJECT_DIR / ".write.lock")


def _flock_acquire() -> bool:
    """Межпроцессная блокировка flock(LOCK_EX) на .write.lock. True если захвачена.

    Один fd на процесс (flock между двумя fd одного файла в том же процессе
    заблокировал бы нас же). Best-effort: нет fcntl / read-only fs → предупреждение
    в stderr один раз, работаем на потоковом уровне.
    """
    global _lock_fd, _lock_fd_path, _flock_warned
    if not _HAVE_FCNTL:
        return False
    try:
        path = _lock_file_path()
        if _lock_fd is None or _lock_fd_path != path:
            if _lock_fd is not None:
                with contextlib.suppress(OSError):
                    os.close(_lock_fd)
            _lock_fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            _lock_fd_path = path
        fcntl.flock(_lock_fd, fcntl.LOCK_EX)  # type: ignore[union-attr]
        return True
    except OSError as e:
        if not _flock_warned:
            _flock_warned = True
            sys.stderr.write(f"WARNING: flock недоступен ({e}) — только потоковая блокировка.\n")
            sys.stderr.flush()
        return False


def _flock_release() -> None:
    if _HAVE_FCNTL and _lock_fd is not None:
        with contextlib.suppress(OSError):
            fcntl.flock(_lock_fd, fcntl.LOCK_UN)  # type: ignore[union-attr]


class _WriteLock:
    """Двухуровневая блокировка записи: RLock (потоки) + flock (процессы).

    Вложенный захват в том же потоке не дедлокится (счётчик глубины на поток;
    flock берётся один раз на внешнем уровне). Ядро снимает flock при смерти
    процесса — «залипших» блокировок не остаётся.
    """

    __slots__ = ("_file_locked",)

    def __init__(self) -> None:
        self._file_locked = False

    def __enter__(self) -> "_WriteLock":
        _WRITE_LOCK.acquire()
        depth = getattr(_local, "depth", 0)
        _local.depth = depth + 1
        if depth == 0:
            self._file_locked = _flock_acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        try:
            if self._file_locked:
                _flock_release()
                self._file_locked = False
            _local.depth = max(getattr(_local, "depth", 1) - 1, 0)
        finally:
            _WRITE_LOCK.release()
        return False


def write_lock():
    """Блокировка записи для read-modify-write (.env, tokens.yaml, мастер-конфиг).

    Два уровня: threading.RLock — потоки одного процесса (anyio threadpool);
    fcntl.flock(LOCK_EX) на .write.lock — процессы (uvicorn --workers > 1 или
    случайный запуск двух экземпляров менеджера на одном хосте). На платформах
    без fcntl и на read-only fs деградирует до потокового уровня (warning в stderr).
    """
    return _WriteLock()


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
