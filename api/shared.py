"""Shared state, helpers, and dependencies for all API routers."""

import contextlib
import contextvars
import json
import logging
import os
import shutil
from pathlib import Path

import yaml
from fastapi import HTTPException

from config.security import (
    _load_token,  # noqa: E402
    _refresh_token_vars,  # noqa: E402
    secure_output_dir,  # noqa: F401,E402
    validate_network_name,  # noqa: F401,E402
)
from config.server_config import (  # noqa: E402
    CONFIG_FILENAME,
    ENV_FILENAME,
    atomic_write_text,
    data_dir,
    load_env_file,
    write_lock,
)

logger = logging.getLogger(__name__)

# ── Nebula defaults ──
NEBULA_DEFAULT_PORT = 4242  # стандартный порт Nebula (listen: 0.0.0.0:4242)

# ── Project paths ──
# Изменяемое состояние (config-nebula.yaml, networks/, .env, .write.lock,
# .config-protected) резолвится через data_dir(): NEBULA_MANAGER_DATA_DIR
# override (Docker: ./data:/app/data + directory mounts — rename работает
# атомарно; одиночные file-mount дают EBUSY на os.replace). output/, for-all/,
# templates/ — не состояние, остаются на PROJECT_DIR.
PROJECT_DIR = Path(__file__).resolve().parent.parent
NEBULA_CONFIG_PATH = os.environ.get("NEBULA_CONFIG_PATH")
CONFIG_PATH = Path(NEBULA_CONFIG_PATH) if NEBULA_CONFIG_PATH else data_dir() / CONFIG_FILENAME
NETWORKS_DIR_OVERRIDE = os.environ.get("NEBULA_MANAGER_NETWORKS_DIR")
NETWORKS_DIR = Path(NETWORKS_DIR_OVERRIDE) if NETWORKS_DIR_OVERRIDE else data_dir() / "networks"
TEMPLATE_PATH = PROJECT_DIR / "templates" / "config.yaml"
TEMPLATES_DIR = PROJECT_DIR / "templates"
OUTPUT_DIR = PROJECT_DIR / "output"
FOR_ALL_DIR = PROJECT_DIR / "for-all"
_BACKUP_SENTINEL = data_dir() / ".config-protected"
ENV_PATH = data_dir() / ENV_FILENAME
ALLOWED_ENV_KEYS = {
    "NEBULA_CA_PASSPHRASE",
    "NEBULA_MANAGER_API_TOKEN",
    "NEBULA_MANAGER_TOKEN_EXPIRES_AT",
    "ALLOW_ENV_EDIT",
    "ALLOW_SHUTDOWN",
    "ALLOW_DEPLOY",
    "ALLOW_NETWORKS",
}

# ── Module instances (lazy to avoid circular import) ──


class _Lazy:
    def __init__(self, getter):
        self._getter = getter
        self._instance = None

    def _get(self):
        if self._instance is None:
            self._instance = self._getter()
        return self._instance

    def __getattr__(self, name):
        return getattr(self._get(), name)


def _get_val():
    from config import validator as val_module

    return val_module.ConfigValidator()


def _get_gen():
    from config import generator as gen_module

    return gen_module.ConfigGenerator()


def _get_dep():
    from config import deployer as dep_mod

    return dep_mod.Deployer()


def _get_inv():
    from config import inventory as inv_module

    return inv_module.InventoryManager()


val = _Lazy(_get_val)
gen = _Lazy(_get_gen)
dep = _Lazy(_get_dep)
inv = _Lazy(_get_inv)

# ── Load API token from .env ──
from config.security import API_TOKEN as _AT  # noqa: E402

if not _AT:
    loaded = _load_token(PROJECT_DIR)
    if loaded:
        import config.security as sec

        sec.API_TOKEN = loaded

# ── Load NEBULA_CA_PASSPHRASE from .env at startup ──
# через единственный парсер server_config.load_env_file (.env как
# каталог/недоступен — best-effort внутри парсера, import не падает)
for _k, _v in load_env_file(ENV_PATH).items():
    if _k == "NEBULA_CA_PASSPHRASE":
        os.environ[_k] = _v


# ── Helper functions ──


def _backup_config():
    """Create backup of config before write (сети текущего запроса)."""
    cfg = active_config_path()
    if cfg.exists():
        size = cfg.stat().st_size
        if size > 0:
            bak = cfg.with_name(cfg.name + ".bak")
            # Если .bak read-only (защита от _protect_config) — делаем writable
            if bak.exists():
                with contextlib.suppress(OSError):
                    bak.chmod(0o644)
            # Атомарно: краш во время бэкапа не оставит обрезанный .bak
            atomic_write_text(bak, cfg.read_text(encoding="utf-8"))


