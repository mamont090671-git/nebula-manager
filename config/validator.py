"""
Config validator for nebula-manager.
Wraps validators.py logic from nebula-config.
"""

import ipaddress
import logging
import re

from api import shared
from config.security import NETWORK_NAME_RE, NODE_NAME_RE

logger = logging.getLogger(__name__)

# классы типов для обязательного IP (маппинг утверждён
# пользователем): локальный класс обязан иметь ip_local; небула-класс (server/pc/
# phone + legacy/неизвестный тип) — nebula_ip; internet — IP нет вовсе (в конфиг
# не попадает, хранится как config["internet"] x/y/name). Единый источник для
# сервера; клиентская копия — LOCAL_IP_TYPES в public/app.js.
LOCAL_IP_TYPES = frozenset({"router", "switch", "firewall", "ap", "other", "printer", "storage"})


def _config_path():
    """Динамическое чтение: monkeypatch api.shared.active_config_path() должен работать."""
    return shared.active_config_path()


def _load_yaml_config() -> dict | None:
    """Читает конфиг из YAML-артефакта (фолбэк load_config, когда сети нет в БД)."""
    config_path = _config_path()
    if not config_path.exists():
        return None
    try:
        import yaml

        with open(config_path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _validate_fingerprint(fp: str) -> bool:
    """Проверяет формат отпечатка SHA-256: sha256:<64 hex chars>"""
    pattern = r"^sha256:[0-9a-fA-F]{64}$"
    return bool(re.match(pattern, fp))


class ConfigValidator:
    """Валидатор config-nebula.yaml."""

    @staticmethod
    def validate(config_dict: dict) -> tuple[bool, str]:
        """Безопасная валидация. Возвращает (is_valid, error)."""
        try:
            # Проверка: хотя бы один lighthouse с nebula_ip обязателен
            lighthouses = config_dict.get("lighthouse", {})
            if not lighthouses:
                logger.warning("Validation failed: no lighthouses in config")
                return False, "Необходимо хотя бы один lighthouse"
            has_ip = False
            for lh in lighthouses.values():
                lh_ip = lh.get("nebula_ip") or {}
                if lh_ip.get("ipv4") or lh_ip.get("ipv6"):
                    has_ip = True
                    break
            if not has_ip:
                return False, "Хотя бы один lighthouse должен иметь nebula_ip (ipv4 или ipv6)"

            # net-name : формат и длина — как у внутреннего
            # имени сети (NETWORK_NAME_RE {1,15}): net-name уходит в tun.dev
            # (IFNAMSIZ=16) и в путь деплоя /etc/nebula-<net-name>. Пробелы,
            # кириллица, >15 символов → 400 на записи.
            net_name = str(config_dict.get("net-name", "") or "").strip()
            if not net_name:
                return False, "net-name не может быть пустым"
            if not NETWORK_NAME_RE.match(net_name):
                return False, (
                    f"net-name '{net_name}': допустимы [a-zA-Z0-9_-], 1-15 символов "
                    "(tun.dev = net-name, лимит ядра IFNAMSIZ=16)"
                )

            # in_pub path validation
            in_pub = config_dict.get("in_pub", "") or ""
            if in_pub:
                if not (in_pub.startswith("/") or in_pub.startswith("./")):
                    return False, f"in_pub должен быть путём к файлу (начинаться с / или ./): '{in_pub}'"
                if not any(in_pub.endswith(ext) for ext in (".pub", ".pem")):
                    return False, f"in_pub должен заканчиваться на .pub или .pem: '{in_pub}'"

            # relay_servers dedup and IP validation
            relay_servers = config_dict.get("relay_servers", []) or []
            seen = set()
            for ip in relay_servers:
                if ip in seen:
                    return False, f"Дублирующийся relay_server: {ip}"
                try:
                    ipaddress.ip_address(ip)
                except ValueError:
                    return False, f"Невалидный relay_server IP: {ip}"
                seen.add(ip)

            # routines: глобальная настройка сети (многопоточность обработки пакетов, только Linux)
            routines = config_dict.get("routines", 4)
            if not isinstance(routines, int) or routines < 1 or routines > 8:
                return False, f"routines должен быть целым числом 1-8, получено: {routines}"

            # handshakes: tuning рукопожатий (глобальная настройка сети)
            hs = config_dict.get("handshakes", {}) or {}
            ti = str(hs.get("try_interval", "100ms"))
            if not re.match(r"^\d+(ms|s|m)$", ti):
                return False, f"handshakes.try_interval: формат числа+единицы (ms/s/m), получено: {ti}"
            retries = hs.get("retries", 10)
            if not isinstance(retries, int) or retries < 1 or retries > 100:
                return False, f"handshakes.retries: целое 1-100, получено: {retries}"
            tb = hs.get("trigger_buffer", 64)
            if not isinstance(tb, int) or tb < 1 or tb > 65536:
                return False, f"handshakes.trigger_buffer: целое 1-65536, получено: {tb}"
            qb = hs.get("query_buffer", 1024)
            if not isinstance(qb, int) or qb < 1 or qb > 65536:
                return False, f"handshakes.query_buffer: целое 1-65536, получено: {qb}"

            # node_name, ssh_target, ip_suffix, _map_id validation
            # (NODE_NAME_RE — модульный импорт из config.security, единый источник)
            # ЖЁСТКИЙ ЗАПРЕТ на дубли ip_suffix внутри сети —
            # два узла с одинаковым suffix получают одинаковый nebula IP (base+suffix),
            # что ломает маршрутизацию overlay. Единая точка: save_validated_config →
            # validate покрывает все пути записи (POST /api/config, /import, /map/import).
            suffix_owner: dict[int, str] = {}
            # ЖЁСТКИЙ ЗАПРЕТ на дубли local IP внутри сети
            # (требование пользователя «НИКАКИХ ДУБЛЕЙ»): два устройства с одинаковым
            # локальным адресом = конфликт маршрутизации LAN.
            local_owner: dict[str, str] = {}
            for label, nodes in [
                ("lighthouse", config_dict.get("lighthouse", {})),
                ("host", config_dict.get("hosts", {})),
            ]:
                for name, data in nodes.items():
                    if not NODE_NAME_RE.match(name):
                        return False, f"{label} '{name}': допустимые символы [a-zA-Z0-9_-]"
                    if isinstance(data, dict):
                        # Поле name узла — это CN сертификата (generator.py:
                        # cert_name = node_data.get("name", node_name)). Если поле
                        # присутствует, оно обязано совпадать с внутренним ключом:
                        # иначе map-export (label = data.get("name", name)) даёт label
                        # ≠ ключ → UI-идентификаторы (deploy-single/export-node шлют
                        # label) ломаются, а import переименовывает ключ конфига.
                        # Отсутствующее поле — ок (CN = ключ). Единая точка всех путей
                        # записи (save_config / import_config / import_map).
                        if "name" in data and str(data["name"]) != name:
                            return False, (
                                f"{label} '{name}': поле name='{data['name']}' должно совпадать "
                                f"с внутренним ключом узла (или отсутствовать)"
                            )
                        # узел обязан иметь IP своего класса
                        # (маппинг): локальный класс
                        # (LOCAL_IP_TYPES) → ip_local; небула-класс (server/pc/phone +
                        # legacy/неизвестный тип) → nebula_ip; lighthouse всегда server.
                        # internet-узлов в конфиге нет (облако = config["internet"]).
                        node_type = str(data.get("_node_type", "") or "").strip()
                        if label == "lighthouse":
                            node_type = "server"
                        if node_type in LOCAL_IP_TYPES:
                            lip = str(data.get("ip_local", "") or "").strip()
                            if not lip:
                                return False, f"{label} '{name}': узел типа '{node_type}' обязан иметь Local IP"
                            local_key = lip.split("/")[0].strip().lower()
                            if local_key in local_owner:
                                return False, (
                                    f"{label} '{name}': local IP {lip} уже занят узлом "
                                    f"'{local_owner[local_key]}' — дубли запрещены"
                                )
                            local_owner[local_key] = name
                        else:
                            nebula_ip = data.get("nebula_ip") or {}
                            if not (nebula_ip.get("ipv4") or nebula_ip.get("ipv6")):
                                return False, (
                                    f"{label} '{name}': узел типа '{node_type or 'host'}' обязан иметь Nebula IP"
                                )
                        # _map_id уходит в onclick-атрибуты
                        # app.js сырой интерполяцией ('${n.id}') — кавычки/спецсимволы
                        # в id = XSS. Режем здесь (единая точка всех путей записи).
                        map_id = str(data.get("_map_id", "") or "")
                        if map_id and not NODE_NAME_RE.match(map_id):
                            return False, f"{label} '{name}': _map_id '{map_id}': допустимы только [a-zA-Z0-9_-]"
                        st = data.get("ssh_target", "")
                        # ssh_target = только <пользователь>@IP (путь убран).
                        # Путь деплоя выводится из имени сети: /etc/nebula-<имя_сети>/.
                        if st and not re.match(r"^[a-zA-Z0-9_]+@[a-zA-Z0-9._-]+$", st):
                            return False, f"{label} '{name}': ssh_target должен быть <пользователь>@IP (без пути): {st}"
                        has_nebula = bool(data.get("nebula_ip"))
                        suffix = data.get("ip_suffix")
                        if has_nebula and suffix is None:
                            return False, f"{label} '{name}': имеет IP, но без ip_suffix"
                        if suffix is not None:
                            try:
                                s = int(suffix)
                            except (ValueError, TypeError):
                                return False, f"{label} '{name}': ip_suffix={suffix} должен быть 1-254"
                            if not (1 <= s <= 254):
                                return False, f"{label} '{name}': ip_suffix={suffix} должен быть 1-254"
                            # дубль ip_suffix → 400 с именем занявшего узла
                            if s in suffix_owner:
                                return False, (
                                    f"{label} '{name}': ip_suffix={s} уже занят узлом "
                                    f"'{suffix_owner[s]}' — ip_suffix уникален внутри сети (1-254)"
                                )
                            suffix_owner[s] = name
                        # advertised_routes: список CIDR; требует nebula_ip у узла-шлюза
                        adv = data.get("advertised_routes") or []
                        if not isinstance(adv, list):
                            return False, f"{label} '{name}': advertised_routes должен быть списком CIDR"
                        nebula_v4 = str((data.get("nebula_ip") or {}).get("ipv4", "")).split("/")[0]
                        nebula_v6 = str((data.get("nebula_ip") or {}).get("ipv6", "")).split("/")[0]
                        for raw in adv:
                            try:
                                net = ipaddress.ip_network(str(raw), strict=False)
                            except ValueError:
                                return False, f"{label} '{name}': невалидный CIDR в advertised_routes: {raw}"
                            if net.version == 4 and not nebula_v4:
                                return False, f"{label} '{name}': advertised_routes {raw} (v4) требует nebula_ip.ipv4"
                            if net.version == 6 and not nebula_v6:
                                return False, f"{label} '{name}': advertised_routes {raw} (v6) требует nebula_ip.ipv6"
                        # advertise_addrs: список ip:port; только для НЕ-lighthouse
                        adv_addrs = data.get("advertise_addrs") or []
                        if not isinstance(adv_addrs, list):
                            return False, f"{label} '{name}': advertise_addrs должен быть списком ip:port"
                        for addr in adv_addrs:
                            addr_str = str(addr)
                            # Формат: ip:port (IPv4 или IPv6 со скобками)
                            if not re.match(r"^\[?[a-fA-F0-9.:]+\]?:\d+$", addr_str):
                                return False, f"{label} '{name}': advertise_addrs '{addr}' должен быть ip:port"
                            port = int(addr_str.rsplit(":", 1)[1])
                            if not (0 <= port <= 65535):
                                return False, f"{label} '{name}': advertise_addrs '{addr}' порт должен быть 0-65535"
                        # services: список {group, ports, proto} — сервисы, которые узел
                        # открывает (группа -> порты). Валидация до генератора: битые
                        # ports/proto дадут невалидный firewall Nebula.
                        services = data.get("services") or []
                        if not isinstance(services, list):
                            return False, f"{label} '{name}': services должен быть списком сервисов"
                        for svc in services:
                            if not isinstance(svc, dict):
                                return False, f"{label} '{name}': сервис должен быть объектом"
                            grp = str(svc.get("group", "") or "")
                            if not grp or not NODE_NAME_RE.match(grp):
                                return False, f"{label} '{name}': сервис group — [a-zA-Z0-9_-]: '{grp}'"
                            ports = str(svc.get("ports", "any") or "any")
                            if ports != "any" and not re.match(r"^\d+(,\d+)*$", ports):
                                return False, f"{label} '{name}': сервис '{grp}' ports — any или числа: '{ports}'"
                            # F4: диапазон 0-65535 для каждого порта (как advertise_addrs) —
                            # ports: "70000" прошёл бы формат, но дал невалидное firewall-правило
                            if ports != "any":
                                for _p in ports.split(","):
                                    if not (0 <= int(_p) <= 65535):
                                        return False, (
                                            f"{label} '{name}': сервис '{grp}' ports '{_p}' — порт должен быть 0-65535"
                                        )
                            proto = str(svc.get("proto", "any") or "any")
                            if proto not in ("any", "tcp", "udp", "icmp"):
                                return False, f"{label} '{name}': сервис '{grp}' proto — any/tcp/udp/icmp: '{proto}'"
                        # admin_access: флаг админ-доступа (bool если задан)
                        if "admin_access" in data and not isinstance(data["admin_access"], bool):
                            return False, f"{label} '{name}': admin_access должен быть true/false"

            # access_links: список связей доступа верхнего уровня {id, from, to, action, ports, proto}.
            # from/to — имена узлов (ключи конфига). Существование не проверяем (lenient):
            # генерация игнорирует связи к несуществующим узлам, фронт чистит связи при удалении узла.
            access_links = config_dict.get("access_links", []) or []
            if not isinstance(access_links, list):
                return False, "access_links должен быть списком связей"
            for link in access_links:
                if not isinstance(link, dict):
                    return False, "связь доступа должна быть объектом"
                src = str(link.get("from", "") or "")
                dst = str(link.get("to", "") or "")
                if not NODE_NAME_RE.match(src) or not NODE_NAME_RE.match(dst):
                    return False, f"связь доступа: from/to должны быть именами узлов [a-zA-Z0-9_-]: '{src}'/'{dst}'"
                if link.get("action") not in ("allow", "deny"):
                    return False, f"связь доступа '{src}->{dst}': action должен быть allow или deny"
                ports = str(link.get("ports", "any") or "any")
                if ports != "any" and not re.match(r"^\d+(,\d+)*$", ports):
                    return False, f"связь доступа '{src}->{dst}': ports — any, число или список через запятую"
                # F4: диапазон 0-65535 для каждого порта (как advertise_addrs)
                if ports != "any":
                    for _p in ports.split(","):
                        if not (0 <= int(_p) <= 65535):
                            return False, f"связь доступа '{src}->{dst}' ports '{_p}' — порт должен быть 0-65535"
                proto = str(link.get("proto", "any") or "any")
                if proto not in ("any", "tcp", "udp", "icmp"):
                    return False, f"связь доступа '{src}->{dst}': proto — any/tcp/udp/icmp"

            # blocklist fingerprint validation
            for fp in config_dict.get("blocklist", []) or []:
                if not _validate_fingerprint(fp):
                    return False, f"Невалидный отпечаток в blocklist: {fp}"

            return True, ""
        except Exception as e:
            return False, str(e)

    @staticmethod
    def load_config() -> dict | None:
        """Загрузить и валидировать конфиг сети.

        Источник истины — SQLite (api.repository.get_network_dict). YAML-
        артефакт — фолбэк для сети, которой ещё нет в БД (первый запуск до
        импорта, тесты без lifespan/импортёра). Семантика None сохранена:
        хотя бы один lighthouse с nebula_ip обязателен.
        """
        from api.repository import get_network_dict

        data = get_network_dict(shared.current_network())
        if data is None:
            data = _load_yaml_config()
        if data is None:
            return None
        # Проверка: хотя бы один lighthouse с nebula_ip обязателен
        lighthouses = data.get("lighthouse", {})
        if not lighthouses:
            return None
        has_ip = False
        for lh in lighthouses.values():
            lh_ip = lh.get("nebula_ip") or {}
            if lh_ip.get("ipv4") or lh_ip.get("ipv6"):
                has_ip = True
                break
        if not has_ip:
            return None
        return data
