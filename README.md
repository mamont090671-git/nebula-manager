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
- Деплой конфига на серверы (SSH): fire-and-forget — менеджер создаёт приватный staging-каталог `/tmp/nebula-stage-<node>/` (0700) на узле, кладёт туда архив+скрипт и запускает detached (каталог не удаляется, перезаписывается при каждом деплое); архитектуру и бинарники v1.12.0 ставит сам узел; узел проверяет версию бинарников (`nebula -version`) и пропускает скачивание, если уже стоит нужная
- Создание systemd сервиса (`nebula-<имя-сети>.service`; у сети default — `nebula-default.service`)
- Автобэкап конфига перед записью
- Деплой на все узлы (`POST /api/deploy`) или на один узел
- Удаление Nebula с узла (`POST /api/deploy/remove`): stop → rm binaries/files/service → daemon-reload
- Динамический инвентарь Ansible
- Relay-серверы автоподтягиваются из узлов с `am_relay: true`
- Доставка CA-ключа через файл (`in_pub` — путь к `.pub`/`.pem` файлу, передаётся в `nebula-cert sign -in-pub`)
- Авто-упаковка `output/<node>/<node>.tar.gz` для всех узлов (конфиг + ca.crt + сертификаты; + `deploy.sh` только у узлов без SSH target)
- **Advertised Routes (unsafe_routes):** поле в модалке узла — CIDR-список подсетей за узлом-шлюзом. Генератор автоматически: подставляет их в `tun.unsafe_routes` конфигов ВСЕХ остальных узлов (via = nebula-IP шлюза), добавляет `-unsafe-networks` в сертификат шлюза и `local_cidr`-правила firewall (необходимы с Nebula v1.10.0)

### Узел-шлюз: что происходит автоматически при деплое
При деплое узла с заполненными Advertised Routes на нём выполняется **полная ОС-настройка без ручных действий** (`gateway-setup.sh`, кладётся в архив узла, запускается из `deploy.sh` шагом 6.5 от root):
1. **IP forwarding:** `net.ipv4.ip_forward=1` сразу + persistence через `/etc/sysctl.d/99-nebula-gateway.conf`
2. **Автоопределение firewall-менеджера НА ЦЕЛЕВОМ УЗЛЕ** (порядок: ufw → firewalld → nftables → iptables → предупреждение): скрипт сам определяет, что установлено на узле, и применяет правила того варианта:
   - **ufw:** `ufw route allow in on <dev> out on <wan> from <overlay> to <CIDR>` + `ufw reload`
   - **firewalld (RHEL-семейство):** детект `systemctl is-active firewalld`; правила через нативный `firewall-cmd --direct --passthrough` (MASQUERADE + FORWARD ACCEPT + conntrack established) — хранятся в конфиге firewalld и переживают `firewall-cmd --reload`, конфликта с сырым `nft -f` нет
   - **nftables:** декларативный `/etc/nftables-nebula.conf` (table `nebula_routing`: nat postrouting masquerade + filter forward accept) → `nft -f`
   - **iptables:** `-t nat POSTROUTING MASQUERADE` + `FORWARD` conntrack/accept правила
3. **WAN-интерфейс автодетектится** (default route узла)
4. **Идемпотентность:** повторный деплой не дублирует правила (проверки `ufw status` / `iptables -C` / flush+перезапись nft-таблицы)
5. **Persistence:** systemd oneshot-юнит `nebula-gateway-os.service` (self-install в `/usr/local/sbin/nebula-gateway-os.sh`) — правила переживают перезагрузку

Ограничения: ОС-автоматизация IPv4 (v6 unsafe_routes работают на уровне nebula, ОС-форвардинг v6 настраивается отдельно); направление subnet→overlay (устройство подсети инициирует соединение в overlay) требует дополнительных правил на устройствах подсети — вне scope.

### Узлы без SSH target: архив = полная автоматизация

