# Архитектура

🌐 **Язык:** Русский | [English](architecture-EN.md) · [README](../README.md)

> Структура проекта, конфигурация, безопасность, блокировка записи, Docker.

## Пайплайн

```mermaid
flowchart LR
    A[Веб-редактор топологии] -->|POST /api/map/import| B[(nebula.db — SQLite, источник)]
    B --> C{Валидатор & Генератор}
    B -->|GET /api/config/export — рендер на лету| G[YAML-экспорт — файл на диске не создаётся]
    C -->|nebula-cert| D[CA + Сертификаты узлов]
    C -->|Шаблоны| E[Конфиги узлов + systemd]
    D & E -->|SSH / Dry-run| F[Удалённые хосты Nebula]
```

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
│   ├── networks.py            # Реестр сетей (CRUD, SQLite)
│   ├── db.py                  # SQLite: соединение + PRAGMA + инициализация схемы
│   ├── repository.py          # Репозиторий: сети/узлы/связи/токены (CRUD, retry на lock)
│   └── migrations/            # SQL-схема БД (001_init.sql)
├── config/
│   ├── __init__.py
│   ├── generator.py           # Генерация конфига
│   ├── validator.py           # Валидация конфига сети (БД)
│   ├── inventory.py           # Динамический инвентарь Ansible
│   ├── deployer.py            # Логика SSH-деплоя
│   ├── security.py            # API-аутентификация + права файлов
│   ├── server_config.py       # get_host(), get_port() из .env
│   ├── arch_map.py            # Маппинг архитектур (binary URLs)
│   ├── ip_allocator.py        # Аллокатор IP-адресов
├── templates/
│   ├── config.yaml            # Шаблон Nebula config
│   ├── deploy.sh              # Шаблон deploy-скрипта (dual-mode: manual/push; содержит юнит systemd)
│   └── gateway-setup.sh       # Шаблон ОС-настройки узла-шлюза (ip_forward + firewall)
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
├── nebula.db                  # SQLite — единственное хранилище сетей/узлов/связей/токенов (не в репо)
├── data/                      # состояние в Docker-раскладке (не в репо): nebula.db (+ -wal/-shm), .env, .write.lock
├── tokens.yaml                # Legacy-файл хэшей токенов — больше не читается (токены в nebula.db; не в репо)
├── enable-auth.sh             # Управление API-токеном
├── install.sh                 # Автоустановка (Python, pip, venv, .env)
├── run.sh                     # Запуск с source .env + activate venv
├── .env.example               # Шаблон конфигурации
├── Dockerfile                 # Docker-образ
├── docker-compose.yml         # Docker Compose (pull из GHCR)
├── docker-compose.dev.yml     # Docker Compose override (build из исходников)
├── .dockerignore              # Исключения Docker
├── .gitignore                 # исключения git
├── .github/workflows/         # CI (pytest-матрица 3.11–3.14) + docker publish
├── pyproject.toml             # зависимости + ruff + pytest
├── fast_ping.c                # исходник fast_ping (бинарник в .gitignore)
├── README.md                # English (primary)
├── README-RU.md             # Русский
└── LICENSE
```

## Конфигурация (.env)

Файл `.env` в корне проекта:

| Переменная | По умолчанию | Описание |
|------------|-------------|----------|
| `NEBULA_MANAGER_HOST` | `127.0.0.1` | Адрес привязки сервера |
| `NEBULA_MANAGER_PORT` | `3000` | Порт сервера |
| `NEBULA_MANAGER_API_TOKEN` | (пусто) | API-токен (автогенерация при первом запуске) |
| `NEBULA_CA_PASSPHRASE` | (пусто) | Пароль CA-сертификата |
| `ALLOW_ENV_EDIT` | `true` | Разрешить POST `/api/env/set` |
| `ALLOW_SHUTDOWN` | `true` | Разрешить POST `/api/shutdown` |
| `ALLOW_DEPLOY` | `false` | Разрешить массовый деплой POST `/api/deploy/push` (кнопка Deploy) |
| `ALLOW_NETWORKS` | `false` | Разрешить создание сетей POST `/api/networks` (кнопка Networks) |
| `NEBULA_MANAGER_DATA_DIR` | корень проекта | Каталог изменяемого состояния (nebula.db + -wal/-shm, .env, .write.lock). В Docker монтируйте только директории: `./data:/app/data` + этот env → `/app/data` |

Значения `ALLOW_*` в колонке «По умолчанию» — из генерируемого `.env` (entrypoint.sh / `.env.example` / install.sh): ENV_EDIT/SHUTDOWN=`true`, DEPLOY/NETWORKS=`false`. Если ключа нет в `.env`, фолбэк кода (`_load_bool`) — `false` для всех четырёх флагов (fail-closed).

Шаблон: `.env.example`

## Конфигурация

- **Host/Port:** `NEBULA_MANAGER_HOST` / `NEBULA_MANAGER_PORT` из `.env` (не хардкод)
- **Автоустановка:** `install.sh` — Python, pip, venv, .env, токен, компиляция fast_ping (gcc + -lm)
- **Запуск:** `run.sh` — source .env + activate venv + uvicorn
- **Шаблон:** `.env.example` — все переменные с дефолтами
- **server_config.py:** `get_host()`, `get_port()` — чтение .env
- **Блокировка записи — двухуровневая:** запись конфигов атомарна (tmp + fsync + rename); конкурентные записи сериализованы threading-локом (потоки одного процесса uvicorn) И fcntl.flock(LOCK_EX) на `.write.lock` (разные процессы — безопасно при `--workers > 1` и при одновременном запуске двух экземпляров; ядро снимает лок при смерти процесса). Без fcntl (Windows) / read-only fs — best-effort деградация с предупреждением в stderr.

## Безопасность

- **API-токен:** `NEBULA_MANAGER_API_TOKEN` env → Bearer/X-API-Token
- **Права файлов:** `output/` → 0700, `*.key` → 0600, конфиги → 0644
- **Шифрование CA:** `NEBULA_CA_PASSPHRASE` env или `passphrase` в теле запроса → `nebula-cert ca -encrypt`
- **Хранилище состояния:** SQLite `nebula.db` (WAL) — единственное хранилище сетей/узлов/связей/токенов; транзакционная запись; бэкап `POST /api/backup/create`
- **Защитные флаги:** `ALLOW_ENV_EDIT=false` — запретить POST `/api/env/set` (только SSH); `ALLOW_SHUTDOWN=false` — запретить POST `/api/shutdown` (только SSH)
- **Опциональные кнопки тулбара:** `ALLOW_DEPLOY=false` — запретить массовый деплой POST `/api/deploy/push` (кнопка Deploy скрыта; индивидуальный деплой с карточки узла НЕ гейтится); `ALLOW_NETWORKS=false` — запретить создание сетей POST `/api/networks` (кнопка Networks скрыта; удаление сетей НЕ гейтится). Дефолт обоих — `false`. Состояние: GET `/api/flags-status`.

### Хранение приватного ключа CA

Корневой ключ `ca.key` — самая критичная точка отказа Nebula: его компрометация позволяет выпустить доверенный сертификат для любого узла сети.

**At rest (на диске):**
- `output/<сеть>/ca/` — права 0700, `ca.key` — 0600 (только владелец читает/пишет); усиление прав применяется автоматически при старте и после каждой генерации (`secure_output_dir`)
- Шифрование в покое: `nebula-cert ca -encrypt` — ключ хранится зашифрованным (маркер `ENCRYPTED` в первой строке), passphrase задаётся через `NEBULA_CA_PASSPHRASE` (env / `.env` 0600 / POST `/api/env/set` при `ALLOW_ENV_EDIT=true`) или поле `passphrase` в теле запроса; в конфиг и в YAML passphrase НЕ попадает
- Статус шифрования: GET `/api/certs/ca-key-status` (шифрован ли ключ)
- Если ключ зашифрован, а passphrase не предоставлен — подписи сертификатов остановятся с явной ошибкой (passphrase не восстанавливается — храните её надёжно)
- Ротация ключа/CA без даунтайма: dual-CA сценарий (POST `/api/certs/rotate-prepare` → `rotate-deploy` trust/certs → `rotate-finish`); старый ключ переезжает в `ca_v1.key.bak`

**Внешние KMS/Vault:** поддержки внешних хранилищ ключей (HashiCorp Vault, cloud KMS) НЕТ — passphrase живёт в `.env`/env процесса. Рекомендация при жёстких требованиях: держать `.env` на зашифрованном томе (LUKS) и ограничить доступ к каталогу проекта; подкладывание секрета через env контейнера (`docker compose` environment) эквивалентно по уровню защиты.

**Компрометация passphrase:** единственный путь — полная ротация CA (dual-CA сценарий выше); зашифрованный ключ без passphrase не восстанавливается.

### Изоляция привилегий (fast_ping)

`fast_ping` — отдельный скомпилированный бинарник (из `fast_ping.c`) для ICMP-пинга узлов. Весь процесс FastAPI работает БЕЗ прав root:

- Бинарник пробует `SOCK_DGRAM` ICMP (не привилегированный путь, работает при `net.ipv4.ping_group_range`, покрывающем GID процесса) и fallback'ится на `SOCK_RAW`, которому нужно `CAP_NET_RAW`
- Минимальная capability закреплена ТОЛЬКО на файле бинарника: `setcap cap_net_raw+ep fast_ping` (install.sh применяет автоматически при запуске от root; Dockerfile — при сборке). Процесс менеджера никаких capabilities не получает
- Docker: контейнер работает от непривилегированного пользователя `nebula`, `cap_add: [NET_RAW]` в `docker-compose.yml` нужен для fallback-пути raw-сокета внутри контейнера
- Без caps и без подходящего `ping_group_range`: `/api/ping` вернёт ошибку сокета для каждого адреса (UI продолжит работать — пинг декоративный); компиляция fast_ping опциональна, при её отсутствии эндпоинт отвечает 503
- Проверка: `getcap fast_ping` → ожидают `fast_ping cap_net_raw=ep`

## Редактор топологии

- Холст 100000x100000px, перетаскивание и масштабирование
- Перетаскиваемые узлы (в том числе отрицательные координаты)
- Связи с автоопределением ближайшего края/угла карточки (9 точек подключения)
- Динамический размер карточек (читает DOM offsetWidth/Height)
- CRUD узлов (серверы, роутеры, ПК, телефоны и т.д.)
- CRUD связей (физические, WiFi, виртуальные, **сотовая связь**)
- **Лейблы связей:** два отдельных поля — метка у source и у target
- Кнопка Edit на линии связи при hover
- Миникарта для навигации
- Имена узлов: только ASCII (a-z, A-Z, 0-9, -, _)
- Узлы без nebula-IP: жёлтый бейдж «Net device» на карточке; деплой с карточки недоступен без nebula-IP
- **Internet Cloud** (тип "Internet"): карточка облака с drag, rename, удалением и 9 точками подключения

## UI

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

## Генерация конфига Nebula и деплой

- Мастер-конфиг сети хранится в SQLite `nebula.db` (единственное хранилище); YAML-экспорт рендерится на лету из БД, файл на диске не создаётся
- Валидация конфига (CIDR, порт, ssh_target, blocklist)
- Генерация CA-сертификата с шифрованием ключа (v2)
- Генерация сертификатов узлов (node.crt/node.key)
- Деплой конфига на серверы (SSH): fire-and-forget — менеджер создаёт приватный staging-каталог `/tmp/nebula-stage-<node>/` (0700) на узле, кладёт туда архив+скрипт и запускает detached (каталог не удаляется, перезаписывается при каждом деплое); архитектуру и бинарники v1.12.0 ставит сам узел; узел проверяет версию бинарников (`nebula -version`) и пропускает скачивание, если уже стоит нужная
- Создание systemd сервиса (`nebula-<имя-сети>.service`; у сети default — `nebula-default.service`)
- Деплой на все узлы (`POST /api/deploy`) или на один узел
- Удаление Nebula с узла (`POST /api/deploy/remove`): stop → rm binaries/files/service → daemon-reload
- Динамический инвентарь Ansible
- Relay-серверы автоподтягиваются из узлов с `am_relay: true`
- Доставка CA-ключа через файл (`in_pub` — путь к `.pub`/`.pem` файлу, передаётся в `nebula-cert sign -in-pub`)
- Авто-упаковка `output/<сеть>/<узел>/<узел>.tar.gz` для всех узлов (конфиг + ca.crt + сертификаты; + `deploy.sh` только у узлов без SSH target)
- **Advertised Routes (unsafe_routes):** поле в модалке узла — CIDR-список подсетей за узлом-шлюзом. Генератор автоматически: подставляет их в `tun.unsafe_routes` конфигов ВСЕХ остальных узлов (via = nebula-IP шлюза), добавляет `-unsafe-networks` в сертификат шлюза и `local_cidr`-правила firewall (необходимы с Nebula v1.10.0)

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

## Docker

### Быстрый старт

`docker-compose.yml` тянет готовый multi-arch образ `ghcr.io/mamont090671-git/nebula-manager:latest` из GHCR — компиляция fast_ping.c и скачивание исходников не нужны:

```bash
docker compose up -d
```

При выпуске тега `vX.Y.Z` workflow параллельно обновляет тег `latest` (версия закреплена за тегом `vX.Y.Z`).

### Сборка из исходников

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

`docker-compose.dev.yml` переопределяет `image` локальным `nebula-manager:dev` и добавляет `build:` из корня репозитория.

### Параметры монтирования

Монтируются **только директории** — одиночные bind-mount файлов ломают атомарную запись: `os.replace` поверх mount point даёт EBUSY «Device or resource busy» (ядро запрещает rename поверх mount point). Всё изменяемое состояние сети живёт в `./data/`:

| Volume | Назначение |
|--------|-----------|
| `./data/` | Всё изменяемое состояние: `nebula.db` (единственное хранилище, + `-wal`/`-shm`), `.env`, `.write.lock` (каталог монтируется целиком → rename атомарен) |
| `output/` | Сертификаты + сгенерированные конфиги (0700) |
| `for-all/` | Бинарники nebula/nebula-cert |

Каталог состояния задаётся env `NEBULA_MANAGER_DATA_DIR` (в compose уже проставлен `/app/data`; по умолчанию — корень проекта, native-запуск не затронут). Если состояние лежало в корне проекта (старый расклад) — перенесите его в `data/`: `mkdir -p data && mv nebula.db* .env data/`.

### Права на папки (ВАЖНО)

Контейнер работает от непривилегированного пользователя `nebula` с **UID 999**. Если папки на хосте принадлежат root (или другому UID) — контейнер не сможет писать в них, и данные будут потеряны при перезапуске.

**Перед первым запуском** создайте папки и выставьте владельца:

```bash
# Создать папки на хосте
sudo mkdir -p /opt/nebula-manager-data /opt/nebula-manager-output

