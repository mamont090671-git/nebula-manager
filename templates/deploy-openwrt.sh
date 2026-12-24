#!/bin/sh
# nebula-deploy — исполняется ЛОКАЛЬНО на узле OpenWrt.
# Генерируется nebula-manager для узла {{NODE_NAME}}. Не редактировать вручную.
#
# Два режима запуска (определяются автоматически):
#   push   — менеджер scp-ит архив + скрипт в приватный staging-каталог
#            /tmp/nebula-stage-{{NODE_NAME}}/ (0700) на узле и запускает скрипт оттуда
#   manual — пользователь распаковал архив и выполняет: sh deploy-openwrt.sh (из распакованной папки)

NODE_NAME="{{NODE_NAME}}"
NEBULA_DIR="/usr/sbin"
NEBULA_CONFIG_DIR="{{REMOTE_DIR}}"
NEBULA_VERSION="{{NEBULA_VERSION}}"
INLINE_CERTS={{INLINE_CERTS}}
TMP=/tmp/nebula-deploy-$$

# 0. root-check — ручной запуск от непривилегированного пользователя.
if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: запустите от root: sh deploy-openwrt.sh" >&2
    exit 1
fi

# 0a. Режим-детект источника:
#     manual — config.yaml + ca.crt рядом со скриптом (пользователь распаковал архив);
#     push   — архив рядом со скриптом в staging-каталоге /tmp/nebula-stage-{{NODE_NAME}}/
SCRIPT_DIR=$(dirname "$0")
ARCHIVE="$SCRIPT_DIR/{{NODE_NAME}}.tar.gz"

if [ -f "$SCRIPT_DIR/config.yaml" ] && [ "$INLINE_CERTS" = "true" ] || [ -f "$SCRIPT_DIR/ca.crt" ]; then
    MODE=manual
    SRC_DIR="$SCRIPT_DIR"
elif [ -f "$ARCHIVE" ]; then
    MODE=push
    mkdir -p "$TMP"
    tar xzf "$ARCHIVE" -C "$TMP"
    SRC_DIR="$TMP"
else
    echo "ERROR: нет источника: распакуйте архив и запускайте deploy-openwrt.sh из него" >&2
    exit 1
fi

# push-режим: весь вывод в лог (fire-and-forget); manual: терминал + лог-файл
if [ "$MODE" = "push" ]; then
    exec >>/var/log/nebula-deploy.log 2>&1 </dev/null
fi

log() {
    msg="$(date -u +%FT%TZ) $*"
    echo "$msg"
    if [ "$MODE" = "manual" ]; then
        echo "$msg" >>/var/log/nebula-deploy.log 2>/dev/null || true
    fi
    return 0
}

fail() {
    log "FAIL node=$NODE_NAME: $*"
    exit 1
}

# 1. Архитектура узла — ЛОКАЛЬНО
ARCH=$(uname -m)

# Детект энддианса MIPS (busybox-sh совместимо)
# printf '\001\000\000\000' | od -An -tu4 → 1 = LE, 16777216 = BE
if [ "$ARCH" = "mips" ] || [ "$ARCH" = "mipsb" ]; then
    ENDIAN=$(printf '\001\000\000\000' | od -An -tu4 | tr -d ' ')
    case "$ENDIAN" in
        1)        ARCH=mipsel ;;
        16777216) ARCH=mips ;;
        *)        fail "endianness detection failed: '$ENDIAN' (od unsupported?)" ;;
    esac
fi

case "$ARCH" in
    x86_64)        NA=linux-amd64 ;;
    aarch64)       NA=linux-arm64 ;;
    armv7l)        NA=linux-arm-7 ;;
    armv6l)        NA=linux-arm-6 ;;
    armv5l)        NA=linux-arm-5 ;;
    armhf)         NA=linux-arm-7 ;;
    i686|i386)     NA=linux-386 ;;
    mips)          NA=linux-mips ;;
    mipsel)        NA=linux-mipsle ;;
    mips64)        NA=linux-mips64 ;;
    mips64el)      NA=linux-mips64le ;;
    riscv64)       NA=linux-riscv64 ;;
    loongarch64)   NA=linux-loong64 ;;
    *) fail "unsupported arch $ARCH" ;;
esac

# 2. Проверка источника
if [ "$INLINE_CERTS" = "true" ]; then
    required_files="config.yaml"
else
    required_files="config.yaml ca.crt {{NODE_NAME}}.crt {{NODE_NAME}}.key"
fi

for f in $required_files; do
    [ -f "$SRC_DIR/$f" ] || fail "source file missing: $f (в $SRC_DIR)"
done

# 3. Бинарники: скачивать только если на узле НЕТ версии ${NEBULA_VERSION}.
URL="https://github.com/slackhq/nebula/releases/download/v${NEBULA_VERSION}/nebula-${NA}.tar.gz"

fetch() {
    if command -v wget >/dev/null 2>&1 && \
       wget -q --timeout=30 --tries=3 -O "$1" "$URL"; then
        return 0
    fi
    if command -v curl >/dev/null 2>&1 && \
       curl -fsSL --connect-timeout 15 --max-time 600 --retry 3 --retry-delay 2 "$URL" -o "$1"; then
        return 0
    fi
    return 1
}

SKIP_DL=0
if [ -x "$NEBULA_DIR/nebula" ] && [ -x "$NEBULA_DIR/nebula-cert" ]; then
    LOCAL_VER=$("$NEBULA_DIR/nebula" -version 2>/dev/null | awk '{print $NF}' | head -1)
    if [ "$LOCAL_VER" = "$NEBULA_VERSION" ]; then
        SKIP_DL=1
        log "nebula ${NEBULA_VERSION} already installed — skip download"
    fi
