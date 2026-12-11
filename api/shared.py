"""Shared state, helpers, and dependencies for all API routers."""

import contextlib
import os
import shutil
import subprocess
from pathlib import Path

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
    """Create backup of config before write."""
    if CONFIG_PATH.exists():
        size = CONFIG_PATH.stat().st_size
        if size > 0:
            # Если .bak read-only (защита от _protect_config) — делаем writable
            if BACKUP_PATH.exists():
                with contextlib.suppress(OSError):
                    BACKUP_PATH.chmod(0o644)
            shutil.copy2(CONFIG_PATH, BACKUP_PATH)


def _restore_from_backup():
    """Restore from backup if config is empty."""
    if CONFIG_PATH.exists() and CONFIG_PATH.stat().st_size == 0 and BACKUP_PATH.exists():
        shutil.copy2(BACKUP_PATH, CONFIG_PATH)


def _protect_config():
    """Mark config as protected — prevents accidental wipe."""
    _BACKUP_SENTINEL.touch(exist_ok=True)
    try:
        BACKUP_PATH.chmod(0o444)
        _BACKUP_SENTINEL.chmod(0o444)
    except OSError:
        pass


def _check_wipe():
    """Check if config was wiped — restore if so."""
    if CONFIG_PATH.exists() and CONFIG_PATH.stat().st_size == 0 and BACKUP_PATH.exists():
        shutil.copy2(BACKUP_PATH, CONFIG_PATH)
        _BACKUP_SENTINEL.chmod(0o644)
        BACKUP_PATH.chmod(0o644)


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
    """
    network = str(network or "").strip()
    if network == "default":
        return CONFIG_PATH
    validate_network_name(network)  # ValueError → 400 в роутере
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