Узлы без `ssh_target` (их нельзя задеплоить по SSH) получают в архиве `deploy.sh` — сценарий **«распаковал → `sudo bash deploy.sh` → забыл»**. Скрипт:
- определяет режим запуска автоматически: **manual** (файлы рядом со скриптом — пользователь распаковал архив) или **push** (архив в приватном staging-каталоге `/tmp/nebula-stage-<node>/` — scp-ил менеджер); запуск от непривилегированного пользователя даёт понятную ошибку «запустите от root»;
- сам определяет архитектуру узла (`uname -m`) и скачивает бинарники nebula v1.12.0 (пропускает скачивание, если нужная версия уже стоит);
- ставит конфиг в `/etc/nebula-<имя-сети>/` (путь выводится из имени сети; одинаков для всех узлов сети), создаёт и включает `nebula-<имя-сети>.service`;
- если узел — шлюз (advertised_routes заполнены), запускает `gateway-setup.sh`: ip_forward + firewall (ufw/firewalld/nftables/iptables — автодетект на узле) + persistence через `nebula-gateway-os.service`.

### Безопасность
- **API-токен:** `NEBULA_MANAGER_API_TOKEN` env → Bearer/X-API-Token
- **Права файлов:** `output/` → 0700, `*.key` → 0600, конфиги → 0644
- **Шифрование CA:** `NEBULA_CA_PASSPHRASE` env или `passphrase` в теле запроса → `nebula-cert ca -encrypt`
- **Бэкап конфига:** автобэкап перед каждой записью, автовосстановление при старте
- **Защитные флаги:** `ALLOW_ENV_EDIT=false` — запретить POST `/api/env/set` (только SSH); `ALLOW_SHUTDOWN=false` — запретить POST `/api/shutdown` (только SSH)
- **Опциональные кнопки тулбара:** `ALLOW_DEPLOY=false` — запретить массовый деплой POST `/api/deploy/push` (кнопка Deploy скрыта; индивидуальный деплой с карточки узла НЕ гейтится); `ALLOW_NETWORKS=false` — запретить создание сетей POST `/api/networks` (кнопка Networks скрыта; удаление сетей НЕ гейтится). Дефолт обоих — `true`. Состояние: GET `/api/flags-status`.

#### Разграничение доступа по группам (ACL)

Генератор строит `firewall.inbound` в конфиге каждого узла из его групп (поле Groups в UI):

| Роль узла | Inbound-правила |
|-----------|------------------|
| Обычный узел (groups: `home`) | any port от пиров с группой `home` + от группы `admin` |
| Админ-узел (groups содержит `admin`) | any port от пиров с его группами (`admin`, …) |
| Маяк (Lighthouse) | any port только от группы `admin`; от всех остальных — только 80/443 tcp |

- **Админ** = узел, чьи Groups содержат `admin`. Он имеет доступ ко всем узлам сети (any port), а к нему самому — только от пиров с разрешёнными ему группами.
- **Между обычными узлами** доступ только при наличии хотя бы одной общей группы (any port). Узлы с несовпадающими группами изолированы (Nebula firewall: default deny).
- **Маяк:** SSH (22) доступен только админам; HTTP/HTTPS (80/443) — всем узлам сети; остальные порты — всем закрыты.
- **Outbound не фильтруется** (allow-any) — контроль доступа идёт на принимающей стороне.
- ⚠️ **Breaking change:** до включения ACL inbound был allow-all на всех узлах. После редеплоя новых конфигов соединения между узлами без общих групп пропадут.
- Дефолт: узлу без групп генератор подписывает сертификат с группой `home` — все безгруппые узлы видят друг друга. Для изоляции задавайте явные уникальные группы.

### Несколько сетей и роли (multi-network + RBAC)

Менеджер поддерживает несколько независимых overlay-сетей Nebula. Каждая сеть изолирована: свой мастер-конфиг, свои токены, свой CA, свой каталог выходных артефактов.

**Единый маяк:** маяк ОДИН — машина, на которой установлено это приложение. Публичный IP и ssh-хост маяка во всех сетях одинаковы; маяки разных сетей отличаются только nebula IP и портом (задаёт супер-админ). Папка деплоя конфига новой сети на маяке — `/etc/nebula-<имя-сети>`; `ssh_target` маяка недоступен изменению админу сети.

**Уникальные порты сетей:** listen-порт маяка уникален для каждой сети — две сети на одной машине не могут делить один UDP-порт (`bind: address already in use`). У сети супер-админа (default) порт остаётся 4242; каждая новая сеть автоматически получает первый свободный (4243, 4244, …), ручные порты уважаются. Дубли портов между существующими сетями мигрируют автоматически при старте сервера (идемпотентно, бэкап `networks/<имя>.yaml.bak`). Systemd-сервис каждой сети именуется `nebula-<имя-сети>.service`; legacy-юнит `nebula.service` удаляется миграцией в `deploy.sh` при следующем деплое.

