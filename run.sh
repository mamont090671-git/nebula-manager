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

# Логирование в файл
LOG_FILE="$SCRIPT_DIR/nebula-manager.log"

# Запуск в фоне с логированием
nohup uvicorn main:app --host "$NEBULA_MANAGER_HOST" --port "$NEBULA_MANAGER_PORT" >> "$LOG_FILE" 2>&1 &

echo "nebula-manager запущен в фоне (PID: $!)"
echo "Логи: $LOG_FILE"
echo "Просмотр логов: tail -f $LOG_FILE"
