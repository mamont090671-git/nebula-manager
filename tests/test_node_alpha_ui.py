"""Тест-якорь обвязки настройки прозрачности карточек (P5 плана сводной карты).

Проверяет все точки: CSS-переменные --node-card-rgb/--node-bg-alpha и фон
.node-card через них (index.html), числовое поле в модалке настроек,
раннее применение из localStorage head-скриптом (без FOUC), чтение значения
в openNetSettings и живой input-листенер applyNodeAlpha (app.js).
Защита от случайного удаления обвязки: выпадение одного звена молча ломает
настройку (поле есть — значение не применяется, или наоборот).
"""

from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "public"


def _read(name: str) -> str:
    return (PUBLIC / name).read_text(encoding="utf-8")


def test_node_alpha_css_vars_and_card_background():
    """CSS: переменные определены в обоих темах, фон карточки — через них."""
    html = _read("index.html")
    assert "--node-card-rgb: 22, 27, 34;" in html  # тёмная тема (= --surface #161b22)
    assert "--node-card-rgb: 246, 248, 250;" in html  # светлая тема (= --surface #f6f8fa)
    assert "--node-bg-alpha: 1;" in html  # дефолт 100% — текущий плотный вид
    assert "background: rgba(var(--node-card-rgb), var(--node-bg-alpha));" in html


def test_node_alpha_field_in_settings_modal():
    """Числовое поле (НЕ слайдер) в модалке настроек, английская подпись."""
    html = _read("index.html")
    assert '<input type="number" id="ns-node-alpha" min="0" max="100"' in html
    assert "Node card transparency (%)" in html
    # окно настроек — два столбца
    assert "fields-grid" in html


def test_node_alpha_early_apply_head_script():
    """Head-скрипт применяет сохранённое значение до загрузки app.js (без FOUC)."""
    html = _read("index.html")
    head = html.split("</head>")[0]
    assert "nm-node-alpha" in head
    assert "--node-bg-alpha" in head


def test_node_alpha_wiring_app_js():
    """app.js: чтение в openNetSettings + живой input + запись в localStorage."""
    js = _read("app.js")
    assert "function applyNodeAlpha(raw)" in js
    assert "localStorage.getItem('nm-node-alpha')" in js
    assert "localStorage.setItem('nm-node-alpha'" in js
    assert "getElementById('ns-node-alpha')?.addEventListener('input'" in js
    # кламп 0-100
    assert "Math.max(0, Math.min(100, v))" in js
