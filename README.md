# nebula-manager

Визуальный редактор топологии и менеджер деплоя для [Nebula VPN](https://github.com/slackhq/nebula).

🌐 **Язык:** Русский | [English](README-EN.md)

[![CI](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![ruff](https://img.shields.io/badge/lint-ruff-ff69b4.svg)](https://github.com/astral-sh/ruff)

<table>
  <tr>
    <td align="center"><b>Редактор топологии</b><br><img src="screenshots/XXX-0.png" width="420"></td>
    <td align="center"><b>Редактор связей</b><br><img src="screenshots/XXX-1.png" width="420"></td>
  </tr>
</table>

## Оглавление

- [Пайплайн](#пайплайн)
- [Возможности](#возможности)
- [Установка](#установка)
- [Запуск](#запуск)
- [Docker](#docker)
- [Аутентификация](#аутентификация)
- [Использование](#использование)
- [REST API](#rest-api)
- [Структура проекта](#структура-проекта)
- [Тесты](#тесты)
- [Лицензия](#лицензия)

## Пайплайн

```mermaid
flowchart LR
    A[Веб-редактор топологии] -->|POST /api/map/import| B[config-nebula.yaml]
    B --> C{Валидатор & Генератор}
    C -->|nebula-cert| D[CA + Сертификаты узлов]
    C -->|Шаблоны| E[Конфиги узлов + systemd]
    D & E -->|SSH / Dry-run| F[Удалённые хосты Nebula]
```

## Возможности

### Редактор топологии
- Холст 100000×100000px, перетаскивание и масштабирование
- Перетаскиваемые узлы (в том числе отрицательные координаты)
- Связи с автоопределением ближайшего края/угла карточки (9 точек подключения)
- Динамический размер карточек (читает DOM offsetWidth/Height)
- CRUD узлов (серверы, роутеры, ПК, телефоны и т.д.)
- CRUD связей (физические, WiFi, виртуальные, **сотовая связь**)
- **Лейблы связей:** два отдельных поля — метка у source и у target
- Кнопка Edit на линии связи при hover
- Миникарта для навигации
- Имена узлов: только ASCII (a-z, A-Z, 0-9, -, _)
- Физические устройства (принтер/телефон/хранилище): бейдж "Только IP", не деплоятся
- **Internet Cloud** (тип "Internet"): карточка облака с drag, rename, удалением и 9 точками подключения

### Генерация конфига Nebula и деплой
- `config-nebula.yaml` из топологии
- Валидация конфига (CIDR, порт, ssh_target, blocklist)
- Генерация CA-сертификата с шифрованием ключа (v2)
- Генерация сертификатов узлов (node.crt/node.key)
- Деплой конфига на серверы (SSH) с валидацией `nebula -test`
- Деплой бинарников Nebula (автоопределение архитектуры, скачивание с GitHub Releases)
- Создание systemd сервиса (`nebula.service`)
- Автобэкап конфига перед записью
- Деплой на все узлы (`POST /api/deploy/push`) или на один узел (`POST /api/deploy/deploy-single`)
- Удаление Nebula с узла (`POST /api/deploy/remove`): stop → rm binaries/files/service → daemon-reload
- Динамический инвентарь Ansible
- Relay-серверы автоподтягиваются из узлов с `am_relay: true`
- Доставка CA-ключа через файл (`in_pub` — путь к `.pub`/`.pem` файлу, передаётся в `nebula-cert sign -in-pub`)

### Безопасность
- **API-токен:** `NEBULA_MANAGER_API_TOKEN` env → Bearer/X-API-Token
- **Права файлов:** `output/` → 0700, `*.key` → 0600, конфиги → 0644
- **Шифрование CA:** `NEBULA_CA_PASSPHRASE` env или `passphrase` в теле запроса → `nebula-cert ca -encrypt`
- **Бэкап конфига:** автобэкап перед каждой записью, автовосстановление при старте

### UI
- Отображение срока действия CA-сертификата в тулбаре (дата, дней осталось, цветовая индикация)
- Отдельные чекбоксы Lighthouse и Relay для каждого узла
- Relay-серверы автоматически вычисляются из узлов с флагом relay
- Кнопки Edit/Delete на карточках узлов (hover)
- Кнопка Edit на линии связи при hover
- Две метки связей — у каждого конца линии
- Сотовая связь — 4-й тип связей (жёлтая пунктирная линия)
- 9 точек подключения на карточках (4 края + 4 угла)
- Логирование деплоя/удаления в консоль сервера (print+flush)

## Установка

```bash
# Зависимости
pip install -r requirements.txt

# (опционально) nebula-cert в for-all/ или в PATH
# https://github.com/slackhq/nebula/releases
```

## Запуск

```bash
# Разработка
python main.py

# Продакшн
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

## Использование

> **Порядок:** первый узел → экспорт → остальные узлы → авто.

### Шаг 1: Первый узел (Lighthouse)

Нажать `+ Node` → заполнить:

1. **Name** → `mh`
2. **Type** → `Server`
3. **Nebula Port** → `1194`
4. **IP Suffix** → `101` (обязательно! валидатор требует 1-254)
5. **Public IP** → `85.140.x.x` (обязательно! для relay-валидации)
6. **Groups** → `home,ssh,ssh_lan`
7. **Lighthouse** → ✓
8. **Relay** → ✓
9. **SSH target** → `root@85.140.x.x`
10. **Description** → (необязательно)

**НЕ заполнять:** Nebula IP, IPv6 Nebula, Base IPv4, Base IPv6, Local IP, IP Suffix (авто), IPv4, IPv6, Сеть.
**НЕ ставить:** Use relays (узлу-релю не нужно использовать ретрансляцию).

Нажать `Save`.

### Шаг 2: Экспорт

Нажать `Nebula` → config-nebula.yaml создан.

### Шаг 3: Остальные узлы — авто

Нажать `+ Node` → заполнить:

1. **Name** → `fl-hysteria`
2. **Public IP** → `85.140.y.y`
3. **SSH target** → `root@85.140.y.y`
4. **Lighthouse** → ✓ (если тоже lighthouse)
5. **Relay** → ✓ (если relay)

**Авто из config-nebula.yaml:**

| Авто | Откуда |
|------|--------|
| Base IPv4 | из lighthouse |
| Base IPv6 | из lighthouse |
| IP Suffix | suffix_lh + 1 |
| Nebula IP | Base IPv4 + Suffix |
| IPv6 Nebula | Base IPv6 + Suffix |
| Nebula Port | порт lighthouse |

### 2. Экспорт в config-nebula.yaml
```bash
curl -X POST http://127.0.0.1:3000/api/map/import \
  -H 'Content-Type: application/json' \
  -d '{"nodes": [...], "links": [...]}'
```

### 3. Генерация конфигов
```bash
curl -X POST http://127.0.0.1:3000/api/config/generate
```

### 4. Генерация CA с шифрованием
```bash
# Passphrase ТОЛЬКО через ENV (не в YAML!)
export NEBULA_CA_PASSPHRASE="my-secret"
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca
```

Результат: `{"ok": true, "ca_dir": "...", "encrypted": true}`

### 5. Деплой

#### Деплой на все узлы
```bash
# Dry-run
curl -X POST http://127.0.0.1:3000/api/deploy/dry-run

# Push
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

#### Деплой на один узел
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/deploy-single \
  -H 'Content-Type: application/json' \
  -d '{"node": "FL-hysteria"}'
```

#### Удаление Nebula с узла
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/remove \
  -H 'Content-Type: application/json' \
  -d '{"node": "FL-hysteria"}'
```

### 6. Инвентарь Ansible
```bash
curl http://127.0.0.1:3000/api/ansible-inventory
curl -o inventory.json http://127.0.0.1:3000/api/ansible-inventory/download
```

## REST API

Все эндпоинты требуют API-токен (если включён): `X-API-Token: <token>` или `Authorization: Bearer <token>`.

### Конфигурация

| # | Method | Endpoint | Описание |
|---|--------|----------|----------|
| 1 | **GET** | `/api/config` | Получить master-конфиг `config-nebula.yaml` |
| | | | **Ответ:** `200 OK` → YAML-объект (без `ca_passphrase`) |
| | | | **Ошибка:** `404` — файл не найден |
| 2 | **POST** | `/api/config` | Сохранить master-конфиг |
| | | | **Тело:** JSON-объект (структура config-nebula.yaml) |
| | | | **Ответ:** `{"ok": true, "message": "Config saved"}` |
| | | | **Ошибка:** `400` — валидация не прошла |
| 3 | **POST** | `/api/config/validate` | Валидация конфига |
| | | | **Тело:** JSON-объект (необязательно; если нет — читает файл) |
| | | | **Ответ:** `{"valid": true, "error": null}` или `{"valid": false, "error": "..."}` |
| 4 | **GET** | `/api/config/template` | Получить шаблон конфига |
| | | | **Ответ:** `{"template": "..."}` — содержимое `templates/config.yaml` |
| 5 | **POST** | `/api/config/generate` | Сгенерировать конфиги + сертификаты для всех узлов |
| | | | **Тело:** `{"passphrase": "..."}` (необязательно, для шифрования CA) |
| | | | **Ответ:** `{"lighthouses": ["RU"], "hosts": ["ASUS","GPD-WIN-4"], "errors": []}` |
| | | | **Скачивает `nebula-cert`** если нет в `for-all/` (v1.12.0) |
| 6 | **GET** | `/api/config/export` | Скачать `config-nebula.yaml` как файл |
| | | | **Ответ:** `Content-Disposition: attachment; filename="config-nebula.yaml"` |
| 7 | **POST** | `/api/config/import` | Загрузить `config-nebula.yaml` (multipart) |
| | | | **Тело:** `multipart/form-data` с полем `file` |
| | | | **Ответ:** `{"ok": true, "message": "Config imported"}` |

### Сертификаты

| # | Method | Endpoint | Описание |
|---|--------|----------|----------|
| 8 | **POST** | `/api/certs/generate-ca` | Сгенерировать CA-сертификат |
| | | | **Тело:** `{"passphrase": "..."}` (необязательно, для шифрования CA key) |
| | | | **Ответ:** `{"ok": true, "ca_dir": "...", "encrypted": false}` |
| | | | **Если CA уже есть:** `{"ok": true, "exists": true}` |
| 9 | **POST** | `/api/certs/generate-host-certs` | Подписать сертификаты для всех узлов |
| | | | **Тело:** `{"passphrase": "..."}` (если CA key зашифрован) |
| | | | **Ответ:** `{"success": ["RU","ASUS"], "failed": []}` |
| 10 | **GET** | `/api/certs/status` | Статус всех сертификатов |
| | | | **Ответ:** `{"ca": {"notAfter": "..."}, "hosts": [{"name":"RU","node":"RU","notAfter":"...","daysLeft":365,"expired":false,"expiring_soon":false}]}` |
| 11 | **GET** | `/api/certs/ca-key-status` | Зашифрован ли CA key |
| | | | **Ответ:** `{"exists": true, "encrypted": true}` |
| 12 | **GET** | `/api/certs/renew-expiring` | Сертификаты, истекающие в N дней (по умолч. 30) |
| | | | **Параметры:** `?days=30` |
| | | | **Ответ:** `{"expiring": 2, "certs": [{"name":"RU",...}]}` |
| 13 | **GET** | `/api/certs/download-ca` | Скачать CA-сертификат (tar.gz) |
| | | | **Ответ:** `application/gzip` с `ca.crt` внутри |

### Деплой

| # | Method | Endpoint | Описание |
|---|--------|----------|----------|
| 14 | **POST** | `/api/deploy/dry-run` | Показать, что будет деплоиться |
| | | | **Ответ:** `{"would_deploy": [{"node":"RU","host":"1.2.3.4","files":[...],"remote_path":"/opt/nebula"}], "would_skip": [...], "errors": []}` |
| 15 | **POST** | `/api/deploy/push` | Деплой конфигов на все узлы с `ssh_target` |
| | | | **Ответ:** результат `deploy_configs()` (success/failed per node) |
| 16 | **POST** | `/api/deploy/deploy-single` | Деплой на один узел |
| | | | **Тело:** `{"node": "RU"}` |
| | | | **Ответ:** `{"ok": true, "message": "..."}` |
| 17 | **POST** | `/api/deploy/remove` | Удалить Nebula с узла (стоп → rm → daemon-reload) |
| | | | **Тело:** `{"node": "RU"}` |
| | | | **Ответ:** `{"ok": true, "message": "..."}` |

### Инвентарь и бэкап

| # | Method | Endpoint | Описание |
|---|--------|----------|----------|
| 18 | **GET** | `/api/ansible-inventory` | Ansible inventory как JSON |
| | | | **Ответ:** `{"all": {"hosts": {...}, "children": {...}}}` |
| 19 | **GET** | `/api/ansible-inventory/download` | Скачать inventory как JSON-файл |
| | | | **Ответ:** `Content-Disposition: attachment; filename="ansible_inventory.json"` |
| 20 | **POST** | `/api/backup/create` | Создать бэкап `output/` + `config-nebula.yaml` |
| | | | **Ответ:** `application/gzip` с архивом (filename `nebula-backup-YYYYMMDD-HHMMSS.tar.gz`) |

### Окружение

| # | Method | Endpoint | Описание |
|---|--------|----------|----------|
| 21 | **GET** | `/api/env/get` | Проверить установлен ли ENV-ключ |
| | | | **Параметры:** `?key=NEBULA_CA_PASSPHRASE` |
| | | | **Ответ:** `{"is_set": true}` или `{"is_set": false}` |
| 22 | **POST** | `/api/env/set` | Установить ENV-ключ в `.env` |
| | | | **Тело:** `{"key": "NEBULA_CA_PASSPHRASE", "value": "secret"}` |
| | | | **Ответ:** `{"ok": true, "message": "NEBULA_CA_PASSPHRASE set in .env"}` |
| | | | **Ограничение:** ключи из `ALLOWED_ENV_KEYS` (только `NEBULA_CA_PASSPHRASE`) |

### Управление

| # | Method | Endpoint | Описание |
|---|--------|----------|----------|
| 23 | **POST** | `/api/map/import` | Импорт карты (nodes/links) → config-nebula.yaml |
| | | | **Тело:** `{"nodes": [...], "links": [...], "cloud": {...}}` |
| | | | **Ответ:** `{"ok": true, "lighthouses": 1, "hosts": 3}` |
| 24 | **GET** | `/api/map/export` | Экспорт config → карта (nodes/links) |
| | | | **Ответ:** `{"nodes": [...], "links": [...], "cloud": {...}}` |
| 25 | **POST** | `/api/shutdown` | Остановить сервер (SIGTERM) |
| | | | **Без тела** |
| | | | **Ответ:** `{"ok": true, "message": "Shutting down..."}` → сервер умирает через ~1 сек |

25 эндпоинтов

## Структура проекта

```
nebula-manager/
├── main.py                    # FastAPI приложение
├── api/                       # APIRouter модули
│   ├── __init__.py
│   ├── shared.py              # Общие константы и helpers
│   ├── config.py              # Config CRUD + generate
│   ├── certs.py               # Сертификаты
│   ├── deploy.py              # Деплой
│   ├── map.py                 # Карта топологии
│   ├── env.py                 # Переменные окружения
│   └── misc.py                # Backup, inventory, shutdown
├── config/
│   ├── __init__.py
│   ├── generator.py           # Генерация конфига
│   ├── validator.py           # Валидация config-nebula.yaml
│   ├── inventory.py           # Динамический инвентарь Ansible
│   ├── deployer.py            # Логика SSH-деплоя
│   └── security.py            # API-аутентификация + права файлов
├── templates/
│   ├── config.yaml            # Шаблон Nebula config
│   └── nebula.service         # Шаблон systemd unit
├── public/                    # Веб-интерфейс
├── tests/
│   ├── __init__.py
│   ├── test_validator.py
│   ├── test_generator.py
│   ├── test_deployer.py
│   ├── test_inventory.py
│   ├── test_api.py
│   ├── test_api_integration.py
│   └── test_config_mapping.py
├── docs/                      # Планы и отчёты
├── screenshots/               # Скриншоты UI
├── for-all/                   # Бинарники nebula/nebula-cert
├── output/                    # Сгенерированные конфиги + сертификаты (0700)
├── config-nebula.yaml         # Мастер-конфиг (не в репо)
├── enable-auth.sh             # Управление API-токеном
├── Dockerfile                 # Docker-образ
├── docker-compose.yml         # Docker Compose
├── .dockerignore              # Исключения Docker
├── pyproject.toml             # зависимости + ruff + pytest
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
