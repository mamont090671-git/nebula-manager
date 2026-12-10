#!/usr/bin/env bash
# nebula-manager: автоматическая ОС-настройка узла-шлюза {{NODE_NAME}}.
# Генерируется автоматически при генерации конфигов. Не редактировать вручную.
#
# Делает ВСЁ без ручных действий пользователя:
#   1. net.ipv4.ip_forward=1 (сразу + persistence через /etc/sysctl.d/)
#   2. АВТООПРЕДЕЛЕНИЕ firewall-менеджера на целевом узле (ufw → firewalld → nft → iptables)
#   3. Идемпотентные правила маршрутизации для advertised routes
#   4. Persistence: systemd oneshot-юнит nebula-gateway-os.service (переживает перезагрузку)
set -uo pipefail

NEBULA_DEV="{{NEBULA_DEV}}"
OVERLAY_SUBNET="{{OVERLAY_SUBNET}}"
ADVERTISED_ROUTES=({{ADVERTISED_ROUTES}})

log() { echo "$(date -u +%FT%TZ) gateway-os: $*"; }

# ── 1. IP forwarding: сразу + persistence (drop-in, идемпотентная перезапись) ──
if [[ -w /proc/sys/net/ipv4/ip_forward ]]; then
    sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || log "WARN: sysctl -w ip_forward failed"
else
    log "WARN: /proc/sys/net/ipv4/ip_forward не доступен (не root?)"
fi
if [[ -d /etc/sysctl.d ]]; then
    printf 'net.ipv4.ip_forward = 1\n' > /etc/sysctl.d/99-nebula-gateway.conf
    sysctl --system >/dev/null 2>&1 || true
fi

# ── 2. WAN-интерфейс: АВТОДЕТЕКТ на целевом узле (default route) ──
WAN_IF="$(ip -4 route show default 2>/dev/null | awk '{print $5; exit}' || true)"
if [[ -z "$WAN_IF" ]]; then
    log "WARN: default route не найден — WAN-интерфейс не определён, правила firewall пропущены"
fi

# ── 3. АВТООПРЕДЕЛЕНИЕ firewall-менеджера (порядок: ufw → firewalld → nft → iptables) ──
MODE=none
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q 'Status: active'; then
    MODE=ufw
elif systemctl is-active firewalld >/dev/null 2>&1 && command -v firewall-cmd >/dev/null 2>&1; then
    # RHEL-семейство (AlmaLinux/Rocky/CentOS/Fedora): firewalld работает поверх
    # nftables/iptables — используем его нативные примитивы (зоны, policies,
    # masquerade), а не прямое вмешательство через nft -f, чтобы не конфликтовать
    # при firewall-cmd --reload.
    MODE=firewalld
elif command -v nft >/dev/null 2>&1 && nft list ruleset >/dev/null 2>&1; then
    MODE=nft
elif command -v iptables >/dev/null 2>&1 && iptables -S >/dev/null 2>&1; then
    MODE=iptables
fi
log "firewall manager: $MODE (wan: ${WAN_IF:-?}, dev: $NEBULA_DEV, overlay: $OVERLAY_SUBNET)"

