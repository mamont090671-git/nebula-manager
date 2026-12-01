"""Shared state, helpers, and dependencies for all API routers."""

import os
import shutil
import subprocess
from pathlib import Path

from config.security import (
    _load_token,  # noqa: E402
    secure_output_dir,  # noqa: F401,E402
)

# ── Project paths ──
PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_DIR / "config-nebula.yaml"
TEMPLATE_PATH = PROJECT_DIR / "templates" / "config.yaml"
OUTPUT_DIR = PROJECT_DIR / "output"
FOR_ALL_DIR = PROJECT_DIR / "for-all"
BACKUP_PATH = PROJECT_DIR / "config-nebula.yaml.bak"
_BACKUP_SENTINEL = PROJECT_DIR / ".config-protected"
ENV_PATH = PROJECT_DIR / ".env"
ALLOWED_ENV_KEYS = {"NEBULA_CA_PASSPHRASE"}

# ── Module instances ──
from config import deployer as dep_mod  # noqa: E402
from config import generator as gen_module  # noqa: E402
from config import inventory as inv_module  # noqa: E402
from config import validator as val_module  # noqa: E402

val = val_module.ConfigValidator()
gen = gen_module.ConfigGenerator()
dep = dep_mod.Deployer()
inv = inv_module.InventoryManager()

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


NEBULA_ARCH_MAP = {
    "x86_64": "amd64",
    "i386": "386",
    "i686": "386",
    "aarch64": "arm64",
    "arm64": "arm64",
    "armv7l": "arm-7",
    "armhf": "arm-7",
    "armv6l": "arm-6",
    "armv5l": "arm-5",
    "riscv64": "riscv64",
    "loongarch64": "loong64",
    "mips": "mips",
    "mipsb": "mips",
    "mipsel": "mipsle",
    "mipsle": "mipsle",
    "mips64": "mips64",
    "mips64b": "mips64",
    "mips64el": "mips64le",
    "mips64le": "mips64le",
    "ppc64le": "ppc64le",
    "ppc64": "ppc64",
}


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
    return NEBULA_ARCH_MAP.get(os.uname().machine)
