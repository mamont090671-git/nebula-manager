"""Shared state, helpers, and dependencies for all API routers."""

import contextlib
import contextvars
import os
import shutil
import subprocess
from pathlib import Path

import yaml

from config.security import (
    _load_token,  # noqa: E402
    secure_output_dir,  # noqa: F401,E402
    validate_network_name,  # noqa: F401,E402
)

# ── Project paths ──
PROJECT_DIR = Path(__file__).resolve().parent.parent
NEBULA_CONFIG_PATH = os.environ.get("NEBULA_CONFIG_PATH")
CONFIG_PATH = Path(NEBULA_CONFIG_PATH) if NEBULA_CONFIG_PATH else PROJECT_DIR / "config-nebula.yaml"
NETWORKS_DIR_OVERRIDE = os.environ.get("NEBULA_MANAGER_NETWORKS_DIR")
NETWORKS_DIR = Path(NETWORKS_DIR_OVERRIDE) if NETWORKS_DIR_OVERRIDE else PROJECT_DIR / "networks"
TEMPLATE_PATH = PROJECT_DIR / "templates" / "config.yaml"
TEMPLATES_DIR = PROJECT_DIR / "templates"
OUTPUT_DIR = PROJECT_DIR / "output"
FOR_ALL_DIR = PROJECT_DIR / "for-all"
BACKUP_PATH = PROJECT_DIR / "config-nebula.yaml.bak"
_BACKUP_SENTINEL = PROJECT_DIR / ".config-protected"
ENV_PATH = PROJECT_DIR / ".env"
ALLOWED_ENV_KEYS = {
    "NEBULA_CA_PASSPHRASE",
    "NEBULA_MANAGER_API_TOKEN",
    "NEBULA_MANAGER_TOKEN_EXPIRES_AT",
    "ALLOW_ENV_EDIT",
    "ALLOW_SHUTDOWN",
}

# ── Module instances (lazy to avoid circular import) ──
_val = None
_gen = None
_dep = None
_inv = None


class _Lazy:
    def __init__(self, getter, cache_name):
        self._getter = getter
        self._cache = cache_name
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


val = _Lazy(_get_val, "_val")
gen = _Lazy(_get_gen, "_gen")
dep = _Lazy(_get_dep, "_dep")
inv = _Lazy(_get_inv, "_inv")

# ── Load API token from .env ──
from config.security import API_TOKEN as _AT  # noqa: E402

if not _AT:
    loaded = _load_token(PROJECT_DIR)
    if loaded:
        import config.security as sec

        sec.API_TOKEN = loaded

# ── Load NEBULA_CA_PASSPHRASE from .env at startup ──
if ENV_PATH.exists():
    for line in ENV_PATH.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            if k in ("NEBULA_CA_PASSPHRASE",):
                os.environ[k] = v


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
            shutil.copy2(cfg, bak)


def _restore_from_backup():
    """Restore from backup if config is empty (сети текущего запроса)."""
    cfg = active_config_path()
    bak = cfg.with_name(cfg.name + ".bak")
    if cfg.exists() and cfg.stat().st_size == 0 and bak.exists():
        shutil.copy2(bak, cfg)


def _protect_config():
    """Mark config as protected — prevents accidental wipe (сети текущего запроса)."""
    _BACKUP_SENTINEL.touch(exist_ok=True)
    bak = active_config_path().with_name(active_config_path().name + ".bak")
    try:
        bak.chmod(0o444)
        _BACKUP_SENTINEL.chmod(0o444)
    except OSError:
        pass


def _check_wipe():
    """Check if config was wiped — restore if so (сети текущего запроса)."""
    cfg = active_config_path()
    bak = cfg.with_name(cfg.name + ".bak")
    if cfg.exists() and cfg.stat().st_size == 0 and bak.exists():
        shutil.copy2(bak, cfg)
        _BACKUP_SENTINEL.chmod(0o644)
        bak.chmod(0o644)


def save_validated_config(data: dict) -> None:
    """Единая точка сохранения мастер-конфига: валидация → backup → запись.

    ValueError при невалидных данных (роутеры превращают в 400).
    Используется из save_config, import_config, import_map.
    """
    is_valid, error = val.validate(data)
    if not is_valid:
        raise ValueError(error)
    _backup_config()
    ensure_networks_dir()
    with open(active_config_path(), "w", encoding="utf-8") as f:
        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)


