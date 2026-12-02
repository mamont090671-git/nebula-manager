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
- [Как составлять карту сети](#как-составлять-карту-сети)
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

### 1. Создание карты сети
- Добавьте узлы через `+ Node`
- Соедините связи через `Link`
- Укажите IP, группы, SSH-целевой хост
- **Имя узла:** только a-z, A-Z, 0-9, -, _ (кириллица не поддерживается)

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

## Как составлять карту сети

### 1. Создание узла

Нажмите `+ Node` → заполните форму:

| Поле | Авто | Ручной | Описание |
|------|------|--------|----------|
| **Name** | ❌ | ✅ | Только `a-z`, `0-9`, `-`, `_`. Кириллица не поддерживается |
| **Type** | ❌ | ✅ | Server, Switch, Router, Firewall, PC, Printer, Storage, Phone, AP, Other |
| **Nebula IP** | ✅ | ✅ | IPv4 адрес Nebula (`10.128.x.x`). Авто из Base + suffix |
| **IPv6 Nebula** | ✅ | ✅ | IPv6 адрес Nebula (`fd00:1234::x`). Авто из Base + suffix |
| **Nebula Port** | ✅ | ✅ | Порт Nebula. **Авто:** если у узла есть `Public IP` → порт берётся от Lighthouse. Без Public IP → `0` |
| **IP Suffix** | ✅ | ✅ | Суффикс 1–254. Авто: следующее свободное число после Lighthouse |
| **Base IPv4** | ✅ | ✅ | Префикс для авто-IП (напр. `192.168.10.0`). Авто из Lighthouse |
| **Base IPv6** | ✅ | ✅ | Префикс для авто-IП (напр. `fd00:1234:5678:a::`). Авто из Lighthouse |
| **IPv4 (авто)** | ✅ | ❌ | Вычисляется из Base IPv4 + suffix. Зелёная рамка = валидно |
| **IPv6 (авто)** | ✅ | ❌ | Вычисляется из Base IPv6 + suffix. Зелёная рамка = валидно |
| **Сеть** | ✅ | ❌ | Сетевая информация: `IPv4: .../24 | IPv6: .../64 → suffix=N` |
| **Groups** | ❌ | ✅ | Группы Nebula через запятую (`home,ssh,ssh_lan`) |
| **Public IP** | ❌ | ✅ | **Ключевое поле!** Если заполнен → порт Nebula берётся от Lighthouse. Если пустой → порт `0` |
| **Local IP** | ❌ | ✅ | Локальный IP (192.168.x.x) |
| **Lighthouse** | ❌ | ✅ | Чекбокс — узел является lighthouse |
| **Relay** | ❌ | ✅ | Чекбокс — узел является relay-сервером |
| **Use relays** | ❌ | ✅ | Чекбокс — узел использует relays для подключения |
| **SSH target** | ❌ | ✅ | Целевой хост для деплоя (`root@192.168.1.10:/etc/nebula`) |
| **Description** | ❌ | ✅ | Описание узла |

### 2. Авто-подстановка от Lighthouse

При первом создании узла система автоматически:

1. **Читает Lighthouse** из `config-nebula.yaml` (или из существующих узлов с `am_lighthouse: true`)
2. **Подтягивает Base IPv4/IPv6** из lighthouse
3. **Вычисляет следующий свободный suffix** — от `lh_suffix + 1` до `254`, пропуская занятые
4. **Вычисляет IPv4** = `base_ipv4[0:3] + suffix` (напр. `192.168.10.101`)
5. **Вычисляет IPv6** = `base_ipv6` с suffix в host-части (напр. `fd00:1234:5678:a::101`)
6. **Вычисляет порт** = порт lighthouse (если у узла есть `Public IP`)

> **Важно:** если у узла есть `Public IP` — порт Nebula **всегда** берётся от Lighthouse, независимо от поля "Nebula Port".

### 3. Связи

Нажмите `Link` или перетащите красный коннектор (`conn-dot`) от одного узла к другому.

| Поле | Авто | Ручной | Описание |
|------|------|--------|----------|
| **Тип связи** | ❌ | ✅ | Physical (зелёная), WiFi (синяя), Virtual (фиолетовая), Cellular (жёлтая пунктирная) |
| **Source label** | ❌ | ✅ | Метка у начала связи (напр. `eth0`) |
| **Target label** | ❌ | ✅ | Метка у конца связи (напр. `eth1`) |
| **Details** | ❌ | ✅ | Детали (напр. `VLAN 100`) |

### 4. Internet Cloud

В форме создания узла выберите тип `Internet` → появится облако Internet в центре холста. Можно перемещать, переименовывать, удалять.

### 5. Экспорт в config-nebula.yaml

Нажмите `Nebula` → валидация → экспорт топологии → `config-nebula.yaml`.

Или через API:
```bash
curl -X POST http://127.0.0.1:3000/api/map/import \
  -H 'Content-Type: application/json' \
  -d '{"nodes": [...], "links": [...]}'
```

### 6. Генерация конфигов

Нажмите `Nebula` → генерация CA → генерация сертификатов → деплой.

Или через API:
```bash
# Валидация
curl -X POST http://127.0.0.1:3000/api/config/validate \
  -H 'Content-Type: application/json' \
  -d @config-nebula.yaml

# Генерация
curl -X POST http://127.0.0.1:3000/api/config/generate

# Деплой на все узлы
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

### 7. Порядок действий (шаблон)

1. **Создать Lighthouse** → заполнить все поля, поставить чекбокс `Lighthouse`, сохранить
2. **Создать Relay-серверы** (если нужны) → те же поля + чекбокс `Relay`
3. **Создать остальные серверы** → автоматически подтянутся Base IPv4/IPv6, suffix, порт
4. **Создать связи** между узлами
5. **Экспорт → Генерация → Деплой**

<details><summary>Показать все 23 эндпоинта REST API</summary>

| № | Метод | URL | Описание |
|---|-------|-----|----------|
| 1 | POST | `/api/config/validate` | Валидация конфига |
| 2 | GET | `/api/config/template` | Получить шаблон конфига |
| 3 | POST | `/api/config/generate` | Сгенерировать конфиги |
| 4 | GET | `/api/config/export` | Скачать config-nebula.yaml |
| 5 | POST | `/api/config/import` | Загрузить config-nebula.yaml |
| 6 | POST | `/api/certs/generate-ca` | Сгенерировать CA |
| 7 | POST | `/api/certs/generate-host-certs` | Сгенерировать сертификаты |
| 8 | GET | `/api/certs/status` | Статус сертификатов |
| 9 | GET | `/api/certs/ca-key-status` | Шифрован ли CA key |
| 10 | GET | `/api/certs/renew-expiring` | Реновация истекающих |
| 11 | GET | `/api/certs/download-ca` | Скачать CA |
| 12 | POST | `/api/deploy/dry-run` | Dry-run деплой |
| 13 | POST | `/api/deploy/push` | Деплой на все узлы |
| 14 | POST | `/api/deploy/deploy-single` | Деплой на один узел |
| 15 | POST | `/api/deploy/remove` | Удаление Nebula с узла |
| 16 | GET | `/api/ansible-inventory` | Ansible inventory JSON |
| 17 | GET | `/api/ansible-inventory/download` | Скачать inventory |
| 18 | POST | `/api/map/import` | Импорт карты → config |
| 19 | GET | `/api/map/export` | Экспорт config → карта |
| 20 | POST | `/api/backup/create` | Скачать бэкап (output/ + config) | tar.gz |
| 21 | GET | `/api/env/get` | Получить переменные окружения |
| 22 | POST | `/api/env/set` | Установить переменные окружения |
| 23 | POST | `/api/shutdown` | Остановить сервер |

23 эндпоинта

</details>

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
