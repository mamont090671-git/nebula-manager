# nebula-manager

Визуальный редактор топологии и менеджер деплоя для [Nebula VPN](https://github.com/slackhq/nebula).

🌐 **Язык:** Русский | [English](README.md)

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

## Сравнение с аналогами

| Функция | **nebula-manager** | Defined Networking | Nebula Commander | Tunnels |
|---------|:------------------:|:------------------:|:----------------:|:-------:|
| **Self-hosted** | ✅ Бесплатно, MIT | ❌ Managed ($1/хост) | ✅ Self-host или $9/мес | ❌ Managed |
| **Визуальный редактор топологии** | ✅ Drag-and-drop холст | ❌ Только список | ❌ Только список | ❌ |
| **Мульти-сеть + RBAC** | ✅ Изолированные сети, токены админов сетей | ✅ Роли | ✅ OIDC + 2FA | ❌ |
| **Ротация CA без даунтайма** | ✅ Dual-CA сценарий | ✅ Автоматическая | ✅ Автоматическая | ❌ |
| **OS-автоматизация шлюза** | ✅ ip_forward + firewall (ufw/firewalld/nft/iptables) | ❌ | ❌ | ❌ |
| **Деплой через архив** | ✅ «Распаковал → запустил → забыл» для узлов без SSH | ❌ | ❌ | ❌ |
| **API-эндпоинтов** | 41 REST эндпоинт | Полный REST API | Полный REST API | Ограниченный |
| **Зависимость от облака** | Нет (чистый self-hosted) | Требуется облако Defined | Опционально облако | Требуется облако Tunnels |

**Уникальные преимущества:**
- **Визуальный редактор топологии** — drag-and-drop холст с живым статусом пинга, не просто список
- **OS-автоматизация шлюза** — автоматические правила ip_forward + firewall при деплое (без ручного SSH)
- **Деплой через архив** — узлы без SSH получают tar.gz с `deploy.sh`: распаковал → запустил → забыл
- **Многопоточность (routines)** — настройка потоков обработки пакетов для сети (только Linux, 1-8 потоков, по умолчанию 4)
- **Tuning рукопожатий (handshakes)** — настройка интервалов, ретраев и буферов рукопожатий для сети (по умолчанию: 100ms/10 ретраев)
- **Advertise адреса** — анонс дополнительных IP:port адресов для port forwarding и нескольких интернет-путей
- **Ноль зависимости от облака** — всё работает на вашем железе, без внешнего control plane

## Быстрый старт

```bash
git clone https://github.com/mamont090671-git/nebula-manager && cd nebula-manager
./install.sh        # Python, pip, venv, .env, API-токен, компиляция fast_ping
./run.sh            # запуск сервера
```

Сервер: `http://127.0.0.1:3000`. API-токен генерируется при первом запуске и пишется в `.env` (0600).

**Docker** (готовый multi-arch образ тянется из GHCR, компиляция не нужна):

```bash
# 1. Создать папки и выставить владельца (UID 999 = пользователь nebula в контейнере)
sudo mkdir -p /opt/nebula-manager-data /opt/nebula-manager-output
sudo chown -R 999:999 /opt/nebula-manager-data /opt/nebula-manager-output
sudo chmod 700 /opt/nebula-manager-data /opt/nebula-manager-output

# 2. Запустить контейнер
docker run -d --name nebula-manager --restart unless-stopped -p 3000:3000 --cap-add NET_RAW -v /opt/nebula-manager-data:/app/data -v /opt/nebula-manager-output:/app/output -e NEBULA_MANAGER_DATA_DIR=/app/data ghcr.io/mamont090671-git/nebula-manager:latest
```

При первом запуске контейнер автоматически создаст `.env` с API-токеном и дефолтный `config-nebula.yaml` в `/opt/nebula-manager-data/`. Токен — в файле `.env` (строка `NEBULA_MANAGER_API_TOKEN=***

> **ВАЖНО:** флаг `--cap-add NET_RAW` обязателен для пинга узлов. Без него `fast_ping` не сможет создавать ICMP-сокеты и все узлы будут показаны как OFFLINE. При запуске через Cockpit добавьте capability `NET_RAW` в секции Capabilities/Advanced.

Образ: `ghcr.io/mamont090671-git/nebula-manager:latest` (при выпуске тега `vX.Y.Z` тег `latest` обновляется параллельно; версия закреплена за тегом `vX.Y.Z`). Сборка из исходников — через override: `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build`.

**Подробная инструкция** (Podman, SELinux, Cockpit, частые проблемы, безопасность): [docs/architecture.md](docs/architecture.md) → раздел «Docker».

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