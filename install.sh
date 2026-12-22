#!/usr/bin/env bash
# nebula-manager — установщик (bare metal).
#
# Два режима запуска:
#   1) curl -fsSL <url>/install.sh | bash — скачать репо в ~/nebula-manager + установить;
#   2) ./install.sh из каталога репозитория — установка на месте.
# В конце — выбор: сервисом (systemd) или ручной запуск (run.sh).
# Промпты читаются через /dev/tty (под curl|bash stdin занят трубой скрипта).
set -eu

REPO_OWNER="mamont090671-git"
REPO_NAME="nebula-manager"
BRANCH="${NEBULA_MANAGER_BRANCH:-master}"
TARGET="${NEBULA_MANAGER_HOME:-$HOME/nebula-manager}"

# ── 0. Bootstrap: я в репозитории или под curl|bash? ──
# Под curl|bash BASH_SOURCE[0] — не путь к файлу → скачать репо + перезапуститься из него.
SRC="${BASH_SOURCE[0]:-$0}"
if [ -f "$SRC" ] && [ -f "$(dirname "$SRC")/pyproject.toml" ]; then
    SCRIPT_DIR="$(cd "$(dirname "$SRC")" && pwd)"
else
    echo "== nebula-manager: скачиваю репозиторий ($BRANCH) в $TARGET =="
    mkdir -p "$TARGET"
    TMP_TARBALL="$(mktemp)"
    if ! curl -fsSL "https://codeload.github.com/$REPO_OWNER/$REPO_NAME/tar.gz/refs/heads/$BRANCH" -o "$TMP_TARBALL"; then
        echo "Ошибка: не удалось скачать репозиторий ($BRANCH). Проверь сеть/ветку." >&2
        rm -f "$TMP_TARBALL"
        exit 1
    fi
    tar xzf "$TMP_TARBALL" -C "$TARGET" --strip-components=1
    rm -f "$TMP_TARBALL"
    # Перезапуск установщика из скачанной копии (теперь это файл → ветка on-place).
    exec bash "$TARGET/install.sh"
fi

ENV_FILE="$SCRIPT_DIR/.env"
PYTHON="python3"

# ── Утилиты ──
check_cmd() {
    command -v "$1" &>/dev/null || return 1
}

# Промпт через /dev/tty (под curl|bash stdin занят трубой скрипта — read из stdin
# съел бы текст скрипта). Промпт печатаем printf'ом в stdout (под curl|bash stdout =
# терминал, он виден): read -p слал бы промпт в stderr, а мы глушим 2>/dev/null —
# промпт не появлялся бы, и установщик выглядел бы зависшим. read -t 30: если tty
# неактивен (ввода не будет) — таймаут и дефолт, а не вечное висение.
ask() {
    local __var="$1" __prompt="$2" __reply=""
    if [ -e /dev/tty ] && [ -r /dev/tty ]; then
        printf '%s' "$__prompt"
        read -r -t 30 __reply 2>/dev/null </dev/tty || __reply=""
    fi
    printf -v "$__var" '%s' "$__reply"
}

# Установка systemd-сервиса nebula-manager.service: uvicorn из venv в foreground,
# токен и переменные — из .env (EnvironmentFile). При отказе прав — откат на
# инструкцию ручного запуска (не роняя установку).
install_service() {
    local UNIT="/etc/systemd/system/nebula-manager.service"
    local SUDO="" RUN_USER
    RUN_USER="$(id -un)"
    if [ "$(id -u)" -ne 0 ] && command -v sudo >/dev/null 2>&1; then SUDO="sudo"; fi

    echo ""
    echo "Устанавливаю systemd-сервис nebula-manager (пользователь: $RUN_USER)..."

    local UNIT_CONTENT
    UNIT_CONTENT="$(cat <<EOFUNIT
[Unit]
Description=nebula-manager (Nebula mesh config manager)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$RUN_USER
WorkingDirectory=$SCRIPT_DIR
EnvironmentFile=$SCRIPT_DIR/.env
ExecStart=$SCRIPT_DIR/.venv/bin/uvicorn main:app --host $HOST_VAL --port $PORT_VAL
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOFUNIT
)"

    if ! printf '%s\n' "$UNIT_CONTENT" | $SUDO tee "$UNIT" >/dev/null 2>&1; then
        echo "  Ошибка: не удалось записать $UNIT (нет прав?)." >&2
        echo "  Откат на ручной запуск: cd $SCRIPT_DIR && ./run.sh" >&2
        return 0
    fi
    $SUDO systemctl daemon-reload
    if $SUDO systemctl enable --now nebula-manager.service >/dev/null 2>&1; then
        echo "  Сервис установлен и запущен."
        echo "  Статус: systemctl status nebula-manager"
    else
        echo "  Предупреждение: сервис создан, но не стартовал. Смотри: journalctl -u nebula-manager" >&2
    fi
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

