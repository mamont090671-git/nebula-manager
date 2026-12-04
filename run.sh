#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# Загрузить переменные из .env
set -a
source "$SCRIPT_DIR/.env" 2>/dev/null || true
set +a

# Дефолты если не задано
export NEBULA_MANAGER_HOST="${NEBULA_MANAGER_HOST:-127.0.0.1}"
export NEBULA_MANAGER_PORT="${NEBULA_MANAGER_PORT:-3000}"

source "$SCRIPT_DIR/.venv/bin/activate"
uvicorn main:app --host "$NEBULA_MANAGER_HOST" --port "$NEBULA_MANAGER_PORT"
