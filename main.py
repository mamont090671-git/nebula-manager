#!/usr/bin/env python3
"""
nebula-manager — FastAPI application
Visual editor and deployment manager for Nebula VPN.
"""

import logging
import os
import re
import time
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from api import certs, config, deploy, env, map, misc, networks, ping, shared, tokens

# Настройка логирования — единая точка для всего приложения
LOG_FILE = Path(__file__).parent / "nebula-manager.log"
MAX_LOG_SIZE = 10 * 1024 * 1024  # 10 MB
BACKUP_COUNT = 5
LOG_LEVEL = os.getenv("NEBULA_MANAGER_LOG_LEVEL", "INFO").upper()

# RotatingFileHandler для логов в файл
file_handler = RotatingFileHandler(
    LOG_FILE,
    maxBytes=MAX_LOG_SIZE,
    backupCount=BACKUP_COUNT,
    encoding="utf-8",
)
file_handler.setFormatter(
    logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
)

# Консольный handler для отладки
console_handler = logging.StreamHandler()
console_handler.setFormatter(
    logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
)

# Настройка root logger
root_logger = logging.getLogger()
root_logger.setLevel(LOG_LEVEL)
root_logger.addHandler(file_handler)
root_logger.addHandler(console_handler)

logger = logging.getLogger(__name__)

# ── Security ──
from config.security import (  # noqa: E402
    ensure_initial_token,
    get_token_expires_at,
    resolve_identity,
    validate_network_name,
)
from config.server_config import atomic_write_text, get_host, get_port  # noqa: E402

