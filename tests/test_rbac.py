"""RBAC tests: resolve_identity, tokens.yaml storage, /api/tokens endpoints.

плана Multi-network + RBAC.
"""

import hashlib
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

import config.security as sec
from main import app


@pytest.fixture
def tokens_env(tmp_path, monkeypatch):
    """Изолированный tokens.yaml + включённая аутентификация (TEST_MODE выключен)."""
    tokens_path = tmp_path / "tokens.yaml"
    monkeypatch.setenv("NEBULA_MANAGER_TOKENS_PATH", str(tokens_path))
    monkeypatch.delenv("NEBULA_MANAGER_TEST_MODE", raising=False)
    monkeypatch.setattr(sec, "API_TOKEN", "super-secret-token")
    monkeypatch.setenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0")
    return tokens_path


@pytest.fixture
def client():
    return TestClient(app)


# ── validate_network_name ──


@pytest.mark.parametrize("name", ["net1", "Net1", "XXX", "my-network", "a_b-c", "x" * 15])
def test_validate_network_name_ok(name):
    assert sec.validate_network_name(name) == name


@pytest.mark.parametrize(
    "name",
    ["", "   ", "сеть", "my net", "a.b", "x" * 16, "cyril" + "лица123"],
)
def test_validate_network_name_rejects(name):
    with pytest.raises(ValueError):
        sec.validate_network_name(name)


# ── tokens.yaml storage ──


def test_issue_token_stores_hash_not_plaintext(tokens_env):
    from api import db

    plain = sec.issue_token("net1")
    conn = db.connect()
    try:
        rows = conn.execute("SELECT hash, network FROM tokens").fetchall()
    finally:
        conn.close()
    hashes = [r["hash"] for r in rows]
    # открытого текста в хранилище НЕТ — только sha256-хэши
    assert plain not in hashes
    assert hashlib.sha256(plain.encode()).hexdigest() in hashes
    assert any(r["network"] == "net1" for r in rows)


def test_issue_token_revoke_list_roundtrip(tokens_env):
    t1 = sec.issue_token("net1")
    t2 = sec.issue_token("net2")
    tokens = sec.list_tokens()
    assert len(tokens) == 2
    assert {t["network"] for t in tokens} == {"net1", "net2"}
    # Открытого текста в списке нет
    assert all("token" not in t for t in tokens)

    hash8 = hashlib.sha256(t1.encode()).hexdigest()[:8]
    assert sec.revoke_token(hash8) is True
    assert len(sec.list_tokens()) == 1
    # Отзыв несуществующего → False
    assert sec.revoke_token("deadbeef") is False
    # Отозванный токен больше не резолвится
    assert sec.resolve_identity({"x-api-token": t1}) is None
    assert sec.resolve_identity({"x-api-token": t2}) is not None


# ── resolve_identity matrix ──


def test_identity_test_mode(tokens_env, monkeypatch):
    monkeypatch.setenv("NEBULA_MANAGER_TEST_MODE", "1")
    ident = sec.resolve_identity({})
    assert ident == {"role": "super", "network": None}


def test_identity_no_auth_configured(monkeypatch, tmp_path):
    monkeypatch.setenv("NEBULA_MANAGER_TOKENS_PATH", str(tmp_path / "none.yaml"))
    monkeypatch.delenv("NEBULA_MANAGER_TEST_MODE", raising=False)
    monkeypatch.setattr(sec, "API_TOKEN", None)
    # Аутентификация не настроена вообще → текущее поведение: пропускаем всё
    assert sec.resolve_identity({}) == {"role": "super", "network": None}


def test_identity_super_token_bearer_and_header(tokens_env):
    bearer = "Bear" + "er"
    assert sec.resolve_identity({"authorization": bearer + " super-secret-token"}) == {"role": "super", "network": None}
    assert sec.resolve_identity({"x-api-token": "super-secret-token"}) == {"role": "super", "network": None}


