#!/usr/bin/env bash
# nebula-manager — настройка API токена
set -eu

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="$SCRIPT_DIR/.env"

if [ "$1" = "--status" ]; then
    if [ -f "$ENV_FILE" ] && grep -q "^NEBULA_MANAGER_API_TOKEN=" "$ENV_FILE" 2>/dev/null; then
        token=$(grep "^NEBULA_MANAGER_API_TOKEN=" "$ENV_FILE" | head -1 | cut -d= -f2-)
        if [ -n "$token" ]; then
            echo "API токен: ВКЛ ($token)"
        else
            echo "API токен: ВЫКЛ (пустой)"
        fi
    else
        echo "API токен: ВЫКЛ"
    fi
    exit 0
fi

if [ "$1" = "--enable" ]; then
    if [ $# -lt 2 ]; then
        echo "Использование: $0 --enable <TOKEN>"
        exit 1
    fi
    TOKEN="$2"
    echo "NEBULA_MANAGER_API_TOKEN=$TOKEN" > "$ENV_FILE"
    echo "API токен включён. Перезапуск сервера..."
    # Перезапуск uvicorn
    pkill -f "uvicorn main:app" 2>/dev/null || true
    sleep 1
    cd "$SCRIPT_DIR"
    nohup uvicorn main:app --host 127.0.0.1 --port 3000 > /tmp/nebula-manager.log 2>&1 &
    sleep 2
    echo "Сервер перезапущен."
elif [ "$1" = "--disable" ]; then
    rm -f "$ENV_FILE"
    echo "API токен выключен. Перезапуск сервера..."
    pkill -f "uvicorn main:app" 2>/dev/null || true
    sleep 1
    cd "$SCRIPT_DIR"
    nohup uvicorn main:app --host 127.0.0.1 --port 3000 > /tmp/nebula-manager.log 2>&1 &
    sleep 2
    echo "Сервер перезапущен."
elif [ "$1" = "--token" ]; then
    if [ -f "$ENV_FILE" ]; then
        grep "^NEBULA_MANAGER_API_TOKEN=" "$ENV_FILE" | head -1 | cut -d= -f2-
    fi
else
    echo "nebula-manager auth manager"
    echo ""
    echo "Использование:"
    echo "  $0 --enable <TOKEN>  — включить токен"
    echo "  $0 --disable          — выключить токен"
    echo "  $0 --status           — показать статус"
    echo "  $0 --token            — показать текущий токен"
    echo ""
    echo "После изменения — перезапустить сервер."
    exit 1
fi
