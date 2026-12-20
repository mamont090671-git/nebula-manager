"""Гигиена shell-скриптов: содержимое скриптов закреплено якорными тестами.

Паттерн тот же, что у test_dockerfile_entrypoint_exists / test_deploy_sh_non_root_layout:
тест парсит содержимое файла скрипта и ассертит наличие нужной механики.
"""

from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


def test_entrypoint_chown_hint_uses_runtime_uid():
    """Подсказка chown в entrypoint.sh печатает фактический UID процесса, не зашитое число.

    Зашитое число расходится с UID пользователя nebula в образе (README/Dockerfile
    говорят 999:999): пользователь меняет владельца не того UID — данные тихо
    уезжают в /tmp/nebula-data и теряются при пересоздании контейнера.
    """
    text = (PROJECT / "entrypoint.sh").read_text(encoding="utf-8")
    assert "$(id -u):$(id -g)" in text, "подсказка chown должна печатать $(id -u):$(id -g)"
    assert "1000:1000" not in text, "в entrypoint.sh не должно быть зашитого UID 1000:1000"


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
