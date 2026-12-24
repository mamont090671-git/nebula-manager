#!/bin/bash
# nebula-deploy — исполняется ЛОКАЛЬНО на узле.
# Генерируется nebula-manager для узла {{NODE_NAME}}. Не редактировать вручную.
#
# Два режима запуска (определяются автоматически):
#   push   — менеджер scp-ит архив + скрипт в приватный staging-каталог
#            /tmp/nebula-stage-{{NODE_NAME}}/ (0700) на узле и запускает скрипт оттуда
#   manual — пользователь распаковал архив и выполняет: sudo bash deploy.sh (из распакованной папки)
set -e
trap '' HUP PIPE                                   # обрыв SSH не убьёт

NODE_NAME="{{NODE_NAME}}"
NEBULA_DIR="{{REMOTE_DIR}}"
NEBULA_VERSION="{{NEBULA_VERSION}}"
INLINE_CERTS={{INLINE_CERTS}}
TMP=$(mktemp -d)                                     # рабочая папка загрузок (оба режима)
trap 'rm -rf "$TMP"' EXIT

# 0. root-check — ручной запуск от непривилегированного пользователя. До редиректа:
#    ошибка должна быть видна в терминале, а не только в логе.
if [[ "$(id -u)" -ne 0 ]]; then
    echo "ERROR: запустите от root: sudo bash deploy.sh" >&2
    exit 1
fi

# 0a. Режим-детект источника:
#     manual — config.yaml + ca.crt рядом со скриптом (пользователь распаковал архив);
#     push   — архив рядом со скриптом в staging-каталоге /tmp/nebula-stage-{{NODE_NAME}}/
#              (scp-ил менеджер; каталог 0700, приватный ключ не виден посторонним).
#     manual проверяется ПЕРВЫМ — защита от протухшего архива.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ARCHIVE="$SCRIPT_DIR/{{NODE_NAME}}.tar.gz"
# manual-режим: config.yaml рядом со скриптом. Для обычного узла дополнительно
# требуется ca.crt (защита от протухшего архива); inline-узел самодостаточен
# (сертификаты внутри config.yaml), ca.crt рядом не кладётся.
if [[ -f "$SCRIPT_DIR/config.yaml" ]] && [[ "$INLINE_CERTS" == "true" || -f "$SCRIPT_DIR/ca.crt" ]]; then
    MODE=manual
    SRC_DIR="$SCRIPT_DIR"
elif [[ -f "$ARCHIVE" ]]; then
    MODE=push
    tar xzf "$ARCHIVE" -C "$TMP"
    SRC_DIR="$TMP"
else
    echo "ERROR: нет источника: распакуйте архив и запускайте deploy.sh из него" >&2
    exit 1
fi

# push-режим: весь вывод в лог (fire-and-forget); manual: терминал + лог-файл
if [[ "$MODE" == push ]]; then
    exec >>/var/log/nebula-deploy.log 2>&1 </dev/null
fi

log() {
    local msg="$(date -u +%FT%TZ) $*"
    echo "$msg"
    if [[ "$MODE" == manual ]]; then
        echo "$msg" >>/var/log/nebula-deploy.log 2>/dev/null || true
    fi
    return 0
}
fail() { log "FAIL node=$NODE_NAME: $*"; exit 1; }
trap 'log "FAIL node=$NODE_NAME rc=$?"' ERR

# 0b. Пользователь nebula — рантайм-процесс работает от него (юнит шагом 7:
#     User=nebula + CapabilityBoundingSet). Идемпотентно: если пользователь
#     уже существует, id -u возвращает 0 и useradd пропускается.
if ! id -u nebula >/dev/null 2>&1; then
    useradd --system --shell /usr/sbin/nologin nebula
    log "useradd: создан системный пользователь nebula"
fi

# 1. Архитектура узла — ЛОКАЛЬНО
ARCH=$(uname -m)