# Project paths — единый источник: api.shared (чтёт NEBULA_CONFIG_PATH / NEBULA_MANAGER_NETWORKS_DIR).
# main.py больше не хардкодит CONFIG_PATH/OUTPUT_DIR/FOR_ALL_DIR — lifespan
# целил НЕ в тот путь при override. Пути читаются в момент вызова (атрибут модуля).


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown hooks."""
    # Ensure token exists
    ensure_initial_token()
    from config.security import _refresh_token_vars

    _refresh_token_vars()

    # Restore from backup if needed: конфиг отсутствует, пуст (0 байт) или
    # не парсится (partial-файл после краша), а .bak валиден → восстановить.
    # Раньше проверялся только size==0 — битый YAML молча глотался
    # (load_config() or {}) и сеть стартовала пустой.
    def _parses_yaml(p) -> bool:
        try:
            import yaml

            yaml.safe_load(Path(p).read_text(encoding="utf-8"))
            return True
        except Exception:
            return False

    cfg = shared.CONFIG_PATH
    backup = cfg.with_name(cfg.name + ".bak")
    cfg_broken = (not cfg.exists()) or cfg.stat().st_size == 0 or not _parses_yaml(cfg)
    if cfg_broken and backup.exists() and _parses_yaml(backup):
        atomic_write_text(cfg, backup.read_text(encoding="utf-8"))
        logger.info("[restore] config восстановлен из .bak (конфиг был отсутствовать/пуст/бит)")

    # Secure output dir
    shared.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    from config.security import secure_output_dir

    secure_output_dir(shared.OUTPUT_DIR)

    # Уборка осиротевших .tmp-хвостов после краша: при SIGKILL/panic
    # atomic_write_text не успевает удалить свой tmp-файл. Хвосты безвредны
    # (чтение идёт только из финального файла), но копятся при повторных крашах.
    for d in (shared.CONFIG_PATH.parent, shared.NETWORKS_DIR):
        try:
            for stale in d.glob("*.tmp.*"):
                stale.unlink(missing_ok=True)
        except OSError:
            pass

    # Миграция дублей listen-портов между сетями:
    # идемпотентно при каждом старте; порт default-сети не трогается.
    # Миграция dev-имён сетей: dev = nebula-<имя-сети> у всех сетей.
    # Под write_lock: при --workers > 1 воркеры стартуют одновременно —
    # flock сериализует миграции между процессами (иначе конкурентные
    # read-modify-write networks/*.yaml гонят друг друга).
    try:
        from api import shared as _shared
        from config.server_config import write_lock as _write_lock

        with _write_lock():
            for line in _shared.migrate_duplicate_network_ports():
                logger.info(f"[ports-migration] {line}")
            for line in _shared.migrate_network_dev_names():
                logger.info(f"[dev-migration] {line}")
            for line in _shared.migrate_lighthouse_am_relay():
                logger.info(f"[relay-migration] {line}")
            for line in _shared.migrate_ssh_target_strip_path():
                logger.info(f"[ssh-target-migration] {line}")
    except Exception as exc:  # startup не роняем ради миграции
        logger.error(f"[migration] ERROR: {exc}")

    # Импорт SQLite (YAML → БД): идемпотентен, guard по schema_version внутри
    # транзакции. Под write_lock: при --workers > 1 воркеры стартуют одновременно —
    # flock сериализует импорт между процессами.
    try:
        from api.db_import import migrate_yaml_to_sqlite
        from config.server_config import write_lock as _db_import_lock

        with _db_import_lock():
            for line in migrate_yaml_to_sqlite():
                logger.info(f"[db-import] {line}")
    except Exception as exc:  # startup не роняем ради импорта
        logger.error(f"[db-import] ERROR: {exc}")

    yield


# Версия приложения — единственный источник: pyproject.toml.
# importlib.metadata читает версию из метаданных установленного пакета
# (pip install -e ., образ Docker); _FALLBACK_VERSION — для запуска из
# исходников без установки, обязана совпадать с pyproject.toml
# (якорь-тест tests/test_release_hygiene.py).
_FALLBACK_VERSION = "0.1.7"


def _app_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("nebula-manager")
    except PackageNotFoundError:
        pass
    return _FALLBACK_VERSION


app = FastAPI(
    title="nebula-manager",
    description="Visual editor and deployment manager for Nebula VPN",
    version=_app_version(),
    lifespan=lifespan,
)


# ── Middleware: API authentication ──

_NET_PATH_RE = re.compile(r"^/api/net/([^/]+)(?:/(.*))?$")

# Серверные эндпоинты — только супер-админ (админ сети не трогает сервер)
_SERVER_ONLY_PREFIXES = (
    "/api/env/set",
    "/api/tokens",
    "/api/backup/",
    "/api/ansible-inventory",
    "/api/shutdown",
    "/api/auth/rotate",
    # Ротация CA деплоит на все узлы — только супер-админ
    "/api/certs/rotate",
)


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    """Require API token on all /api/* routes."""
    if request.url.path.startswith("/api/"):
        # Публичные эндпоинты — не требуют авторизации
        public_paths = {"/api/env/token-status"}
        headers = {k.lower(): v for k, v in request.headers.items()}
        identity = resolve_identity(headers)
        request.state.identity = identity
        if request.url.path not in public_paths and identity is None:
            # Check if token expired
            expires_at = get_token_expires_at()
            detail = "unauthorized"
            if expires_at and time.time() > expires_at:
                detail = "Срок действия токена истёк. Выполните ./enable-auth.sh --rotate"
            return JSONResponse(
                status_code=401,
                content={"error": detail},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # ── резолв сети текущего запроса ──
        # /api/net/<имя>/rest → /api/rest (роутер видит обычный путь),
        # ContextVar сети ставится для всех хендлеров (sync и async).
        m = _NET_PATH_RE.match(request.url.path)
        if m:
            name = m.group(1)
            try:
                validate_network_name(name)
            except ValueError as exc:
                return JSONResponse(status_code=400, content={"detail": str(exc)})
            if identity and identity.get("role") == "network" and identity.get("network") != name:
                return JSONResponse(status_code=403, content={"detail": "super-admin required"})
            request.scope["path"] = "/api/" + (m.group(2) or "")
            shared.set_current_network(name)
            request.state.network = name
        else:
            # Старые пути: админ сети → его сеть; остальные → default
            net = identity.get("network") if identity and identity.get("role") == "network" else "default"
            shared.set_current_network(str(net or "default"))
            request.state.network = net

        # Серверные эндпоинты — только супер-админ (проверяем эффективный путь)
        if identity and identity.get("role") == "network" and request.scope["path"].startswith(_SERVER_ONLY_PREFIXES):
            return JSONResponse(status_code=403, content={"detail": "super-admin required"})
    response = await call_next(request)
    return response


# ── Register API routers ──
app.include_router(config.router)
app.include_router(certs.router)
app.include_router(deploy.router)
app.include_router(map.router)
app.include_router(env.router)
app.include_router(misc.router)
app.include_router(ping.router)
app.include_router(tokens.router)
app.include_router(networks.router)

# ── Serve frontend ──
PUBLIC_DIR = shared.PROJECT_DIR / "public"
if PUBLIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(PUBLIC_DIR), html=True), name="public")


@app.middleware("http")
async def cache_control_middleware(request: Request, call_next):
    """Disable browser caching for all responses."""
    response = await call_next(request)
    if request.url.path.startswith("/api/") or request.url.path in (
        "/",
        "/app.js",
        "/index.html",
    ):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response


if __name__ == "__main__":
    uvicorn.run(app, host=get_host(), port=get_port())