# ── 4. Правила по режиму — идемпотентно ──
case "$MODE" in
  ufw)
    for CIDR in "${ADVERTISED_ROUTES[@]}"; do
        # Идемпотентность: правило добавляется только если его ещё нет в status
        if ! ufw status 2>/dev/null | grep -qF "$CIDR"; then
            if [[ -n "$WAN_IF" ]]; then
                ufw route allow in on "$NEBULA_DEV" out on "$WAN_IF" from "$OVERLAY_SUBNET" to "$CIDR" >/dev/null 2>&1 \
                    && log "ufw route allow: $OVERLAY_SUBNET -> $CIDR (out $WAN_IF)" \
                    || log "WARN: ufw route allow failed: $CIDR"
            else
                ufw route allow in on "$NEBULA_DEV" from "$OVERLAY_SUBNET" to "$CIDR" >/dev/null 2>&1 \
                    && log "ufw route allow (без out): $OVERLAY_SUBNET -> $CIDR" \
                    || log "WARN: ufw route allow failed: $CIDR"
            fi
        fi
    done
    ufw reload >/dev/null 2>&1 || true
    ;;
  firewalld)
    # RHEL-семейство (AlmaLinux/Rocky/CentOS/Fedora): firewalld управляет ядром
    # поверх nftables/iptables. Используем ЕГО нативный механизм --direct:
    # правила хранятся в конфиге firewalld и переживают firewall-cmd --reload
    # (в отличие от сырого nft -f, который firewalld затирает при перезагрузке).
    # Семантика идентична iptables-ветке: MASQUERADE + FORWARD ACCEPT для
    # overlay->advertised CIDR, плюс conntrack established. Идемпотентно через -C.
    for CIDR in "${ADVERTISED_ROUTES[@]}"; do
        # MASQUERADE: nat POSTROUTING
        if ! firewall-cmd --direct --passthrough ipv4 -t nat -C POSTROUTING -s "$OVERLAY_SUBNET" -d "$CIDR" -j MASQUERADE >/dev/null 2>&1; then
            firewall-cmd --permanent --direct --passthrough ipv4 -t nat -A POSTROUTING -s "$OVERLAY_SUBNET" -d "$CIDR" -j MASQUERADE >/dev/null 2>&1 \
                && log "firewalld direct MASQUERADE: $OVERLAY_SUBNET -> $CIDR" \
                || log "WARN: firewalld direct MASQUERADE failed: $CIDR"
        fi
        # FORWARD ACCEPT: filter FORWARD
        if ! firewall-cmd --direct --passthrough ipv4 -t filter -C FORWARD -i "$NEBULA_DEV" -s "$OVERLAY_SUBNET" -d "$CIDR" -j ACCEPT >/dev/null 2>&1; then
            if [[ -n "$WAN_IF" ]]; then
                firewall-cmd --permanent --direct --passthrough ipv4 -t filter -I FORWARD -i "$NEBULA_DEV" -o "$WAN_IF" -s "$OVERLAY_SUBNET" -d "$CIDR" -j ACCEPT >/dev/null 2>&1 \
                    && log "firewalld direct FORWARD: $NEBULA_DEV -> $WAN_IF $CIDR" \
                    || log "WARN: firewalld direct FORWARD failed: $CIDR"
            else
                firewall-cmd --permanent --direct --passthrough ipv4 -t filter -I FORWARD -i "$NEBULA_DEV" -s "$OVERLAY_SUBNET" -d "$CIDR" -j ACCEPT >/dev/null 2>&1 \
                    && log "firewalld direct FORWARD (без oif): $CIDR" \
                    || log "WARN: firewalld direct FORWARD failed: $CIDR"
            fi
        fi
    done
    # conntrack ESTABLISHED/RELATED в FORWARD (обратный трафик)
    if ! firewall-cmd --direct --passthrough ipv4 -t filter -C FORWARD -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT >/dev/null 2>&1; then
        firewall-cmd --permanent --direct --passthrough ipv4 -t filter -I FORWARD -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT >/dev/null 2>&1 \
            && log "firewalld direct FORWARD: conntrack established ACCEPT" \
            || log "WARN: firewalld direct FORWARD conntrack failed"
    fi
    # Применить permanent -> runtime
    firewall-cmd --reload >/dev/null 2>&1 || log "WARN: firewall-cmd --reload failed"
    ;;
  nft)
    # Декларативный файл: переписывается ЦЕЛИКОМ каждый запуск → идемпотентно.
    # Перед загрузкой flush существующей таблицы (иначе дубли правил при накоплении).
    NFT_FILE=/etc/nftables-nebula.conf
    {
        echo "table ip nebula_routing {"
        echo "  chain postrouting {"
        echo "    type nat hook postrouting priority srcnat; policy accept;"
        for CIDR in "${ADVERTISED_ROUTES[@]}"; do
            echo "    ip saddr $OVERLAY_SUBNET ip daddr $CIDR counter masquerade"
        done
        echo "  }"
        echo "  chain forward {"
        echo "    type filter hook forward priority filter; policy accept;"
        echo "    ct state related,established counter accept"
        if [[ -n "$WAN_IF" ]]; then
            for CIDR in "${ADVERTISED_ROUTES[@]}"; do
                echo "    iifname $NEBULA_DEV oifname $WAN_IF ip saddr $OVERLAY_SUBNET ip daddr $CIDR counter accept"
            done
        else
            for CIDR in "${ADVERTISED_ROUTES[@]}"; do
                echo "    iifname $NEBULA_DEV ip saddr $OVERLAY_SUBNET ip daddr $CIDR counter accept"
            done
        fi
        echo "  }"
        echo "}"
    } > "$NFT_FILE"
    if nft list table ip nebula_routing >/dev/null 2>&1; then
        nft flush table ip nebula_routing >/dev/null 2>&1 || log "WARN: nft flush failed"
    fi
    if nft -f "$NFT_FILE" 2>/dev/null; then
        log "nft: таблица nebula_routing загружена ($NFT_FILE)"
    else
        log "WARN: nft -f $NFT_FILE failed"
    fi
    ;;
  iptables)
    # Идемпотентность: каждое правило проверяется через iptables -C перед добавлением.
    for CIDR in "${ADVERTISED_ROUTES[@]}"; do
        if ! iptables -t nat -C POSTROUTING -s "$OVERLAY_SUBNET" -d "$CIDR" -j MASQUERADE 2>/dev/null; then
            iptables -t nat -A POSTROUTING -s "$OVERLAY_SUBNET" -d "$CIDR" -j MASQUERADE >/dev/null 2>&1 \
                && log "iptables MASQUERADE: $OVERLAY_SUBNET -> $CIDR" \
                || log "WARN: iptables MASQUERADE failed: $CIDR"
        fi
    done
    if ! iptables -C FORWARD -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT 2>/dev/null; then
        iptables -I FORWARD 1 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT >/dev/null 2>&1 \
            && log "iptables FORWARD: conntrack established ACCEPT" \
            || log "WARN: iptables FORWARD conntrack failed"
    fi
    for CIDR in "${ADVERTISED_ROUTES[@]}"; do
        if ! iptables -C FORWARD -i "$NEBULA_DEV" -s "$OVERLAY_SUBNET" -d "$CIDR" -j ACCEPT 2>/dev/null; then
            if [[ -n "$WAN_IF" ]]; then
                iptables -I FORWARD 2 -i "$NEBULA_DEV" -o "$WAN_IF" -s "$OVERLAY_SUBNET" -d "$CIDR" -j ACCEPT >/dev/null 2>&1 \
                    && log "iptables FORWARD: $NEBULA_DEV -> $WAN_IF $CIDR" \
                    || log "WARN: iptables FORWARD failed: $CIDR"
            else
                iptables -I FORWARD 2 -i "$NEBULA_DEV" -s "$OVERLAY_SUBNET" -d "$CIDR" -j ACCEPT >/dev/null 2>&1 \
                    && log "iptables FORWARD (без oif): $CIDR" \
                    || log "WARN: iptables FORWARD failed: $CIDR"
            fi
        fi
    done
    ;;
  none)
    log "WARN: firewall-менеджер не обнаружен — forwarding включён, правила firewall не применены"
    ;;
esac

# ── 5. Persistence (D8): self-install + systemd oneshot-юнит ──
# Скрипт копирует себя в /usr/local/sbin и ставит oneshot-юнит, выполняющий его
# при каждой загрузке (After=network-online). Юнит идемпотентен: все шаги
# выше безопасны при повторном выполнении.
if [[ "$(id -u)" -eq 0 ]]; then
    install -m 0755 "$0" /usr/local/sbin/nebula-gateway-os.sh 2>/dev/null \
        && log "installed /usr/local/sbin/nebula-gateway-os.sh" \
        || log "WARN: self-install failed"
    cat > /etc/systemd/system/nebula-gateway-os.service <<'SVCEOF'
[Unit]
Description=Nebula gateway OS setup (ip_forward + firewall rules)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/nebula-gateway-os.sh
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
SVCEOF
    systemctl daemon-reload >/dev/null 2>&1 || true
    systemctl enable nebula-gateway-os.service >/dev/null 2>&1 \
        && log "enabled nebula-gateway-os.service" \
        || log "WARN: enable nebula-gateway-os.service failed"
else
    log "WARN: не root — persistence-юнит не установлен"
fi

log "OK gateway OS setup complete (node={{NODE_NAME}})"