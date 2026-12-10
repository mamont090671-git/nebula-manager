#!/bin/bash
# nebula-deploy — исполняется ЛОКАЛЬНО на узле, fire-and-forget (D4).
# Генерируется nebula-manager для узла {{NODE_NAME}}. Не редактировать вручную.
set -e
trap '' HUP PIPE                                   # обрыв SSH не убьёт
exec >>/var/log/nebula-deploy.log 2>&1 </dev/null   # вывод в лог, stdin закрыт

NODE_NAME="{{NODE_NAME}}"
NEBULA_DIR="{{REMOTE_DIR}}"
NEBULA_VERSION="{{NEBULA_VERSION}}"
ARCHIVE="/tmp/nebula-{{NODE_NAME}}.tar.gz"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

log() { echo "$(date -u +%FT%TZ) $*"; }
fail() { log "FAIL node=$NODE_NAME: $*"; exit 1; }
trap 'log "FAIL node=$NODE_NAME rc=$?"' ERR

# 1. Архитектура узла — ЛОКАЛЬНО (A6)
ARCH=$(uname -m)
case "$ARCH" in
    x86_64)     NA=linux-amd64 ;;
    aarch64)    NA=linux-arm64 ;;
    armv7l)     NA=linux-arm-7 ;;
    armv6l)     NA=linux-arm-6 ;;
    armv5l)     NA=linux-arm-5 ;;
    i686|i386)  NA=linux-386 ;;
    loongarch64) NA=linux-loong64 ;;
    *) fail "unsupported arch $ARCH" ;;
esac

# 2. Распаковать архив во временную папку (A3)
[[ -f "$ARCHIVE" ]] || fail "archive not found: $ARCHIVE"
tar xzf "$ARCHIVE" -C "$TMP"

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

# 4. Остановить и отключить старый сервис (A4) — здесь тунель может умереть, это норма
systemctl stop nebula 2>/dev/null || true
systemctl disable nebula 2>/dev/null || true

# 5. Установка (A5, D3): при свежем скачивании — чистое удаление старого.
#    При SKIP_DL бинарники узла не трогаем, конфиг перезаписывается шагом 6.
[[ -n "$NEBULA_DIR" ]] || fail "empty NEBULA_DIR"
mkdir -p "$NEBULA_DIR"
if [[ "$SKIP_DL" == 0 ]]; then
    rm -rf "${NEBULA_DIR:?}"/*
    install -m 0755 "$TMP/nebula" "$TMP/nebula-cert" "$NEBULA_DIR/"
fi

# 6. Новые config/ca/crt/key из архива (A6)
install -m 0644 "$TMP/config.yaml" "$NEBULA_DIR/config.yaml"
install -m 0644 "$TMP/ca.crt" "$NEBULA_DIR/ca.crt"
install -m 0600 "$TMP/{{NODE_NAME}}.crt" "$NEBULA_DIR/{{NODE_NAME}}.crt"
install -m 0600 "$TMP/{{NODE_NAME}}.key" "$NEBULA_DIR/{{NODE_NAME}}.key"

# 6.5. Автоматическая ОС-настройка узла-шлюза (Фаза 7 unsafe_routes):
#      ip_forward + автодетект firewall-менеджера (ufw/nftables/iptables) + persistence.
#      Файл есть в архиве ТОЛЬКО у узлов с advertised_routes. Идемпотентен.
if [[ -f "$TMP/gateway-setup.sh" ]]; then
    bash "$TMP/gateway-setup.sh" || log "WARN gateway OS setup failed (см. вывод выше)"
fi

# 7. Юнит + запуск (A7) — содержимое как templates/nebula.service
cat > /etc/systemd/system/nebula.service <<'SVCEOF'
[Unit]
Description=Nebula overlay networking
Wants=network-online.target
After=network-online.target

[Service]
Type=notify
ExecStart={{REMOTE_DIR}}/nebula -config {{REMOTE_DIR}}/config.yaml
ExecReload=/bin/kill -HUP $MAINPID
Restart=always
RestartSec=5

# Hardening
User=root
AmbientCapabilities=CAP_NET_ADMIN CAP_NET_RAW CAP_NET_BIND_SERVICE
ProtectSystem=strict
ProtectHome=true
NoNewPrivileges=true
ReadWritePaths={{REMOTE_DIR}}
PrivateTmp=true

[Install]
WantedBy=multi-user.target
SVCEOF
systemctl daemon-reload
systemctl enable nebula
systemctl start nebula

# 8. Итог (A8)
log "OK node=$NODE_NAME version=v${NEBULA_VERSION} dir=$NEBULA_DIR"
echo "OK $(date -u +%FT%TZ) node=$NODE_NAME" >> /run/nebula-deploy-status