"""Тест-якорь: порядок наложения модалок и поведение Escape.

Класс бага: confirm-modal делила .modal-overlay (z-index 200) со всеми
остальными модалками; при равном z-index стопку решает порядок в DOM —
ca-rotate-modal (позже в DOM) перекрывала открытую поверх неё confirm-модалку
( CA-rotation wizard: Start → подтверждение за визиром, недоступно для клика).
Второй симптом класса: обработчик Escape без return гасил по одному нажатию
весь стек открытых диалогов.

Якоря: #confirm-modal имеет явный z-index строго больше .modal-overlay;
каждая ветка Escape-обработчика закрывает один диалог и делает return.
"""

import re
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "public"


def _read(name: str) -> str:
    return (PUBLIC / name).read_text(encoding="utf-8")


def _zindex(css_block: str) -> int:
    m = re.search(r"z-index:\s*(\d+)", css_block)
    assert m, "no z-index in CSS block"
    return int(m.group(1))


def test_confirm_modal_above_other_modals():
    """#confirm-modal строго выше .modal-overlay — стек диалогов."""
    html = _read("index.html")
    overlay = re.search(r"\.modal-overlay\s*\{([^}]*)\}", html)
    confirm = re.search(r"#confirm-modal\s*\{([^}]*)\}", html)
    assert overlay, "правило .modal-overlay не найдено"
    assert confirm, (
        "у #confirm-modal нет явного z-index: при равном z-index стопку "
        "решает DOM, и модалка позже в DOM накрывает confirm"
    )
    assert _zindex(confirm.group(1)) > _zindex(overlay.group(1))


def test_escape_closes_only_topmost_dialog():
    """Escape-обработчик: каждая ветка закрытия заканчивается return."""
    js = _read("app.js")
    handler = None
    for m in re.finditer(r"document\.addEventListener\('keydown', e => \{(.*?)\n\}\);", js, re.S):
        if "hideConfirm()" in m.group(1):
            handler = m.group(1)
            break
    assert handler, "Escape-обработчик с hideConfirm не найден"
    pattern = re.compile(r"(hideConfirm|closePassphraseModal|closeCaRotateModal|closeTokenRotateModal)\(\);")
    found = list(pattern.finditer(handler))
    assert len(found) >= 3, "ожидаются ветки закрытия диалогов в обработчике"
    for m in found:
        tail = handler[m.end() : m.end() + 40].lstrip()
        assert tail.startswith("return;"), (
            f"ветка Escape {m.group(1)}() без return после закрытия — одно нажатие гасит весь стек открытых диалогов"
        )
