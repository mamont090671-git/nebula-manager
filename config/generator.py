"""
Config generator for nebula-manager.
Wraps generate_configs.py logic from nebula-config.
"""

import ipaddress
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
TEMPLATE_PATH = TEMPLATE_DIR / "config.yaml"

# Группа-маркер администраторов: узел с этой группой имеет доступ ко всем (any port),
# и все узлы сети принимают от него входящие.
ADMIN_GROUP = "admin"

# Требование пользователя 2026-12-12: все генерируемые сертификаты — ТОЛЬКО version 2.
CERT_VERSION = "2"

# Параллелизм поузловых этапов генерации (подпись сертификатов и упаковка
# архивов). Сигнатура ECDSA и gzip — CPU-bound → пул по числу CPU, потолок 8.
GENERATE_MAX_WORKERS = min(os.cpu_count() or 4, 8)

# ЕДИНСТВЕННЫЙ источник истины о «физических типах» — типы узлов,
# которые НЕ запускают nebula-agent (нет конфига, сертификата, deploy.sh, не деплоятся).
# ТРЕБОВАНИЕ ПОЛЬЗОВАТЕЛЯ: phone НЕ входит в этот набор — телефон запускает Nebula
# (приложение), ему ГЕНЕРИРУЮТСЯ config.yaml + <узел>.crt/.key + ca.crt + tar.gz,
# но он НЕ деплоится по SSH (нет ssh_target) → NO_DEPLOY_TYPES.
# router ИСКЛЮЧЁН из PHYSICAL_TYPES (решение пользователя 2026-12-21): роутер
# (GL.iNet, OpenWrt и т.п.) может запускать nebula-agent — ему генерируются
# конфиг и сертификат наравне с остальными узлами.
# Новый тип добавляется ТОЛЬКО здесь: все фильтры импортируют эти константы.
PHYSICAL_TYPES = frozenset({"printer", "storage", "switch", "router-switch", "access-point"})
# Типы, которые НЕ деплоятся по SSH: PHYSICAL_TYPES + phone (телефон — клиент Nebula).
NO_DEPLOY_TYPES = PHYSICAL_TYPES | {"phone"}

# Требование пользователя 2026-12-13: ВСЕ узлы одной сети имеют ОДИНАКОВЫЙ путь
# деплоя /etc/nebula-<имя_сети>/. Путь выводится из ИМЕНИ СЕТИ, а не из ssh_target.
# ssh_target — только <пользователь>@IP (путь из поля убран по требованию пользователя).


def node_remote_dir(network_name: str) -> str:
    """Деплой-каталог ВСЕХ узлов сети: /etc/nebula-<имя_сети>.

    путь одинаков для всех узлов одной сети и выводится
    из имени сети (не из ssh_target). Используется для pki-путей ({{REMOTE_DIR}})
    и NEBULA_DIR deploy.sh. ЕДИНСТВЕННЫЙ источник истины.
    """
    return f"/etc/nebula-{network_name}"


def run_ca_cmd(
    nebula_cert: str,
    network_name: str,
    ca_dir: Path,
    passphrase: str = "",
    crt_name: str = "ca.crt",
    key_name: str = "ca.key",
) -> subprocess.CompletedProcess:
    """Единственная точка генерации CA: всегда -version 2. Вызывается из api/certs.py и api/config.py.

    crt_name/key_name — имена выходных файлов в ca_dir (для ротации: ca_v2.crt/ca_v2.key).
    """
    cmd = [
        nebula_cert,
        "ca",
        "-name",
        network_name,
        "-version",
        CERT_VERSION,
        "-out-key",
        str(ca_dir / key_name),
        "-out-crt",
        str(ca_dir / crt_name),
    ]
    env = {}
    if passphrase:
        cmd.append("-encrypt")
        env["NEBULA_CA_PASSPHRASE"] = passphrase
    return subprocess.run(cmd, capture_output=True, text=True, timeout=30, env={**os.environ, **env})


def _norm_groups(groups) -> list[str]:
    """groups из мастер-конфига: строка 'a,b' или список -> список имён."""
    if isinstance(groups, str):
        return [g.strip() for g in groups.split(",") if g.strip()]
    if isinstance(groups, list):
        return [str(g).strip() for g in groups if str(g).strip()]
    return []