fi

if [ "$SKIP_DL" = "0" ]; then
    fetch "$TMP/n.tgz" || fail "download failed: $URL"
    tar xzf "$TMP/n.tgz" -C "$TMP"
fi

# 4. Остановить и отключить старый сервис — здесь тунель может умереть, это норма.
# Миграция: legacy-сервис nebula (до переименования) удаляется, если он есть.
/etc/init.d/nebula stop 2>/dev/null || true
/etc/init.d/nebula disable 2>/dev/null || true

# Миграция: старый per-network сервис nebula-<внутреннее_имя_сети> → per-host
# nebula-<имя_узла>. Без удаления старый сервис продолжил бы работать с тем
# же конфигом — два процесса nebula делили бы один tun-интерфейс и один порт.
if [ -f "/etc/init.d/{{OLD_SERVICE_NAME}}" ] && [ "{{OLD_SERVICE_NAME}}" != "nebula-$NODE_NAME" ]; then
    /etc/init.d/{{OLD_SERVICE_NAME}} stop 2>/dev/null || true
    /etc/init.d/{{OLD_SERVICE_NAME}} disable 2>/dev/null || true
    rm -f "/etc/init.d/{{OLD_SERVICE_NAME}}"
    log "migration: old service {{OLD_SERVICE_NAME}} removed"
fi

# 5. Установка бинарников в /usr/sbin: при свежем скачивании — чистое удаление старых.
#    При SKIP_DL бинарники узла не трогаем, конфиг перезаписывается шагом 6.
mkdir -p "$NEBULA_DIR"
mkdir -p "$NEBULA_CONFIG_DIR"
if [ "$SKIP_DL" = "0" ]; then
    rm -f "$NEBULA_DIR/nebula" "$NEBULA_DIR/nebula-cert"
    cp "$TMP/nebula" "$TMP/nebula-cert" "$NEBULA_DIR/" || fail "copy binaries failed"
    chmod 0755 "$NEBULA_DIR/nebula" "$NEBULA_DIR/nebula-cert" || fail "chmod binaries failed"
fi

# 6. Новые config/ca/crt/key из источника.
log "installing config from $SRC_DIR to $NEBULA_CONFIG_DIR"
if [ "$INLINE_CERTS" = "true" ]; then
    cp "$SRC_DIR/config.yaml" "$NEBULA_CONFIG_DIR/config.yaml" || fail "copy config.yaml failed"
    chmod 0600 "$NEBULA_CONFIG_DIR/config.yaml" || fail "chmod config.yaml failed"
else
    cp "$SRC_DIR/config.yaml" "$NEBULA_CONFIG_DIR/config.yaml" || fail "copy config.yaml failed"
    chmod 0644 "$NEBULA_CONFIG_DIR/config.yaml" || fail "chmod config.yaml failed"
    cp "$SRC_DIR/ca.crt" "$NEBULA_CONFIG_DIR/ca.crt" || fail "copy ca.crt failed"
    chmod 0644 "$NEBULA_CONFIG_DIR/ca.crt" || fail "chmod ca.crt failed"
    cp "$SRC_DIR/{{NODE_NAME}}.crt" "$NEBULA_CONFIG_DIR/{{NODE_NAME}}.crt" || fail "copy {{NODE_NAME}}.crt failed"
    chmod 0600 "$NEBULA_CONFIG_DIR/{{NODE_NAME}}.crt" || fail "chmod {{NODE_NAME}}.crt failed"
    cp "$SRC_DIR/{{NODE_NAME}}.key" "$NEBULA_CONFIG_DIR/{{NODE_NAME}}.key" || fail "copy {{NODE_NAME}}.key failed"
    chmod 0600 "$NEBULA_CONFIG_DIR/{{NODE_NAME}}.key" || fail "chmod {{NODE_NAME}}.key failed"
fi

# 6b. Владение каталога конфигурации: процесс nebula работает от пользователя nebula.
# Файлы установлены от root — вернуть владение, иначе процесс не прочитает свой ключ 0600.
# На OpenWrt пользователь nebula может не существовать — пропускаем chown если его нет.
if id -u nebula >/dev/null 2>&1; then
    chown -R nebula:nebula "$NEBULA_CONFIG_DIR" || log "WARNING: chown nebula:nebula failed (user may not exist)"
else
    log "WARNING: user 'nebula' not found, skipping chown (files remain owned by root)"
fi
chmod 0700 "$NEBULA_CONFIG_DIR"

# 7. Создание procd init-скрипта
cat > "/etc/init.d/nebula-$NODE_NAME" <<'INITEOF'
#!/bin/sh /etc/rc.common

USE_PROCD=1
START=99
STOP=01

start_service() {
    procd_open_instance
    procd_set_param command /usr/sbin/nebula -config {{REMOTE_DIR}}/config.yaml
    procd_set_param respawn
    procd_set_param stdout 1
    procd_set_param stderr 1
    procd_close_instance
}

stop_service() {
    :
}
INITEOF

chmod +x "/etc/init.d/nebula-$NODE_NAME"

# 8. Включение автозапуска и запуск сервиса
/etc/init.d/nebula-$NODE_NAME enable
/etc/init.d/nebula-$NODE_NAME start

# 9. Очистка временных файлов
[ "$MODE" = "push" ] && rm -rf "$TMP"

# 10. Итог
log "OK node=$NODE_NAME version=v${NEBULA_VERSION} bin=$NEBULA_DIR config=$NEBULA_CONFIG_DIR service=nebula-$NODE_NAME"
echo "OK $(date -u +%FT%TZ) node=$NODE_NAME" >> /var/run/nebula-deploy-status