**ЖЁСТКИЙ ЗАПРЕТ на пересечение overlay-подсетей + уникальность имён:** overlay-подсети РАЗНЫХ сетей на одном маяке не должны пересекаться — одинаковые подсети на разных TUN-интерфейсах (`nebula-<имя-сети>.service`) дают конфликт таблицы маршрутизации ядра. Проверка: `POST /api/networks` (создание) и ЛЮБОЕ сохранение конфига (единая точка записи `save_validated_config`: save_config, import_config, import_map) — `ipaddress.ip_network.overlaps()` между `base_ipv4`/`base_ipv6`/`nebula_ip` всех узлов новой/сохраняемой сети и всех ДРУГИХ сетей; пересечение → 400 с ошибкой «ЖЁСТКИЙ ЗАПРЕТ: пересечение overlay-подсетей — <моя подсеть> ↔ сеть '<имя>': <чужая подсеть>» и рекомендацией выбрать другую подсеть. `0.0.0.0`/`::` (фолбэк «адрес не назначен», нет якоря) overlay-подсетью не считается. Имена сетей уникальны БЕЗ учёта регистра: дубль (`office` и `OFFICE`) → 409.
- **Жёсткий блок дублей ip_suffix:** `ip_suffix` уникален внутри сети — два узла с одинаковым suffix получают одинаковый nebula IP (base+suffix), что ломает маршрутизацию overlay. Проверка на единой точке записи (единая точка валидации `ConfigValidator.validate`, покрывает `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`): дубль → 400 «ip_suffix=N уже занят узлом 'X'». UI: префилл поля IP Suffix в форме создания узла = max(существующих)+1; при вводе занятого suffix или переполнении 1-254 сохранение блокируется с ошибкой.
- **Обязательный IP по классу типа + блок дублей local IP:** узел обязан иметь IP своего класса: локальный класс (router/switch/firewall/ap/other/printer/storage) → `ip_local`; небула-класс (server/pc/phone + legacy/неизвестный тип) → `nebula_ip`; internet — IP нет вовсе. Дубли `ip_local` внутри сети запрещены. Проверка на единой точке валидации (покрывает `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`): нарушение → 400. UI: ошибки выводятся ВНУТРИ модалки узла (тулбар перекрыт её оверлеем); пустое поле IP Suffix автозаполняется max(существующих)+1 при сохранении; при типе internet IP-поля скрыты. Существующие конфиги не мигрируются — правило срабатывает при следующем сохранении сети.

**dev = <net-name>:** имя TUN-интерфейса (tun.dev) = ОТОБРАЖАЕМОЕ имя сети (net-name), БЕЗ префикса `nebula-`. У сети default net-name = `nebula-net` → dev = `nebula-net` (НЕ `nebula-default`); у net-x/net-y net-name совпадает с внутренним именем → dev = `net-x`/`net-y`. Имя сети ограничено 15 символами при создании (IFNAMSIZ=16: ядро Linux лимитирует имя TUN-интерфейса 15 символами, а tun.dev = <net-name> = имя сети); более длинное имя отклоняется с 400. Dev существующих сетей мигрирует автоматически при старте сервера (идемпотентно); POST /api/config принуждает dev на сервере.

**Хранилище:**
- Сеть `default` — существующий `config-nebula.yaml` в корне (оригинал + `.bak` + `.config-protected` не трогаются).
- Каждая новая сеть — `networks/<имя-сети>.yaml` (каталог 0700, в `.gitignore`). Имя сети = имя файла: `[a-zA-Z0-9_-]+`, 1–15 символов (лимит IFNAMSIZ=16, см. «dev = <net-name>» выше); имя `ca` зарезервировано.
- Токены сетей — `tokens.yaml` (0600, в `.gitignore`): хранятся только sha256-хэши; открытый текст показывается ОДИН раз в ответе на выдачу.

**Выходные артефакты (output):**
- Сеть `default` — плоская раскладка `output/<узел>/` (боевые данные не мигрируют).
- Именованная сеть — `output/<имя-сети>/<узел>/` + свой CA `output/<имя-сети>/ca/`.