def test_identity_wrong_token_rejected(tokens_env):
    assert sec.resolve_identity({"x-api-token": "wrong"}) is None
    assert sec.resolve_identity({}) is None


def test_identity_network_token(tokens_env):
    token = sec.issue_token("office")
    ident = sec.resolve_identity({"x-api-token": token})
    assert ident == {"role": "network", "network": "office"}


def test_identity_expired_network_token_rejected(tokens_env):
    from api import db

    expired = "expired-token-value"
    conn = db.connect()
    db.init_schema(conn)
    conn.execute(
        "INSERT INTO tokens (hash, network, expires_at, created) VALUES (?,?,?,?)",
        (hashlib.sha256(expired.encode()).hexdigest(), "net1", int(time.time()) - 100, 0),
    )
    conn.close()
    assert sec.resolve_identity({"x-api-token": expired}) is None


def test_identity_expired_super_token_rejected(tokens_env, monkeypatch):
    monkeypatch.setenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", str(int(time.time()) - 100))
    assert sec.resolve_identity({"x-api-token": "super-secret-token"}) is None


def test_token_status_public_without_token(client, monkeypatch):
    """GET /api/env/token-status — публичный эндпоинт (public_paths, main.py:189):
    запрос БЕЗ токена → 200. TEST_MODE выключен + API_TOKEN настроен → без токена
    identity=None, поэтому публичность закреплена по-настоящему: удаление
    эндпоинта из public_paths → 401 (реплика). Состав полей: set(keys) —
    тихое добавление красит тест (info-утечка неаутентифицированным)."""
    monkeypatch.delenv("NEBULA_MANAGER_TEST_MODE", raising=False)
    monkeypatch.setattr(sec, "API_TOKEN", "secret-token")
    monkeypatch.setenv("NEBULA_MANAGER_API_TOKEN", "secret-token")
    monkeypatch.setenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", str(int(time.time()) + 86400 * 10))
    r = client.get("/api/env/token-status")
    assert r.status_code == 200  # публичный — без токена
    body = r.json()
    assert set(body.keys()) == {"has_token", "expires_at", "days_remaining", "expired"}
    assert body["has_token"] is True
    assert body["expired"] is False


def test_set_env_var_token_refreshes_module_global(monkeypatch, tmp_path):
    """_set_env_var(NEBULA_MANAGER_API_TOKEN) должен обновлять sec.API_TOKEN глобально,
    иначе resolve_identity продолжит сравнивать со старым токеном до перезапуска."""
    from api import shared

    monkeypatch.setattr(shared, "ENV_PATH", tmp_path / ".env")
    monkeypatch.delenv("NEBULA_MANAGER_TEST_MODE", raising=False)
    # регистрируем исходное значение, чтобы monkeypatch откатил os.environ после теста
    monkeypatch.setenv("NEBULA_MANAGER_API_TOKEN", "old-token-value")
    monkeypatch.setattr(sec, "API_TOKEN", "old-token-value")
    shared._set_env_var("NEBULA_MANAGER_API_TOKEN", "new-token-value")
    assert sec.API_TOKEN == "new-token-value"
    assert sec.resolve_identity({"x-api-token": "new-token-value"}) == {"role": "super", "network": None}
    assert sec.resolve_identity({"x-api-token": "old-token-value"}) is None


