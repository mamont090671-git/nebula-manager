"""
IP address allocator for nebula-manager.

Computes IPv4 and IPv6 from ip_suffix using the first lighthouse as reference.
Example:
    lighthouse IPv4: 192.168.10.100/24, suffix=101
    → node IPv4: 192.168.10.101/24

    lighthouse IPv6: fd00:1234:5678:a::100/64, suffix=101
    → node IPv6: fd00:1234:5678:a::101/64
"""

import ipaddress


def _extract_prefix_ipv4(cidr: str) -> tuple[ipaddress.IPv4Network, int]:
    """Разбирает CIDR в (сеть, префикс-длина). Если CIDR нет — по умолчанию /24."""
    if "/" not in cidr:
        cidr = f"{cidr}/24"
    net = ipaddress.IPv4Network(cidr, strict=False)
    return net, net.prefixlen


def _replace_last_octet_ipv4(network: ipaddress.IPv4Network, suffix: int) -> str:
    """Заменяет последний октет IPv4 на suffix, возвращает CIDR-строку."""
    base = network.network_address
    parts = str(base).split(".")
    new_addr = ipaddress.IPv4Address(f"{parts[0]}.{parts[1]}.{parts[2]}.{suffix}")
    return f"{new_addr}/{network.prefixlen}"


def _extract_prefix_ipv6(cidr: str) -> tuple[ipaddress.IPv6Network, int]:
    """Разбирает CIDR в (сеть, префикс-длина). Если CIDR нет — по умолчанию /64."""
    if "/" not in cidr:
        cidr = f"{cidr}/64"
    net = ipaddress.IPv6Network(cidr, strict=False)
    return net, net.prefixlen


def _expand_compressed(compressed: str) -> list[str]:
    """Разворачивает свёрнутый IPv6-адрес в 8 групп (string-уровень, без потери вида)."""
    head, sep, tail = compressed.partition("::")
    left = head.split(":") if head else []
    right = tail.split(":") if tail else []
    missing = 8 - len(left) - len(right)
    return left + ["0"] * missing + right


def _replace_last_segment_ipv6(network: ipaddress.IPv6Network, suffix: int) -> str:
    """Заменяет последний сегмент сетевого префикса на десятичный suffix.

    IPv6: fd00:1234:5678:a::100/64 → fd00:1234:5678:a::101/64
    suffix сохраняется в десятичном виде (не hex).

    Развёртывание в 8 групп — через string-парсинг свёрнутой формы,
    независимо от числа нулевых групп (чинит fd00::/64 → fd00::::101).
    """
    net_segments = network.prefixlen // 16
    groups = _expand_compressed(str(network.network_address))
    head = ":".join(groups[:net_segments])
    return f"{head}::{suffix}/{network.prefixlen}"


def _find_first_lighthouse(lighthouses: dict, hosts: dict):
    """Находит первый lighthouse с валидным nebula_ip."""
    for name, data in lighthouses.items():
        nebula_ip = data.get("nebula_ip") or {}
        if nebula_ip.get("ipv4") or nebula_ip.get("ipv6"):
            return name, data
    # fallback: ищем в hosts с am_relay
    for name, data in hosts.items():
        if data.get("am_relay"):
            nebula_ip = data.get("nebula_ip") or {}
            if nebula_ip.get("ipv4") or nebula_ip.get("ipv6"):
                return name, data
    return None, None


def _check_suffix_collision(lighthouses: dict, hosts: dict, suffix: int, exclude_node: str = None) -> str | None:
    """Проверяет, занят ли suffix кем-то из узлов."""
    for name, data in {**lighthouses, **hosts}.items():
        if name == exclude_node:
            continue
        other_suffix = data.get("ip_suffix")
        if other_suffix is None:
            continue
        try:
            other_int = int(other_suffix)
        except (TypeError, ValueError):
            continue  # неконвертируемый ip_suffix — пропускаем (мусор не участвует в коллизиях)
        if other_int == suffix:
            return f"ip_suffix={suffix} уже занят узлом '{name}'"
    return None


class IPAllocator:
    """Вычисляет IPv4 и IPv6 из ip_suffix на основе первого lighthouse."""

    @staticmethod
    def allocate(node_data: dict, lighthouses: dict, hosts: dict, exclude_node: str = None) -> dict:
        """Вычисляет IP-адреса для узла.

        Args:
            node_data: данные узла (возможно, с ip_suffix)
            lighthouses: словарь lighthouse
            hosts: словарь hosts
            exclude_node: имя узла для исключения из проверки коллизий

        Returns:
            {'ipv4': str | None, 'ipv6': str | None, 'warning': str | None}
        """
        result = {"ipv4": None, "ipv6": None, "warning": None}

        suffix = node_data.get("ip_suffix")
        if suffix is None:
            # Нет suffix — IPv4/IPv6 из данных, проверяем только если есть
            if not (node_data.get("nebula_ip")):
                return result
            # Есть IP но нет suffix — warning, не ошибка
            result["warning"] = "Узел имеет IP, но без ip_suffix"
            return result

        try:
            suffix = int(suffix)
        except (TypeError, ValueError):
            # Мусорный ip_suffix (рукописная опечатка: abc, "1a") — warning, не 500.
            # config-nebula.yaml поддерживается для правки на диске (автовосстановление
            # из .bak, правка через SSH); валидатор ловит мусор на путях записи UI/API,
            # но не на ручной правке файла — этот гард закрывает путь генерации.
            return {"ipv4": None, "ipv6": None, "warning": f"ip_suffix '{suffix}' — не число"}
        if suffix < 1 or suffix > 254:
            return {
                "ipv4": None,
                "ipv6": None,
                "warning": f"ip_suffix={suffix} вне диапазона 1–254",
            }

        # Проверка коллизий (исключая текущий узел)
        collision = _check_suffix_collision(lighthouses, hosts, suffix, exclude_node=exclude_node)
        if collision:
            suggested = suffix + 1 if suffix < 254 else suffix - 1
            result["warning"] = f"{collision}. Предложение: ip_suffix={suggested}"
            return result

        # Находим первый lighthouse
        lh_name, lh_data = _find_first_lighthouse(lighthouses, hosts)
        if not lh_name:
            result["warning"] = "Нет lighthouse с nebula IP для вычисления префиксов"
            return result

        lh_nebula = lh_data.get("nebula_ip") or {}

        # Вычисляем IPv4
        ipv4_raw = lh_nebula.get("ipv4", "")
        if ipv4_raw:
            try:
                network, _ = _extract_prefix_ipv4(ipv4_raw)
                result["ipv4"] = _replace_last_octet_ipv4(network, suffix)
            except (ValueError, TypeError):
                result["warning"] = (result["warning"] or "") + " | Неверный IPv4 lighthouse"

        # Вычисляем IPv6
        ipv6_raw = lh_nebula.get("ipv6", "")
        if ipv6_raw:
            try:
                network, _ = _extract_prefix_ipv6(ipv6_raw)
                result["ipv6"] = _replace_last_segment_ipv6(network, suffix)
            except (ValueError, TypeError):
                result["warning"] = (result["warning"] or "") + " | Неверный IPv6 lighthouse"

        return result