# Выставить владельца UID 999 (пользователь nebula в контейнере)
sudo chown -R 999:999 /opt/nebula-manager-data /opt/nebula-manager-output

# Права 700 — только владелец может читать/писать
sudo chmod 700 /opt/nebula-manager-data /opt/nebula-manager-output
```

**Почему 999:** в образе создан системный пользователь `nebula` (`useradd -r`), которому назначается первый свободный системный UID — 999. Проверить: `docker run --rm --entrypoint id ghcr.io/mamont090671-git/nebula-manager:latest` → `uid=999(nebula)`.

**Если папки принадлежат другому UID** — контейнер не сможет создать `.env` и `nebula.db`. В логах будет: `[entrypoint] ВНИМАНИЕ: нет прав на запись`. Данные уйдут в `/tmp` внутри контейнера и пропадут при перезапуске.

### Запуск через Docker (терминал)

```bash
docker run -d \
  --name nebula-manager \
  --restart unless-stopped \
  -p 3000:3000 \
  --cap-add NET_RAW \
  -v /opt/nebula-manager-data:/app/data \
  -v /opt/nebula-manager-output:/app/output \
  -e NEBULA_MANAGER_DATA_DIR=/app/data \
  ghcr.io/mamont090671-git/nebula-manager:latest
```

При первом запуске контейнер автоматически:
- Создаст `.env` с API-токеном в `/opt/nebula-manager-data/.env`
- Создаст `/opt/nebula-manager-output/<net-name>/ca/` и `/opt/nebula-manager-output/<net-name>/<узел>/` для сертификатов и конфигов (папка на сеть по её ОТОБРАЖАЕМОМУ имени net-name, а не по внутреннему идентификатору: у сети супер-админа внутреннее имя «default», но папка — по net-name, например `net-homelab/`)

Состояние сети (SQLite `nebula.db`) создаётся при первом сохранении.

**Токен API** — в файле `/opt/nebula-manager-data/.env` (строка `NEBULA_MANAGER_API_TOKEN=***