# ── 3c. nebula-cert (for-all/ в .gitignore — в свежем клоне/tarball его нет) ──
# Приложение умеет скачать его on-demand при генерации, но здесь качаем заранее,
# чтобы бинарник присутствовал сразу после установки (CA/сертификаты не зависят
# от очерёдности генерации). Версия — из api/config.py (единый источник), arch —
# uname-маппинг для типичных платформ; редкие архитектуры оставлены on-demand приложению.
NEBULA_VERSION="$(grep '^NEBULA_VERSION' "$SCRIPT_DIR/api/config.py" | head -1 | grep -oE '[0-9][0-9.]*' || true)"
case "$(uname -m)" in
    x86_64)  NEBULA_ARCH="amd64" ;;
    aarch64) NEBULA_ARCH="arm64" ;;
    arm64)   NEBULA_ARCH="arm64" ;;
    *)       NEBULA_ARCH="" ;;
esac
if [ -f "$SCRIPT_DIR/for-all/nebula-cert" ]; then
    echo "nebula-cert уже есть"
elif [ -n "$NEBULA_VERSION" ] && [ -n "$NEBULA_ARCH" ]; then
    echo "Скачиваю nebula-cert v$NEBULA_VERSION ($NEBULA_ARCH)..."
    mkdir -p "$SCRIPT_DIR/for-all"
    CERT_TGZ="$(mktemp)"
    if curl -fsSL "https://github.com/slackhq/nebula/releases/download/v${NEBULA_VERSION}/nebula-linux-${NEBULA_ARCH}.tar.gz" -o "$CERT_TGZ" && tar xzf "$CERT_TGZ" -C "$SCRIPT_DIR/for-all" "nebula-cert"; then
        chmod 755 "$SCRIPT_DIR/for-all/nebula-cert"
        echo "  nebula-cert готов"
    else
        echo "  Предупреждение: nebula-cert не скачан — приложение возьмёт его on-demand при генерации"
    fi
    rm -f "$CERT_TGZ"
else
    echo "  Предупреждение: неизвестная архитектура ($(uname -m)) или не найдена версия nebula — приложение возьмёт nebula-cert on-demand при генерации"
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

# ── Защитные флаги ──
# Разрешить изменение переменных окружения через POST /api/env/set
ALLOW_ENV_EDIT=true
# Разрешить остановку сервера через POST /api/shutdown
ALLOW_SHUTDOWN=true
EOFENV
    chmod 600 "$ENV_FILE"
    echo "  .env создан OK"
fi

# Гарантируем наличие флагов
if ! grep -q "^ALLOW_ENV_EDIT=" "$ENV_FILE"; then
    echo "" >> "$ENV_FILE"
    echo "# ── Защитные флаги ──" >> "$ENV_FILE"
    echo "ALLOW_ENV_EDIT=true" >> "$ENV_FILE"
    echo "ALLOW_SHUTDOWN=true" >> "$ENV_FILE"
    echo "  Добавлены отсутствующие флаги в .env"
fi
# опциональные кнопки тулбара (дефолт — выключено, fail-closed)
if ! grep -q "^ALLOW_DEPLOY=" "$ENV_FILE"; then
    echo "ALLOW_DEPLOY=false" >> "$ENV_FILE"
    echo "  Добавлен ALLOW_DEPLOY=false в .env"
fi
if ! grep -q "^ALLOW_NETWORKS=" "$ENV_FILE"; then
    echo "ALLOW_NETWORKS=false" >> "$ENV_FILE"
    echo "  Добавлен ALLOW_NETWORKS=false в .env"
fi

# ── 5. Интерактивный ввод ──
echo ""
echo "Настройки сервера:"

# Host
ask INPUT_HOST "  Host (адрес привязки) [127.0.0.1]: "
HOST_VAL="${INPUT_HOST:-127.0.0.1}"

# Port
ask INPUT_PORT "  Port (порт) [3000]: "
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

# ── 7. Финал: сервис или ручной запуск ──
echo ""
echo "=================================================="
echo "  Установка завершена OK"
echo "=================================================="
echo ""
echo "Токен: $TOKEN"
echo ""
echo "Как запускать сервер?"
echo "  1) Сервисом (systemd) — автозапуск при загрузке"
echo "  2) Ручной запуск (run.sh)"
ask LAUNCH_MODE "  Выбор [1/2, по умолчанию 2]: "
LAUNCH_MODE="${LAUNCH_MODE:-2}"

if [ "$LAUNCH_MODE" = "1" ]; then
    install_service
else
    echo ""
    echo "Запуск: cd $SCRIPT_DIR && ./run.sh"
fi

echo ""
echo "Управление токеном: $SCRIPT_DIR/enable-auth.sh --status / --rotate"
echo ""
