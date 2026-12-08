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

# 3. Остановить и отключить старый сервис (A4) — здесь тунель может умереть, это норма
systemctl stop nebula 2>/dev/null || true
systemctl disable nebula 2>/dev/null || true

# 4. Чистое удаление старого (A5, D3) — guard от пустой переменной
[[ -n "$NEBULA_DIR" ]] || fail "empty NEBULA_DIR"
mkdir -p "$NEBULA_DIR"
rm -rf "${NEBULA_DIR:?}"/*

# 5. Бинарники nebula/nebula-cert v${NEBULA_VERSION} для своей архитектуры (A6)
curl -fsSL --retry 3 --retry-delay 2 \
    "https://github.com/slackhq/nebula/releases/download/v${NEBULA_VERSION}/nebula-${NA}.tar.gz" \
    -o "$TMP/n.tgz"
tar xzf "$TMP/n.tgz" -C "$TMP"
install -m 0755 "$TMP/nebula" "$TMP/nebula-cert" "$NEBULA_DIR/"

# 6. Новые config/ca/crt/key из архива (A6)
install -m 0644 "$TMP/config.yaml" "$NEBULA_DIR/config.yaml"
install -m 0644 "$TMP/ca.crt" "$NEBULA_DIR/ca.crt"
install -m 0600 "$TMP/{{NODE_NAME}}.crt" "$NEBULA_DIR/{{NODE_NAME}}.crt"
install -m 0600 "$TMP/{{NODE_NAME}}.key" "$NEBULA_DIR/{{NODE_NAME}}.key"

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