### Запуск через Podman

Podman использует SELinux по умолчанию. Если папки на хосте не помечены для контейнера — SELinux заблокирует запись. Решения:

**Вариант 1** — отключить SELinux-метку для тома (рекомендуется):
```bash
sudo podman run -d \
  --name nebula-manager \
  --restart unless-stopped \
  -p 3000:3000 \
  --cap-add NET_RAW \
  --security-opt label=disable \
  -v /opt/nebula-manager-data:/app/data \
  -v /opt/nebula-manager-output:/app/output \
  -e NEBULA_MANAGER_DATA_DIR=/app/data \
  ghcr.io/mamont090671-git/nebula-manager:latest
```

**Вариант 2** — пометить папку как контейнерную (если установлен `semanage`):
```bash
sudo semanage fcontext -a -t container_file_t "/opt/nebula-manager-data(/.*)?"
sudo restorecon -R /opt/nebula-manager-data
# То же для output
sudo semanage fcontext -a -t container_file_t "/opt/nebula-manager-output(/.*)?"
sudo restorecon -R /opt/nebula-manager-output
```

**Вариант 3** — shared label `:z`:
```bash
-v /opt/nebula-manager-data:/app/data:z
-v /opt/nebula-manager-output:/app/output:z
```

### Запуск через Cockpit

