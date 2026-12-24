"""Nebula binary architecture mapping — uname.machine → nebula platform string.

Single source of truth for all architecture lookups. Zero dependencies.
"""

NEBULA_ARCH_MAP: dict[str, str] = {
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
    "mipsel": "mipsle",
    "mipsle": "mipsle",
    "mips64": "mips64",
    "mips64b": "mips64",
    "mips64el": "mips64le",
    "mips64le": "mips64le",
    "ppc64le": "ppc64le",
    # ppc64 (big-endian) намеренно не маппим: nebula не релизит linux-ppc64 (только ppc64le)
    # mipsb не маппим: невалидное значение os.uname().machine (MIPS энддианс определяется в deploy.sh)
}

SUPPORTED_PLATFORMS = ", ".join(sorted(set(NEBULA_ARCH_MAP.values())))


def uname_to_nebula_arch(uname_machine: str) -> str | None:
    """Map uname.machine output to a nebula binary platform string."""
    return NEBULA_ARCH_MAP.get(uname_machine)