**Роли:**
- **Супер-админ** (глобальный `NEBULA_MANAGER_API_TOKEN`): видит все сети; UI показывает панель вкладок сетей и кнопку «Networks» (создание/удаление сетей, выдача/отзыв токенов сетей).
- **Админ сети** (токен, выданный через `POST /api/tokens`): видит только свою сеть; вкладки скрыты; маяк read-only.

**Ограничения админа сети (принудительно на бэкенде, UI-скрытие — лишь косметика):**
- Админ-токены выдаются ТОЛЬКО для именованных сетей: `POST /api/tokens` с сетью `default` → 400; токен, привязанный к `default` (legacy-запись в `tokens.yaml`), отклоняется при аутентификации → 401. Сеть `default` — сеть супер-админа, админского токена для неё не существует.
- Секция `lighthouse` мастер-конфига всегда берётся из хранилища: `POST /api/config`, `POST /api/config/import`, `POST /api/map/import` игнорируют `lighthouse` в payload админа.
- `POST /api/deploy/deploy-single` и `POST /api/deploy/remove` для узла-маяка → 403; `POST /api/deploy/push` и dry-run пропускают маяки с причиной `lighthouse — super-admin only`.
- `GET /api/config/export-node/{маяк}` → 403; генерация не трогает маяк.
- Серверные эндпоинты (`/api/env/set`, `/api/tokens`, `/api/backup/*`, `/api/ansible-inventory*`, `/api/shutdown`, `/api/auth/rotate`) → 403.

**Скоупинг API:** любой сетевой эндпоинт доступен с префиксом `/api/net/<имя-сети>/...` (например `/api/net/office/config`). Middleware переписывает путь и ставит сеть в ContextVar — синхронные и асинхронные хендлеры видят её одинаково. Чужая сеть для админа → 403, невалидное имя → 400.

**Docker:** volumes `./networks:/app/networks` и `./tokens.yaml:/app/tokens.yaml` смонтированы в `docker-compose.yml`; при пересоздании контейнера без этих mounts данные сетей и токенов потеряются.

### UI
- Отображение срока действия CA-сертификата в тулбаре (дата, дней осталось, цветовая индикация)
- Отдельные чекбоксы Lighthouse и Relay для каждого узла
- Relay-серверы автоматически вычисляются из узлов с флагом relay
- Кнопки Edit/Delete на карточках узлов (hover)
- Кнопка Edit на линии связи при hover
- Две метки связей — у каждого конца линии
- Сотовая связь — 4-й тип связей (жёлтая линия)
- Стиль линии связи зависит от онлайн-статуса узлов: оба конца онлайн — сплошная линия, любой конец офлайн — пунктирная (обновляется каждые 60 с через `GET /api/ping`; тип связи влияет только на цвет)
- 9 точек подключения на карточках (4 края + 4 угла)
- Логирование деплоя/удаления в консоль сервера (print+flush)
- Кнопка скачивания архива (S) на карточках узлов без SSH target (в архиве лежит `deploy.sh`: распаковал → `sudo bash deploy.sh` → забыл)
- Кнопки D/R скрыты на карточках узлов без SSH target (кроме локального узла — машины, на которой запущен менеджер; определяется автоматически по её IPv4)
- Тултип со всеми IP узла при наведении на карточку (nebula v4, nebula v6, public, local)
- Пинг всех IPv4-адресов узлов раз в минуту (fast_ping): доступные адреса подсвечиваются зелёным (`GET /api/ping`)

### Конфигурация
- **Host/Port:** `NEBULA_MANAGER_HOST` / `NEBULA_MANAGER_PORT` из `.env` (не хардкод)
- **Автоустановка:** `install.sh` — Python, pip, venv, .env, токен, компиляция fast_ping (gcc + -lm)
- **Запуск:** `run.sh` — source .env + activate venv + uvicorn
- **Шаблон:** `.env.example` — все переменные с дефолтами
- **server_config.py:** `get_host()`, `get_port()` — чтение .env
- **Блокировка записи — двухуровневая:** запись конфигов атомарна (tmp + fsync + rename); конкурентные записи сериализованы threading-локом (потоки одного процесса uvicorn) И fcntl.flock(LOCK_EX) на `.write.lock` (разные процессы — безопасно при `--workers > 1` и при одновременном запуске двух экземпляров; ядро снимает лок при смерти процесса). Без fcntl (Windows) / read-only fs — best-effort деградация с предупреждением в stderr.

## Установка

