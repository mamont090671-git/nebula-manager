#!/bin/bash
# Deploy script for {{NODE_NAME}}
set -e

REMOTE="{{SSH_TARGET}}"
REMOTE_DIR="{{REMOTE_DIR}}"
NEBULA_VERSION="1.12.0"

# Detect remote architecture
ARCH=$(ssh -o StrictHostKeyChecking=accept-new "$REMOTE" "uname -m")
case "$ARCH" in
    x86_64)   NEBULA_ARCH="linux-amd64" ;;
    aarch64)  NEBULA_ARCH="linux-arm64" ;;
    armv7l)   NEBULA_ARCH="linux-arm-7" ;;
    armv6l)   NEBULA_ARCH="linux-arm-6" ;;
    armv5l)   NEBULA_ARCH="linux-arm-5" ;;
    i686|i386) NEBULA_ARCH="linux-386" ;;
    loongarch64) NEBULA_ARCH="linux-loong64" ;;
    *) echo "ERROR: unsupported arch $ARCH"; exit 1 ;;
esac

# Install nebula binary if missing
if ! ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \
    "test -f '$REMOTE_DIR'/nebula && test -f '$REMOTE_DIR'/nebula-cert"; then
    ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \
        "curl -L -o /tmp/nebula.tgz \
         https://github.com/slackhq/nebula/releases/download/v${NEBULA_VERSION}/nebula-${NEBULA_ARCH}.tar.gz"
    ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \
        "tar -xzf /tmp/nebula.tgz -C '$REMOTE_DIR'/ && rm /tmp/nebula.tgz"
fi

# SCP files
scp -o StrictHostKeyChecking=accept-new \
    config.yaml ca.crt {{CERT_NAME}}.crt {{CERT_NAME}}.key \
    "$REMOTE":"${REMOTE_DIR}/"

# Create systemd service
ssh -o StrictHostKeyChecking=accept-new "$REMOTE" "cat > /etc/systemd/system/nebula.service << 'SVCEOF'
[Unit]
Description=Nebula VPN
After=network-online.target

[Service]
ExecStart={{REMOTE_DIR}}/nebula -config {{REMOTE_DIR}}/config.yaml
ExecReload=/bin/kill -HUP $MAINPID
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
SVCEOF"

ssh -o StrictHostKeyChecking=accept-new "$REMOTE" \
    "systemctl daemon-reload && systemctl enable nebula && systemctl restart nebula"

echo "Deployed to $REMOTE"