# Детект энддианса MIPS (bash-совместимо)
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
    x86_64)     NA=linux-amd64 ;;
    aarch64)    NA=linux-arm64 ;;
    armv7l)     NA=linux-arm-7 ;;
    armv6l)     NA=linux-arm-6 ;;
    armv5l)     NA=linux-arm-5 ;;
    i686|i386)  NA=linux-386 ;;
    loongarch64) NA=linux-loong64 ;;
    riscv64)     NA=linux-riscv64 ;;
    arm64)       NA=linux-arm64 ;;
    armhf)       NA=linux-arm-7 ;;
    mips)        NA=linux-mips ;;
    mipsb)       NA=linux-mips ;;
    mipsel)      NA=linux-mipsle ;;
    mipsle)      NA=linux-mipsle ;;
    mips64)      NA=linux-mips64 ;;
    mips64b)     NA=linux-mips64 ;;
    mips64el)    NA=linux-mips64le ;;
    mips64le)    NA=linux-mips64le ;;
    ppc64le)     NA=linux-ppc64le ;;
    *) fail "unsupported arch $ARCH" ;;
esac

# 2. Проверка источника: в push-режиме архив уже распакован в $TMP (шаг 0a),
#    в manual — лежит рядом со скриптом ($SRC_DIR). inline-узел: только
#    config.yaml (сертификаты внутри); обычный узел: + ca/crt/key.
if [[ "$INLINE_CERTS" == "true" ]]; then
    required_files=(config.yaml)
else
    required_files=(config.yaml ca.crt "{{NODE_NAME}}.crt" "{{NODE_NAME}}.key")
fi
for f in "${required_files[@]}"; do
    [[ -f "$SRC_DIR/$f" ]] || fail "source file missing: $f (в $SRC_DIR)"
done

# 3. Бинарники: скачивать только если на узле НЕТ версии ${NEBULA_VERSION}.
#    Источник истины — сам бинарник: "./nebula -version" → "Version: 1.12.0".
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
if [[ -x "$NEBULA_DIR/nebula" && -x "$NEBULA_DIR/nebula-cert" ]]; then
    LOCAL_VER=$("$NEBULA_DIR/nebula" -version 2>/dev/null | awk '{print $NF}' | head -1)
    if [[ "$LOCAL_VER" == "$NEBULA_VERSION" ]]; then
        SKIP_DL=1
        log "nebula ${NEBULA_VERSION} already installed — skip download"
    fi
fi
if [[ "$SKIP_DL" == 0 ]]; then
    fetch "$TMP/n.tgz" || fail "download failed: $URL"
    tar xzf "$TMP/n.tgz" -C "$TMP"
fi

# 4. Остановить и отключить старый сервис — здесь тунель может умереть, это норма.
#    Миграция: legacy-юнит nebula.service (до переименования) удаляется,
#    если он есть и отличается от текущего имени сервиса этой сети.
systemctl stop "{{SERVICE_NAME}}" 2>/dev/null || true
systemctl disable "{{SERVICE_NAME}}" 2>/dev/null || true
if [[ -f /etc/systemd/system/nebula.service && "{{SERVICE_NAME}}" != "nebula.service" ]]; then
    systemctl stop nebula 2>/dev/null || true
    systemctl disable nebula 2>/dev/null || true
    rm -f /etc/systemd/system/nebula.service
    log "migration: legacy nebula.service removed"
fi
# Миграция: старый per-network юнит nebula-<внутреннее_имя_сети>.service → per-host
# nebula-<имя_узла>.service. Без удаления старый юнит продолжил бы работать с тем
# же конфигом — два процесса nebula делили бы один tun-интерфейс и один порт.
if [[ -f /etc/systemd/system/{{OLD_SERVICE_NAME}} && "{{OLD_SERVICE_NAME}}" != "{{SERVICE_NAME}}" ]]; then
    systemctl stop "{{OLD_SERVICE_NAME}}" 2>/dev/null || true
    systemctl disable "{{OLD_SERVICE_NAME}}" 2>/dev/null || true
    rm -f /etc/systemd/system/{{OLD_SERVICE_NAME}}
    log "migration: old unit {{OLD_SERVICE_NAME}} removed"