```bash
# Автоустановка (рекомендуется)
chmod +x install.sh
./install.sh

# Или вручную
pip install -e .
cp .env.example .env
# Заполнить .env, затем:
./run.sh
```

## Запуск

```bash
# Через run.sh (рекомендуется)
./run.sh

# Или вручную
python main.py

# Продакшн
uvicorn main:app --host "$NEBULA_MANAGER_HOST" --port "$NEBULA_MANAGER_PORT"
```

Сервер на `http://$NEBULA_MANAGER_HOST:$NEBULA_MANAGER_PORT` (по умолчанию `127.0.0.1:3000`).

## Конфигурация (.env)

Файл `.env` в корне проекта:

| Переменная | По умолчанию | Описание |
|------------|-------------|----------|
| `NEBULA_MANAGER_HOST` | `127.0.0.1` | Адрес привязки сервера |
| `NEBULA_MANAGER_PORT` | `3000` | Порт сервера |
| `NEBULA_MANAGER_API_TOKEN` | (пусто) | API-токен (автогенерация при первом запуске) |
| `NEBULA_CA_PASSPHRASE` | (пусто) | Пароль CA-сертификата |
| `ALLOW_ENV_EDIT` | `false` | Разрешить POST `/api/env/set` |
| `ALLOW_SHUTDOWN` | `false` | Разрешить POST `/api/shutdown` |
| `ALLOW_DEPLOY` | `true` | Разрешить массовый деплой POST `/api/deploy/push` (кнопка Deploy) |
| `ALLOW_NETWORKS` | `true` | Разрешить создание сетей POST `/api/networks` (кнопка Networks) |
| `NEBULA_MANAGER_DATA_DIR` | корень проекта | Каталог изменяемого состояния (config-nebula.yaml, tokens.yaml, .env, networks/, .write.lock). В Docker монтируйте только директории: `./data:/app/data` + этот env → `/app/data` |

Шаблон: `.env.example`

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

Монтируются **только директории** — одиночные bind-mount файлов ломают атомарную запись: `os.replace` поверх mount point даёт EBUSY «Device or resource busy» (ядро запрещает rename поверх mount point). Всё изменяемое состояние сети живёт в `./data/`:

| Volume | Назначение |
|--------|-----------|
| `./data/` | Всё изменяемое состояние: `config-nebula.yaml`, `tokens.yaml`, `.env`, `networks/`, `.write.lock` (каталог монтируется целиком → rename атомарен) |
| `output/` | Сертификаты + сгенерированные конфиги (0700) |
| `for-all/` | Бинарники nebula/nebula-cert |

Каталог состояния задаётся env `NEBULA_MANAGER_DATA_DIR` (в compose уже проставлен `/app/data`; по умолчанию — корень проекта, native-запуск не затронут). Миграция со старого расклада (состояние в корне): `mkdir -p data && mv config-nebula.yaml tokens.yaml .env networks data/`.

### Без docker-compose

```bash
docker build --build-arg TARGETARCH=amd64 --build-arg NEBULA_MANAGER_PORT=3000 -t nebula-manager .
docker run -p 3000:3000 \
  -v $(pwd)/data:/app/data \
  -v $(pwd)/output:/app/output \
  -v $(pwd)/for-all:/app/for-all \
  -e NEBULA_MANAGER_DATA_DIR=/app/data \
  -e NEBULA_MANAGER_API_TOKEN=\$NEBULA_MANAGER_API_TOKEN \
  -e NEBULA_MANAGER_HOST=\$NEBULA_MANAGER_HOST \
  -e NEBULA_MANAGER_PORT=\$NEBULA_MANAGER_PORT \
  nebula-manager
```

### SSH-ключи для деплоя

Для `POST /api/deploy` контейнеру нужны SSH-ключи. По умолчанию OpenSSH ищет ключи в `$HOME/.ssh/` — у нас HOME=/app (пользователь `nebula`), поэтому:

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

**По умолчанию включена.** При первом запуске, если `NEBULA_MANAGER_API_TOKEN` не установлен — генерируется случайный токен со сроком 30 дней, пишется в `.env` (права 0600).

Настроить вручную — на сервере:
```bash
# Через скрипт (автоматически перезапустит сервер):
./enable-auth.sh --enable "moya-sekretnaya-fraza"

# Или вручную (токен пишется в .env):
export NEBULA_MANAGER_API_TOKEN="moya-sekretnaya-fraza"
```