1. Откройте Cockpit → **Podman/Docker containers** → **Create container**
2. Заполните:
   - **Name:** `nebula-manager`
   - **Image:** `ghcr.io/mamont090671-git/nebula-manager:latest`
   - **Command:** оставьте пустым
   - **Restart policy:** `Always`
3. Вкладка **Ports:** Host `3000` → Container `3000`
4. Вкладка **Volumes** (или **Integrations** → **Add volume**):
   - `/opt/nebula-manager-data` → `/app/data`
   - `/opt/nebula-manager-output` → `/app/output`
5. Вкладка **Environment:** `NEBULA_MANAGER_DATA_DIR` = `/app/data`
6. **Capabilities:** добавьте `NET_RAW` (обязательно для пинга узлов — без него все узлы будут OFFLINE)
7. Нажмите **Create and Run**

**Важно:** перед созданием контейнера выполните команду создания папок с `chown 999:999` (см. раздел «Права на папки»). Cockpit не создаёт папки автоматически и не выставляет правильного владельца.

### Проверка после запуска

```bash
# Логи — должны быть строки [entrypoint]
sudo podman logs nebula-manager
# или
docker logs nebula-manager

# Файлы на хосте
sudo ls -la /opt/nebula-manager-data/
# Ожидаемый вывод: .env, nebula.db (+ -wal/-shm), .write.lock

sudo ls -la /opt/nebula-manager-output/
# Ожидаемый вывод: ca/, <имя-узла>/
```

