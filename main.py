#!/usr/bin/env python3
"""
nebula-manager — FastAPI application
Visual editor and deployment manager for Nebula VPN.
"""

from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from api import certs, config, deploy, env, map, misc, networks, ping, tokens

# ── Security ──
from config.security import ensure_initial_token, get_token_expires_at, resolve_identity  # noqa: E402
from config.server_config import get_host, get_port  # noqa: E402

# Project paths
PROJECT_DIR = __import__("pathlib").Path(__file__).resolve().parent
CONFIG_PATH = PROJECT_DIR / "config-nebula.yaml"
OUTPUT_DIR = PROJECT_DIR / "output"
FOR_ALL_DIR = PROJECT_DIR / "for-all"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown hooks."""
    # Ensure token exists
    ensure_initial_token()
    from config.security import _refresh_token_vars

    _refresh_token_vars()

    # Restore from backup if needed
    if CONFIG_PATH.exists() and CONFIG_PATH.stat().st_size == 0:
        backup = CONFIG_PATH.with_suffix(".yaml.bak")
        if backup.exists():
            __import__("shutil").copy2(backup, CONFIG_PATH)

    # Secure output dir
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    from config.security import secure_output_dir

    secure_output_dir(OUTPUT_DIR)

    yield


app = FastAPI(
    title="nebula-manager",
    description="Visual editor and deployment manager for Nebula VPN",
    version="0.1.0",
    lifespan=lifespan,
)


# ── Middleware: API authentication ──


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
PUBLIC_DIR = PROJECT_DIR / "public"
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