Проверить статус: `./enable-auth.sh --status`

После этого в браузере появится токен-модал при входе — ввести тот же токен.

Перевыпуск: `./enable-auth.sh --rotate`

## Использование

> **Порядок:** первый узел → экспорт → остальные узлы → авто.

### Шаг 1: Первый узел (Lighthouse)

Нажать `+ Node` → заполнить:

1. **Name** → `mh`
2. **Type** → `Server`
3. **Nebula Port** → `1194`
4. **IP Suffix** → `101` (обязательно! валидатор требует 1-254)
5. **Public IP** → `85.140.x.x` (если есть — нужен для static_hosts маяка/ретрансляции; валидатор его не требует)
6. **Groups** → `home,ssh,ssh_lan`
7. **Lighthouse** → ✓
8. **Relay** → ✓
9. **SSH target** → `root@85.140.x.x`
10. **Description** → (необязательно)

**НЕ заполнять:** Nebula IP, IPv6 Nebula, Base IPv4, Base IPv6, Local IP, IP Suffix (авто), IPv4, IPv6, Сеть.
**НЕ ставить:** Use relays (узлу-релю не нужно использовать ретрансляцию).

Нажать `Save`.

> **Примечание:** config-nebula.yaml создаётся автоматически при сохранении первого узла.

### Шаг 2: Остальные узлы (автозаполнение)

Нажать `+ Node` → заполнить:

1. **Name** → `fl-hysteria`
2. **Public IP** → `85.140.y.y` (если есть — не у всех узлов публичный IP)
3. **SSH target** → `root@85.140.y.y` (не обязательно, но желательно)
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

