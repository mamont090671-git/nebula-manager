"""Тест-якорь: серые связи недоступных узлов (isNodeDown / linkIsDown).

Запускает tests/link_ping_check.mjs через node — тот извлекает чистые функции
из public/app.js и проверяет на моках: узел недоступен, когда ни один
nebula-адрес не 'up' (локальный/публичный не учитываются — только VPN-связность);
связь красится серым, когда недоступен любой из её концов. Предотвращает
регрессию серой окраски связей по статусу пинга.
"""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "tests" / "link_ping_check.mjs"


def test_link_ping_node_check():
    assert CHECK.exists(), "tests/link_ping_check.mjs не найден"
    result = subprocess.run(
        ["node", str(CHECK)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = (result.stdout + result.stderr).strip()
    assert result.returncode == 0, "node-якорь серых связей упал:\n" + output
    assert "0 failed" in output, "неожиданный вывод node-якоря:\n" + output
