#!/usr/bin/env bash
# nebula-manager — настройка API токена
set -eu

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="$SCRIPT_DIR/.env"

# Загрузить host/port из .env
NEBULA_MANAGER_HOST=$(grep "^NEBULA_MANAGER_HOST=" "$ENV_FILE" 2>/dev/null | cut -d= -f2 || echo "127.0.0.1")
NEBULA_MANAGER_PORT=$(grep "^NEBULA_MANAGER_PORT=" "$ENV_FILE" 2>/dev/null | cut -d= -f2 || echo "3000")

# Проверить что .env существует
if [ ! -f "$ENV_FILE" ]; then
    echo "Ошибка: .env не найден в $SCRIPT_DIR"
    exit 1
fi

# Функция запуска сервера
start_server() {
    # Активировать .venv при его наличии (паттерн run.sh): на хосте, где uvicorn
    # есть только в .venv, голый вызов uvicorn его не найдёт
    if [ -f "$SCRIPT_DIR/.venv/bin/activate" ]; then
        source "$SCRIPT_DIR/.venv/bin/activate"
    fi
    cd "$SCRIPT_DIR"
    local log_file="$SCRIPT_DIR/nebula-manager.log"
    local server_pid
    nohup uvicorn main:app --host "$NEBULA_MANAGER_HOST" --port "$NEBULA_MANAGER_PORT" >> "$log_file" 2>&1 &
    server_pid=$!
    # Проверка живости: процесс умер — падать сразу; ждём ответа API до 10 секунд
    local i
    for i in {1..10}; do
        sleep 1
        if ! kill -0 "$server_pid" 2>/dev/null; then
            echo "ОШИБКА: сервер не запустился (процесс умер). Лог: $log_file" >&2
            return 1
        fi
        if curl -sf "http://127.0.0.1:${NEBULA_MANAGER_PORT}/api/env/token-status" >/dev/null 2>&1; then
            echo "Сервер перезапущен (PID: $server_pid)."
            return 0
        fi
    done
    echo "ОШИБКА: сервер не ответил на /api/env/token-status за 10 секунд. Лог: $log_file" >&2
    return 1
}

rotate_token() {
    NEW_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
    EXPIRES_AT=$(($(date +%s) + 2592000)) # +30 дней

    touch "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    sed -i '/^NEBULA_MANAGER_API_TOKEN=/d' "$ENV_FILE"
    sed -i '/^NEBULA_MANAGER_TOKEN_EXPIRES_AT=/d' "$ENV_FILE"

    echo "NEBULA_MANAGER_API_TOKEN=${NEW_TOKEN}" >> "$ENV_FILE"
    echo "NEBULA_MANAGER_TOKEN_EXPIRES_AT=${EXPIRES_AT}" >> "$ENV_FILE"

    echo "Токен перевыпущен (действителен 30 дней):"
    echo "${NEW_TOKEN}"
    start_server
}

if [ $# -eq 0 ]; then
    cat <<EOF
nebula-manager auth manager

Использование:
  $0 --enable [TOKEN]    — включить токен (без TOKEN → автогенерация)
  $0 --rotate            — перевыпустить токен (+30 дней)
  $0 --disable           — выключить токен
  $0 --status            — показать статус
  $0 --token             показать текущий токен

После изменения — перезапустить сервер.
EOF
    exit 1
fi

if [ "$1" = "--status" ]; then
    if [ -f "$ENV_FILE" ] && grep -q "^NEBULA_MANAGER_API_TOKEN=" "$ENV_FILE" 2>/dev/null; then
        token=$(grep "^NEBULA_MANAGER_API_TOKEN=" "$ENV_FILE" | head -1 | cut -d= -f2-)
        expires=$(grep "^NEBULA_MANAGER_TOKEN_EXPIRES_AT=" "$ENV_FILE" | head -1 | cut -d= -f2- 2>/dev/null || echo "")
        if [ -n "$token" ]; then
            if [ -n "$expires" ] && [ "$expires" -gt 0 ] 2>/dev/null; then
                remaining=$(( (expires - $(date +%s)) / 86400 ))
                echo "API токен: ВКЛ ($remaining дней осталось)"
            else
                echo "API токен: ВКЛ (без срока)"
            fi
        else
            echo "API токен: ВЫКЛ (пустой)"
        fi
    else
        echo "API токен: ВЫКЛ"
    fi
    exit 0
fi

if [ "$1" = "--rotate" ]; then
    rotate_token
    exit 0
fi

if [ "$1" = "--enable" ]; then
    if [ $# -ge 3 ] && [ -n "$2" ]; then
        TOKEN="$2"
        # токен с sed-метасимволами (&, |, \)
        # повреждал запись в .env. Валидируем формат — тот же алфавит, что у
        # secrets.token_urlsafe ([A-Za-z0-9_-]), так что автогенерация проходит.
        if ! [[ "$TOKEN" =~ ^[A-Za-z0-9_-]+$ ]]; then
            echo "ERROR: токен должен состоять только из [A-Za-z0-9_-] (без sed-метасимволов & | \\)" >&2
            exit 1
        fi
        EXPIRES_AT=$(($(date +%s) + 2592000))
        # Добавляем токен в существующий .env, не удаляя другие строки
        if grep -q "^NEBULA_MANAGER_API_TOKEN=" "$ENV_FILE" 2>/dev/null; then
            sed -i "s|^NEBULA_MANAGER_API_TOKEN=.*|NEBULA_MANAGER_API_TOKEN=$TOKEN|" "$ENV_FILE"
            sed -i "s|^NEBULA_MANAGER_TOKEN_EXPIRES_AT=.*|NEBULA_MANAGER_TOKEN_EXPIRES_AT=$EXPIRES_AT|" "$ENV_FILE"
        else
            echo "NEBULA_MANAGER_API_TOKEN=$TOKEN" >> "$ENV_FILE"
            echo "NEBULA_MANAGER_TOKEN_EXPIRES_AT=$EXPIRES_AT" >> "$ENV_FILE"
        fi
        chmod 600 "$ENV_FILE"
        echo "API токен включён. Перезапуск сервера..."
        pkill -f "uvicorn main:app" 2>/dev/null || true
        sleep 1
        start_server
    else
        # Авто-генерация токена
        rotate_token
    fi
elif [ "$1" = "--disable" ]; then
    if [ -f "$ENV_FILE" ]; then
        # Удаляем ТОЛЬКО строки токена — host/port, CA-passphrase и защитные флаги остаются
        sed -i '/^NEBULA_MANAGER_API_TOKEN=/d' "$ENV_FILE"
        sed -i '/^NEBULA_MANAGER_TOKEN_EXPIRES_AT=/d' "$ENV_FILE"
    fi
    echo "API токен выключен. Перезапуск сервера..."
    pkill -f "uvicorn main:app" 2>/dev/null || true
    sleep 1
    start_server
elif [ "$1" = "--token" ]; then
    if [ -f "$ENV_FILE" ]; then
        grep "^NEBULA_MANAGER_API_TOKEN=" "$ENV_FILE" | head -1 | cut -d= -f2-
    fi
else
    echo "nebula-manager auth manager"
    echo ""
    echo "Использование:"
    echo "  $0 --enable [TOKEN]    — включить токен (без TOKEN → автогенерация)"
    echo "  $0 --rotate            — перевыпустить токен (+30 дней)"
    echo "  $0 --disable           — выключить токен"
    echo "  $0 --status            — показать статус"
    echo "  $0 --token             — показать текущий токен"
    echo ""
    echo "После изменения — перезапустить сервер."
    exit 1
fi
