# nebula-manager

Визуальный редактор топологии и менеджер деплоя для [Nebula VPN](https://github.com/slackhq/nebula).

[![CI passing](https://img.shields.io/github/actions/workflow/status/mamont090671-git/nebula-manager/ci.yml?branch=master&label=CI&logo=github)](https://github.com/mamont090671-git/nebula-manager/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![ruff](https://img.shields.io/badge/lint-ruff-ff69b4.svg)](https://github.com/astral-sh/ruff)

## Возможности

### Визуальный редактор топологии
- Canvas 100000×100000px, pannable и zoomable
- Узлы draggable в отрицательные координаты
- Связи с **автоматическим выбором ближайших граней** карточек (не петляют при перемещении)
- Dynamic sizing карточек (читает DOM `offsetWidth/Height`, не хардкод)
- CRUD узлов (серверы, роутеры, ПК, телефоны и т.д.)
- CRUD связей (физические, WiFi, виртуальные)
- Minimap для навигации по большой карте
- **Имена узлов:** ТОЛЬКО ASCII (a-z, A-Z, 0-9, -, _) — кириллица запрещена
- **Физические устройства** (printer/phone/storage): бейдж "📌 IP only", не деплоятся, config.yaml не генерируется
- Авто-транслитерация кириллицы в именах узлов при загрузке карты

### Генерация и деплой Nebula
- Генерация `config-nebula.yaml` из карты
- Импорт `config-nebula.yaml` в карту
- Валидация конфига (CIDR, порт, ssh_target, blocklist)
- Генерация CA-сертификатов
- Генерация сертификатов узлов (node.crt/node.key)
- Реновация истекающих сертификатов
- Деплой конфигов на сервера (SSH) — пропускает физические устройства
- Ansible dynamic inventory
- Шаблоны systemd service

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

### 4. Сгенерировать CA
```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca
```

### 5. Сгенерировать сертификаты
```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-host-certs
```

### 6. Деплой
```bash
# Dry-run
curl -X POST http://127.0.0.1:3000/api/deploy/dry-run

# Push
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

### 7. Ansible inventory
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
| POST | `/api/certs/renew-expiring` | Реновация истекающих |
| GET | `/api/certs/download-ca` | Скачать CA |
| POST | `/api/deploy/dry-run` | Dry-run деплой |
| POST | `/api/deploy/push` | Деплой |
| GET | `/api/ansible-inventory` | Ansible inventory JSON |
| GET | `/api/ansible-inventory/download` | Скачать inventory |
| POST | `/api/map/import` | Импорт карты → config |
| GET | `/api/map/export` | Экспорт config → карта |
| GET | `/api/config/export` | Скачать config-nebula.yaml |
| POST | `/api/config/import` | Загрузить config-nebula.yaml |

## Структура проекта

```
nebula-manager/
├── main.py                    # FastAPI application
├── config/
│   ├── __init__.py
│   ├── generator.py           # Шаблонизация конфигов
│   ├── validator.py           # Валидация config-nebula.yaml
│   ├── inventory.py           # Ansible dynamic inventory
│   └── deployer.py            # SSH deploy logic
├── templates/
│   ├── config.yaml            # Шаблон Nebula config
│   └── nebula.service         # systemd unit template
├── for-all/                   # Бинарники nebula/nebula-cert
├── output/                    # Сгенерированные конфиги + certs
├── public/                    # Веб-интерфейс
├── tests/
│   ├── __init__.py
│   ├── test_validator.py      # Тесты валидации
│   ├── test_generator.py      # Тесты генерации
│   ├── test_deployer.py       # Тесты деплоя
│   ├── test_inventory.py      # Тесты inventory
│   └── test_config_mapping.py # Тесты маппинга
├── config-nebula.example.yaml # Пример master config
├── requirements.txt
├── pyproject.toml
├── .gitignore
├── README.md
└── LICENSE
```

## Тесты

```bash
pytest tests/ -v
```

## Лицензия

MIT License — см. [LICENSE](LICENSE).
