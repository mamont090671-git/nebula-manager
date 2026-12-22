"""Тест-якорь: маяк сети админа в UI — админ получает только пинг.

Запускает tests/admin_net_lighthouse_check.mjs через node — тот извлекает
функции из public/app.js и проверяет на моках (зеркало admin_net_lh в
config/generator.py): для маяка СЕТИ АДМИНА (ACTIVE_NETWORK != 'default')
админ-группа получает pingOnly (icmp) вместо полного доступа, а syncAdminLinks
не создаёт админ-связь allow к такому маяку. Для сети супер-админа (default) —
поведение как прежде (админ → any). Предотвращает регрессию, когда карта и
попапы рисуют «полный доступ к маяку» сети админа.
"""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "tests" / "admin_net_lighthouse_check.mjs"


def test_admin_net_lighthouse_ui_node_check():
    assert CHECK.exists(), "tests/admin_net_lighthouse_check.mjs не найден"
    result = subprocess.run(
        ["node", str(CHECK)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = (result.stdout + result.stderr).strip()
    assert result.returncode == 0, "node-якорь маяка сети админа (UI) упал:\n" + output
    assert "0 failed" in output, "неожиданный вывод node-якоря:\n" + output


def test_admin_net_lighthouse_ui_wiring():
    """UI-развёртка: секция grant скрыта для ping-only маяка, счётчик «acc» не считает пинг."""
    app_js = (ROOT / "public" / "app.js").read_text(encoding="utf-8")
    # Секция «Grant access to me» под guard'ом isAdminNetLighthouse (маяк только-пинг — не выдаём доступ).
    assert "if (!isAdminNetLighthouse(n))" in app_js, (
        "renderAccessPanel: «Grant access to me» должен прятаться для ping-only маяка сети админа"
    )
    # Счётчик «acc» на карточках считает только настоящий доступ (hasRealAccess), а не .allowed.
    assert "hasRealAccess(n.label, o.label)" in app_js and "hasRealAccess(o.label, n.label)" in app_js, (
        "renderNodes: счётчик «acc» должен считать только настоящий доступ (hasRealAccess)"
    )
