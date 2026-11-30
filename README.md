# nebula-manager

Visual topology editor and deploy manager for [Nebula VPN](https://github.com/slackhq/nebula).

[![CI](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![ruff](https://img.shields.io/badge/lint-ruff-ff69b4.svg)](https://github.com/astral-sh/ruff)

| | |
|:--:|:--:|
| **Topology Map**<br>![Topology Editor](screenshots/screenshot-map.png) | **Link Editor**<br>![Link Editor](screenshots/screenshot-topology.png) |

## Features

### Topology Editor
- 100000x100000px canvas, pannable and zoomable
- Draggable nodes (including negative coordinates)
- Links with auto-detected nearest card edges
- Dynamic card sizing (reads DOM offsetWidth/Height)
- Node CRUD (servers, routers, PCs, phones, etc.)
- Link CRUD (physical, WiFi, virtual)
- Minimap for navigation
- Node names: ASCII only (a-z, A-Z, 0-9, -, _)
- Physical devices (printer/phone/storage): "IP only" badge, not deployable

### Nebula Config Generation & Deploy
- `config-nebula.yaml` from topology map
- Config validation (CIDR, port, ssh_target, blocklist)
- CA certificate generation with key encryption (v2)
- Node certificate generation (node.crt/node.key)
- Config deploy to servers (SSH) with `nebula -test` validation
- Ansible dynamic inventory
- Relay servers auto-synced from nodes with `am_relay: true`
- CA key delivery via file (`in_pub` — путь к `.pub`/`.pem` файлу, передаётся в `nebula-cert sign -in-pub`)

### Security
- **API token:** `NEBULA_MANAGER_API_TOKEN` env → Bearer/X-API-Token
- **File permissions:** `output/` → 0700, `*.key` → 0600, configs → 0644
- **CA encryption:** `NEBULA_CA_PASSPHRASE` env or `passphrase` in request body → `nebula-cert ca -encrypt`
- **Config backup:** auto-backup before every write, auto-restore on startup

### UI
- CA certificate expiry display in toolbar (date, days left, color-coded)
- Separate Lighthouse and Relay checkboxes per node
- Relay servers automatically computed from nodes marked as relay

## Установка

```bash
# Dependencies
pip install -r requirements.txt

# (optional) nebula-cert in for-all/ or PATH
# https://github.com/slackhq/nebula/releases
```

## Run

```bash
# Development
python main.py

# Production
uvicorn main:app --host 127.0.0.1 --port 3000
```

Server on `http://127.0.0.1:3000` (localhost only).

## Docker

### Быстрый старт

```bash
docker compose up -d
```

### Сборка

```bash
docker compose build
```

### Параметры монтирования

| Volume | Назначение |
|--------|-----------|
| `config-nebula.yaml` | Мастер-конфиг (запись через truncate+write) |
| `output/` | Сертификаты + сгенерированные конфиги (0700) |
| `for-all/` | Бинарники nebula/nebula-cert |
| `.env` | Секреты (API-токен, CA passphrase через `NEBULA_CA_PASSPHRASE`) |

### Без docker-compose

```bash
docker build --build-arg TARGETARCH=amd64 -t nebula-manager .
docker run -p 3000:3000 \
  -v $(pwd)/config-nebula.yaml:/app/config-nebula.yaml \
  -v $(pwd)/output:/app/output \
  -v $(pwd)/for-all:/app/for-all \
  -v $(pwd)/.env:/app/.env:ro \
  -e NEBULA_MANAGER_API_TOKEN=\$NEBULA_MANAGER_API_TOKEN \
  nebula-manager
```

### SSH-ключи для деплоя

Для `POST /api/deploy/push` контейнеру нужны SSH-ключи. По умолчанию OpenSSH ищет ключи в `$HOME/.ssh/` — у нас HOME=/app (пользователь `nebula`), поэтому:

```yaml
# В docker-compose.yml:
volumes:
  - ~/.ssh:/app/.ssh:ro
```

**Важно:** права и UID. OpenSSH отвергает ключи, если владелец файла не совпадает с UID контейнера. Решения:
- Совпадение UID: `docker run --user $(id -u):$(id -g) ...`
- Или права 0600: `chmod 600 ~/.ssh/id_*`
- И `~/.ssh/` тоже 0700: `chmod 700 ~/.ssh`

Контейнер автоматически подхватит `~/.ssh/id_ed25519` / `~/.ssh/id_rsa`.
Отпечатки новых серверов пишутся в `/tmp/nebula_known_hosts` (не в read-only том).

## Аутентификация

**По умолчанию — ВЫКЛЮЧЕНА.** Если `NEBULA_MANAGER_API_TOKEN` не установлен, сервер работает как раньше.

Чтобы включить — на сервере:
```bash
# Через скрипт (автоматически перезапустит сервер):
./enable-auth.sh --enable "moya-sekretnaya-fraza"

# Или вручную (токен пишется в .env):
export NEBULA_MANAGER_API_TOKEN="moya-sekretnaya-fraza"
```

Проверить статус: `./enable-auth.sh --status`

После этого в браузере появится токен-модал при входе — ввести тот же токен.

Если не нужно — **ничего не делайте**, работает без авторизации.
## Usage

### 1. Create network map
- Add nodes via `+ Node`
- Connect links via `Link`
- Set IP, groups, SSH target
- **Node name:** only a-z, A-Z, 0-9, -, _ (Cyrillic not allowed)

### 2. Export to config-nebula.yaml
```bash
curl -X POST http://127.0.0.1:3000/api/map/import \
  -H 'Content-Type: application/json' \
  -d '{"nodes": [...], "links": [...]}'
```

### 3. Generate configs
```bash
curl -X POST http://127.0.0.1:3000/api/config/generate
```

### 4. Generate CA with encryption
```bash
# Passphrase via ENV only (never in YAML!)
export NEBULA_CA_PASSPHRASE="my-secret"
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca
```

Result: `{"ok": true, "ca_dir": "...", "encrypted": true}`

### 5. Deploy
```bash
# Dry-run
curl -X POST http://127.0.0.1:3000/api/deploy/dry-run

# Push
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

### 6. Ansible inventory
```bash
curl http://127.0.0.1:3000/api/ansible-inventory
curl -o inventory.json http://127.0.0.1:3000/api/ansible-inventory/download
```

## REST API

| Метод | URL | Описание |
|-------|-----|----------|
| GET | `/api/config` | Получить config-nebula.yaml |
| POST | `/api/config` | Сохранить config-nebula.yaml |
| POST | `/api/config/validate` | Валидация конфига |
| GET | `/api/config/template` | Получить шаблон конфига |
| POST | `/api/config/generate` | Сгенерировать конфиги |
| POST | `/api/certs/generate-ca` | Сгенерировать CA |
| POST | `/api/certs/generate-host-certs` | Сгенерировать сертификаты |
| GET | `/api/certs/status` | Статус сертификатов |
| GET | `/api/certs/ca-key-status` | Шифрован ли CA key |
| GET | `/api/certs/renew-expiring` | Реновация истекающих |
| GET | `/api/certs/download-ca` | Скачать CA |
| POST | `/api/deploy/dry-run` | Dry-run деплой |
| POST | `/api/deploy/push` | Деплой |
| GET | `/api/ansible-inventory` | Ansible inventory JSON |
| GET | `/api/ansible-inventory/download` | Скачать inventory |
| POST | `/api/map/import` | Импорт карты → config |
| GET | `/api/map/export` | Экспорт config → карта |
| GET | `/api/config/export` | Скачать config-nebula.yaml |
| POST | `/api/config/import` | Загрузить config-nebula.yaml |
| POST | `/api/backup/create` | Скачать бэкап (output/ + config) | tar.gz |
| GET | `/api/env/get` | Получить переменные окружения |
| POST | `/api/env/set` | Установить переменные окружения |
| POST | `/api/shutdown` | Остановить сервер |

## Структура проекта

```
nebula-manager/
├── main.py                    # FastAPI application
├── config/
│   ├── __init__.py
│   ├── generator.py           # Config templating
│   ├── validator.py           # config-nebula.yaml validation
│   ├── inventory.py           # Ansible dynamic inventory
│   ├── deployer.py            # SSH deploy logic
│   └── security.py            # API auth + file permissions
├── templates/
│   ├── config.yaml            # Nebula config template
│   └── nebula.service         # systemd unit template
├── public/                    # Web interface
├── tests/
│   ├── __init__.py
│   ├── test_validator.py
│   ├── test_generator.py
│   ├── test_deployer.py
│   ├── test_inventory.py
│   ├── test_api.py
│   ├── test_api_integration.py
│   └── test_config_mapping.py
├── docs/                      # Plans and reports
├── for-all/                   # nebula/nebula-cert binaries
├── output/                    # Generated configs + certs (0700)
├── config-nebula.yaml         # Master config (not committed)
├── enable-auth.sh             # API token management
├── Dockerfile                 # Docker image
├── docker-compose.yml         # Docker Compose
├── .dockerignore              # Docker exclusions
├── pyproject.toml             # deps + ruff + pytest
├── requirements.txt
├── README.md
├── README-EN.md
└── LICENSE
```

## Тесты

```bash
pytest tests/ -v
```

## Лицензия

MIT License — см. [LICENSE](LICENSE).

