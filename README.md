# nebula-manager

Визуальный редактор топологии и менеджер деплоя для [Nebula VPN](https://github.com/slackhq/nebula).

[![CI](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![ruff](https://img.shields.io/badge/lint-ruff-ff69b4.svg)](https://github.com/astral-sh/ruff)

![Nebula Manager Dashboard](screenshots/screenshot-map.png)
![Topology Editor](screenshots/screenshot-topology.png)

## Возможности

### Визуальный редактор топологии
- Canvas 10000×10000px, pannable и zoomable
- Узлы draggable в отрицательные координаты
- Связи с **автоматическим выбором ближайших граней** карточек
- Dynamic sizing карточек (читает DOM `offsetWidth/Height`)
- CRUD узлов (серверы, роутеры, ПК, телефоны и т.д.)
- CRUD связей (физические, WiFi, виртуальные)
- Minimap для навигации
- **Имена узлов:** ТОЛЬКО ASCII (a-z, A-Z, 0-9, -, _)
- **Физические устройства** (printer/phone/storage): бейдж "📌 IP only", не деплоятся

### Генерация и деплой Nebula
- Генерация `config-nebula.yaml` из карты
- Валидация конфига (CIDR, порт, ssh_target, blocklist)
- Генерация CA-сертификатов **с шифрованием ключа** (v2)
- Генерация сертификатов узлов (node.crt/node.key)
- Деплой конфигов на сервера (SSH) с `nebula -test` валидацией
- Ansible dynamic inventory
- Relay servers (nebula-IP)
- CA key delivery через email (`in_pub`)

### Безопасность
- **API токен:** `NEBULA_MANAGER_API_TOKEN` env → Bearer/X-API-Token
- **Права файлов:** `output/` → 0700, `*.key` → 0600, конфиги → 0644
- **Шифрование CA:** `ca_passphrase` → `nebula-cert ca -encrypt`

## Установка

```bash
# Зависимости
pip install -r requirements.txt

# (опционально) nebula-cert в for-all/ или PATH
# https://github.com/slackhq/nebula/releases
```

## Запуск

```bash
# Development
python main.py

# Production
uvicorn main:app --host 127.0.0.1 --port 3000
```

Сервер на `http://127.0.0.1:3000` (только localhost).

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
| `.env` | Секреты (API-токен, CA passphrase) |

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

После этого в браузере появится 🔑 при входе — ввести тот же токен.

Если не нужно — **ничего не делайте**, работает без авторизации.
## Использование

### 1. Создать карту сети
- Добавьте узлы через `＋ Узел`
- Соедините связи через `🔗 Связь`
- Настройте IP, группы, SSH target
- **Имя узла:** только a-z, A-Z, 0-9, -, _ (кириллица не допускается)

### 2. Экспорт в config-nebula.yaml
```bash
curl -X POST http://127.0.0.1:3000/api/map/import \
  -H 'Content-Type: application/json' \
  -d '{"nodes": [...], "links": [...]}'
```

### 3. Сгенерировать конфиги
```bash
curl -X POST http://127.0.0.1:3000/api/config/generate
```

### 4. Сгенерировать CA с шифрованием
```bash
# Passphrase ТОЛЬКО через ENV (не в YAML!)
export NEBULA_CA_PASSPHRASE="my-secret"
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca
```

Результат: `{"ok": true, "ca_dir": "...", "encrypted": true}`

### 5. Деплой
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
| POST | `/api/shutdown` | Остановить сервер |

## Структура проекта

```
nebula-manager/
├── main.py                    # FastAPI application
├── config/
│   ├── __init__.py
│   ├── generator.py           # Шаблонизация конфигов
│   ├── validator.py           # Валидация config-nebula.yaml
│   ├── inventory.py           # Ansible dynamic inventory
│   ├── deployer.py            # SSH deploy logic
│   └── security.py            # API auth + file permissions
├── templates/
│   ├── config.yaml            # Шаблон Nebula config
│   └── nebula.service         # systemd unit template
├── public/                    # Веб-интерфейс
├── tests/
│   ├── __init__.py
│   ├── test_validator.py      # Тесты валидации
│   ├── test_generator.py      # Тесты генерации
│   ├── test_deployer.py       # Тесты деплоя
│   ├── test_inventory.py      # Тесты inventory
│   ├── test_api.py            # Тесты API
│   ├── test_api_integration.py # Интеграционные тесты
│   └── test_config_mapping.py # Тесты маппинга
├── docs/                      # Планы и отчёты
├── screenshots/               # Скриншоты UI
├── for-all/                   # Бинарники nebula/nebula-cert
├── output/                    # Сгенерированные конфиги + certs (0700)
├── config-nebula.yaml         # Мастер-конфиг (не коммитится)
├── config-nebula.example.yaml # Пример master config
├── enable-auth.sh             # Управление API-токеном
├── Dockerfile                 # Docker-образ
├── docker-compose.yml         # Docker Compose
├── .dockerignore              # Исключения для Docker
├── pyproject.toml             # deps + ruff + pytest
├── requirements.txt
├── task_plan.md               # План работ
├── CHANGELOG.md               # История изменений
├── AGENTS.md                  # Контекст для AI-агентов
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