def _protect_config():
    """Mark config as protected — prevents accidental wipe (сети текущего запроса)."""
    _BACKUP_SENTINEL.touch(exist_ok=True)
    bak = active_config_path().with_name(active_config_path().name + ".bak")
    try:
        bak.chmod(0o444)
        _BACKUP_SENTINEL.chmod(0o444)
    except OSError:
        pass


def save_validated_config(data: dict) -> None:
    """Единая точка сохранения мастер-конфига: валидация → БД (источник) → YAML-артефакт.

    ValueError при невалидных данных (роутеры превращают в 400).
    Используется из save_config, import_config, import_map.
    БД — источник истины (транзакция upsert_network); YAML — экспортный
    артефакт-зеркало (пересоздаётся при каждом сохранении для чтения/экспорта/
    совместимости). write_lock (RLock+flock) сериализует пару «БД + артефакт»,
    чтобы два процесса не перепутали источник и зеркало.
    """
    is_valid, error = val.validate(data)
    if not is_valid:
        logger.warning(f"Config validation failed: {error}")
        raise ValueError(error)
    # ЖЁСТКИЙ ЗАПРЕТ на пересечение overlay-подсетей между сетями:
    # маяк поднимает отдельный TUN на каждую сеть; одинаковые/пересекающиеся подсети
    # на разных TUN-интерфейсах → конфликт таблицы маршрутизации ядра.
    conflicts = find_overlay_conflicts(current_network(), data)
    if conflicts:
        raise ValueError(
            "ЖЁСТКИЙ ЗАПРЕТ: пересечение overlay-подсетей — " + "; ".join(conflicts) + ". "
            "Разные сети на одном маяке не должны иметь пересекающихся overlay-подсетей "
            "(конфликт таблицы маршрутизации ядра: одинаковые подсети на разных TUN-интерфейсах). "
            "Рекомендация: выберите для своей сети ДРУГУЮ overlay-подсеть, не пересекающуюся с занятыми."
        )
    # am_relay маяка принудительно true во всех сетях.
    # ЕДИНСТВЕННАЯ точка записи — ни один путь (super/network/evil payload) не выключит relay.
    for _lh in (data.get("lighthouse") or {}).values():
        if isinstance(_lh, dict):
            _lh["am_relay"] = True
    from . import repository  # ленивый импорт: shared → repository (без цикла)

    with write_lock():
        # БД — источник истины (транзакция: networks + nodes + access_links)
        repository.upsert_network(current_network(), data)
        # YAML — экспортный артефакт-зеркало (чтение/экспорт/совместимость)
        _backup_config()
        ensure_networks_dir()
        atomic_write_text(
            active_config_path(),
            yaml.dump(data, default_flow_style=False, allow_unicode=True),
        )


def _read_env() -> str:
    if ENV_PATH.exists():
        # .env может быть каталогом (docker-монтирование) или недоступен —
        # тот же паттерн best-effort, что в security._load_token
        try:
            return ENV_PATH.read_text()
        except OSError:
            pass
    return ""


def _write_env(text: str):
    """best-effort запись .env — паттерн security._write_token_to_env.

    compose монтирует .env как :ro → write_text бросает OSError; без catch
    POST /api/env/set давал бы 500 и значение не попадало даже в os.environ.
    После успешной записи chmod 0600 (файл содержит токены).
    """
    try:
        # Атомарно + 0600 задаётся на tmp до replace (права .env сохраняются)
        atomic_write_text(ENV_PATH, text, mode=0o600)
    except OSError as e:
        import sys

        sys.stderr.write(
            f"WARNING: cannot write .env ({e}) — значение живёт только в памяти процесса. "
            "Создайте .env на хосте до запуска (см. docker-compose.yml).\n"
        )
        sys.stderr.flush()
        return


def _set_env_var(key: str, value: str):
    """Set variable in .env and os.environ."""
    if key not in ALLOWED_ENV_KEYS:
        raise ValueError(f"Unauthorized env key: {key}")
    with write_lock():
        content = _read_env()
        prefix = f"{key}="
        found = False
        lines = []
        for line in content.splitlines():
            if line.startswith(prefix):
                lines.append(f"{key}={value}")
                found = True
            else:
                lines.append(line)
        if not found:
            lines.append(f"{key}={value}")
        _write_env("\n".join(lines) + "\n")
        os.environ[key] = value
        # синхронизировать модульные глобалы security.API_TOKEN / expires —
        # иначе resolve_identity продолжит сравнивать со СТАРЫМ токеном до перезапуска.
        _refresh_token_vars()