class TestB5DockerEnvResilience:
    """.env как каталог / read-only (docker-монтирование) не роняет старт и запросы."""

    def test_write_token_best_effort_when_env_is_directory(self, monkeypatch, tmp_path):
        env_dir = tmp_path
        (env_dir / ".env").mkdir()  # docker создаёт каталог вместо файла
        monkeypatch.setattr(sec, "_get_project_dir", lambda: env_dir)
        monkeypatch.setenv("NEBULA_MANAGER_API_TOKEN", "")
        monkeypatch.setenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", "0")
        # не должно бросать; токен живёт в os.environ
        sec._write_token_to_env("tok-123", 999)
        import os

        assert os.environ["NEBULA_MANAGER_API_TOKEN"] == "tok-123"
        assert sec.API_TOKEN == "tok-123"

    def test_load_token_returns_none_when_env_is_directory(self, monkeypatch, tmp_path):
        (tmp_path / ".env").mkdir()
        assert sec._load_token(tmp_path) is None

    def test_ensure_initial_token_survives_env_directory(self, monkeypatch, tmp_path):
        (tmp_path / ".env").mkdir()
        monkeypatch.setattr(sec, "_get_project_dir", lambda: tmp_path)
        monkeypatch.delenv("NEBULA_MANAGER_API_TOKEN", raising=False)
        monkeypatch.delenv("NEBULA_MANAGER_TOKEN_EXPIRES_AT", raising=False)
        sec.ensure_initial_token()  # не должно падать
        import os

        assert len(os.environ.get("NEBULA_MANAGER_API_TOKEN", "")) >= 32

    def test_dockerfile_entrypoint_exists(self):
        """Dockerfile должен содержать ENTRYPOINT на entrypoint.sh."""
        from pathlib import Path

        dockerfile = (Path(__file__).resolve().parent.parent / "Dockerfile").read_text()
        entrypoint_line = [ln for ln in dockerfile.splitlines() if ln.startswith("ENTRYPOINT")]
        assert len(entrypoint_line) == 1, "ENTRYPOINT не найден в Dockerfile"
        assert "entrypoint.sh" in entrypoint_line[0]

    def test_nebula_version_single_source(self):
        """NEBULA_VERSION в Dockerfile ARG должен совпадать с api/config.py — расхождение версий не проходит CI."""
        import re
        from pathlib import Path

        from api.config import NEBULA_VERSION

        dockerfile = (Path(__file__).resolve().parent.parent / "Dockerfile").read_text()
        m = re.search(r"^ARG NEBULA_VERSION=(\S+)", dockerfile, re.MULTILINE)
        assert m, "ARG NEBULA_VERSION не найден в Dockerfile"
        assert m.group(1) == NEBULA_VERSION, (
            f"Расхождение версий nebula: Dockerfile={m.group(1)} != api/config.py={NEBULA_VERSION}"
        )

    def test_set_env_var_survives_env_readonly(self, monkeypatch, tmp_path):
        """.env read-only (compose :ro) → _set_env_var не бросает, значение попадает в os.environ."""
        from api import shared

        env_file = tmp_path / ".env"
        env_file.write_text("")
        env_file.chmod(0o444)
        monkeypatch.setattr(shared, "ENV_PATH", env_file)
        monkeypatch.setenv("ALLOW_SHUTDOWN", "false")
        shared._set_env_var("ALLOW_SHUTDOWN", "true")  # не должно бросать
        import os

        assert os.environ["ALLOW_SHUTDOWN"] == "true"

    def test_set_env_var_survives_env_is_directory(self, monkeypatch, tmp_path):
        """.env — каталог (docker-монтирование) → _set_env_var не бросает."""
        from api import shared

        (tmp_path / ".env").mkdir()
        monkeypatch.setattr(shared, "ENV_PATH", tmp_path / ".env")
        monkeypatch.setenv("ALLOW_SHUTDOWN", "false")
        shared._set_env_var("ALLOW_SHUTDOWN", "true")  # не должно бросать
        import os

        assert os.environ["ALLOW_SHUTDOWN"] == "true"

    def test_write_env_chmods_0600(self, monkeypatch, tmp_path):
        """.env, созданный через API, получает права 0600 (содержит токены)."""
        from api import shared

        env_file = tmp_path / ".env"
        monkeypatch.setattr(shared, "ENV_PATH", env_file)
        shared._write_env("NEBULA_MANAGER_API_TOKEN=***\n")
        assert env_file.stat().st_mode & 0o777 == 0o600


# ── /api/tokens endpoints ──


