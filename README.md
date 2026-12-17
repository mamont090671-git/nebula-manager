# nebula-manager

Визуальный редактор топологии и менеджер деплоя для [Nebula VPN](https://github.com/slackhq/nebula).

🌐 **Язык:** Русский | [English](README-EN.md)

[![CI](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![ruff](https://img.shields.io/badge/lint-ruff-ff69b4.svg)](https://github.com/astral-sh/ruff)

<table>
  <tr>
    <td align="center"><b>Карта топологии</b><br><img src="screenshots/topology-map.png" width="420"></td>
    <td align="center"><b>Редактирование узла</b><br><img src="screenshots/node-editor.png" width="420"></td>
  </tr>
</table>

> **Редактор топологии** — визуальный редактор сети Nebula с холстом 100000×100000px, перетаскиваемыми узлами и связями.
> **Деплой** — генерация конфигов, сертификатов и автоматический деплой на удалённые хосты.

## Quick Start

```bash
git clone https://github.com/mamont090671-git/nebula-manager && cd nebula-manager
./install.sh        # Python, pip, venv, .env, API-токен, компиляция fast_ping
./run.sh            # запуск сервера
```

Сервер: `http://127.0.0.1:3000`. API-токен генерируется при первом запуске и пишется в `.env` (0600).

**Docker** (готовый multi-arch образ тянется из GHCR, компиляция не нужна):

```bash
docker compose up -d
```

Образ: `ghcr.io/mamont090671-git/nebula-manager:latest` (при выпуске тега `vX.Y.Z` тег `latest` обновляется параллельно; версия закреплена за тегом `vX.Y.Z`). Сборка из исходников — через override: `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build`.

## Базовый сценарий

1. Откройте веб-интерфейс, введите API-токен (модал при входе).
2. `+ Node` → первый узел (Lighthouse): Name, Type=Server, Nebula Port, IP Suffix, Groups, SSH target. Сохранение первого узла создаёт `config-nebula.yaml`.
3. Остальные узлы: IP заполняются автоматически от lighthouse (Base IPv4/IPv6, IP Suffix = suffix_lh+1, Nebula IP).
4. Генерация конфигов и сертификатов, деплой — через UI или REST API (подробно: [docs/usage.md](docs/usage.md)).

## Документация

| Тема | Файл |
|------|------|
| Сценарий использования: аутентификация, первый узел, генерация, деплой, Ansible | [docs/usage.md](docs/usage.md) |
| Архитектура: структура проекта, конфигурация (.env), безопасность, ACL, блокировка записи, Docker | [docs/architecture.md](docs/architecture.md) |
| Несколько сетей и роли: изоляция, RBAC, скоупинг, хранилище, миграции | [docs/multi-network.md](docs/multi-network.md) |
| Узел-шлюз и узлы без SSH: ОС-настройка при деплое, gateway-setup.sh, архивная автоматизация | [docs/gateway.md](docs/gateway.md) |
| REST API: все 41 эндпоинтов | [docs/api/README.md](docs/api/README.md) |

## Бэкапы, восстановление и миграции

Состояние сети — это файлы в каталоге состояния (`data/` в Docker, корень проекта при native-запуске): `config-nebula.yaml` (+ `networks/*.yaml` для именованных сетей), `tokens.yaml`, `.env`.

**Что бэкапить:**

| Файл | Что содержит |
|------|--------------|
| `config-nebula.yaml` | Мастер-конфиг сети default (узлы, группы, IP) |
| `networks/*.yaml` | Конфиги именованных сетей |
| `tokens.yaml` | Хэши токенов админов сетей |
| `.env` | API-токен, CA-passphrase, флаги |
| `output/` | Сгенерированные конфиги + CA + сертификаты узлов |

**Автоматика:**
- Перед каждой записью конфиг получает `.bak`-бэкап; при старте сервера битый/пустой конфиг автоматически восстанавливается из `.bak`
- Атомарная запись (tmp + fsync + rename): краш не оставляет обрезанный файл

**Ручной бэкап** (только супер-админ): `POST /api/backup/create` — tar.gz с `config-nebula.yaml` + всем `output/`. Восстановление: распаковать архив, вернуть `config-nebula.yaml` и `output/` на место, перезапустить сервер.

**Миграции при обновлении версий:** при старте сервера выполняются идемпотентные миграции (логи в stdout, бэкап каждого правленого `networks/<имя>.yaml` — `.bak`): уникальные listen-порты сетей, `dev`/`net-name`, `am_relay` у маяков, очистка пути из `ssh_target`, удаление legacy-юнита `nebula.service`. Ручных шагов при обновлении не требуется; перед обновлением рекомендуется сохранить копию каталога состояния.

## Тесты

```bash
pytest tests/ -v
```

## Лицензия

MIT License — см. [LICENSE](LICENSE).