def _read_env():
    if ENV_PATH.exists():
        return ENV_PATH.read_text()
    return ""


def _write_env(text: str):
    ENV_PATH.write_text(text)


def _set_env_var(key: str, value: str):
    """Set variable in .env and os.environ."""
    if key not in ALLOWED_ENV_KEYS:
        raise ValueError(f"Unauthorized env key: {key}")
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
    result = subprocess.run(["which", "nebula-cert"], capture_output=True, text=True)
    if result.returncode == 0:
        return result.stdout.strip()
    return None


def local_nebula_arch() -> str | None:
    """Return the Nebula platform string for the current machine, or None."""
    from config.arch_map import uname_to_nebula_arch

    return uname_to_nebula_arch(os.uname().machine)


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


def active_config_path() -> Path:
    """Путь к мастер-конфигу сети текущего запроса."""
    return get_config_path(current_network())


def active_output_dir() -> Path:
    """Каталог выходных артефактов сети текущего запроса (Фаза 5).

    - "default" → OUTPUT_DIR (плоская раскладка output/<узел>/ — существующее
      поведение и боевые данные не трогаются, A4).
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


# ── Фаза 4 (D5/A3): маяк read-only для админа сети ──


def _default_lighthouse_public() -> tuple[str, str]:
    """(public_ip, ssh_user) маяка сети default — единого маяка всего проекта.

    Маяк ОДИН: машина, на которой работает это приложение. Публичный IP и
    ssh-хост одинаковы во всех сетях; от сети к сети отличаются только
    nebula IP и порт (задаёт супер-админ). Пустая строка, если в конфиге
    default нет маяка с public_ip.
    """
    try:
        import yaml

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


def placeholder_lighthouse(network_name: str) -> dict:
    """A3: маяк-заглушка — появляется в каждой новой сети автоматически при создании.

    Дизайн (утверждён пользователем 2026-12-12): маяк ОДИН — машина, где
    установлено это приложение. Публичный IP и ssh-хост маяка во всех сетях
    ОДИНАКОВЫ (копируются из сети default); маяки разных сетей отличаются
    только nebula IP и портом (их задаёт супер-админ). Папка деплоя конфига
    новой сети на маяке: /etc/nebula-<имя-сети> — зашита в ssh_target
    заглушки. Для админа сети маяк READ-ONLY (D5): вся секция lighthouse
    принудительно берётся из хранилища, ssh_target он изменить не может.
    """
    public_ip, ssh_user = _default_lighthouse_public()
    ssh_target = f"{ssh_user}@{public_ip}:/etc/nebula-{network_name}" if public_ip else ""
    return {
        "am_lighthouse": True,
        "am_relay": False,
        "groups": [],
        "nebula_ip": {"ipv4": "0.0.0.0/32"},  # nebula IP — отличие сети, задаёт супер-админ
        "ip_suffix": 1,
        "port": "4242",
        "public_ip": public_ip,  # единый для всех сетей (маяк один)
        "ssh_target": ssh_target,  # /etc/nebula-<имя-сети> на маяке; админ сети не меняет (D5)
        # Тип маяка ВСЕГДА "server" (единственный допустимый тип маяка —
        # в UI-селекте типов нет значения "lighthouse", а боевой маяк RU имеет _node_type: server)
        "_node_type": "server",
        "_placeholder": True,
        "_map_id": network_name,
        "_map_x": 0,
        "_map_y": 0,
    }


def stored_lighthouse_section() -> dict:
    """Секция lighthouse из хранилища текущей сети (D5: payload игнорируется для маяка)."""
    path = active_config_path()
    if not path.exists():
        return {}
    try:
        import yaml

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
    """D5-принуждение ЕДИНСТВЕННАЯ точка: секция lighthouse для админа сети
    всегда берётся ИЗ ХРАНИЛИЩА (payload игнорируется).

    Если хранилище пусто и файла сети ещё нет — сидируется маяк-заглушка (A3),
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
    data["lighthouse"] = stored
    return data
