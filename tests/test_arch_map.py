"""Tests for config.arch_map — маппинг uname.machine → nebula platform string."""

import pytest

from config.arch_map import NEBULA_ARCH_MAP, SUPPORTED_PLATFORMS, uname_to_nebula_arch


class TestUnamToNebulaArch:
    """Проверка функции uname_to_nebula_arch."""

    @pytest.mark.parametrize(
        "uname_machine,expected",
        [
            # x86 архитектуры
            ("x86_64", "amd64"),
            ("i386", "386"),
            ("i686", "386"),
            # ARM архитектуры
            ("aarch64", "arm64"),
            ("arm64", "arm64"),
            ("armv7l", "arm-7"),
            ("armhf", "arm-7"),
            ("armv6l", "arm-6"),
            ("armv5l", "arm-5"),
            # RISC-V
            ("riscv64", "riscv64"),
            # LoongArch
            ("loongarch64", "loong64"),
            # MIPS архитектуры
            ("mips", "mips"),
            # mipsb не маппим: детект энддианса в deploy.sh перезаписывает mipsb→mipsel/mips
            ("mipsel", "mipsle"),
            ("mipsle", "mipsle"),
            ("mips64", "mips64"),
            ("mips64b", "mips64"),
            ("mips64el", "mips64le"),
            ("mips64le", "mips64le"),
            # PowerPC (big-endian ppc64 — у nebula нет бинарника, намеренно отсутствует)
            ("ppc64le", "ppc64le"),
        ],
    )
    def test_known_architectures(self, uname_machine, expected):
        """Известные архитектуры маппятся корректно."""
        assert uname_to_nebula_arch(uname_machine) == expected

    def test_unknown_architecture(self):
        """Неизвестная архитектура возвращает None."""
        assert uname_to_nebula_arch("unknown_arch") is None

    def test_empty_string(self):
        """Пустая строка возвращает None."""
        assert uname_to_nebula_arch("") is None

    def test_case_sensitivity(self):
        """Маппинг чувствителен к регистру (x86_64 != X86_64)."""
        assert uname_to_nebula_arch("X86_64") is None
        assert uname_to_nebula_arch("AARCH64") is None

    def test_ppc64_big_endian_unsupported(self):
        """big-endian ppc64 намеренно не маппится: у nebula нет linux-ppc64 (только ppc64le)."""
        assert uname_to_nebula_arch("ppc64") is None
        assert uname_to_nebula_arch("ppc64le") == "ppc64le"


class TestNebulaArchMap:
    """Проверка словаря NEBULA_ARCH_MAP."""

    def test_map_not_empty(self):
        """Словарь не пуст."""
        assert len(NEBULA_ARCH_MAP) > 0

    def test_all_values_are_strings(self):
        """Все значения — строки."""
        for key, value in NEBULA_ARCH_MAP.items():
            assert isinstance(key, str), f"Ключ {key} не строка"
            assert isinstance(value, str), f"Значение {value} для ключа {key} не строка"

    def test_supported_platforms_contains_all_values(self):
        """SUPPORTED_PLATFORMS содержит все уникальные значения из NEBULA_ARCH_MAP."""
        unique_values = set(NEBULA_ARCH_MAP.values())
        for value in unique_values:
            assert value in SUPPORTED_PLATFORMS, f"{value} отсутствует в SUPPORTED_PLATFORMS"

    def test_no_duplicate_values(self):
        """Нет дубликатов значений (каждая архитектура маппится в одну платформу)."""
        # Это не ошибка, но полезно знать
        from collections import Counter

        value_counts = Counter(NEBULA_ARCH_MAP.values())
        duplicates = {v: c for v, c in value_counts.items() if c > 1}
        # _arm64 маппится из aarch64 и arm64 — это нормально
        # Но проверяем, что это осознанно
        assert "arm64" in duplicates  # aarch64 и arm64 → arm64
        assert "arm-7" in duplicates  # armv7l и armhf → arm-7
        assert "mipsle" in duplicates  # mipsel и mipsle → mipsle
        assert "mips64" in duplicates  # mips64 и mips64b → mips64
        assert "mips64le" in duplicates  # mips64el и mips64le → mips64le
        assert "386" in duplicates  # i386 и i686 → 386


def _deploy_sh_arch_keys() -> set:
    """Ключи uname-машин из блока case "$ARCH" in ... esac в deploy.sh."""
    import re
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / "templates" / "deploy.sh").read_text(encoding="utf-8")
    m = re.search(r'case "\$ARCH" in\n(.*?)\nesac', text, re.DOTALL)
    assert m, 'case "$ARCH" блок не найден в deploy.sh'
    keys = set()
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        pm = re.match(r"^([^\)]+)\)", line)
        if not pm:
            continue
        pattern = pm.group(1).strip()
        if pattern == "*":  # default-ветка
            continue
        for k in pattern.split("|"):
            k = k.strip()
            if k:
                keys.add(k)
    return keys


def test_deploy_sh_case_matches_arch_map():
    """case в deploy.sh (скачивание бинарника НА УЗЛЕ) == ключи arch_map (машина менеджера).

    Дубль константы между файлами разных технологий (Python-карта ↔ bash case) —
    расхождение ловит этот якорь. Обе стороны покрывают одни и те же uname-машины,
    все с реальными бинарниками nebula (big-endian ppc64 отсутствует с обеих сторон —
    у nebula нет такого бинарника).
    """
    map_keys = set(NEBULA_ARCH_MAP)
    sh_keys = _deploy_sh_arch_keys()
    assert sh_keys == map_keys, (
        f"deploy.sh case и arch_map разошлись: "
        f"в arch_map но не в deploy.sh: {sorted(map_keys - sh_keys)}; "
        f"в deploy.sh но не в arch_map: {sorted(sh_keys - map_keys)}"
    )
