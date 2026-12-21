"""Тест-якорь: сервисные связи на карте (членство в сервис-группе).

Запускает tests/service_connections_check.mjs через node — тот извлекает чистые
функции из public/app.js и проверяет на моках: связь появляется сама при
совпадении группы источника с сервис-группой цели, а удаление связи (✕)
вырезает группу у узла целиком. Предотвращает регрессию поведения
«удалить связь → потерять группу».
"""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "tests" / "service_connections_check.mjs"


def test_service_connections_node_check():
    assert CHECK.exists(), "tests/service_connections_check.mjs не найден"
    result = subprocess.run(
        ["node", str(CHECK)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = (result.stdout + result.stderr).strip()
    assert result.returncode == 0, "node-якорь сервисных связей упал:\n" + output
    assert "0 failed" in output, "неожиданный вывод node-якоря:\n" + output