### Частые проблемы

| Симптом | Причина | Решение |
|---------|---------|---------|
| `[entrypoint] ВНИМАНИЕ: нет прав на запись` | Папки принадлежат не UID 999 | `sudo chown -R 999:999 /opt/nebula-manager-data /opt/nebula-manager-output` |
| Файлы не появляются в папках на хосте | Контейнер пишет в `/tmp` внутри себя | Проверить `chown 999:999`, пересоздать контейнер |
| `Permission denied` при доступе к папкам из-под обычного пользователя | Папки с правами 700 от UID 999 | Использовать `sudo` для чтения, или `sudo chmod 755` |
| Podman: SELinux блокирует запись | Папки не помечены для контейнера | `--security-opt label=disable` или `:z` |
| `docker compose up` не работает | Нет `docker-compose.yml` на хосте | Скачать: `wget https://raw.githubusercontent.com/mamont090671-git/nebula-manager/master/docker-compose.yml` |

### Безопасность

**Почему данные должны быть на хосте, а не внутри контейнера:**

1. **CA-ключ** (`/opt/nebula-manager-output/<net-name>/ca/ca.key`; у сети супер-админа — по её net-name, например `/opt/nebula-manager-output/net-homelab/ca/ca.key`) — закрытый ключ сертификата authority. Если скомпрометирован — можно подписать сертификат на любой узел mesh-сети и получить доступ ко всему трафику.
2. **API-токен** (`/opt/nebula-manager-data/.env`) — доступ к веб-интерфейсу и REST API.
3. **Состояние сети** (`/opt/nebula-manager-data/nebula.db`) — топология, IP-адреса, порты всех узлов.

