"""Гигиена shell-скриптов: содержимое скриптов закреплено якорными тестами.

Паттерн тот же, что у test_deploy_sh_non_root_layout:
тест парсит содержимое файла скрипта и ассертит наличие нужной механики.
"""

from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


def test_enable_auth_start_server_venv_and_liveness():
    """start_server в enable-auth.sh: venv, проектный лог, проверка живости.

    Без активации .venv на хосте, где uvicorn есть только в venv, новый сервер
    не стартует, а скрипт после sleep 2 рапортует успех (старый процесс уже убит
    pkill) — API лежит, токен при этом уже перевыпущен.
    """
    text = (PROJECT / "enable-auth.sh").read_text(encoding="utf-8")
    assert ".venv/bin/activate" in text, "start_server должен активировать .venv (паттерн run.sh)"
    assert "/tmp/nebula-manager.log" not in text, "лог должен писаться в $SCRIPT_DIR, не в /tmp"
    assert "kill -0" in text, "нужна проверка живости процесса после старта"
