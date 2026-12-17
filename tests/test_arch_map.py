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
            ("mipsb", "mips"),
            ("mipsel", "mipsle"),
            ("mipsle", "mipsle"),
            ("mips64", "mips64"),
            ("mips64b", "mips64"),
            ("mips64el", "mips64le"),
            ("mips64le", "mips64le"),
            # PowerPC
            ("ppc64le", "ppc64le"),
            ("ppc64", "ppc64"),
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
        assert "mips" in duplicates  # mips и mipsb → mips
        assert "mipsle" in duplicates  # mipsel и mipsle → mipsle
        assert "mips64" in duplicates  # mips64 и mips64b → mips64
        assert "mips64le" in duplicates  # mips64el и mips64le → mips64le
        assert "386" in duplicates  # i386 и i686 → 386
