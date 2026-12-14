"""Якорь гидиены доков: публичные доки и комментарии кода не содержат
трекерных маркеров (даты-требования, ID находок, номера фаз, ссылки на
внутренние файлы плана). Канонические паттерны — P3 плана 2026-12-14.

Сканит все отслеживаемые git-ом текстовые файлы, кроме себя и .gitignore.
"""

import re
import subprocess
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
SELF = "tests/test_docs_hygiene.py"

# Канонические паттерны трекерных маркеров
PATTERNS = [
    # Даты-требования в скобках: "(2026-12-14)", "(требование 2026-12-13)",
    # "(requirement ...)", "(дизайн ...)", "(design ...)"
    r"\(\s*(?:требование |requirement |дизайн |design )?20\d\d-\d\d-\d\d",
    # ID находок в скобках: "(D5)", "(A10)", "(D4/D5)", "(C1)"
    r"\([A-Z]\d{1,2}[,/)]",
    # "аудит A1" / "audit A3"
    r"(?:аудит|audit)\s+[A-Z]\d",
    # Номера фаз: "Фаза 4", "Phase 5"
    r"\b(?:Фаза|Phase)\s+\d",
    # Ссылки на утверждение пользователем
    r"утверждён пользователем|approved by the user",
    # Ссылки на внутренний файл плана
    r"\btask_plan\.md\b",
    # Голые маркеры без скобок: "Требование 2026-12-13:", "requirement 2026-...",
    # "Дизайн 2026-...", "design 2026-..."
    r"(?:требование|requirement|дизайн|design)\s+20\d\d",
    # Формулировки-ссылки на внутренний трекер: "прямое требование",
    # "explicit requirement" (публичные доки описывают поведение, не историю задач)
    r"прямое требование|explicit requirement",
]

# Композиция паттернов: case-sensitive только для ID-находок ([A-Z]\d);
# текстовые паттерны — с (?i), чтобы ловить и "Требование 2026-12-14"
_COMPILED_SPECS = [
    (0, re.IGNORECASE),  # даты-требования
    (1, 0),  # ID находок — строго заглавные
    (2, re.IGNORECASE),  # аудит/audit
    (3, re.IGNORECASE),  # Фаза/Phase
    (4, re.IGNORECASE),  # утверждён пользователем
    (5, 0),  # task_plan.md
    (6, re.IGNORECASE),  # голые маркеры
    (7, re.IGNORECASE),  # прямое требование/explicit requirement
]
COMPILED = [re.compile(PATTERNS[i], fl) for i, fl in _COMPILED_SPECS]


def _tracked_text_files():
    out = subprocess.run(
        ["git", "-C", str(PROJECT), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
    )
    for rel in out.stdout.splitlines():
        if rel in (SELF, ".gitignore"):
            continue
        if rel.endswith((".png", ".jpg", ".jpeg", ".gif", ".ico")):
            continue
        path = PROJECT / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # бинарные файлы пропускаем
        yield rel, text


def test_no_tracker_markers_in_tracked_files():
    """Ни один отслеживаемый файл не содержит трекерных маркеров."""
    violations = []
    for rel, text in _tracked_text_files():
        for lineno, line in enumerate(text.splitlines(), 1):
            for rx in COMPILED:
                m = rx.search(line)
                if m:
                    violations.append(f"{rel}:{lineno}: {m.group(0)!r}")
    assert not violations, (
        "Найдены трекерные маркеры в отслеживаемых файлах "
        "(публичные доки не должны содержать внутренние пометки):\n" + "\n".join(violations[:40])
    )
