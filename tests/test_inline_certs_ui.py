"""
Тест-якорь обвязки чекбокса inline_certs в модалке узла.

Проверяет наличие всех точек синхронизации: markup чекбокса (index.html) +
сброс в openAddNode, чтение в openEditNode, чтение/запись в saveNodeModal
(app.js). Защита от случайного удаления обвязки — модалка узла имеет три
синхронных места, выпадение одного молча ломает сохранение/чтение флага.
"""

from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "public"


def _read(name: str) -> str:
    return (PUBLIC / name).read_text(encoding="utf-8")


def test_inline_certs_checkbox_in_modal():
    """Чекбокс присутствует в разметке модалки узла (английская подпись)."""
    html = _read("index.html")
    assert 'id="nm-inline-certs"' in html
    assert "Inline certs" in html


def test_inline_certs_wiring_app_js():
    """app.js: все точки синхронизации чекбокса обвязаны."""
    js = _read("app.js")
    # openAddNode — сброс для нового узла
    assert "getElementById('nm-inline-certs').checked = false" in js
    # openEditNode — чтение значения узла
    assert "getElementById('nm-inline-certs').checked = !!n.inline_certs" in js
    # saveNodeModal — чтение из чекбокса
    assert "const inline_certs = document.getElementById('nm-inline-certs').checked" in js
    # saveNodeModal — запись в editingNode (редактирование)
    assert "editingNode.inline_certs = inline_certs" in js
    # saveNodeModal — payload newNode (создание)
    assert "use_relays, inline_certs," in js
