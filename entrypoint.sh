#!/bin/sh
# nebula-manager — entrypoint для контейнера
# Автоматически создаёт дефолтные файлы при первом запуске.
# Работает из коробки: с монтированием и без.

set -e

DATA_DIR="${NEBULA_MANAGER_DATA_DIR:-/app/data}"
ENV_FILE="$DATA_DIR/.env"
CONFIG_FILE="$DATA_DIR/config-nebula.yaml"

# Создать директории если их нет
mkdir -p "$DATA_DIR" 2>/dev/null || true
mkdir -p /app/output 2>/dev/null || true

# Если нет прав на запись — попробовать исправить
if [ ! -w "$DATA_DIR" ]; then
    chown -R "$(id -u):$(id -g)" "$DATA_DIR" 2>/dev/null || true
    chmod 700 "$DATA_DIR" 2>/dev/null || true
fi
if [ ! -w /app/output ]; then
    chown -R "$(id -u):$(id -g)" /app/output 2>/dev/null || true
    chmod 700 /app/output 2>/dev/null || true
fi

# Если всё ещё нет прав — использовать временную директорию
if [ ! -w "$DATA_DIR" ]; then
    echo "[entrypoint] ВНИМАНИЕ: нет прав на запись в $DATA_DIR"
    echo "[entrypoint] Использую /tmp/nebula-data вместо этого"
    echo "[entrypoint] Чтобы данные были на хосте, выполни на машине:"
    echo "[entrypoint]   sudo chown -R $(id -u):$(id -g) /opt/nebula-manager-data"
    DATA_DIR="/tmp/nebula-data"
    ENV_FILE="$DATA_DIR/.env"
    CONFIG_FILE="$DATA_DIR/config-nebula.yaml"
    mkdir -p "$DATA_DIR"
fi

# Сгенерировать .env если его нет
if [ ! -f "$ENV_FILE" ]; then
    echo "[entrypoint] Генерация .env с токеном..."
    API_TOKEN_VALUE=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
    EXPIRES=$(($(date +%s) + 31536000))  # +1 год

    cat > "$ENV_FILE" <<EOF
# nebula-manager — конфигурация сервера
NEBULA_MANAGER_HOST=0.0.0.0
NEBULA_MANAGER_PORT=${NEBULA_MANAGER_PORT:-3000}

# API токен
NEBULA_MANAGER_API_TOKEN=$API_TOKEN_VALUE
NEBULA_MANAGER_TOKEN_EXPIRES_AT=$EXPIRES

# Парольная фраза для закрытого ключа CA (необязательно)
NEBULA_CA_PASSPHRASE=

# Уровень логирования: DEBUG | INFO | WARNING | ERROR | CRITICAL
NEBULA_MANAGER_LOG_LEVEL=INFO

# Защитные флаги
ALLOW_ENV_EDIT=true
ALLOW_SHUTDOWN=true
ALLOW_DEPLOY=false
ALLOW_NETWORKS=false
EOF
    chmod 600 "$ENV_FILE"
    echo "[entrypoint] .env создан: $ENV_FILE"
    # Токен API в stdout не печатаем: stdout = docker logs (токен жил бы в логах бессрочно).
    # Токен в .env (0600); разовый показ — в UI-модалке ротации.
else
    echo "[entrypoint] .env уже существует — пропускаю"
fi

# Создать дефолтный config-nebula.yaml если его нет
if [ ! -f "$CONFIG_FILE" ]; then
    echo "[entrypoint] Создание дефолтного config-nebula.yaml..."
    cat > "$CONFIG_FILE" <<EOF
# nebula-manager — конфигурация Nebula VPN сети
# Отредактируй этот файл под свою сеть

net-name: nebula-net
dev: nebula1

# Lighthouse (маяк) — узел который помогает другим узлам находить друг друга
lighthouse:
  lh-1:
    groups: home,admin
    nebula_ip:
      ipv4: 192.168.10.101/24
      ipv6: fd00:1234:5678:a::101/64
    ip_suffix: 101
    port: "4242"
    public_ip: 203.0.113.1
    am_lighthouse: true
    am_relay: true

# Hosts (узлы) — добавляй свои узлы сюда
hosts: {}

# Blocklist — отпечатки сертификатов для блокировки
blocklist: []

# access_links — связи-доступа (заполняются через UI)
access_links: []
EOF
    echo "[entrypoint] config-nebula.yaml создан: $CONFIG_FILE"
else
    echo "[entrypoint] config-nebula.yaml уже существует — пропускаю"
fi

# Запустить приложение
echo "[entrypoint] Запуск nebula-manager..."
exec uvicorn main:app --host "${NEBULA_MANAGER_HOST:-0.0.0.0}" --port "${NEBULA_MANAGER_PORT:-3000}"