# Push (то же)
curl -X POST http://127.0.0.1:3000/api/deploy/push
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
```

## REST API

[Подробная русская документация](docs/api/README.md) | [English documentation](docs/api/README-EN.md)

### Сводная таблица

| # | Метод | Эндпоинт | Описание |
|---|-------|----------|----------|
| 1 | GET | `/api/config` | Получить master-конфиг |
| 2 | POST | `/api/config` | Сохранить master-конфиг |
| 3 | POST | `/api/config/validate` | Валидация конфига |
| 4 | GET | `/api/config/template` | Получить шаблон конфига |
| 5 | POST | `/api/config/generate` | Сгенерировать конфиги + сертификаты + tar.gz (packed_no_ssh) |
| 6 | GET | `/api/config/export` | Скачать config-nebula.yaml |
| 7 | GET | `/api/config/export-node/{node_name}` | Скачать tar.gz архив узла |
| 8 | POST | `/api/config/import` | Загрузить config-nebula.yaml |
| 9 | POST | `/api/certs/generate-ca` | Сгенерировать CA |
| 10 | POST | `/api/certs/generate-host-certs` | Сгенерировать сертификаты |
| 11 | GET | `/api/certs/status` | Статус сертификатов |
| 12 | GET | `/api/certs/ca-key-status` | Шифрован ли CA key |
| 13 | GET | `/api/certs/expiring` | Истекающие сертификаты |
| 14 | GET | `/api/certs/download-ca` | Скачать CA |
| 15 | POST | `/api/deploy/dry-run` | Сухой деплой |
| 16 | POST | `/api/deploy/push` | Деплой всех узлов |
| 17 | POST | `/api/deploy/deploy-single` | Деплой одного узла |
| 18 | POST | `/api/deploy/remove` | Удалить Nebula с узла |
| 19 | GET | `/api/map/export` | Карта топологии (JSON) |
| 20 | POST | `/api/map/import` | Импорт карты → config |
| 21 | GET | `/api/env/get` | Окружение сервера (ключ из query) |
| 22 | POST | `/api/env/set` | Обновить env-переменные |
| 23 | GET | `/api/env/token-status` | Статус API-токена |
| 24 | POST | `/api/backup/create` | Создать бэкап |
| 25 | GET | `/api/ansible-inventory` | Инвентарь узлов |
| 26 | GET | `/api/ansible-inventory/download` | Скачать инвентарь (JSON) |
| 27 | GET | `/api/shutdown-status` | Проверить доступность shutdown |
| 28 | POST | `/api/shutdown` | Остановить сервер |
| 29 | POST | `/api/auth/rotate` | Ротация API-токена (требуется валидный токен) |
| 30 | GET | `/api/ping` | Пинг всех IPv4-адресов узлов (fast_ping) |
| 31 | GET | `/api/tokens` | Список токенов сетей (только супер-админ) |
| 32 | POST | `/api/tokens` | Выдать токен админу сети (только супер-админ) |
| 33 | DELETE | `/api/tokens/{hash8}` | Отозвать токен (только супер-админ) |
| 34 | GET | `/api/networks` | Список сетей (супер-админ: все; админ сети: своя) |
| 35 | POST | `/api/networks` | Создать сеть `networks/<имя>.yaml` |
| 36 | DELETE | `/api/networks/{name}` | Удалить сеть (только супер-админ) |
| 37 | GET | `/api/flags-status` | Состояние опциональных кнопок (ALLOW_DEPLOY/ALLOW_NETWORKS) |

## Структура проекта

```
nebula-manager/
├── main.py                    # FastAPI приложение
├── api/                       # APIRouter модули
│   ├── __init__.py
│   ├── shared.py              # Общие константы и helpers
│   ├── config.py              # Config CRUD + generate + export-node
│   ├── certs.py               # Сертификаты
│   ├── deploy.py              # Деплой
│   ├── map.py                 # Карта топологии
│   ├── env.py                 # Переменные окружения
│   ├── misc.py                # Backup, inventory, shutdown
│   ├── ping.py                # Пинг узлов (fast_ping)
│   ├── tokens.py              # Токены админов сетей (супер-админ)
│   └── networks.py            # Реестр сетей (CRUD networks/<имя>.yaml)
├── config/
│   ├── __init__.py
│   ├── generator.py           # Генерация конфига
│   ├── validator.py           # Валидация config-nebula.yaml
│   ├── inventory.py           # Динамический инвентарь Ansible
│   ├── deployer.py            # Логика SSH-деплоя
│   ├── security.py            # API-аутентификация + права файлов
│   ├── server_config.py       # get_host(), get_port() из .env
│   ├── arch_map.py            # Маппинг архитектур (binary URLs)
│   ├── ip_allocator.py        # Аллокатор IP-адресов
├── templates/
│   ├── config.yaml            # Шаблон Nebula config
│   ├── deploy.sh              # Шаблон deploy-скрипта (dual-mode: manual/push)
│   ├── gateway-setup.sh       # Шаблон ОС-настройки узла-шлюза (ip_forward + firewall)
│   └── nebula.service         # Шаблон systemd unit
├── public/                    # Веб-интерфейс
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_validator.py
│   ├── test_generator.py
│   ├── test_deployer.py
│   ├── test_inventory.py
│   ├── test_ip_allocator.py
│   ├── test_api.py
│   ├── test_api_integration.py
│   ├── test_api_ping.py
│   ├── test_config_mapping.py
│   ├── test_map_local.py
│   ├── test_unsafe_routes.py
│   ├── test_rbac.py
│   ├── test_networks.py
│   ├── test_atomic_writes.py
│   ├── test_docs_hygiene.py
│   ├── test_flags.py
│   ├── test_lighthouse_readonly.py
│   ├── test_output_per_network.py
│   └── test_scoping.py
├── docs/                      # Документация (API)
├── screenshots/               # Скриншоты для README
├── for-all/                   # Бинарники nebula/nebula-cert
├── output/                    # Сгенерированные конфиги + сертификаты (0700)
├── config-nebula.yaml         # Мастер-конфиг сети default (не в репо)
├── networks/                  # Конфиги дополнительных сетей: networks/<имя-сети>.yaml (не в репо)
├── data/                      # состояние в Docker-раскладке (не в репо): конфиг/токены/.env/networks
├── tokens.yaml                # Хэши токенов админов сетей (не в репо)
├── enable-auth.sh             # Управление API-токеном
├── install.sh                 # Автоустановка (Python, pip, venv, .env)
├── run.sh                     # Запуск с source .env + activate venv
├── .env.example               # Шаблон конфигурации
├── Dockerfile                 # Docker-образ
├── docker-compose.yml         # Docker Compose
├── .dockerignore              # Исключения Docker
├── .gitignore                 # исключения git
├── .github/workflows/         # CI (pytest-матрица 3.11–3.14) + docker publish
├── pyproject.toml             # зависимости + ruff + pytest
├── fast_ping.c                # исходник fast_ping (бинарник в .gitignore)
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