fi

# 5. Установка: при свежем скачивании — чистое удаление старого.
#    При SKIP_DL бинарники узла не трогаем, конфиг перезаписывается шагом 6.
[[ -n "$NEBULA_DIR" ]] || fail "empty NEBULA_DIR"
mkdir -p "$NEBULA_DIR"
if [[ "$SKIP_DL" == 0 ]]; then
    rm -rf "${NEBULA_DIR:?}"/*
    install -m 0755 "$TMP/nebula" "$TMP/nebula-cert" "$NEBULA_DIR/"
fi

# 6. Новые config/ca/crt/key из источника. inline-узел: config.yaml
#    самодостаточен (сертификаты внутри) → ставится только он, 0600 (ключ внутри).
if [[ "$INLINE_CERTS" == "true" ]]; then
    install -m 0600 "$SRC_DIR/config.yaml" "$NEBULA_DIR/config.yaml"
else
    install -m 0644 "$SRC_DIR/config.yaml" "$NEBULA_DIR/config.yaml"
    install -m 0644 "$SRC_DIR/ca.crt" "$NEBULA_DIR/ca.crt"
    install -m 0600 "$SRC_DIR/{{NODE_NAME}}.crt" "$NEBULA_DIR/{{NODE_NAME}}.crt"
    install -m 0600 "$SRC_DIR/{{NODE_NAME}}.key" "$NEBULA_DIR/{{NODE_NAME}}.key"
fi

# 6b. Владение каталогом узла: процесс nebula работает от пользователя nebula
#     (юнит шагом 7: User=nebula). Файлы установлены от root — вернуть
#     владение, иначе процесс не прочитает свой ключ 0600 и tun не поднимется.
chown -R nebula:nebula "$NEBULA_DIR"
chmod 0700 "$NEBULA_DIR"

# 6.5. Автоматическая ОС-настройка узла-шлюза:
#      ip_forward + автодетект firewall-менеджера (ufw/firewalld/nftables/iptables) + persistence.
#      Файл есть в архиве ТОЛЬКО у узлов с advertised_routes. Идемпотентен.
if [[ -f "$SRC_DIR/gateway-setup.sh" ]]; then
    bash "$SRC_DIR/gateway-setup.sh" || log "WARN gateway OS setup failed (см. вывод выше)"
fi

# 7. Юнит + запуск — единственный источник юнита: этот heredoc
cat > /etc/systemd/system/{{SERVICE_NAME}} <<'SVCEOF'
[Unit]
Description=Nebula overlay networking ({{SERVICE_NAME}})
Wants=network-online.target
After=network-online.target

[Service]
Type=notify
ExecStart={{REMOTE_DIR}}/nebula -config {{REMOTE_DIR}}/config.yaml
ExecReload=/bin/kill -HUP $MAINPID
Restart=always
RestartSec=5

# Non-root: процесс работает от пользователя nebula с минимальными
# capabilities (CAP_NET_ADMIN — tun; CAP_NET_BIND_SERVICE — порты <1024).
User=nebula
Group=nebula
CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_BIND_SERVICE
AmbientCapabilities=CAP_NET_ADMIN CAP_NET_BIND_SERVICE
ProtectSystem=strict
ProtectHome=true
NoNewPrivileges=true
ReadWritePaths={{REMOTE_DIR}}
PrivateTmp=true

[Install]
WantedBy=multi-user.target
SVCEOF
systemctl daemon-reload
systemctl enable "{{SERVICE_NAME}}"
systemctl start "{{SERVICE_NAME}}"

# 8. Итог
log "OK node=$NODE_NAME version=v${NEBULA_VERSION} dir=$NEBULA_DIR service={{SERVICE_NAME}}"
echo "OK $(date -u +%FT%TZ) node=$NODE_NAME" >> /run/nebula-deploy-status