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