def _norm_services(services) -> list[dict]:
    """services из мастер-конфига: список {group, ports, proto} -> нормализованный список.
    Каждый сервис = {group: str, ports: str, proto: str}. Битые записи (не dict,
    пустой group) пропускаются. Аналог _norm_groups для сервисов узла.
    """
    out = []
    if not isinstance(services, list):
        return out
    for svc in services:
        if not isinstance(svc, dict):
            continue
        grp = str(svc.get("group", "") or "").strip()
        if not grp:
            continue
        ports = str(svc.get("ports", "any") or "any").strip() or "any"
        proto = str(svc.get("proto", "any") or "any").strip() or "any"
        out.append({"group": grp, "ports": ports, "proto": proto})
    return out


class ConfigGenerator:
    """Генератор конфигов Nebula из templates/config.yaml."""

    def load_template(self) -> str:
        """Загрузить шаблон конфига."""
        if not TEMPLATE_PATH.exists():
            raise FileNotFoundError(f"Template not found: {TEMPLATE_PATH}")
        with open(TEMPLATE_PATH, encoding="utf-8") as f:
            return f.read()

    def build_static_host_map_for_client(self, lighthouses: dict) -> str:
        """Строит static_host_map для клиента."""
        lines = ["static_host_map:"]
        lines.append("  # Внутренний IPv4 маяка: [Публичный_IP:Порт]")
        lines.append("  # Внутренний IPv6 маяка: [Публичный_IP:Порт]")

        for lh_data in lighthouses.values():
            ipv4_raw = lh_data.get("nebula_ip", {}).get("ipv4", "")
            ipv6_raw = lh_data.get("nebula_ip", {}).get("ipv6", "")
            # Сохраняем CIDR-префикс (ip_interface strip-ит его!)
            ipv4 = ipv4_raw.split("/")[0] if ipv4_raw else ""
            ipv6 = ipv6_raw.split("/")[0] if ipv6_raw else ""
            public_ip = lh_data.get("public_ip", "")
            # Пустой порт маяка = «использовать стандартный» (Nebula default 4242,
            # wiki nebula-overlay-network.md:90,155). Без fallback маяк с пустым
            # port выпадал из static_host_map — нарушалось требование «запись для
            # КАЖДОГО lighthouse» (nebula-host-discovery.md:52).
            port = str(lh_data.get("port", "") or "").strip() or "4242"

            if ipv4 and public_ip and port:
                lines.append(f'  "{ipv4}": ["{public_ip}:{port}"]')
            if ipv6 and public_ip and port:
                lines.append(f'  "{ipv6}": ["{public_ip}:{port}"]')

        return "\n".join(lines)

    def build_static_host_map_for_lighthouse(self, lighthouses: dict) -> str:
        """Строит static_host_map для маяка.

        Содержимое идентично клиентскому (маяк — тоже lighthouse и уже включён
        в обход всех); порядок записей в static_host_map семантически не важен.
        """
        return self.build_static_host_map_for_client(lighthouses)

    def build_lighthouse_hosts_for_client(self, lighthouses: dict) -> str:
        """Строит hosts для клиента (список всех маяков)."""
        lines = []
        for lh_data in lighthouses.values():
            ipv6 = lh_data.get("nebula_ip", {}).get("ipv6", "").split("/")[0]
            ipv4 = lh_data.get("nebula_ip", {}).get("ipv4", "").split("/")[0]
            if ipv6:
                lines.append(f'    - "{ipv6}"')
            if ipv4:
                lines.append(f'    - "{ipv4}"')
        return "\n".join(lines)

    def build_relays_servers(self, relay_servers_list: list) -> str | None:
        """Строит relay.relays: секцию из списка relay-серверов.
        Возвращает None если нет relay-серверов — значит закомментировать relays:.
        """
        if not relay_servers_list:
            return None
        lines = []
        for ip in relay_servers_list:
            lines.append(f"    - {ip}")
        return "\n".join(lines)

    def build_inline_ca_block(self, ca_pem: str) -> str | None:
        """Строит pki.ca секцию с inline PEM."""
        if not ca_pem:
            return None
        lines = ["ca: |"]
        for line in ca_pem.split("\n"):
            lines.append(f"  {line}")
        return "\n".join(lines)

    def build_inline_pem_block(self, field: str, pem: str, base_indent: str = "  ") -> str:
        """Секция `field: |` с PEM для секции pki: field на base_indent, строки PEM на base_indent+2.

        Инлайн-режим (inline_certs): pki.ca/cert/key как инлайн PEM вместо путей
        к внешним файлам. PEM strip-ится (без хвостового переноса → пустой строки).
        """
        pem_lines = pem.strip().split("\n")
        body = "\n".join(f"{base_indent}  {ln}" for ln in pem_lines)
        return f"{base_indent}{field}: |\n{body}"

    def build_firewall_rules(self, rules: list) -> str:
        """Строит блок firewall.inbound. Пустой список -> 'inbound: []' (deny all)."""
        if not rules:
            return "  inbound: []"
        lines = ["  inbound:"]
        for rule in rules:
            lines.append(f"    - port: {rule.get('port', 'any')}")
            lines.append(f"      proto: {rule.get('proto', 'any')}")
            if rule.get("group"):
                lines.append(f"      group: {rule['group']}")
            if rule.get("host"):
                lines.append(f"      host: {rule['host']}")
            if rule.get("local_cidr"):
                lines.append(f'      local_cidr: "{rule["local_cidr"]}"')
        return "\n".join(lines)

    def build_inbound_rules_for_node(self, node_data: dict, is_lighthouse: bool, admin_net_lh: bool = False) -> list:
        """Inbound-правила по СЕРВИСНОЙ модели:
        - каждый сервис узла: group: <service.group> -> port <service.ports>;
        - админ-правило group: admin -> any, если admin_access не выключен флагом;
        - local_cidr-правила для объявленных подсетей — по сервис-группам узла
        ГРУППЫ УЗЛА БОЛЬШЕ НЕ генерируют group: g -> any — это фикс «все ко всем»
        (раньше общая группа давала полный реш между узлами).
        """
        rules = []
        services = _norm_services(node_data.get("services", []))
        # 1. Сервисы: каждая сервис-группа открывает свои порты (не узел целиком)
        for svc in services:
            rules.append({"port": svc["ports"], "proto": svc["proto"], "group": svc["group"]})
        # 2. Админ-доступ (отменяется флагом admin_access=false или deny-связью).
        # Для маяка сети админа (admin_net_lh) админ-правило НЕ добавляется: маяк —
        # машина супер-админа, у сети админа к нему доступа нет. Вместо админ-
        # правила — ICMP-правило: пинг маяка разрешён (дока Nebula: минимум
        # inbound-правил для проверки связности — ICMP), доступа к портам нет.
        if node_data.get("admin_access", True) and not admin_net_lh:
            rules.append({"port": "any", "proto": "any", "group": ADMIN_GROUP})
        elif admin_net_lh:
            rules.append({"port": "any", "proto": "icmp", "host": "any"})
        # с v1.10.0 (default_local_cidr_any=false) правила без local_cidr
        # применяются только к собственным overlay-адресам узла; для маршрутизации
        # к подсетям за шлюзом нужны правила с local_cidr. По сервис-группам узла
        for raw in node_data.get("advertised_routes") or []:
            try:
                net = str(ipaddress.ip_network(str(raw), strict=False))
            except ValueError:
                continue
            for svc in services:
                rules.append({"port": "any", "proto": "any", "group": svc["group"], "local_cidr": net})
        # Явный доступ к подсети: группа из subnet_access_group получает полный
        # доступ (any port) ко всем объявленным подсетям шлюза.
        sgroup = str(node_data.get("subnet_access_group", "") or "").strip()
        if sgroup:
            for raw in node_data.get("advertised_routes") or []:
                try:
                    net = str(ipaddress.ip_network(str(raw), strict=False))
                except ValueError:
                    continue
                rules.append({"port": "any", "proto": "any", "group": sgroup, "local_cidr": net})
        return rules

    @staticmethod
    def _effective_pairs(reach: dict | None, link: dict | None) -> list:
        """Объединение портов группового авто-доступа и allow-связи -> [(port, proto)].

        Если любая часть 'any' — одна пара ('any', 'any') (покрывает всё).
        Иначе — объединение (port, proto) с сохранением порядка и дедупликацией.
        """
        parts = []
        if reach:
            parts.append((str(reach.get("ports", "any")), str(reach.get("proto", "any"))))
        if link:
            parts.append((str(link.get("ports", "any") or "any"), str(link.get("proto", "any") or "any")))
        if not parts:
            return []
        if any(p == "any" for p, _ in parts):
            return [("any", "any")]
        seen = set()
        out = []
        for ports, proto in parts:
            for p in ports.split(","):
                p = p.strip()
                if p and (p, proto) not in seen:
                    seen.add((p, proto))
                    out.append((p, proto))
        return out

    def build_inbound_rules_explicit(
        self,
        node_name: str,
        node_data: dict,
        is_lighthouse: bool,
        all_nodes: dict,
        access_links: list,
        admin_net_lh: bool = False,
    ) -> list:
        """Явный режим: у узла есть входящие access_links.

        База — сервисная модель (как build_inbound_rules_for_node): сервисные
        правила group: <service.group> -> port + админ-правило group: admin -> any
        (если admin_access вкл и нет deny-связи от админ-узла).
        Поверх — allow-связи, материализованные в per-node правила
        host: <имя сертификата источника> с портами связи; deny-связи исключают
        источник из per-node правил (Nebula firewall allow-only — вычесть пару из
        группового правила нельзя, поэтому deny только per-node).
        Allow-связь от узла с группой admin НЕ материализуется per-node, если
        групповое admin-правило добавлено (иначе дубль). При admin_access=false
        или deny от админ-узла группового правила нет — такая связь
        материализуется per-node (F5: синхронизация с UI effectiveAccess).
        Маяк СЕТИ АДМИНА (admin_net_lh) не материализует НИКАКИХ per-node правил
        из allow-связей — чёрный ящик: только ICMP-правило (пинг), никаких host-правил.

        + local_cidr-правила для объявленных подсетей — по сервис-группам узла
        """
        # Связи с облаком ('__cloud__') — только визуальные: Nebula firewall между
        # узлами, интернет-доступ через маршрутизацию, поэтому связь облако->узел
        # не превращается в firewall-правило (узел->облако и так не входящая).
        incoming = [
            lnk
            for lnk in access_links
            if str(lnk.get("to", "") or "") == node_name and str(lnk.get("from", "") or "") != "__cloud__"
        ]
        allow_links = {}
        deny_from = set()
        for lnk in incoming:
            src = str(lnk.get("from", "") or "")
            if not src:
                continue
            if lnk.get("action") == "deny":
                deny_from.add(src)
            elif lnk.get("action") == "allow":
                allow_links[src] = lnk

        all_nodes = all_nodes or {}
        services = _norm_services(node_data.get("services", []))
        rules = []
        # 1. Сервисные правила: каждая сервис-группа открывает свои порты
        for svc in services:
            rules.append({"port": svc["ports"], "proto": svc["proto"], "group": svc["group"]})
        # 2. Админ-правило: если admin_access вкл и нет deny-связи от админ-узла
        admin_deny = any(ADMIN_GROUP in _norm_groups(all_nodes.get(src, {}).get("groups", [])) for src in deny_from)
        # Для маяка сети админа (admin_net_lh) админ-правило НЕ добавляется: маяк —
        # машина супер-админа, доступа нет. Вместо админ-правила — ICMP-правило
        # (пинг разрешён; дока Nebula: минимум inbound-правил для связности — ICMP).
        admin_rule_added = node_data.get("admin_access", True) and not admin_deny and not admin_net_lh
        if admin_rule_added:
            rules.append({"port": "any", "proto": "any", "group": ADMIN_GROUP})
        elif admin_net_lh:
            rules.append({"port": "any", "proto": "icmp", "host": "any"})
        # 3. Allow-связи -> per-node правила host: <источник>, минус deny-источники.
        # Источник с группой admin пропускается, ТОЛЬКО если групповое admin-правило
        # добавлено (иначе per-node дубль). При admin_access=false или deny от админ-узла
        # группового правила нет — явная allow-связь от админа материализуется per-node
        # (F5: синхронизация с UI effectiveAccess, иначе панель показывает «доступ
        # разрешён», а конфига для админа нет).
        emitted = set()  # (host, port, proto) — дедупликация правил

        def _emit(host: str, port: str, proto: str):
            key = (host, port, proto)
            if key in emitted:
                return
            emitted.add(key)
            rules.append({"port": port, "proto": proto, "host": host})

        for src, link in allow_links.items():
            # Маяк СЕТИ АДМИНА (admin_net_lh) — чёрный ящик: НИКАКИХ per-node host-
            # правил вообще, только ICMP-правило выше (пинг разрешён, доступа нет).
            # Иначе любая allow-связь от user-узла (без группы admin) материализуется
            # как host: <узел>, port: any, proto: any на машине супер-админа.
            if admin_net_lh:
                continue
            if src == node_name or src in deny_from:
                continue
            src_data = all_nodes.get(src) or {}
            # Админ-связь не материализуется per-node, если покрыта групповым правилом
            # group: admin (иначе per-node дубль).
            if ADMIN_GROUP in _norm_groups(src_data.get("groups", [])) and admin_rule_added:
                continue
            host = src_data.get("name", src)
            for port, proto in self._effective_pairs(None, link):
                _emit(host, port, proto)
        # 4. local_cidr-правила для объявленных подсетей (маршрутизация за шлюзом)
        # по сервис-группам узла
        for raw in node_data.get("advertised_routes") or []:
            try:
                net = str(ipaddress.ip_network(str(raw), strict=False))
            except ValueError:
                continue
            for svc in services:
                rules.append({"port": "any", "proto": "any", "group": svc["group"], "local_cidr": net})
        # Явный доступ к подсети: группа из subnet_access_group получает полный
        # доступ (any port) ко всем объявленным подсетям шлюза.
        sgroup = str(node_data.get("subnet_access_group", "") or "").strip()
        if sgroup:
            for raw in node_data.get("advertised_routes") or []:
                try:
                    net = str(ipaddress.ip_network(str(raw), strict=False))
                except ValueError:
                    continue
                rules.append({"port": "any", "proto": "any", "group": sgroup, "local_cidr": net})
        return rules

    def build_unsafe_routes(self, all_nodes: dict, current_name: str) -> str | None:
        """tun.unsafe_routes для current_name: маршруты ДРУГИХ узлов-шлюзов.
        via = nebula-IP шлюза того же семейства. Готовый блок с ключом или None."""
        entries = []
        for name, data in all_nodes.items():
            if name == current_name:
                continue
            adv = data.get("advertised_routes") or []
            if not adv:
                continue
            nebula = data.get("nebula_ip") or {}
            for raw in adv:
                try:
                    net = ipaddress.ip_network(str(raw), strict=False)
                except ValueError:
                    continue
                via = nebula.get("ipv4") if net.version == 4 else nebula.get("ipv6")
                via = str(via or "").split("/")[0]
                if not via:
                    continue
                entries.append(f'    - route: "{net}"\n      via: {via}')
        if not entries:
            return None
        return "  unsafe_routes:\n" + "\n".join(entries)

    def build_blocklist(self, blocklist: list) -> str:
        """Строит blocklist из конфига (внутри pki:)."""
        if not blocklist:
            return "    # Нет отозванных сертификатов\n"
        lines = ["    blocklist:"]
        for fp in blocklist:
            lines.append(f'      - "{fp}"')
        return "\n".join(lines) + "\n"

    def build_advertise_addrs(self, node_data: dict) -> str | None:
        """Строит lighthouse.advertise_addrs блок из данных узла.

        Возвращает готовый yaml блок или None если список пуст.
        Только для НЕ-lighthouse узлов (lighthouse не анонсирует).
        """
        addrs = node_data.get("advertise_addrs") or []
        if not addrs:
            return None
        lines = ["  advertise_addrs:"]
        for addr in addrs:
            lines.append(f'    - "{addr}"')
        return "\n".join(lines)

    def render_config(
        self,
        template: str,
        node_name: str,
        node_data: dict,
        node_type: str,
        lighthouses: dict,
        relay_servers: list,
        blocklist: list,
        network_dev: str = "nebula-default",
        network_subnet: str = "192.168.10.0/24",
        all_nodes: dict | None = None,
        access_links: list | None = None,
        network_name: str = "default",
        is_admin_network: bool = False,
        routines: int = 4,
        hs_try_interval: str = "100ms",
        hs_retries: int = 10,
        hs_trigger_buffer: int = 64,
        hs_query_buffer: int = 1024,
        output_dir: Path | None = None,
    ) -> str:
        """Единственная функция рендеринга для любого типа узла."""
        is_lighthouse = node_data.get("am_lighthouse", False) or node_type == "lighthouse"
        # Маяк сети админа (сеть != default): в firewall нет админ-правила — машина
        # супер-админа недоступна из сети админа (только пинг). Сеть default не трогаем.
        admin_net_lh = is_lighthouse and is_admin_network
        is_relay = node_data.get("am_relay", False)  # relay может быть и у hosts
        if is_lighthouse:
            static_map = self.build_static_host_map_for_lighthouse(lighthouses)
            # По доке Nebula hosts на lighthouse ДОЛЖЕН быть пустым
            lh_hosts = None
            am_relay_val = str(node_data.get("am_relay", False)).lower()
            am_lighthouse_val = str(node_data.get("am_lighthouse", False)).lower()
            am_aware_val = "true"
            # use_relays: только если node_data явно содержит use_relays=true И есть relay-серверы
            use_relays_val = str(node_data["use_relays"]).lower() if "use_relays" in node_data else "false"
            # Если есть use_relays но нет relay-серверов — отключить
            if use_relays_val == "true" and not relay_servers:
                use_relays_val = "false"
        else:
            # host — am_relay/am_aware из данных узла, не только из lighthouse
            static_map = self.build_static_host_map_for_client(lighthouses)
            lh_hosts = self.build_lighthouse_hosts_for_client(lighthouses)
            am_relay_val = str(node_data.get("am_relay", False)).lower()
            am_lighthouse_val = "false"
            am_aware_val = am_relay_val
            port_val = str(node_data.get("port", "4242"))
            # use_relays из данных узла, fallback на port==0
            if "use_relays" in node_data:
                use_relays_val = str(node_data["use_relays"]).lower()
            else:
                use_relays_val = "true" if port_val == "0" else "false"

        relays_val = self.build_relays_servers(relay_servers) if not is_relay else None
        listen_host = "::"

        # Порт: если у узла пустой порт и есть public_ip — берём порт маяка, иначе — свой или дефолт
        lighthouse_port = ""
        for lh_data in lighthouses.values():
            lighthouse_port = lh_data.get("port", "")
            if lighthouse_port:
                break

        node_port = node_data.get("port")
        public_ip = node_data.get("public_ip", "")
        # локальная переменная не затеняет одноимённый параметр render_config
        effective_type = node_data.get("_node_type", "host")
        # PHYSICAL_TYPES — единый источник; типы без nebula-agent получают порт 0
        is_physical = effective_type in PHYSICAL_TYPES

        # Порт: если узел — физический тип → 0; если есть public_ip и нет своего порта → берём от маяка
        if is_physical:
            listen_port = "0"
        elif not node_port and public_ip and lighthouse_port:
            listen_port = lighthouse_port
        else:
            listen_port = str(node_port or "4242")

        # Заменяем плейсхолдеры
        result = template
        # inline_certs: pki.ca/cert/key инлайн PEM-блоками вместо путей к
        # внешним файлам. PEM читаются из output_dir (сертификаты уже подписаны
        # generate_host_certs до рендера). Замена сырых строк шаблона — до подстановки
        # {{REMOTE_DIR}}/{{HOST_NAME}} (инлайн-блоки этих плейсхолдеров не содержат).
        if node_data.get("inline_certs", False):
            if output_dir is None:
                raise ValueError("inline_certs требует output_dir (источник PEM-сертификатов)")
            _ca_crt = output_dir / "ca" / "ca.crt"
            _cert_crt = output_dir / node_name / f"{node_name}.crt"
            _key_file = output_dir / node_name / f"{node_name}.key"
            for _p in (_ca_crt, _cert_crt, _key_file):
                if not _p.is_file():
                    raise ValueError(f"inline_certs: нет файла сертификата: {_p}")
            result = result.replace(
                '  ca: "{{REMOTE_DIR}}/ca.crt"',
                self.build_inline_pem_block("ca", _ca_crt.read_text(encoding="utf-8")),
            )
            result = result.replace(
                '  cert: "{{REMOTE_DIR}}/{{HOST_NAME}}.crt"',
                self.build_inline_pem_block("cert", _cert_crt.read_text(encoding="utf-8")),
            )
            result = result.replace(
                '  key: "{{REMOTE_DIR}}/{{HOST_NAME}}.key"',
                self.build_inline_pem_block("key", _key_file.read_text(encoding="utf-8")),
            )
        result = result.replace("{{REMOTE_DIR}}", node_remote_dir(network_name))
        result = result.replace("{{HOST_NAME}}", node_name)
        result = result.replace("# STATIC_HOST_MAP", static_map or "# Нет static_host_map")
        result = result.replace("      # LHM", lh_hosts or "      # Нет других маяков")
        result = result.replace("{{AM_RELAY}}", am_relay_val)
        result = result.replace("{{AM_LIGHTHOUSE}}", am_lighthouse_val)
        result = result.replace("{{AM_AWARE}}", am_aware_val)
        result = result.replace("{{USE_RELAYS}}", use_relays_val)
        if relays_val is None:
            result = result.replace("  relays:\n    # RELAYS\n", "  #relays:\n")
        else:
            result = result.replace("    # RELAYS", relays_val)
        result = result.replace("{{LISTEN_HOST}}", listen_host)
        result = result.replace("{{LISTEN_PORT}}", listen_port)
        # FIREWALL_INBOUND: явный режим, если у узла есть входящие access_links
        _incoming_access = [lnk for lnk in (access_links or []) if str(lnk.get("to", "") or "") == node_name]
        if _incoming_access:
            fw_rules = self.build_inbound_rules_explicit(
                node_name, node_data, is_lighthouse, all_nodes or {}, access_links or [], admin_net_lh
            )
        else:
            fw_rules = self.build_inbound_rules_for_node(node_data, is_lighthouse, admin_net_lh)
        result = result.replace("  # FIREWALL_INBOUND", self.build_firewall_rules(fw_rules))
        result = result.replace("{{NETWORK_DEV}}", network_dev)
        result = result.replace("{{NETWORK_SUBNET}}", network_subnet)
        # routines: валидация + замена плейсхолдера
        if not isinstance(routines, int) or routines < 1 or routines > 8:
            raise ValueError(f"routines должен быть целым числом 1-8, получено: {routines}")
        result = result.replace("{{ROUTINES}}", str(routines))
        # handshakes: валидация + замена плейсхолдеров
        import re as _re

        if not _re.match(r"^\d+(ms|s|m)$", str(hs_try_interval)):
            raise ValueError(f"handshakes.try_interval: формат числа+единицы (ms/s/m), получено: {hs_try_interval}")
        if not isinstance(hs_retries, int) or hs_retries < 1 or hs_retries > 100:
            raise ValueError(f"handshakes.retries: целое 1-100, получено: {hs_retries}")
        if not isinstance(hs_trigger_buffer, int) or hs_trigger_buffer < 1 or hs_trigger_buffer > 65536:
            raise ValueError(f"handshakes.trigger_buffer: целое 1-65536, получено: {hs_trigger_buffer}")
        if not isinstance(hs_query_buffer, int) or hs_query_buffer < 1 or hs_query_buffer > 65536:
            raise ValueError(f"handshakes.query_buffer: целое 1-65536, получено: {hs_query_buffer}")
        result = result.replace("{{HS_TRY_INTERVAL}}", str(hs_try_interval))
        result = result.replace("{{HS_RETRIES}}", str(hs_retries))
        result = result.replace("{{HS_TRIGGER_BUFFER}}", str(hs_trigger_buffer))
        result = result.replace("{{HS_QUERY_BUFFER}}", str(hs_query_buffer))
        # unsafe_routes: маршруты ДРУГИХ узлов-шлюзов; пусто -> ключ закомментирован
        unsafe_routes_val = self.build_unsafe_routes(all_nodes or {}, node_name)
        result = result.replace("  # UNSAFE_ROUTES", unsafe_routes_val or "  #unsafe_routes:")
        # advertise_addrs: только для НЕ-lighthouse узлов
        adv_addrs_val = self.build_advertise_addrs(node_data) if not is_lighthouse else None
        result = result.replace("  # ADVERTISE_ADDRS", adv_addrs_val or "")
        result = result.replace("# {{INITIATING_VERSION}}", "initiating_version: 2")

        # Blocklist
        blocklist_text = self.build_blocklist(blocklist)
        result = result.replace("  # blocklist-placeholder:\n", blocklist_text)

        return result

    def generate_host_certs(
        self,
        config: dict,
        passphrase: str = "",
        output_dir=None,
        find_nebula_cert=None,
        output_dir_cls=None,
        ca_crt_name: str = "ca.crt",
        ca_key_name: str = "ca.key",
        suffix: str = "",
    ) -> dict:
        """Подписывает сертификаты для всех узлов.

        Возвращает: {"success": [nodes], "failed": [(node, error)]}

        ca_crt_name/ca_key_name — имена файлов CA в output/ca/ (для ротации: ca_v2.crt/ca_v2.key).
        suffix — суффикс для выходных файлов хостов (для ротации: ".v2" → {node}.crt.v2).
        """
        from pathlib import Path as _Path

        if output_dir_cls is None:
            raise RuntimeError("output_dir_cls must be provided")

        lighthouses = config.get("lighthouse", {})
        hosts = config.get("hosts", {})
        all_nodes = {**lighthouses, **hosts}

        if output_dir is None:
            output_dir = output_dir_cls("output")
        ca_crt = output_dir / "ca" / ca_crt_name
        if not ca_crt.exists():
            raise RuntimeError(f"CA not found: {ca_crt_name}. Generate CA first.")

        if find_nebula_cert is None:
            raise RuntimeError("find_nebula_cert not provided")
        nebula_cert = find_nebula_cert()
        if not nebula_cert:
            raise RuntimeError("nebula-cert not found")

        ca_key = output_dir / "ca" / ca_key_name
        env = {}
        if ca_key.exists():
            with open(ca_key) as f:
                first_line = f.readline().strip()
            if "ENCRYPTED" in first_line:
                if not passphrase:
                    passphrase = os.environ.get("NEBULA_CA_PASSPHRASE", "")
                if not passphrase:
                    raise RuntimeError("CA key is encrypted. Pass 'passphrase' or set NEBULA_CA_PASSPHRASE.")
                env["NEBULA_CA_PASSPHRASE"] = passphrase

        in_pub = config.get("in_pub", "") or None
        results = {"success": [], "failed": []}

        def _sign_node(node_name, node_data):
            # Подпись одного узла. Читает только разделяемые значения только для
            # чтения (ca_crt, ca_key, env, in_pub, nebula_cert, output_dir, suffix);
            # пишет только в свой каталог output/<узел>. Потокобезопасно.
            node_type = node_data.get("_node_type", "host")
            # PHYSICAL_TYPES — типы без nebula-agent → пропускаем
            if node_type in PHYSICAL_TYPES:
                return node_name, "skip", None

            ipv4 = node_data.get("nebula_ip", {}).get("ipv4", "")
            ipv6 = node_data.get("nebula_ip", {}).get("ipv6", "")
            if not ipv4 and not ipv6:
                return node_name, "failed", "no nebula_ip"
            networks = []
            if ipv4:
                networks.append(f"{ipv4}" if "/" in ipv4 else f"{ipv4}/24")
            if ipv6:
                # Strip any existing CIDR and validate
                addr = ipv6.split("/")[0]
                # Validate IPv6 — reject corrupted addresses (e.g. from old buggy code)
                try:
                    import ipaddress as _ipaddr

                    _ipaddr.IPv6Address(addr)
                except ValueError:
                    return node_name, "failed", f"invalid IPv6 '{ipv6}' — regenerate config"
                networks.append(f"{addr}/64")
            networks_str = ",".join(networks)
            groups = node_data.get("groups", "home")
            if isinstance(groups, list):
                groups = ",".join(groups)
            cert_name = node_data.get("name", node_name)
            node_dir = output_dir / node_name
            node_dir.mkdir(parents=True, exist_ok=True)
            # Удаляем старые файлы только если suffix пустой (обычная генерация)
            # Для ротации (suffix=".v2") старые файлы не трогаем
            if not suffix:
                for ext in (".crt", ".key"):
                    old = node_dir / f"{node_name}{ext}"
                    if old.exists():
                        old.unlink()
            cmd = [
                nebula_cert,
                "sign",
                "-name",
                cert_name,
                "-networks",
                networks_str,
                "-groups",
                groups,
                "-ca-crt",
                str(ca_crt),
                "-ca-key",
                str(ca_key),
            ]
            # сертификат via-узла ОБЯЗАН нести свои подсети в unsafeNetworks,
            # иначе Nebula молча отказывается маршрутизировать через него
            adv = node_data.get("advertised_routes") or []
            if adv:
                nets = []
                for raw in adv:
                    try:
                        nets.append(str(ipaddress.ip_network(str(raw), strict=False)))
                    except ValueError:
                        continue
                if nets:
                    cmd.extend(["-unsafe-networks", ",".join(nets)])
            if in_pub:
                in_pub_path = output_dir / in_pub if not in_pub.startswith("/") else _Path(in_pub)
                if in_pub_path.exists():
                    cmd.extend(["-in-pub", in_pub])
            cmd.extend(
                [
                    "-out-crt",
                    str(node_dir / f"{node_name}.crt{suffix}"),
                    "-out-key",
                    str(node_dir / f"{node_name}.key{suffix}"),
                ]
            )

            try:
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env={**os.environ, **env})
                if result.returncode == 0:
                    return node_name, "ok", None
                return node_name, "failed", result.stderr[:200]
            except subprocess.TimeoutExpired:
                return node_name, "failed", "timeout"
            except Exception as e:
                return node_name, "failed", str(e)

        # Параллельная подпись: pool.map сохраняет порядок узлов, результаты
        # собираются в главном потоке (гонок на results нет). Сигнатура —
        # subprocess (освобождает GIL), конкурентное чтение ca_key безопасно.
        with ThreadPoolExecutor(max_workers=GENERATE_MAX_WORKERS) as pool:
            for node_name, outcome, detail in pool.map(_sign_node, all_nodes.keys(), all_nodes.values()):
                if outcome == "ok":
                    results["success"].append(node_name)
                elif outcome == "failed":
                    results["failed"].append((node_name, detail))

        return results
