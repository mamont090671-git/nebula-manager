#!/usr/bin/env bash
# nebula-manager — установщик
set -eu

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="$SCRIPT_DIR/.env"
PYTHON="python3"

# ── Утилиты ──
check_cmd() {
    command -v "$1" &>/dev/null || return 1
}

# ── 1. Проверка Python ──
echo "Проверка Python..."
if ! check_cmd python3; then
    echo "Ошибка: python3 не найден. Установите Python 3.11+."
    exit 1
fi

PYTHON_VER=$($PYTHON -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PY_MAJOR=$(echo "$PYTHON_VER" | cut -d. -f1)
PY_MINOR=$(echo "$PYTHON_VER" | cut -d. -f2)

if [ "$PY_MAJOR" -lt 3 ] || ([ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 11 ]); then
    echo "Ошибка: нужен Python 3.11+, найден $PYTHON_VER"
    exit 1
fi
echo "  Python $PYTHON_VER OK"

# ── 2. Проверка pip ──
echo "Проверка pip..."
if ! check_cmd pip3; then
    echo "Ошибка: pip3 не найден. Установите pip."
    exit 1
fi
echo "  pip OK"

# ── 3. Установка зависимостей ──
echo "Установка зависимостей..."

# Блокируем SOCKS-прокси (всё что ниже — в этой оболочке)
export all_proxy=
export ALL_PROXY=
export http_proxy=
export https_proxy=
export HTTP_PROXY=
export HTTPS_PROXY=

VENV_DIR="$SCRIPT_DIR/.venv"
VENV_PIP="$VENV_DIR/bin/pip"
VENV_PY="$VENV_DIR/bin/python"

# Создаём venv ТОЛЬКО если нет или нет pip
if [ ! -d "$VENV_DIR" ] || [ ! -x "$VENV_PIP" ]; then
    if [ -d "$VENV_DIR" ]; then
        echo "  .venv есть, но нет pip — пересоздаю..."
        rm -rf "$VENV_DIR"
    fi
    
    echo "  Создание virtualenv..."
    $PYTHON -m venv "$VENV_DIR"
    
    # Проверяем pip
    if [ ! -x "$VENV_PIP" ]; then
        echo "  pip не найден в venv — устанавливаем..."
        if $PYTHON -c "import ensurepip" 2>/dev/null; then
            $PYTHON -m venv --with-ensurepip "$VENV_DIR"
        else
            if check_cmd curl; then
                curl -sS https://bootstrap.pypa.io/get-pip.py | "$VENV_PY"
            elif check_cmd wget; then
                wget -qO- https://bootstrap.pypa.io/get-pip.py | "$VENV_PY"
            else
                echo "Ошибка: нет curl/wget для установки pip. Установите python3-venv."
                exit 1
            fi
        fi
    fi
    
    # Финальная проверка pip
    if [ ! -x "$VENV_PIP" ]; then
        echo "Ошибка: pip не установлен в .venv"
        echo "Установите: apt install python3-venv (Debian/Ubuntu)"
        exit 1
    fi
    
    echo "  venv создан"
else
    echo "  .venv с pip уже есть"
fi

# Проверяем нужные пакеты
MISSING=""
for pkg in fastapi uvicorn pyyaml python-multipart httpx; do
    if ! "$VENV_PIP" show "$pkg" &>/dev/null; then
        MISSING="$MISSING $pkg"
    fi
done

if [ -n "$MISSING" ]; then
    echo "  Обновление:$MISSING"

    # pyproject.toml — единственный источник истины по зависимостям
    "$VENV_PIP" install --no-cache-dir --upgrade -e "$SCRIPT_DIR"
    echo "  Готово"
else
    echo "  Все зависимости уже установлены"
fi

# ── 3b. fast_ping: gcc при отсутствии ставим пакетным менеджером, затем компиляция + права ICMP ──
echo "Проверка fast_ping (gcc)..."
ensure_gcc() {
    command -v gcc >/dev/null 2>&1 && return 0
    echo "  gcc не найден — устанавливаю..."
    SUDO=""
    if [ "$(id -u)" -ne 0 ] && command -v sudo >/dev/null 2>&1; then SUDO="sudo"; fi
    if command -v apt-get >/dev/null 2>&1; then
        $SUDO apt-get update -qq && $SUDO apt-get install -y gcc
    elif command -v dnf >/dev/null 2>&1; then
        $SUDO dnf install -y gcc
    elif command -v yum >/dev/null 2>&1; then
        $SUDO yum install -y gcc
    elif command -v pacman >/dev/null 2>&1; then
        $SUDO pacman -S --noconfirm gcc
    elif command -v apk >/dev/null 2>&1; then
        $SUDO apk add gcc
    else
        return 1
    fi
    command -v gcc >/dev/null 2>&1
}
if ensure_gcc && [ -f "$SCRIPT_DIR/fast_ping.c" ]; then
    # -lm обязателен: sqrt() на ARM64 эмитится как вызов libm (на x86-64 встраивается в sqrtsd)
    if gcc -O2 -pthread -o "$SCRIPT_DIR/fast_ping" "$SCRIPT_DIR/fast_ping.c" -lm; then
        echo "  fast_ping собран"
        if [ "$(id -u)" -eq 0 ] && command -v setcap >/dev/null 2>&1; then
            setcap cap_net_raw+ep "$SCRIPT_DIR/fast_ping"
            echo "  setcap cap_net_raw+ep применён"
        else
            echo "  Для пинга без root выполните от root: setcap cap_net_raw+ep $SCRIPT_DIR/fast_ping"
            echo "  или: sysctl net.ipv4.ping_group_range='0 2147483647'"
        fi
    else
        echo "  Предупреждение: компиляция fast_ping не удалась — /api/ping вернёт 503"
    fi
else
    echo "  gcc недоступен или fast_ping.c не найден — fast_ping пропущен, /api/ping вернёт 503"
fi

# ── 4. Создание/обновление .env ──
if [ -f "$ENV_FILE" ]; then
    echo ".env уже существует — проверяю флаги..."
else
    echo "Создание .env..."
    cat > "$ENV_FILE" <<'EOFENV'
# nebula-manager — конфигурация сервера
NEBULA_MANAGER_HOST=127.0.0.1
NEBULA_MANAGER_PORT=3000

# ── API токен ──
# Генерируется автоматически при первом запуске.
# Для ручной установки: NEBULA_MANAGER_API_TOKEN=<ваш_токен>
NEBULA_MANAGER_API_TOKEN=

# ── CA сертификат ──
# Парольная фраза для закрытого ключа CA (необязательно)
NEBULA_CA_PASSPHRASE=

# ── Защитные флаги (по умолчанию — заблокировано) ──
# Разрешить изменение переменных окружения через POST /api/env/set
ALLOW_ENV_EDIT=false
# Разрешить остановку сервера через POST /api/shutdown
ALLOW_SHUTDOWN=false
EOFENV
    chmod 600 "$ENV_FILE"
    echo "  .env создан OK"
fi

# Гарантируем наличие флагов
if ! grep -q "^ALLOW_ENV_EDIT=" "$ENV_FILE"; then
    echo "" >> "$ENV_FILE"
    echo "# ── Защитные флаги ──" >> "$ENV_FILE"
    echo "ALLOW_ENV_EDIT=false" >> "$ENV_FILE"
    echo "ALLOW_SHUTDOWN=false" >> "$ENV_FILE"
    echo "  Добавлены отсутствующие флаги в .env"
fi
# опциональные кнопки тулбара (дефолт — разрешено)
if ! grep -q "^ALLOW_DEPLOY=" "$ENV_FILE"; then
    echo "ALLOW_DEPLOY=true" >> "$ENV_FILE"
    echo "  Добавлен ALLOW_DEPLOY=true в .env"
fi
if ! grep -q "^ALLOW_NETWORKS=" "$ENV_FILE"; then
    echo "ALLOW_NETWORKS=true" >> "$ENV_FILE"
    echo "  Добавлен ALLOW_NETWORKS=true в .env"
fi

# ── 5. Интерактивный ввод ──
echo ""
echo "Настройки сервера:"

# Host
read -r -p "  Host (адрес привязки) [127.0.0.1]: " INPUT_HOST
HOST_VAL="${INPUT_HOST:-127.0.0.1}"

# Port
read -r -p "  Port (порт) [3000]: " INPUT_PORT
PORT_VAL="${INPUT_PORT:-3000}"

# Валидация перед sed-подстановкой: метасимволы (& | \) повреждают .env.
# Тот же класс защиты, что для токена в enable-auth.sh.
if ! [[ "$HOST_VAL" =~ ^[A-Za-z0-9_.:-]+$ ]]; then
    echo "ERROR: Host должен состоять только из [A-Za-z0-9_.:-] (IP/hostname, без sed-метасимволов & | \\)" >&2
    exit 1
fi
if ! [[ "$PORT_VAL" =~ ^[0-9]+$ ]]; then
    echo "ERROR: Port должен быть числом" >&2
    exit 1
fi

# Обновить .env
sed -i "s/^NEBULA_MANAGER_HOST=.*/NEBULA_MANAGER_HOST=$HOST_VAL/" "$ENV_FILE"
sed -i "s/^NEBULA_MANAGER_PORT=.*/NEBULA_MANAGER_PORT=$PORT_VAL/" "$ENV_FILE"
echo "  Host: $HOST_VAL, Port: $PORT_VAL"

# ── 6. Токен ──
echo ""
echo "API токен:"
TOKEN=$($VENV_PY -c 'import secrets; print(secrets.token_urlsafe(32))')
echo "  Токен сгенерирован: $TOKEN"

sed -i "s/^NEBULA_MANAGER_API_TOKEN=.*/NEBULA_MANAGER_API_TOKEN=$TOKEN/" "$ENV_FILE"
chmod 600 "$ENV_FILE"

# ── 7. Создание run.sh ──
if [ ! -f "$SCRIPT_DIR/run.sh" ]; then
    echo "Создание run.sh..."
    cat > "$SCRIPT_DIR/run.sh" <<'EOFRUN'
#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$SCRIPT_DIR/.venv/bin/activate"
uvicorn main:app --host "$NEBULA_MANAGER_HOST" --port "$NEBULA_MANAGER_PORT"
EOFRUN
    chmod +x "$SCRIPT_DIR/run.sh"
    echo "  run.sh создан OK"
fi

# ── Готово ──
echo ""
echo "=================================================="
echo "  Установка завершена OK"
echo "=================================================="
echo ""
echo "Токен: $TOKEN"
echo ""
echo "Запуск: cd $SCRIPT_DIR && ./run.sh"
echo ""
echo "Или используйте enable-auth.sh:"
echo "  $SCRIPT_DIR/enable-auth.sh --status"
echo "  $SCRIPT_DIR/enable-auth.sh --rotate"
echo ""