def test_api_tokens_requires_auth(client, tokens_env):
    # Без токена → 401 (middleware)
    assert client.get("/api/tokens").status_code == 401


def test_api_tokens_super_only(client, tokens_env):
    headers = {"x-api-token": "super-secret-token"}
    # Список: супер-админу доступен
    r = client.get("/api/tokens", headers=headers)
    assert r.status_code == 200
    assert r.json() == {"tokens": []}

    # Создание
    r = client.post("/api/tokens", headers=headers, json={"network": "net1"})
    assert r.status_code == 200
    body = r.json()
    assert body["network"] == "net1"
    assert body["token"]

    # Список показывает токен без открытого текста
    r = client.get("/api/tokens", headers=headers)
    tokens = r.json()["tokens"]
    assert len(tokens) == 1
    assert tokens[0]["network"] == "net1"
    assert "token" not in tokens[0]

    # Отзыв по hash8
    hash8 = tokens[0]["hash8"]
    r = client.delete(f"/api/tokens/{hash8}", headers=headers)
    assert r.status_code == 200
    assert client.get("/api/tokens", headers=headers).json() == {"tokens": []}
    # Повторный отзыв → 404
    assert client.delete(f"/api/tokens/{hash8}", headers=headers).status_code == 404


def test_api_tokens_network_admin_forbidden(client, tokens_env):
    headers = {"x-api-token": "super-secret-token"}
    r = client.post("/api/tokens", headers=headers, json={"network": "net1"})
    net_token = r.json()["token"]

    # Админ сети не управляет токенами
    assert client.get("/api/tokens", headers={"x-api-token": net_token}).status_code == 403
    assert client.post("/api/tokens", headers={"x-api-token": net_token}, json={"network": "net2"}).status_code == 403
    assert client.delete("/api/tokens/abcd1234", headers={"x-api-token": net_token}).status_code == 403


def test_api_certs_rotate_network_admin_forbidden(client, tokens_env):
    """F8: /api/certs/rotate-* — только супер-админ (ротация CA деплоит на все узлы).

    Админ сети получает 403 от RBAC-мидлвари (_SERVER_ONLY_PREFIXES содержит
    /api/certs/rotate). Якорь: без префикса в списке rotate-эндпоинты были бы
    доступны админу сети (массовый деплой в обход воли супер-админа).
    """
    headers = {"x-api-token": "super-secret-token"}
    r = client.post("/api/tokens", headers=headers, json={"network": "net1"})
    net_headers = {"x-api-token": r.json()["token"]}
    for path in ("/api/certs/rotate-prepare", "/api/certs/rotate-deploy", "/api/certs/rotate-finish"):
        resp = client.post(path, headers=net_headers, json={"phase": "trust"})
        assert resp.status_code == 403, f"{path}: ожидался 403 для админа сети, получен {resp.status_code}"


def test_api_tokens_invalid_network_name(client, tokens_env):
    headers = {"x-api-token": "super-secret-token"}
    r = client.post("/api/tokens", headers=headers, json={"network": " Сеть "})
    assert r.status_code == 400
    r = client.post("/api/tokens", headers=headers, json={"network": ""})
    assert r.status_code == 400
    r = client.post("/api/tokens", headers=headers, json={"network": "net1", "ttl_days": "abc"})
    assert r.status_code == 400


def test_api_tokens_default_network_rejected(client, tokens_env):
    """Токен для сети 'default' запрещён: он давал бы доступ к сети супер-админа."""
    headers = {"x-api-token": "super-secret-token"}
    for name in ("default", " default "):
        r = client.post("/api/tokens", headers=headers, json={"network": name})
        assert r.status_code == 400, name
    # 'DEFAULT' — отдельное case-sensitive имя сети (имена сетей в БД регистрозависимы,
    # дубли отсекает create_network регистронезависимым сравнением), выдача легитимна
    r = client.post("/api/tokens", headers=headers, json={"network": "DEFAULT"})
    assert r.status_code == 200
