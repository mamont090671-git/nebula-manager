# nebula-manager

Визуальный редактор топологии и менеджер деплоя для [Nebula VPN](https://github.com/slackhq/nebula).

**Язык:** Русский | [English](README.md)

[![CI](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![ruff](https://img.shields.io/badge/lint-ruff-ff69b4.svg)](https://github.com/astral-sh/ruff)

<table>
  <tr>
    <td align="center"><b>Карта топологии</b><br><img src="screenshots/map-overview.png" width="420"></td>
    <td align="center"><b>Редактирование узла</b><br><img src="screenshots/node-edit-modal.png" width="420"></td>
  </tr>
  <tr>
    <td align="center"><b>Новый узел</b><br><img src="screenshots/node-create-modal.png" width="420"></td>
    <td align="center"><b>Сети</b><br><img src="screenshots/networks-modal.png" width="420"></td>
  </tr>
  <tr>
    <td align="center"><b>Ротация CA</b><br><img src="screenshots/ca-rotate-modal.png" width="420"></td>
    <td align="center"><b>Ротация API-токена</b><br><img src="screenshots/token-rotate-modal.png" width="420"></td>
  </tr>
  <tr>
    <td align="center"><b>Настройки сети</b><br><img src="screenshots/network-settings-modal.png" width="420"></td>
    <td align="center"><b>Панель доступа</b><br><img src="screenshots/access-panel.png" width="420"></td>
  </tr>
</table>

> **Редактор топологии** — визуальный редактор сети Nebula с холстом 100000x100000px, перетаскиваемыми узлами и связями.
> **Деплой** — генерация конфигов, сертификатов и автоматический деплой на удалённые хосты.
> **Без control plane в рантайме** — в отличие от Tailscale/NetBird, Nebula работает на сертификатах и P2P-туннелях; маяк (lighthouse) — просто ещё один узел, а nebula-manager — инструмент проектирования и деплоя, а не рантайм-зависимость.

## Сравнение с аналогами

| Функция | **nebula-manager** | Defined Networking | Nebula Commander | Tunnels |
|---------|:------------------:|:------------------:|:----------------:|:-------:|
| **Self-hosted** | Бесплатно, MIT | Managed ($1/хост) | Self-host или $9/мес | Self-host бесплатно или $4-8/мес |
| **Визуальный редактор топологии** | Drag-and-drop холст | Только список | Только список | — |
| **Мульти-сеть + RBAC** | Изолированные сети, токены админов сетей | Роли | OIDC + 2FA | — |
| **Ротация CA без даунтайма** | Dual-CA сценарий | Автоматическая | Автоматическая | — |
| **OS-автоматизация шлюза** | ip_forward + firewall (ufw/firewalld/nft/iptables) | — | — | — |
| **Деплой через архив** | «Распаковал → запустил → забыл» для узлов без SSH | — | — | — |
| **API-эндпоинтов** | 46 REST эндпоинтов | Полный REST API | Полный REST API | Ограниченный |
| **Зависимость от облака** | Нет (чистый self-hosted) | Требуется облако Defined | Опционально облако | Опционально: self-host бесплатно, платно за public network |

> *Примечание: Tunnels (tunnels.is) — на базе WireGuard, другой стек, не Nebula. «—» в Nebula-строках означает «не применимо», а не «хуже».*

**Уникальные преимущества:**
- **Визуальный редактор топологии** — drag-and-drop холст с живым статусом пинга, не просто список
- **OS-автоматизация шлюза** — автоматические правила ip_forward + firewall при деплое (без ручного SSH)
- **Деплой через архив** — узлы без SSH получают tar.gz с `deploy.sh`: распаковал → запустил → забыл
- **Многопоточность (routines)** — настройка потоков обработки пакетов для сети (только Linux, 1-8 потоков, по умолчанию 4)
- **Tuning рукопожатий (handshakes)** — настройка интервалов, ретраев и буферов рукопожатий для сети (по умолчанию: 100ms/10 ретраев)
- **Advertise адреса** — анонс дополнительных IP:port адресов для port forwarding и нескольких интернет-путей
- **Сводная карта** — супер-админ видит обзор всех сетей-арендаторов: карточки с именем, диапазоном адресов, привязанным маяком, числом узлов и статусом блокировки (`GET /api/map/export-all`)
- **Блокировка сетей** — супер-админ блокирует/разблокирует сеть-арендатора, останавливая/запуская её сервис на маяке по SSH (systemctl); состояние блокировки хранится в БД
- **Приватность маяка (чёрный ящик)** — админ сети получает пинг до маяка, но не его ssh_target / публичный IP / локальный IP — маскируются на всех путях выдачи
- **Ноль зависимости от облака** — всё работает на вашем железе, без внешнего control plane

### Если выбираете между Tailscale / Headscale / NetBird

Это другой класс продуктов: полноценные mesh VPN с control plane и клиентскими приложениями. Nebula — децентрализованный overlay: сертификаты и P2P-туннели; маяк (lighthouse — ваш собственный узел) нужен только для обнаружения при рукопожатии, а nebula-manager — инструмент проектирования и деплоя, а не рантайм-зависимость.

| Категория | Tailscale | Headscale | NetBird | **Nebula + nebula-manager** |
|-----------|-----------|-----------|---------|-----------------------------|
| **Control plane в рантайме** | SaaS coordination-сервер | Свой сервер (self-hosted) | Management Service (облако или self-hosted) | **Нет: маяк = свой узел, туннели P2P** |
| **Лицензия / владение** | Personal $0 (до 6 пользователей, некоммерч.), Standard $8/польз./мес | BSD-3-Clause, сервер свой | Клиент BSD-3, сервер AGPLv3 (с v0.53.0); платные облачные тарифы | **MIT, всё ваше, без аккаунтов** |
| **Подключение устройств** | Приложения Tailscale + SSO | Те же приложения Tailscale | Приложения NetBird + SSO | Сертификат + конфиг на устройство; менеджер автоматизирует (SSH-деплой, архив) |
| **Гранулярность конфига** | ACL-политика (файл) | ACL-политика (файл) | Policies / rules | **Полный конфиг узла: firewall, маршруты, релеи, tuning рукопожатий** |
| **Деплой** | Установка клиента + enrollment | То же | То же (+ setup keys для массового) | **SSH-деплой конфигов + сертификатов, OS-автоматизация шлюза** |

*Цены и лицензии — по состоянию на декабрь 2026; перед решением сверяйтесь с официальными сайтами.*

**Когда что выбирать:**
- **Tailscale / Headscale / NetBird** — когда нужно быстро подключить устройства конечных пользователей (ноутбуки, телефоны), managed DNS (MagicDNS), SSO и минимум администрирования. Здесь Tailscale объективно сильнее: приложения в один клик, MagicDNS, управляющая сеть DERP-релеи.
- **Nebula + nebula-manager** — когда не нужна рантайм-зависимость от чужого облака или control plane, нужно полное владение сертификатами и конфигом, тонкий контроль firewall/маршрутизации, автоматизация деплоя на серверы по SSH, мульти-сети с токенами админов сетей и отсутствие per-seat-биллинга.

## Быстрый старт

**Одна строка** — скачивает репозиторий в `~/nebula-manager` и устанавливает:

```bash
curl -fsSL https://raw.githubusercontent.com/mamont090671-git/nebula-manager/master/install.sh | bash
```

В конце установщик спросит, как запускать сервер: systemd-сервисом (автозапуск при загрузке) или вручную.

**Или из клона:**

```bash
git clone https://github.com/mamont090671-git/nebula-manager && cd nebula-manager
./install.sh        # Python, pip, venv, .env, API-токен, компиляция fast_ping
./run.sh            # запуск сервера
```

Сервер: `http://127.0.0.1:3000`. API-токен генерируется при первом запуске и пишется в `.env` (0600).

> **Почему без Docker?** Пробовали контейнеризацию nebula-manager, но она вывернулась наоборот: вместо упрощения добавила целый слой проблем с правами доступа — несовпадение UID контейнера и владельца файлов хоста, chmod, SELinux, монтирование томов. nebula-manager нужны raw-сокеты, SSH-ключи хоста, запись на диск и systemd — через контейнер всё это устроить сложнее. Docker должен упрощать и делать удобной работу с пакетом, а не доставлять геморрой. Поэтому bare metal (`install.sh` + `run.sh`) — теперь основной и поддерживаемый способ запуска.

## Базовый сценарий

1. Откройте веб-интерфейс, введите API-токен (модал при входе).
2. `+ Node` → первый узел (Lighthouse): Name, Type=Server, Nebula Port, IP Suffix, Groups, SSH target. Сохранение первого узла записывает состояние сети в SQLite (`nebula.db`) — единственный источник истины.
3. Остальные узлы: IP заполняются автоматически от lighthouse (Base IPv4/IPv6, IP Suffix = suffix_lh+1, Nebula IP).
4. Генерация конфигов и сертификатов, деплой — через UI или REST API (подробно: [docs/usage.md](docs/usage.md)).

## Документация

| Тема | Файл |
|------|------|
| Сценарий использования: аутентификация, первый узел, генерация, деплой, Ansible | [docs/usage.md](docs/usage.md) |
| Архитектура: структура проекта, конфигурация (.env), безопасность, ACL, блокировка записи | [docs/architecture.md](docs/architecture.md) |
| Несколько сетей и роли: изоляция, RBAC, скоупинг, хранилище, миграции | [docs/multi-network.md](docs/multi-network.md) |
| Узел-шлюз и узлы без SSH: ОС-настройка при деплое, gateway-setup.sh, архивная автоматизация | [docs/gateway.md](docs/gateway.md) |
| REST API: все 46 эндпоинтов | [docs/api/README.md](docs/api/README.md) |

## Поддерживаемые платформы

nebula-manager поддерживает мультиплатформенный деплой:

| Платформа | Init-система | Скрипт деплоя | Управление сервисом |
|-----------|--------------|---------------|---------------------|
| **Linux (Debian/Ubuntu/Fedora/Arch)** | systemd | `deploy.sh` | `systemctl` |
| **OpenWrt** | procd | `deploy-openwrt.sh` | `/etc/init.d/` + `service` |
| **Windows** | Windows Services | `deploy-windows.ps1` | `sc.exe` + `Start-Service` |

Менеджер автоматически определяет init-систему на целевом узле и выбирает appropriate скрипт деплоя. Для неподдерживаемых систем деплой отклоняется с предложением ручной установки.

**Совместимость бинарников:**
- Linux-бинарники (linux-amd64, linux-arm64 и т.д.) работают на OpenWrt (совместимы с musl libc)
- Windows-бинарники (windows-amd64, windows-386) используются для узлов Windows
- Путь деплоя для Windows: `C:\nebula\<network>\`

## Бэкапы, восстановление и миграции

Состояние сети хранится в базе SQLite — `nebula.db` в каталоге состояния (по умолчанию — корень проекта; override через `NEBULA_MANAGER_DATA_DIR`) — единственный источник истины для всех сетей, узлов, связей и токенов админов сетей. YAML-файлы (`config-nebula.yaml`, `networks/*.yaml`) больше НЕ создаются: БД — единственное хранилище и вход, а YAML-экспорт (`GET /api/config/export`) рендерится на лету из БД (файл на диске не появляется), поэтому ручная правка YAML на состояние не влияет — правьте через UI/API. `.env` хранит API-токен, CA-passphrase и флаги.

**Что бэкапить:**

| Файл | Что содержит |
|------|--------------|
| `nebula.db` | **Источник истины** — сети, узлы, связи, токены админов сетей (SQLite, WAL) |
| `.env` | API-токен, CA-passphrase, флаги |
| `output/` | Сгенерированные конфиги + CA + сертификаты узлов |

**Автоматика:**
- Запись состояния сети транзакционна (SQLite, WAL): краш не оставляет обрезанную базу
- Атомарная запись (tmp + fsync + rename) для `.env` и выходных файлов: краш не оставляет обрезанный файл

**Ручной бэкап** (только супер-админ): `POST /api/backup/create` — tar.gz с консистентным снимком `nebula.db` (SQLite backup API, WAL-safe) + всем `output/` (без YAML-конфига: он не хранится на диске). Восстановление: распаковать архив, вернуть файлы на место, перезапустить сервер.

**Миграции при обновлении версий:** схема БД применяется идемпотентно при старте (первое соединение создаёт/обновляет таблицы по `api/migrations/001_init.sql`). Ручных шагов при обновлении не требуется; перед обновлением рекомендуется сохранить копию каталога состояния.

## Тесты

```bash
pytest tests/ -v
```

## Лицензия

MIT License — см. [LICENSE](LICENSE).