При хранении на хосте:
- Контейнер можно удалить/пересоздать — данные остаются
- Доступ к файлам контролируется через Unix-права на хосте
- Бэкап: просто скопировать папки
- При компрометации контейнера — ключи на хосте под защитой прав root

**Рекомендации:**
- Держите `/opt/nebula-manager-output` с правами `700` (только UID 999)
- Не монтируйте `~/.ssh` в контейнер без необходимости
- Используйте `--cap-add NET_RAW` только если нужен ping из контейнера
- Регулярно делайте бэкап: `POST /api/backup/create` (super-admin)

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


## Логирование

Приложение использует стандартный модуль `logging` Python.

### Уровни логирования

- **INFO**: обычные операции (создание сетей, деплой, генерация конфигов, создание токенов)
- **WARNING**: ошибки валидации, попытки доступа с недостаточными правами, отключённые функции
- **ERROR**: исключения, сбои операций

### Что логируется

- Все API запросы (метод, путь, параметры)
- Критические операции:
  - Создание/удаление сетей (`api/networks.py`)
  - Создание/отзыв токенов (`api/tokens.py`)
  - Генерация CA и сертификатов (`api/certs.py`)
  - Деплой на узлы (`api/deploy.py`)
  - Генерация конфигурации (`api/config.py`)
  - Shutdown и ротация токена (`api/misc.py`)
- Ошибки валидации конфигурации (`config/validator.py`)
- Ошибки сохранения конфигурации (`api/shared.py`)

### Что НЕ логируется

- Токены, пароли, приватные ключи
- Полные тела запросов (только параметры: имя сети, hash8 токена)
- Содержимое конфигурации (только факты валидации)

### Примеры логов

```
2026-12-19 10:30:15 [INFO] api.networks: Creating network: user=super, network=default
2026-12-19 10:30:15 [INFO] api.networks: Network created successfully: test-net
2026-12-19 10:31:22 [WARNING] config.validator: Validation failed: no lighthouses in config
2026-12-19 10:32:45 [INFO] api.tokens: Token creation request: user=super, network=test-net, ttl_days=30
2026-12-19 10:32:45 [INFO] api.tokens: Token created successfully: network=test-net
```

### Настройка логирования

Логирование настраивается в `main.py` через `logging.basicConfig()`:

```python
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
```

Для production рекомендуется настроить rotation через `logrotate` или Docker logging driver.
