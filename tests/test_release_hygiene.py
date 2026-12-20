"""Гигиена релиза: версия приложения — единственный источник pyproject.toml.

importlib.metadata читает версию из метаданных установленного пакета
(pip install -e ., образ Docker). Fallback-константа main.py (_FALLBACK_VERSION)
обязана совпадать с pyproject.toml — для запуска из исходников без установки.
Последний git-тег не должен превышать версию pyproject: тег без бампа версии —
то самое расхождение, которое этот якорь ловит. Сравнение с тегом — «не
превышает», а не «равен»: между коммитом бампа и пушем тега pyproject уже
впереди последнего тега — нормальное окно релиза.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))


def _pyproject_version() -> str:
    text = (PROJECT_DIR / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version = "([^"]+)"', text, re.MULTILINE)
    assert m, "версия не найдена в pyproject.toml"
    return m.group(1)


def _latest_tag() -> str:
    """Последний тег по номеру версии; пусто — тегов нет или git недоступен."""
    try:
        out = subprocess.run(
            ["git", "tag", "--sort=-v:refname"],
            cwd=PROJECT_DIR,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = out.stdout.strip().splitlines()
    return lines[0] if lines else ""


def _vtuple(v: str) -> tuple:
    return tuple(int(x) for x in v.split("."))


def test_app_version_single_source():
    """pyproject.toml == fallback-константа main.py; последний тег <= pyproject."""
    import main

    py_ver = _pyproject_version()
    assert py_ver == main._FALLBACK_VERSION, (
        f"fallback-константа main.py ({main._FALLBACK_VERSION}) != версия pyproject.toml ({py_ver})"
    )

    latest = _latest_tag()
    if latest:
        tag_ver = latest.lstrip("v")
        assert _vtuple(py_ver) >= _vtuple(tag_ver), (
            f"последний тег {latest} превышает версию pyproject {py_ver} — "
            "подними версию в pyproject.toml до создания тега"
        )


def test_changelog_covers_latest_tag():
    """CHANGELOG.md содержит запись последнего тега."""
    latest = _latest_tag()
    if not latest:
        pytest.skip("git-теги недоступны — сверка CHANGELOG пропущена")
    changelog = (PROJECT_DIR / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [v{latest.lstrip('v')}]" in changelog, f"CHANGELOG.md не содержит запись последнего тега {latest}"
