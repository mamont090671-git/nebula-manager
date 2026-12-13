#!/usr/bin/env python3
"""
nebula-manager — FastAPI application
Visual editor and deployment manager for Nebula VPN.
"""

import re
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from api import certs, config, deploy, env, map, misc, networks, ping, shared, tokens

# ── Security ──
from config.security import (  # noqa: E402
    ensure_initial_token,
    get_token_expires_at,
    resolve_identity,
    validate_network_name,
)
from config.server_config import get_host, get_port  # noqa: E402

# Project paths — единый источник: api.shared (чтёт NEBULA_CONFIG_PATH / NEBULA_MANAGER_NETWORKS_DIR).
# B3: main.py больше не хардкодит CONFIG_PATH/OUTPUT_DIR/FOR_ALL_DIR — lifespan
# целил НЕ в тот путь при override. Пути читаются в момент вызова (атрибут модуля).


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown hooks."""
    # Ensure token exists
    ensure_initial_token()
    from config.security import _refresh_token_vars

    _refresh_token_vars()

    # Restore from backup if needed
    if shared.CONFIG_PATH.exists() and shared.CONFIG_PATH.stat().st_size == 0:
        backup = shared.CONFIG_PATH.with_name(shared.CONFIG_PATH.name + ".bak")
        if backup.exists():
            __import__("shutil").copy2(backup, shared.CONFIG_PATH)

    # Secure output dir
    shared.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    from config.security import secure_output_dir

    secure_output_dir(shared.OUTPUT_DIR)

    # Миграция дублей listen-портов между сетями (Фаза 2, 2026-12-12):
    # идемпотентно при каждом старте; порт default-сети не трогается.
    # Миграция dev-имён сетей (2026-12-12): dev = nebula-<имя-сети> у всех сетей.
    try:
        from api import shared as _shared

        for line in _shared.migrate_duplicate_network_ports():
            print(f"[ports-migration] {line}", flush=True)
        for line in _shared.migrate_network_dev_names():
            print(f"[dev-migration] {line}", flush=True)
        for line in _shared.migrate_lighthouse_am_relay():
            print(f"[relay-migration] {line}", flush=True)
        for line in _shared.migrate_ssh_target_strip_path():
            print(f"[ssh-target-migration] {line}", flush=True)
    except Exception as exc:  # startup не роняем ради миграции
        print(f"[migration] ERROR: {exc}", flush=True)

    yield


app = FastAPI(
    title="nebula-manager",
    description="Visual editor and deployment manager for Nebula VPN",
    version="0.1.0",
    lifespan=lifespan,
)


# ── Middleware: API authentication ──

_NET_PATH_RE = re.compile(r"^/api/net/([^/]+)(?:/(.*))?$")

# Серверные эндпоинты — только супер-админ (D5: админ сети не трогает сервер)
_SERVER_ONLY_PREFIXES = (
    "/api/env/set",
    "/api/tokens",
    "/api/backup/",
    "/api/ansible-inventory",
    "/api/shutdown",
    "/api/auth/rotate",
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
            import time

            expires_at = get_token_expires_at()
            detail = "unauthorized"
            if expires_at and time.time() > expires_at:
                detail = "Срок действия токена истёк. Выполните ./enable-auth.sh --rotate"
            return JSONResponse(
                status_code=401,
                content={"error": detail},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # ── Фаза 3: резолв сети текущего запроса ──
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