async def _json_body(request) -> dict:
    """единый разбор JSON-тела запроса.

    Битый JSON → 400 (раньше json.loads/request.json() давал 500);
    пустое тело → {}; JSON не-объект (массив/строка) → {}.
    """
    raw = await request.body()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON in request body")
    return data if isinstance(data, dict) else {}


def find_nebula_cert():
    """Find nebula-cert binary on the system."""
    candidates = [
        FOR_ALL_DIR / "nebula-cert",
        Path("/usr/local/bin/nebula-cert"),
        Path("/usr/bin/nebula-cert"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    # shutil.which (stdlib) вместо subprocess-вызова
    result = shutil.which("nebula-cert")
    if result:
        return result
    return None


# ── Multi-network: пути конфигов сетей ──


def get_config_path(network: str) -> Path:
    """Путь к мастер-конфигу сети.

    - "default" → CONFIG_PATH (config-nebula.yaml или NEBULA_CONFIG_PATH override).
    - любое другое имя → networks/<имя>.yaml (имя валидируется: [a-z0-9_-]+).
    Каталог networks/ создаётся с правами 0700 при первом обращении к нестандартной сети.
    """
    network = str(network or "").strip()
    if network == "default":
        return CONFIG_PATH
    validate_network_name(network)  # ValueError → 400 в роутере
    ensure_networks_dir()
    return NETWORKS_DIR / f"{network}.yaml"


def list_networks() -> list[str]:
    """Имена всех сетей: "default" (если есть конфиг) + networks/*.yaml."""
    names: list[str] = []
    if CONFIG_PATH.exists():
        names.append("default")
    if NETWORKS_DIR.exists():
        for p in sorted(NETWORKS_DIR.glob("*.yaml")):
            names.append(p.stem)
    return names


# ── Multi-network: сеть текущего запроса (ContextVar, ставит middleware) ──

_current_network = contextvars.ContextVar("nm_network", default="default")


def current_network() -> str:
    """Имя сети текущего запроса ("default" — если не задано)."""
    return _current_network.get()


def set_current_network(name: str) -> None:
    _current_network.set(name)


def current_net_name() -> str:
    """Отображаемое имя текущей сети (net-name из конфига); фолбэк — внутреннее имя.

    путь деплоя = /etc/nebula-<net-name>/ (ОТОБРАЖАЕМОЕ
    имя сети, не внутреннее). У сети default net-name = "nebula-net" →
    /etc/nebula-nebula-net/. У net-x/net-y net-name совпадает с внутренним именем.
    """
    internal = current_network()
    try:
        path = active_config_path()
        if path.exists():
            with open(path, encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
            if isinstance(cfg, dict):
                nn = str(cfg.get("net-name") or "").strip()
                if nn:
                    return nn
    except Exception:
        pass
    return internal


def active_config_path() -> Path:
    """Путь к мастер-конфигу сети текущего запроса."""
    return get_config_path(current_network())


def active_output_dir() -> Path:
    """Каталог выходных артефактов сети текущего запроса.

    - "default" → OUTPUT_DIR (плоская раскладка output/<узел>/ — существующее
      поведение и боевые данные не трогаются).
    - именованная сеть → OUTPUT_DIR/<имя-сети>/ (изоляция: свой CA, свои узлы).
    """
    net = current_network()
    if not net or net == "default":
        return OUTPUT_DIR
    return OUTPUT_DIR / net


def ensure_networks_dir() -> None:
    """Каталог networks/ с правами 0700 (для записи конфигов новых сетей)."""
    NETWORKS_DIR.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(NETWORKS_DIR, 0o700)


# ── маяк read-only для админа сети ──


def _default_lighthouse_public() -> tuple[str, str]:
    """(public_ip, ssh_user) маяка сети default — единого маяка всего проекта.

    Маяк ОДИН: машина, на которой работает это приложение. Публичный IP и
    ssh-хост одинаковы во всех сетях; от сети к сети отличаются только
    nebula IP и порт (задаёт супер-админ). Пустая строка, если в конфиге
    default нет маяка с public_ip.
    """
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        for entry in (cfg.get("lighthouse") or {}).values():
            if isinstance(entry, dict) and entry.get("public_ip"):
                public_ip = str(entry["public_ip"]).strip()
                ssh_user = "root"
                st = str(entry.get("ssh_target") or "")
                if "@" in st:
                    ssh_user = st.split("@", 1)[0].strip() or ssh_user
                return public_ip, ssh_user
    except Exception:
        pass
    return "", "root"


def _network_of(addr: str, default_prefix: int):
    """Адрес/база → сеть (с учётом явного префикса, если он задан; иначе — конвенция проекта).

    Конвенция проекта: IPv4 — /24, IPv6 — /64 (те же, что используют generator
    и ip_allocator при вычислении сетей узлов). Пустая строка/мусор → None.
    """
    import ipaddress

    addr = str(addr or "").strip()
    if not addr:
        return None
    try:
        if "/" in addr:
            return ipaddress.ip_network(addr, strict=False)
        return ipaddress.ip_network(f"{addr}/{default_prefix}", strict=False)
    except ValueError:
        return None


def _parse_port(raw) -> int | None:
    """Значение поля port → валидный int (1-65535), иначе None.

    Пусто/0/мусор → None (0 в Nebula = динамический порт, не конфликт).
    """
    try:
        p = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return p if 1 <= p <= 65535 else None


def _default_nebula_anchor() -> tuple:
    """(IPv4Network|None, IPv6Network|None, ip_suffix, listen_port) маяка сети default.

    Якорь авто-адресации новых сетей (требование пользователя 2026-12-12):
    если у сети супер-админа 192.168.10.0/24, созданная сеть получает
    следующую свободную /24 (192.168.11.0/24); IPv6 — следующую /64.
    Хост-часть маяка новой сети повторяет ip_suffix якоря.
    listen_port: первый валидный порт маяка default (обычно 4242), иначе 4242 —
    якорь для аллокатора уникальных портов.
    """
    net4 = net6 = None
    suffix = None
    port = None
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    except Exception:
        return None, None, 1, NEBULA_DEFAULT_PORT
    for entry in (cfg.get("lighthouse") or {}).values():
        if not isinstance(entry, dict):
            continue
        neb = entry.get("nebula_ip") or {}
        if net4 is None:
            net4 = _network_of(str(entry.get("base_ipv4") or neb.get("ipv4") or ""), 24)
        if net6 is None:
            net6 = _network_of(str(entry.get("base_ipv6") or neb.get("ipv6") or ""), 64)
        if suffix is None:
            s = entry.get("ip_suffix")
            if isinstance(s, int) and 1 <= s <= 254:
                suffix = s
        if port is None:
            port = _parse_port(entry.get("port"))
        if net4 is not None and net6 is not None and suffix is not None and port is not None:
            break
    return net4, net6, (suffix if suffix is not None else 1), (port if port is not None else NEBULA_DEFAULT_PORT)


def _used_base_networks() -> tuple[set, set]:
    """(занятые v4-сети, занятые v6-сети) как множества int(network_address).

    Сканирует default-конфиг и все networks/*.yaml — чтобы новая сеть не
    коллировала с уже существующими подсетями.
    """
    used4: set = set()
    used6: set = set()
    paths = []
    if CONFIG_PATH.exists():
        paths.append(CONFIG_PATH)
    try:
        if NETWORKS_DIR.exists():
            paths.extend(sorted(NETWORKS_DIR.glob("*.yaml")))
    except OSError:
        pass
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
        except Exception:
            continue
        if not isinstance(cfg, dict):
            continue
        for entry in (cfg.get("lighthouse") or {}).values():
            if not isinstance(entry, dict):
                continue
            neb = entry.get("nebula_ip") or {}
            net4 = _network_of(str(entry.get("base_ipv4") or neb.get("ipv4") or ""), 24)
            if net4 is not None:
                used4.add(int(net4.network_address))
            net6 = _network_of(str(entry.get("base_ipv6") or neb.get("ipv6") or ""), 64)
            if net6 is not None:
                used6.add(int(net6.network_address))
    return used4, used6


def _next_free_network(anchor_net, used: set):
    """Следующая свободная сеть того же префикса: якорь+1 шаг, пропуская занятые.

    Возвращает IPv4Network/IPv6Network или None, если якоря нет.
    """
    if anchor_net is None:
        return None
    import ipaddress

    cand = int(anchor_net.network_address)
    step = anchor_net.num_addresses
    while cand in used:
        cand += step
    if anchor_net.version == 4:
        return ipaddress.ip_network(f"{ipaddress.IPv4Address(cand)}/{anchor_net.prefixlen}", strict=False)
    return ipaddress.ip_network(f"{ipaddress.IPv6Address(cand)}/{anchor_net.prefixlen}", strict=False)


def _overlay_cidrs_of(cfg) -> set:
    """Overlay-подсети конфига сети: {(version, "CIDR")} из base_ipv4/base_ipv6 или nebula_ip.

    Сканирует обе секции (lighthouse и hosts) — у любого узла сети может быть base-поле.
    Нормализация: IPv4 → /24, IPv6 → /64 (конвенция проекта, как в _network_of).
    (ЖЁСТКИЙ ЗАПРЕТ): overlay-подсети РАЗНЫХ сетей на одном
    маяке не должны пересекаться — одинаковые подсети на разных TUN-интерфейсах
    дают конфликт таблицы маршрутизации ядра.
    """
    out: set = set()
    if not isinstance(cfg, dict):
        return out
    for section in ("lighthouse", "hosts"):
        nodes = cfg.get(section)
        if not isinstance(nodes, dict):
            continue
        for data in nodes.values():
            if not isinstance(data, dict):
                continue
            neb = data.get("nebula_ip")
            if not isinstance(neb, dict):
                neb = {}
            for key, neb_key, prefix in (("base_ipv4", "ipv4", 24), ("base_ipv6", "ipv6", 64)):
                addr = str(data.get(key) or "").strip()
                if not addr:
                    addr = str(neb.get(neb_key) or "").strip()
                net = _network_of(addr, prefix)
                # 0.0.0.0/:: — фолбэк-маркер «адрес не назначен» (нет якоря), а не overlay-подсеть.
                if net is not None and not net.network_address.is_unspecified:
                    out.add((net.version, str(net)))
    return out


def _read_network_config(name: str) -> dict:
    """Сохранённый конфиг сети name из хранилища ({} если файла нет/он битый)."""
    try:
        path = get_config_path(name)
        if not path.exists():
            return {}
        with open(path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def find_overlay_conflicts(net_name: str, data: dict | None = None) -> list:
    """ЖЁСТКИЙ ЗАПРЕТ на пересечение overlay-подсетей между РАЗНЫМИ сетями.

    Сравнивает overlay-подсети сохраняемого конфига (data; если None — сохранённый
    конфиг сети net_name) с overlay-подсетями всех ДРУГИХ сетей на этом маяке.
    Возвращает список конфликтов "моя подсеть ↔ сеть 'X': чужая подсеть" (пусто = конфликтов нет).
    """
    import ipaddress

    mine = _overlay_cidrs_of(data if data is not None else _read_network_config(net_name))
    if not mine:
        return []
    conflicts: list = []
    for other in list_networks():
        if other == net_name:
            continue
        theirs = _overlay_cidrs_of(_read_network_config(other))
        if not theirs:
            continue
        for ver, net_s in sorted(mine):
            net = ipaddress.ip_network(net_s)
            for over_ver, other_s in sorted(theirs):
                if over_ver != ver:
                    continue
                if net.overlaps(ipaddress.ip_network(other_s)):
                    conflicts.append(f"{net_s} ↔ сеть '{other}': {other_s}")
    return conflicts


def _used_nebula_ports() -> set:
    """Занятые listen-порты маяков ВСЕХ сетей (default + networks/*.yaml) как set[int].

    Сканирует только секцию lighthouse — порты узлов не учитываются (узел
    наследует порт маяка своей сети при генерации). порты разных сетей НЕ должны совпадать (два процесса nebula на одной
    машине не могут делить один UDP-порт — bind: address already in use).
    """
    used: set = set()
    paths = []
    if CONFIG_PATH.exists():
        paths.append(CONFIG_PATH)
    try:
        if NETWORKS_DIR.exists():
            paths.extend(sorted(NETWORKS_DIR.glob("*.yaml")))
    except OSError:
        pass
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
        except Exception:
            continue
        if not isinstance(cfg, dict):
            continue
        for entry in (cfg.get("lighthouse") or {}).values():
            if isinstance(entry, dict):
                p = _parse_port(entry.get("port"))
                if p is not None:
                    used.add(p)
    return used


def _next_free_port(anchor: int, used: set) -> int:
    """Первый свободный порт, начиная с якоря (якорь обычно занят самой default-сетью)."""
    cand = max(1, int(anchor))
    while cand in used:
        cand += 1
    return cand


def _derive_network_nebula() -> tuple[dict, str, str, int, int]:
    """(nebula_ip, base_ipv4, base_ipv6, ip_suffix, listen_port) для новой сети — от якоря default.

    Требование пользователя 2026-12-12: новая сеть АВТОМАТИЧЕСКИ получает
    nebula-адресацию, производную от сети супер-админа:
      IPv4: 192.168.10.0/24 → 192.168.11.0/24 (следующая свободная, без коллизий);
      IPv6: fd00:1234:5678:abcd:: → fd00:1234:5678:abce:: (следующая /64).
    Хост маяка новой сети = base + ip_suffix якоря (маяк ОДИН — та же машина,
    тот же хост-номер, другая подсеть). Фолбэк без якоря: 0.0.0.0/32 (как было).

    listen_port: уникальный порт маяка сети — первый свободный, начиная с
    якорного порта default (4242 → 4243, 4244, …), пропуская занятые.
    Ручные порты других сетей уважаются (скан _used_nebula_ports).
    """
    from config.ip_allocator import _replace_last_octet_ipv4, _replace_last_segment_ipv6

    anchor4, anchor6, suffix, anchor_port = _default_nebula_anchor()
    used4, used6 = _used_base_networks()
    used_ports = _used_nebula_ports()
    listen_port = _next_free_port(anchor_port, used_ports)
    nebula_ip: dict = {}
    base_ipv4 = base_ipv6 = ""
    if anchor4 is not None:
        net4 = _next_free_network(anchor4, used4)
        nebula_ip["ipv4"] = _replace_last_octet_ipv4(net4, suffix).split("/")[0]
        base_ipv4 = str(net4.network_address)
    else:
        nebula_ip["ipv4"] = "0.0.0.0/32"
    if anchor6 is not None:
        net6 = _next_free_network(anchor6, used6)
        nebula_ip["ipv6"] = _replace_last_segment_ipv6(net6, suffix).split("/")[0]
        base_ipv6 = str(net6.network_address)
    return nebula_ip, base_ipv4, base_ipv6, suffix, listen_port


def placeholder_lighthouse(network_name: str) -> dict:
    """маяк-заглушка — появляется в каждой новой сети автоматически при создании.

    Дизайн: маяк ОДИН — машина, где
    установлено это приложение. Публичный IP и ssh-хост маяка во всех сетях
    ОДИНАКОВЫ (копируются из сети default); маяки разных сетей отличаются
    только nebula IP и портом. Папка деплоя конфига новой сети на маяке:
    /etc/nebula-<имя-сети> — выводится из имени сети (node_remote_dir), ssh_target
    содержит только user@IP (путь убран по требованию 2026-12-13). Для админа сети
    маяк READ-ONLY: вся секция lighthouse принудительно берётся из
    хранилища, ssh_target он изменить не может.

    Авто-адресация (требование пользователя 2026-12-12): nebula IP новой сети
    выводится из якоря (сети супер-админа) — следующая свободная подсеть того же
    префикса (192.168.10.0/24 → 192.168.11.0/24; fd00:...:abcd:: → fd00:...:abce::),
    хост маяка повторяет ip_suffix якоря. Без якоря — фолбэк 0.0.0.0/32.
    """
    public_ip, ssh_user = _default_lighthouse_public()
    # ssh_target = только user@IP (путь убран). Путь деплоя
    # выводится из имени сети: /etc/nebula-<имя_сети>/ (node_remote_dir).
    ssh_target = f"{ssh_user}@{public_ip}" if public_ip else ""
    nebula_ip, base_ipv4, base_ipv6, ip_suffix, listen_port = _derive_network_nebula()
    node = {
        "am_lighthouse": True,
        "am_relay": True,  # маяк ВСЕГДА релей
        "groups": [],
        "nebula_ip": nebula_ip,
        "ip_suffix": ip_suffix,
        "port": str(listen_port),  # уникальный порт сети (4242 остаётся у default)
        "public_ip": public_ip,  # единый для всех сетей (маяк один)
        "ssh_target": ssh_target,  # только user@IP (путь убран 2026-12-13); админ сети не меняет
        # Тип маяка ВСЕГДА "server" (единственный допустимый тип маяка —
        # в UI-селекте типов нет значения "lighthouse", а боевой маяк RU имеет _node_type: server)
        "_node_type": "server",
        "_placeholder": True,
        "_map_id": network_name,
        "_map_x": 0,
        "_map_y": 0,
    }
    if base_ipv4:
        node["base_ipv4"] = base_ipv4
    if base_ipv6:
        node["base_ipv6"] = base_ipv6
    return node


def migrate_network_dev_names() -> list[str]:
    """Идемпотентная миграция: dev каждой сети = <net-name>.

    tun.dev = ОТОБРАЖАЕМОЕ имя сети (net-name из её конфига), БЕЗ префикса "nebula-".
    У сети default net-name = "nebula-net" → dev = "nebula-net". Приводит dev всех
    сетей (default + networks/*.yaml) к виду <net-name>; уже верные значения не трогаются.
    Возвращает строки лога (пусто — всё уже верно).
    """
    paths: list[tuple[str, Path]] = []
    if CONFIG_PATH.exists():
        paths.append(("default", CONFIG_PATH))
    try:
        if NETWORKS_DIR.exists():
            paths.extend((p.stem, p) for p in sorted(NETWORKS_DIR.glob("*.yaml")))
    except OSError:
        pass
    lines: list[str] = []
    for name, path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
        except Exception:
            continue
        if not isinstance(cfg, dict):
            continue
        # dev = <net-name> (отображаемое имя сети); фолбэк — внутреннее имя.
        expected = str(cfg.get("net-name") or name).strip()
        if cfg.get("dev") == expected:
            continue
        old = cfg.get("dev")
        cfg["dev"] = expected
        try:
            atomic_write_text(path, yaml.safe_dump(cfg, default_flow_style=False, sort_keys=True, allow_unicode=True))
            lines.append(f"{name}: dev {old!r} -> {expected}")
        except OSError as exc:
            lines.append(f"{name}: dev migration FAILED ({exc})")
    return lines


def migrate_duplicate_network_ports() -> list[str]:
    """Идемпотентная миграция: уникальные listen-порты между сетями.

    Требование пользователя: у сети супер-админа (default) порт НЕ трогается;
    среди остальных сетей дубли портов (совпадают с другой сетью или с default)
    переназначаются на первый свободный, начиная с якорного порта (4242 → 4243, …).
    Обработка — в сортировке имён сетей; бэкап networks/<имя>.yaml.bak перед правкой.
    Возвращает строки лога (пусто — дублей нет).
    """
    import shutil

    paths: list[tuple[str, Path]] = []
    if CONFIG_PATH.exists():
        paths.append(("default", CONFIG_PATH))
    try:
        if NETWORKS_DIR.exists():
            paths.extend((p.stem, p) for p in sorted(NETWORKS_DIR.glob("*.yaml")))
    except OSError:
        pass

    # Порт сети = первый валидный порт её lighthouse-секции (как якорь авто-адресации)
    net_port: dict[str, int | None] = {}
    raw_cfg: dict[str, dict] = {}
    for name, path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
        except Exception:
            net_port[name] = None
            continue
        if not isinstance(cfg, dict):
            net_port[name] = None
            continue
        raw_cfg[name] = cfg
        p = None
        for entry in (cfg.get("lighthouse") or {}).values():
            if isinstance(entry, dict):
                p = _parse_port(entry.get("port"))
                if p is not None:
                    break
        net_port[name] = p

    counts: dict[int, int] = {}
    for p in net_port.values():
        if p is not None:
            counts[p] = counts.get(p, 0) + 1
    default_port = net_port.get("default")
    anchor = default_port if default_port is not None else NEBULA_DEFAULT_PORT
    used: set = {p for p in counts if p is not None}
    # Первая (по алфавиту) не-default сеть с дублирующим портом сохраняет его,
    # остальные получают новые — детерминированно и без изменений у default.
    first_keeper: dict[int, str] = {}
    for name in sorted(net_port):
        if name == "default":
            continue
        p = net_port[name]
        if p is not None and p not in first_keeper:
            first_keeper[p] = name

    moved: dict[str, tuple[int, int]] = {}
    for name in sorted(net_port):
        if name == "default":
            continue
        p = net_port[name]
        if p is None:
            continue
        if default_port is not None and p == default_port:
            must_move = True  # порт принадлежит сети супер-админа
        elif counts.get(p, 0) > 1:
            must_move = first_keeper[p] != name
        else:
            must_move = False
        if must_move:
            new = _next_free_port(anchor, used)
            used.add(new)
            moved[name] = (p, new)

    lines: list[str] = []
    for name, (old, new) in moved.items():
        path = NETWORKS_DIR / f"{name}.yaml"
        try:
            shutil.copy2(path, path.with_name(path.name + ".bak"))
            cfg = raw_cfg[name]
            n = 0
            for entry in (cfg.get("lighthouse") or {}).values():
                if isinstance(entry, dict) and _parse_port(entry.get("port")) == old:
                    entry["port"] = str(new)
                    n += 1
            atomic_write_text(path, yaml.safe_dump(cfg, default_flow_style=False, sort_keys=True, allow_unicode=True))
            lines.append(f"{name}: listen port {old} -> {new} ({n} lighthouse entries)")
        except OSError as exc:
            lines.append(f"{name}: migration FAILED ({exc})")
    return lines


def migrate_lighthouse_am_relay() -> list[str]:
    """Идемпотентная миграция: am_relay=true у ВСЕХ маяков всех сетей.

    Принуждение на запись уже делает save_validated_config; миграция гарантирует
    инвариант в хранилищах с первого запуска (для файлов, которые не пересохранялись).
    Возвращает строки лога (пусто — всё уже верно).
    """
    paths: list[tuple[str, Path]] = []
    if CONFIG_PATH.exists():
        paths.append(("default", CONFIG_PATH))
    try:
        if NETWORKS_DIR.exists():
            paths.extend((p.stem, p) for p in sorted(NETWORKS_DIR.glob("*.yaml")))
    except OSError:
        pass
    lines: list[str] = []
    for name, path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
        except Exception:
            continue
        if not isinstance(cfg, dict):
            continue
        lh = cfg.get("lighthouse")
        if not isinstance(lh, dict):
            continue
        changed = False
        for entry in lh.values():
            if isinstance(entry, dict) and entry.get("am_relay") is not True:
                entry["am_relay"] = True
                changed = True
        if not changed:
            continue
        try:
            atomic_write_text(path, yaml.safe_dump(cfg, default_flow_style=False, sort_keys=True, allow_unicode=True))
            lines.append(f"{name}: lighthouse am_relay -> true")
        except OSError as exc:
            lines.append(f"{name}: relay migration FAILED ({exc})")
    return lines


def migrate_ssh_target_strip_path() -> list[str]:
    """Идемпотентная миграция: ssh_target = только user@IP.

    Путь деплоя выводится из имени сети (/etc/nebula-<имя_сети>/), путь в ssh_target
    больше не нужен. Миграция срезает путь из старого формата user@host:/path → user@IP
    во всех хранилищах (default + networks/*.yaml), секции lighthouse и hosts.
    Возвращает строки лога (пусто — всё уже верно).
    """
    paths: list[tuple[str, Path]] = []
    if CONFIG_PATH.exists():
        paths.append(("default", CONFIG_PATH))
    try:
        if NETWORKS_DIR.exists():
            paths.extend((p.stem, p) for p in sorted(NETWORKS_DIR.glob("*.yaml")))
    except OSError:
        pass
    lines: list[str] = []
    for name, path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
        except Exception:
            continue
        if not isinstance(cfg, dict):
            continue
        changed = False
        for section in ("lighthouse", "hosts"):
            nodes = cfg.get(section)
            if not isinstance(nodes, dict):
                continue
            for entry in nodes.values():
                if isinstance(entry, dict):
                    st = entry.get("ssh_target", "")
                    if isinstance(st, str) and ":/" in st:
                        entry["ssh_target"] = st.split(":/", 1)[0]
                        changed = True
        if not changed:
            continue
        try:
            atomic_write_text(path, yaml.safe_dump(cfg, default_flow_style=False, sort_keys=True, allow_unicode=True))
            lines.append(f"{name}: ssh_target путь срезан -> user@IP")
        except OSError as exc:
            lines.append(f"{name}: ssh_target migration FAILED ({exc})")
    return lines


def stored_lighthouse_section() -> dict:
    """Секция lighthouse из хранилища текущей сети (payload игнорируется для маяка)."""
    path = active_config_path()
    if not path.exists():
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        lh = data.get("lighthouse")
        return lh if isinstance(lh, dict) else {}
    except Exception:
        return {}


def is_network_admin(request) -> bool:
    """Роль текущего запроса — админ сети (не супер-админ)?"""
    ident = getattr(request.state, "identity", None) or {}
    return ident.get("role") == "network"


def apply_lighthouse_enforcement(request, data: dict) -> dict:
    """принуждение ЕДИНСТВЕННАЯ точка: секция lighthouse для админа сети
    всегда берётся ИЗ ХРАНИЛИЩА (payload игнорируется полностью).

    am_relay маяка принудительно true во всех сетях —
    проставляется в save_validated_config (единая точка записи), поэтому
    слияние am_relay из payload (1b6d998) больше не нужно.

    Если хранилище пусто и файла сети ещё нет — сидируется маяк-заглушка,
    чтобы админ мог наполнять свою сеть валидным конфигом.
    Супер-админ: data не изменяется.
    """
    if not is_network_admin(request):
        return data
    stored = stored_lighthouse_section()
    if not stored:
        # Хранилище пусто (новая/удалённая сеть) — сидинг-заглушка, чтобы конфиг
        # админа сети всегда проходил валидацию (≥1 lighthouse с nebula_ip).
        net = current_network()
        stored = {net: placeholder_lighthouse(net)}
    data["lighthouse"] = {k: dict(v) for k, v in stored.items()}
    return data
