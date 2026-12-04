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
OUTDATED=""
for pkg in fastapi uvicorn pyyaml python-multipart httpx opentelemetry-api opentelemetry-sdk; do
    if ! "$VENV_PIP" show "$pkg" &>/dev/null; then
        MISSING="$MISSING $pkg"
    fi
done

# Проверить opentelemetry-api >= 1.27.0
OTEL_VER=$("$VENV_PIP" show opentelemetry-api 2>/dev/null | grep '^Version:' | awk '{print $2}') || true
if [ -n "$OTEL_VER" ]; then
    # Сравниваем версии: 1.27.0 = минимальная
    if [ "$(printf '%s\n' "1.27.0" "$OTEL_VER" | sort -V | head -n1)" = "$OTEL_VER" ] && [ "$OTEL_VER" != "1.27.0" ]; then
        OUTDATED="$OUTDATED opentelemetry-api opentelemetry-sdk"
    fi
fi

if [ -n "$MISSING" ] || [ -n "$OUTDATED" ]; then
    NEEDS_INSTALL=""
    if [ -n "$MISSING" ]; then NEEDS_INSTALL="$MISSING"; fi
    if [ -n "$OUTDATED" ]; then NEEDS_INSTALL="$NEEDS_INSTALL $OUTDATED"; fi
    echo "  Обновление: $NEEDS_INSTALL"
    
    # PySocks — скачиваем напрямую (pip через SOCKS не может его установить)
    PYSOCKS_WHL="$SCRIPT_DIR/.tmp/PySocks-1.7.1-py3-none-any.whl"
    mkdir -p "$SCRIPT_DIR/.tmp"
    if [ ! -f "$PYSOCKS_WHL" ]; then
        echo "  Скачивание PySocks..."
        curl -sL -o "$PYSOCKS_WHL" https://files.pythonhosted.org/packages/6e/f3/d4acf210283f72f595efae700f9a0bc3e6aa89bafb5a3c8f3a8e0a1a2a4d/PySocks-1.7.1-py3-none-any.whl
    fi
    "$VENV_PIP" install --no-cache-dir "$PYSOCKS_WHL"
    "$VENV_PIP" install --no-cache-dir --upgrade -r "$SCRIPT_DIR/requirements.txt"
    rm -rf "$SCRIPT_DIR/.tmp"
    echo "  Готово"
else
    echo "  Все зависимости уже установлены"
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

# ── 5. Интерактивный ввод ──
echo ""
echo "Настройки сервера:"

# Host
read -r -p "  Host (адрес привязки) [127.0.0.1]: " INPUT_HOST
HOST_VAL="${INPUT_HOST:-127.0.0.1}"

# Port
read -r -p "  Port (порт) [3000]: " INPUT_PORT
PORT_VAL="${INPUT_PORT:-3000}"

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
