# Узел-шлюз и узлы без SSH

🌐 **Язык:** Русский | [English](gateway-EN.md) · [README](../README.md)

> ОС-настройка шлюза при деплое, сценарий «распаковал → запустил → забыл».

## Узел-шлюз: что происходит автоматически при деплое

При деплое узла с заполненными Advertised Routes на нём выполняется **полная ОС-настройка без ручных действий** (`gateway-setup.sh`, кладётся в архив узла, запускается из `deploy.sh` шагом 6.5 от root):
1. **IP forwarding:** `net.ipv4.ip_forward=1` сразу + persistence через `/etc/sysctl.d/99-nebula-gateway.conf`
2. **Автоопределение firewall-менеджера НА ЦЕЛЕВОМ УЗЛЕ** (порядок: ufw → firewalld → nftables → iptables → предупреждение): скрипт сам определяет, что установлено на узле, и применяет правила того варианта:
   - **ufw:** `ufw route allow in on <dev> out on <wan> from <overlay> to <CIDR>` + `ufw reload`
   - **firewalld (RHEL-семейство):** детект `systemctl is-active firewalld`; правила через нативный `firewall-cmd --direct --passthrough` (MASQUERADE + FORWARD ACCEPT + conntrack established) — хранятся в конфиге firewalld и переживают `firewall-cmd --reload`, конфликта с сырым `nft -f` нет
   - **nftables:** декларативный `/etc/nftables-nebula.conf` (table `nebula_routing`: nat postrouting masquerade + filter forward accept) → `nft -f`
   - **iptables:** `-t nat POSTROUTING MASQUERADE` + `FORWARD` conntrack/accept правила
3. **WAN-интерфейс автодетектится** (default route узла)
4. **Идемпотентность:** повторный деплой не дублирует правила (проверки `ufw status` / `iptables -C` / flush+перезапись nft-таблицы)
5. **Persistence:** systemd oneshot-юнит `nebula-gateway-os.service` (self-install в `/usr/local/sbin/nebula-gateway-os.sh`) — правила переживают перезагрузку

Ограничения: ОС-автоматизация IPv4 (v6 unsafe_routes работают на уровне nebula, ОС-форвардинг v6 настраивается отдельно); направление subnet→overlay (устройство подсети инициирует соединение в overlay) требует дополнительных правил на устройствах подсети — вне scope.

## Узлы без SSH target: архив = полная автоматизация

Узлы без `ssh_target` (их нельзя задеплоить по SSH) получают в архиве `deploy.sh` — сценарий **«распаковал → `sudo bash deploy.sh` → забыл»**. Скрипт:
- определяет режим запуска автоматически: **manual** (файлы рядом со скриптом — пользователь распаковал архив) или **push** (архив в приватном staging-каталоге `/tmp/nebula-stage-<node>/` — scp-ил менеджер); запуск от непривилегированного пользователя даёт понятную ошибку «запустите от root»;
- сам определяет архитектуру узла (`uname -m`) и скачивает бинарники nebula v1.12.0 (пропускает скачивание, если нужная версия уже стоит);
- ставит конфиг в `/etc/nebula-<имя-сети>/` (путь выводится из имени сети; одинаков для всех узлов сети), создаёт и включает `nebula-<имя-сети>.service`;
- если узел — шлюз (advertised_routes заполнены), запускает `gateway-setup.sh`: ip_forward + firewall (ufw/firewalld/nftables/iptables — автодетект на узле) + persistence через `nebula-gateway-os.service`.
