# Nebula Manager REST API

Server: `http://127.0.0.1:3000`

🌐 **Русский** | [English](README-EN.md)

## Содержание

- [Сводная таблица](#сводная-таблица)
- [Конфигурация](#configuration)
  - [GET /api/config](#get-apiconfig)
  - [POST /api/config](#post-apiconfig)
  - [POST /api/config/validate](#post-apiconfigvalidate)
  - [GET /api/config/template](#get-apiconfigtemplate)
  - [POST /api/config/generate](#post-apiconfiggenerate)
  - [GET /api/config/export](#get-apiconfigexport)
  - [GET /api/config/export-node/{node_name}](#get-apiconfigexport-node-name)
  - [POST /api/config/import](#post-apiconfigimport)
- [Сертификаты](#certificates)
  - [POST /api/certs/generate-ca](#post-apicertsgenerate-ca)
  - [POST /api/certs/generate-ca-v2](#post-apicertsgenerate-ca-v2)
  - [POST /api/certs/generate-host-certs](#post-apicertsgenerate-host-certs)
  - [GET /api/certs/status](#get-apicertsstatus)
  - [GET /api/certs/ca-key-status](#get-apicertsca-key-status)
  - [GET /api/certs/expiring](#get-apicertsexpiring)
  - [GET /api/certs/download-ca](#get-apicertsdownload-ca)
  - [POST /api/certs/rotate-prepare](#post-apicertsrotate-prepare)
  - [POST /api/certs/rotate-deploy](#post-apicertsrotate-deploy)
  - [POST /api/certs/rotate-finish](#post-apicertsrotate-finish)
- [Деплой](#deploy)
  - [POST /api/deploy/dry-run](#post-apideploydry-run)
  - [POST /api/deploy/push](#post-apideploypush)
  - [POST /api/deploy/remove](#post-apideployremove)
  - [POST /api/deploy/deploy-single](#post-apideploydeploy-single)
- [Карта топологии](#topology-map)
  - [GET /api/map/export](#get-apimapexport)
  - [POST /api/map/import](#post-apimapimport)
- [Окружение](#environment)
  - [GET /api/env/get](#get-apienvget)
  - [POST /api/env/set](#post-apienvset)
  - [GET /api/env/token-status](#get-apienvtoken-status)
- [Инвентарь и прочее](#inventory--misc)
  - [POST /api/backup/create](#post-apibackupcreate)
  - [GET /api/ansible-inventory](#get-apiansible-inventory)
  - [GET /api/ansible-inventory/download](#get-apiansible-inventorydownload)
  - [POST /api/shutdown](#post-apishutdown)
  - [GET /api/shutdown-status](#get-apishutdown-status)
  - [GET /api/flags-status](#get-apiflags-status)
  - [POST /api/auth/rotate](#post-apiauthrotate)
- [Токены сетей (только супер-админ)](#tokens)
  - [GET /api/tokens](#get-apitokens)
  - [POST /api/tokens](#post-apitokens)
  - [DELETE /api/tokens/{hash8}](#delete-apitokenshash8)
- [Реестр сетей](#networks)
  - [GET /api/networks](#get-apinetworks)
  - [POST /api/networks](#post-apinetworks)
  - [DELETE /api/networks/{name}](#delete-apinetworksname)
- [GET /api/ping](#get-apiping)
- [Скоупинг по сети: /api/net/{network}/...](#network-scoping)

## Сводная таблица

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
| 10 | POST | `/api/certs/generate-ca-v2` | Сгенерировать CA v2 (для ротации) |
| 11 | POST | `/api/certs/generate-host-certs` | Сгенерировать сертификаты |
| 12 | GET | `/api/certs/status` | Статус сертификатов |
| 13 | GET | `/api/certs/ca-key-status` | Шифрован ли CA key |
| 14 | GET | `/api/certs/expiring` | Истекающие сертификаты |
| 15 | GET | `/api/certs/download-ca` | Скачать CA |
| 16 | POST | `/api/certs/rotate-prepare` | Подготовить ротацию CA (bundle + certs v2) |
| 17 | POST | `/api/certs/rotate-deploy` | Задеплоить ротацию CA (фазы: trust → certs) |
| 18 | POST | `/api/certs/rotate-finish` | Завершить ротацию CA (убрать старый CA) |
| 19 | POST | `/api/deploy/dry-run` | Сухой деплой |
| 20 | POST | `/api/deploy/push` | Деплой всех узлов |
| 21 | POST | `/api/deploy/deploy-single` | Деплой одного узла |
| 22 | POST | `/api/deploy/remove` | Удалить Nebula с узла |
| 23 | GET | `/api/map/export` | Карта топологии (JSON) |
| 24 | POST | `/api/map/import` | Импорт карты → config |
| 25 | GET | `/api/env/get` | Окружение сервера (ключ из query) |
| 26 | POST | `/api/env/set` | Обновить env-переменные |
| 27 | GET | `/api/env/token-status` | Статус API-токена |
| 28 | POST | `/api/backup/create` | Создать бэкап |
| 29 | GET | `/api/ansible-inventory` | Инвентарь узлов |
| 30 | GET | `/api/ansible-inventory/download` | Скачать инвентарь (JSON) |
| 31 | GET | `/api/shutdown-status` | Проверить доступность shutdown |
| 32 | POST | `/api/shutdown` | Остановить сервер |
| 33 | POST | `/api/auth/rotate` | Ротация API-токена (требуется валидный токен) |
| 34 | GET | `/api/ping` | Пинг всех IPv4-адресов узлов (fast_ping) |
| 35 | GET | `/api/tokens` | Список токенов сетей (только супер-админ) |
| 36 | POST | `/api/tokens` | Выдать токен админу сети (только супер-админ) |
| 37 | DELETE | `/api/tokens/{hash8}` | Отозвать токен (только супер-админ) |
| 38 | GET | `/api/networks` | Список сетей (супер-админ: все; админ сети: своя) |
| 39 | POST | `/api/networks` | Создать сеть `networks/<имя>.yaml` |
| 40 | DELETE | `/api/networks/{name}` | Удалить сеть (только супер-админ) |
| 41 | GET | `/api/flags-status` | Состояние опциональных кнопок (ALLOW_DEPLOY/ALLOW_NETWORKS) |

---

## Авторизация

Все эндпоинты требуют API-токен (if enabled via `NEBULA_MANAGER_API_TOKEN`):

Исключение: `GET /api/env/token-status` — публичный, не требует токена.

```bash
curl -H 'X-API-Token: <token>' http://127.0.0.1:3000/api/config
```

---

## Скоупинг по сети: /api/net/{network}/... {#network-scoping}

Любой сетевой эндпоинт доступен с префиксом сети: `/api/net/<имя-сети>/<путь>`.

Middleware переписывает `/api/net/office/config` → `/api/config` и резолвит активную сеть:

| Кто | Старый путь `/api/config` | `/api/net/office/config` |
|-----|---------------------------|---------------------------|
| Супер-админ | сеть `default` | сеть `office` (или любое валидное имя) |
| Админ сети (токен из БД) | ПРИНУДИТЕЛЬНО его сеть | только своя сеть; чужая → 403 |

- Имя сети в пути валидируется: `[a-zA-Z0-9_-]+`, 1-15 символов (лимит IFNAMSIZ=16, tun.dev = <net-name>); иначе 400.
- Сетевые ресурсы (config, map, certs, deploy, ping, networks) скоупятся по сети.
- Серверные эндпоинты — только супер-админ (403 для админа сети): `POST /api/env/set`, `POST /api/backup/create`, `GET /api/ansible-inventory*`, `POST /api/shutdown`, `GET /api/shutdown-status`, `POST /api/auth/rotate`, `/api/certs/rotate-*` (ротация CA), `/api/tokens/*`.
- `GET /api/networks` доступен обеим ролям (фильтрация по identity).
- Хранилище: источник истины — SQLite `nebula.db`; YAML (`config-nebula.yaml`, `networks/<имя>.yaml`) — экспортный артефакт (пересоздаётся при сохранении, ручная правка не является входом). Сети создаются через `POST /api/networks`.
- **Маяк read-only для админа сети:** секция `lighthouse` мастер-конфига для админа сети всегда берётся ИЗ ХРАНИЛИЩА — `POST /api/config`, `POST /api/config/import` и `POST /api/map/import` принудительно игнорируют `lighthouse` в payload админа. Админ сети не может изменить `ssh_target` маяка ни в одной сети. **am_relay маяка принудителен:** `am_relay` маяка ВСЕГДА `true` во всех сетях — принуждение сервера в единой точке записи (`save_validated_config`); ни один путь записи (POST /api/config, POST /api/config/import, POST /api/map/import, любая роль) не может выключить relay на маяке. `am_relay` хостов остаётся выбором (чекбокс в модалке узла).
- **Единый маяк:** маяк ОДИН — машина, на которой установлено это приложение. Публичный IP (`public_ip`) и ssh-хост маяка во всех сетях ОДИНАКОВЫ; маяки разных сетей отличаются только nebula IP и портом. При создании сети (`POST /api/networks`) автоматически сидируется маяк-заглушка с предзаполненными `public_ip`/`ssh_target` из сети default; папка деплоя конфига новой сети на маяке — `/etc/nebula-<имя-сети>` (выводится из имени сети; `ssh_target` содержит только `user@IP`).
- **Авто-адресация новых сетей:** маяк-заглушка новой сети получает nebula-адресацию, производную от якоря (сети супер-админа): следующая СВОБОДНАЯ подсеть того же префикса (IPv4 /24, IPv6 /64) — `192.168.10.0/24 → 192.168.11.0/24`, `fd00:1234:5678:abcd:: → fd00:1234:5678:abce::`; коллизии с уже существующими сетями пропускаются. Хост маяка новой сети = base + `ip_suffix` якоря (тот же хост-номер, другая подсеть). Заглушка дополнительно несёт `base_ipv4`/`base_ipv6`. Без якоря — фолбэк `0.0.0.0/32`.
- **Уникальные порты сетей + именованные сервисы:** listen-порт маяка уникален для каждой сети (две сети на одной машине не делят один UDP-порт). Порт сети супер-админа (default) остаётся 4242; каждая новая сеть автоматически получает первый свободный (4243, 4244, …), ручные порты других сетей уважаются. Дубли портов между существующими сетями мигрируют автоматически при старте сервера (идемпотентно; бэкап `networks/<имя>.yaml.bak`; лог `[ports-migration]`). Systemd-сервис каждой сети именуется `nebula-<имя-сети>.service` (рендер `deploy.sh`; legacy-юнит `nebula.service` удаляется миграцией в `deploy.sh` при следующем деплое; `POST /api/deploy/remove` останавливает именованный сервис текущей сети).
- **ЖЁСТКИЙ ЗАПРЕТ на пересечение overlay-подсетей + уникальность имён:** overlay-подсети РАЗНЫХ сетей на одном маяке не пересекаются — проверка `ipaddress.ip_network.overlaps()` при `POST /api/networks` и при ЛЮБОМ сохранении конфига (единая точка записи `save_validated_config`: save_config, import_config, import_map); источник подсетей — `base_ipv4`/`base_ipv6`/`nebula_ip` всех узлов (lighthouse + hosts) каждой сети. Пересечение → 400 «ЖЁСТКИЙ ЗАПРЕТ: пересечение overlay-подсетей — <моя> ↔ сеть '<имя>': <чужая>» + рекомендация выбрать другую подсеть. `0.0.0.0`/`::` (фолбэк без якоря) overlay-подсетью не считается. Имена сетей уникальны без учёта регистра: дубль → 409.
- **Жёсткий блок дублей ip_suffix:** `ip_suffix` уникален внутри сети — два узла с одинаковым suffix получают одинаковый nebula IP (base+suffix), что ломает маршрутизацию overlay. Проверка на единой точке записи (единая точка валидации `ConfigValidator.validate`, покрывает `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`): дубль → 400 «ip_suffix=N уже занят узлом 'X'». UI: префилл поля IP Suffix в форме создания узла = max(существующих)+1; при вводе занятого suffix или переполнении 1-254 сохранение блокируется с ошибкой.
- **Обязательный IP по классу типа + блок дублей local IP:** узел обязан иметь IP своего класса: локальный класс (`router`, `switch`, `firewall`, `ap`, `other`, `printer`, `storage`) → обязателен `ip_local`; небула-класс (`server`, `pc`, `phone` + legacy/неизвестный тип) → обязателен `nebula_ip`; тип `internet` — IP нет вовсе (облако хранится как `config["internet"]` x/y/name). Дубли `ip_local` внутри сети запрещены. Проверка на единой точке валидации (`ConfigValidator.validate`, покрывает `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`): нарушение → 400 «узел типа 'X' обязан иметь Local IP» / «... Nebula IP» / «local IP Y уже занят узлом 'Z' — дубли запрещены». UI: ошибки выводятся ВНУТРИ модалки узла (блок `#node-error` + красная рамка поля — тулбар перекрыт оверлеем модалки); пустое поле IP Suffix при сохранении автозаполняется значением max(существующих)+1; при типе `internet` IP-поля модалки скрыты. Существующие конфиги НЕ мигрируются: правило срабатывает при следующем сохранении сети.
- **Диапазон портов сервисов и связей-доступа:** `ports` в `services` и `access_links` — `any` или числа 0-65535 (список через запятую); порт вне диапазона (напр. `70000`) → 400 «порт должен быть 0-65535» на единой точке валидации (`ConfigValidator.validate`, покрывает `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`). Иначе сгенерировалось бы невалидное firewall-правило Nebula (тихая поломка на стороне узла).
- **dev = <net-name>:** имя TUN-интерфейса (tun.dev) = ОТОБРАЖАЕМОЕ имя сети (net-name), БЕЗ префикса `nebula-`. У сети default net-name = `nebula-net` → dev = `nebula-net` (НЕ `nebula-default`, НЕ `nebula-nebula-net`); у net-x/net-y net-name совпадает с внутренним именем → dev = `net-x`/`net-y`. Dev существующих сетей мигрирует при старте сервера (идемпотентно, лог `[dev-migration]`); POST /api/config принуждает dev на сервере: dev выводится из net-name ТЕЛА запроса (при переименовании сети dev следует за новым net-name в этом же сохранении; поле Dev в UI readonly и синхронизируется из Net Name). Имя сети ограничено 15 символами при создании (IFNAMSIZ=16: tun.dev = <net-name> = имя TUN-интерфейса).
- **Деплой маяка — только супер-админ:** `POST /api/deploy/deploy-single` и `POST /api/deploy/remove` для узла из секции `lighthouse` → 403 для админа сети; `POST /api/deploy/push` и `dry-run` пропускают маяки с причиной `lighthouse — super-admin only`.
- **Генерация для админа сети:** `POST /api/config/generate` и `POST /api/certs/generate-host-certs` не генерируют config/deploy.sh/gateway-setup/tar.gz и не перевыпускают certs для маяков; `GET /api/config/export-node/{node_name}` для маяка → 403 для админа сети.
- **Output per-network:** выходные артефакты изолированы по сетям — именованная сеть пишет `output/<имя-сети>/<узел>/` и свой CA `output/<имя-сети>/ca/`; сеть `default` сохраняет плоскую раскладку `output/<узел>/` (боевые данные не мигрируют). Имя сети «ca» зарезервировано (400); имя, коллидирующее с существующим каталогом `output/<имя>`, отклоняется (409).
- **Пути pki в конфиге узла = /etc/nebula-<net-name>/:** ВСЕ узлы одной сети имеют ОДИНАКОВЫЙ деплой-путь `/etc/nebula-<net-name>/`, где `<net-name>` — ОТОБРАЖАЕМОЕ имя сети (поле `net-name` конфига), а не внутреннее. У сети default `net-name: nebula-net` → путь `/etc/nebula-nebula-net/`; у net-x/net-y net-name совпадает с внутренним именем. `ssh_target` содержит только `<пользователь>@IP` (путь убран из поля ввода; валидатор требует формат `user@IP`). Единый хелпер `node_remote_dir(net_name)` (config/generator.py) + `shared.current_net_name()` используются для pki-путей (`{{REMOTE_DIR}}`) и `NEBULA_DIR` в deploy.sh. ВНИМАНИЕ: `tun.dev` = net-name (см. выше); от ВНУТРЕННЕГО имени сети остаётся только имя systemd-сервиса (`nebula-<внутреннее>.service`).

---

<details id="get-apiconfig">
<summary>GET `/api/config`</summary>

Get master config `config-nebula.yaml`.

```bash
curl http://127.0.0.1:3000/api/config
```

**Response `200 OK`:**
```json
{
  "net-name": "nebula-net",
  "lighthouse": {
    "RU": {
      "groups": "home",
      "nebula_ip": {"ipv4": "10.0.0.1/24", "ipv6": "fd00::1/64"},
      "port": "4242",
      "ssh_target": "user@1.2.3.4",
      "am_lighthouse": true,
      "am_relay": true,
      "_deployable": true
    }
  },
  "hosts": {
    "ASUS": {
      "groups": "home",
      "nebula_ip": {"ipv4": "10.0.0.2/24"},
      "port": "4242",
      "ssh_target": "user@5.6.7.8",
      "am_relay": false,
      "_deployable": true
    }
  },
  "relay_servers": ["10.0.0.1"],
  "blocklist": []
}
```

**Response `404`:** `{"detail": "config-nebula.yaml not found"}`

</details>

<details id="post-apiconfig">
<summary>POST `/api/config`</summary>

Save master config. Auto-validates and creates backup.

```bash
curl -X POST http://127.0.0.1:3000/api/config \
  -H 'Content-Type: application/json' \
  -d '{"net-name": "nebula-net", "lighthouse": {"RU": {"groups": "home"}}, "hosts": {}}'
```

**Response `200 OK`:** `{"ok": true, "message": "Config saved"}`
**Response `400`:** `{"detail": "Validation error: ..."}`

Валидация `net-name`: `[a-zA-Z0-9_-]`, 1-15 символов — net-name уходит в `tun.dev` (лимит ядра IFNAMSIZ=16) и в путь деплоя `/etc/nebula-<net-name>`; пробелы, кириллица, точка, слэш или >15 символов → 400.

</details>

<details id="post-apiconfigvalidate">
<summary>POST `/api/config/validate`</summary>

Validate config. If body omitted, reads `config-nebula.yaml`.

**Body:** optional — JSON config object. If omitted, reads from disk.

```bash
curl -X POST http://127.0.0.1:3000/api/config/validate \
  -H 'Content-Type: application/json' \
  -d '{"net-name": "test"}'
```

**Response:** `{"valid": true, "error": null}` or `{"valid": false, "error": "..."}`

</details>

<details id="get-apiconfigtemplate">
<summary>GET `/api/config/template`</summary>

Get config template (`templates/config.yaml`).

```bash
curl http://127.0.0.1:3000/api/config/template
```

**Response:** `{"template": "..."}`
**Response `404`:** `{"detail": "Template not found"}`

</details>

<details id="post-apiconfiggenerate">
<summary>POST `/api/config/generate`</summary>

Generate configs + certificates for all nodes.

**Steps:**
1. Load `config-nebula.yaml`
2. Assign IPs via `IPAllocator` (if `ip_suffix` present)
3. Download `nebula-cert` v1.12.0 from GitHub if not in `for-all/`
4. Generate CA if `output/ca/ca.crt` missing
5. Sign host certificates
6. Render `config.yaml` for each node via template
7. Create `deploy.sh` for all deployable nodes (device types skipped; `NEBULA_DIR=/etc/nebula-<имя-сети>` — выводится из имени сети, одинаков для всех узлов сети)
8. Copy `ca.crt` to nodes
9. Pack `output/<node>/<node>.tar.gz` for all nodes (config.yaml, ca.crt, node.crt, node.key; + gateway-setup.sh for gateway nodes; + deploy.sh only for nodes without `ssh_target`)

```bash
curl -X POST http://127.0.0.1:3000/api/config/generate \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "secret"}'
```

**Response:**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS", "GPD-WIN-4", "GPD-WIN-5"],
  "packed_no_ssh": ["Tel", "GL-3000"],
  "errors": []
}
```

Note: `packed_no_ssh` now lists all nodes for which an archive was built (the key is kept for backward compatibility).

</details>

<details id="get-apiconfigexport">
<summary>GET `/api/config/export`</summary>

Download the network master config as YAML — rendered from SQLite `nebula.db` (the source of truth; the YAML file is an export artifact).

**Response headers:**

| Header | Value |
|--------|-------|
| `Content-Type` | `application/x-yaml` |
| `Content-Disposition` | `attachment; filename="config-nebula.yaml"` |

```bash
curl -o config-nebula.yaml http://127.0.0.1:3000/api/config/export
```

</details>

<details id="get-apiconfigexport-node-name">
<summary>GET `/api/config/export-node/{node_name}`</summary>

Download deployment archive for a node without SSH target.

**Path param:**

| Param | Description |
|-------|-------------|
| `node_name` | Node name (must match config-nebula.yaml host key) |

```bash
curl -o RU-nebula.tar.gz http://127.0.0.1:3000/api/config/export-node/RU
```

**Response:** archive `node_name-nebula.tar.gz` containing `config.yaml`, `ca.crt`, `node.crt`, `node.key` (+ `gateway-setup.sh` for gateway nodes, + `deploy.sh` for nodes without SSH target)

**Response `404`:** `{"detail": "Archive for 'NODE_NAME' not found. Run /api/config/generate first."}`

</details>

<details id="post-apiconfigimport">
<summary>POST `/api/config/import`</summary>

Upload `config-nebula.yaml` (multipart/form-data).

```bash
curl -X POST http://127.0.0.1:3000/api/config/import -F 'file=@config-nebula.yaml'
```

**Response `200 OK`:** `{"ok": true, "message": "Config imported"}`
**Response `400`:** `{"detail": "Invalid YAML: ..."}` or `{"detail": "Validation error: ..."}`

</details>

<details id="post-apicertsgenerate-ca">
<summary>POST `/api/certs/generate-ca`</summary>

Generate CA certificate.

**Body:** `{"passphrase": "secret"}` (optional)

```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca \
  -H 'Content-Type: application/json'
```

**Response (new CA):**
```json
{"ok": true, "ca_dir": "...", "encrypted": true}
```
**Response (exists):** same + `"exists": true`
**Response `500`:** `{"detail": "nebula-cert not found. Install in for-all/ or PATH."}`

**Result:** `output/ca/ca.crt` and `output/ca/ca.key`

</details>

<details id="post-apicertsgenerate-ca-v2">
<summary>POST `/api/certs/generate-ca-v2`</summary>

Generate CA v2 certificate for rotation without downtime. Generates `ca_v2.crt`/`ca_v2.key` in the same directory, WITHOUT touching the current CA.

**Body:** `{"passphrase": "secret"}` (optional)

```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca-v2 \
  -H 'Content-Type: application/json'
```

**Response (new CA v2):**
```json
{"ok": true, "ca_dir": "...", "encrypted": true}
```
**Response (exists):** same + `"exists": true` (idempotency guard)
**Response `500`:** `{"detail": "nebula-cert not found. Install in for-all/ or PATH."}`

**Result:** `output/ca/ca_v2.crt` and `output/ca/ca_v2.key` (current `ca.crt`/`ca.key` untouched)

</details>

<details id="post-apicertsgenerate-host-certs">
<summary>POST `/api/certs/generate-host-certs`</summary>

Sign certificates for all nodes (lighthouse + hosts).

```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-host-certs \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "secret"}'
```

**Response:**
```json
{
  "success": ["RU", "ASUS", "GPD-WIN-4", "GPD-WIN-5"],
  "failed": []
}
```

**Result:** for each node — `output/<NODE>/node.crt` and `output/<NODE>/node.key`

</details>

<details id="get-apicertsstatus">
<summary>GET `/api/certs/status`</summary>

Status of all certificates (CA + host).

```bash
curl http://127.0.0.1:3000/api/certs/status
```

**Response:**
```json
{
  "ca": {"notAfter": "2027-01-01T00:00:00Z"},
  "hosts": [
    {"name": "RU", "node": "RU", "notAfter": "2027-01-01T00:00:00Z", "daysLeft": 365, "expired": false, "expiring_soon": false},
    {"name": "ASUS", "node": "ASUS", "notAfter": "2026-12-15T00:00:00Z", "daysLeft": 12, "expired": false, "expiring_soon": true}
  ],
  "lighthouses": []
}
```

**Response `404`:** `{"detail": "CA not found"}`

</details>

<details id="get-apicertsca-key-status">
<summary>GET `/api/certs/ca-key-status`</summary>

Check if CA key is encrypted.

```bash
curl http://127.0.0.1:3000/api/certs/ca-key-status
```

**Response:** `{"exists": true, "encrypted": true}` or `{"exists": true, "encrypted": false}` or `{"exists": false}`

</details>

<details id="get-apicertsexpiring">
<summary>GET `/api/certs/expiring`</summary>

Certificates expiring within N days (default 30).

```bash
curl 'http://127.0.0.1:3000/api/certs/expiring?days=30'
```

**Response:**
```json
{
  "expiring": 2,
  "certs": [
    {"name": "ASUS", "node": "ASUS", "notAfter": "2026-12-15T00:00:00Z", "daysLeft": 12, "expired": false, "expiring_soon": true}
  ]
}
```

</details>

<details id="get-apicertsdownload-ca">
<summary>GET `/api/certs/download-ca`</summary>

Download CA certificate only (ca.key stays on server).

**Response headers:**

| Header | Value |
|--------|-------|
| `Content-Type` | `application/gzip` |
| `Content-Disposition` | `attachment; filename="ca-certs.tar.gz"` |

```bash
curl -o ca-certs.tar.gz http://127.0.0.1:3000/api/certs/download-ca
```

**Archive contents:** `ca.crt`

</details>

<details id="post-apicertsrotate-prepare">
<summary>POST `/api/certs/rotate-prepare`</summary>

Подготовка ротации CA: создание trust bundle + подпись host-сертификатов печатью v2.

Шаги:
1. Бэкап `ca.crt` → `ca.crt.v1.bak`
2. `ca.crt` = bundle (ca_v1 + ca_v2) — два PEM-блока
3. Генерация host-сертификатов, подписанных печатью v2: `{node}.crt.v2`/`{node}.key.v2`

```bash
curl -X POST http://127.0.0.1:3000/api/certs/rotate-prepare
```

**Response:**
```json
{
  "ok": true,
  "bundle_ready": true,
  "host_certs": {"success": ["RU", "ASUS"], "failed": []},
  "message": "Trust bundle prepared, 2 host certs signed with v2"
}
```
**Response (идемпотентность):** `{"ok": true, "bundle_ready": true, "message": "Trust bundle already prepared"}`
**Response `404`:** `{"detail": "CA not found. Generate CA first."}`
**Response `400`:** `{"detail": "CA v2 not found. Generate CA v2 first."}`

**Доступ:** только супер-админ (админу сети — 403).

**Результат:** `output/ca/ca.crt` (bundle с 2 PEM-блоками), `output/ca/ca.crt.v1.bak`, `output/<node>/<node>.crt.v2`, `output/<node>/<node>.key.v2`

</details>

<details id="post-apicertsrotate-deploy">
<summary>POST `/api/certs/rotate-deploy`</summary>

Деплой ротации CA: две фазы (trust bundle → host certs).

Фазы:
- `trust`: деплой ca.crt на все узлы + systemctl reload (без рестарта)
- `certs`: деплой ca.crt + {node}.crt.v2→{node}.crt + {node}.key.v2→{node}.key + рестарт

**Body:** `{"phase": "trust"}` или `{"phase": "certs"}`

```bash
curl -X POST http://127.0.0.1:3000/api/certs/rotate-deploy \
  -H 'Content-Type: application/json' \
  -d '{"phase": "trust"}'
```

**Response:**
```json
{
  "ok": true,
  "phase": "trust",
  "deploy_result": {"deployed": [...], "failed": [...], "skipped": [...]},
  "message": "Rotation phase 'trust' completed"
}
```
**Response `400`:** `{"detail": "phase must be 'trust' or 'certs'"}`
**Response `409`:** `{"detail": "Trust phase not completed. Run phase=trust first."}` (certs без trust)
**Response `403`:** только супер-админ (админу сети — 403); и при `ALLOW_DEPLOY=false` в `.env` — гейт массового деплоя: `{"detail": "Bulk deploy is disabled (ALLOW_DEPLOY=false). CA rotation deploy is blocked."}`

**Состояние:** `output/ca/rotation-state.json` отслеживает завершение фаз.

</details>

<details id="post-apicertsrotate-finish">
<summary>POST `/api/certs/rotate-finish`</summary>

Завершение ротации CA: удаление старого CA из bundle, ротация ключей.

Шаги:
1. Проверка: фаза certs завершена (иначе 409)
2. `ca.crt` сохраняет только ОДИН v2-блок
3. `ca_v2.key` → `ca.key` (старый ключ переезжает в `ca_v1.key.bak`)
4. Запись `rotation-state.json` с `bak_cleanup_after` = now + 10 дней

```bash
curl -X POST http://127.0.0.1:3000/api/certs/rotate-finish
```

**Response:**
```json
{
  "ok": true,
  "finished": true,
  "message": "CA rotation finished. Old CA removed from bundle. .bak files will be cleaned up after 10 days.",
  "bak_cleanup_after": "2026-12-28T12:00:00+00:00"
}
```
**Response `409`:** `{"detail": "Rotation already finished"}` (bundle уже с 1 блоком)
**Response `409`:** `{"detail": "Certs phase not completed. Run phase=certs first."}`

**Доступ:** только супер-админ (админу сети — 403).

**Результат:** `output/ca/ca.crt` (1 PEM-блок), `output/ca/ca.key` (v2 ключ), `output/ca/ca_v1.key.bak` (старый ключ)

</details>

<details id="post-apideploydry-run">
<summary>POST `/api/deploy/dry-run`</summary>

Dry-run deployment: show what would change without executing.

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/dry-run
```

**Response:**
```json
{
  "would_deploy": [
    {"node": "RU", "host": "85.140.x.x", "files": ["config.yaml", "node.crt", ...], "remote_path": "/opt/nebula"}
  ],
  "would_skip": [
    {"node": "GL-3000", "reason": "no ssh_target"},
    {"node": "printer", "reason": "physical device — no nebula agent"}
  ],
  "errors": []
}
```

</details>

<details id="post-apideploypush">
<summary>POST `/api/deploy/push`</summary>

Deploy configs to all nodes with `ssh_target`. Wave deploy: wave 1 = regular nodes, wave 2 = lighthouses, wave 3 = admin nodes (`groups` contains `admin`). Waves are executed strictly sequentially, within a wave — in parallel. Nodes whose `_node_type` is a non-deploy type (`NO_DEPLOY_TYPES` = `PHYSICAL_TYPES` + `phone` in `config/generator.py`: printer, storage, switch, router-switch, access-point, phone) or have no Nebula IP (`nebula_ip` empty — checked directly from the node data, not via the derived `_deployable` flag, which can go stale until the next map save) are skipped (reason: `physical device — no nebula agent` / `no nebula IP`) — the same filter as `dry-run` (single source: `deploy_configs`). A `phone` node still gets `config.yaml`, `<node>.crt/.key`, `ca.crt` and its archive (it is a Nebula client) — only SSH deploy and `deploy.sh` are filtered out.

Fire-and-forget: the manager creates a private staging dir `/tmp/nebula-stage-<node>/` (0700) on the node, scp's the archive + script into it, launches the script detached (`setsid nohup ... &`) and forgets about it. The staging dir is NOT deleted after deploy (user decision): it is 0700 and overwritten on every deploy, so nothing accumulates. `deployed` in the response means **launched**, not "installed and verified" — check connectivity manually with ping.

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

**Response:**
```json
{
  "deployed": [{"node": "ASUS", "launched": true, "message": "launched on root@5.6.7.8 (fire-and-forget)"}],
  "failed": [{"node": "RU", "error": "prep root@h: Connection refused"}, {"node": "EU", "error": "scp /tmp/nebula-stage-EU/EU.tar.gz: ..."}],
  "skipped": [{"node": "Tel", "reason": "no ssh_target"}],
  "waves": [{"wave": 1, "nodes": ["ASUS"]}, {"wave": 3, "nodes": ["RU"]}]
}
```

**Response `403` (если `ALLOW_DEPLOY=false` в `.env`):** `{"detail": "Bulk deploy is disabled. Set ALLOW_DEPLOY=true in .env"}` — массовый деплой опционален; индивидуальный `POST /api/deploy/deploy-single` этим флагом НЕ гейтится.
</details>

<details id="post-apideploydeploy-single">
<summary>POST `/api/deploy/deploy-single`</summary>

Deploy Nebula configs to a single node (button "D"). Fire-and-forget: scp archive + script into the node's private staging dir `/tmp/nebula-stage-<node>/` (0700), launch detached. The response `ok: true` means **launched**, not verified.

**Body:** `{"node": "FL-hysteria"}`

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/deploy-single \
  -H 'Content-Type: application/json' \
  -d '{"node": "FL-hysteria"}'
```

**Response:** `{"ok": true, "message": "launched on root@5.6.7.8 (fire-and-forget)"}`
**Response `400`:** `{"detail": "no ssh_target"}` (формат `ssh_target` = `<user>@IP` валидируется при сохранении конфига)
**Response `500`:** `{"detail": "scp ...: ..."}` (node unavailable)
</details>

<details id="post-apideployremove">
<summary>POST `/api/deploy/remove`</summary>

Remove Nebula from a node: stop → rm binaries/files/service → daemon-reload.

**Body:** `{"node": "FL-hysteria"}`

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/remove \
  -H 'Content-Type: application/json' \
  -d '{"node": "FL-hysteria"}'
```

**Response:** `{"ok": true, "message": "Nebula removed from FL-hysteria"}`

Лог в консоль сервера: `print(f"Remove: node={node} result={ok} msg={msg[:100]}", flush=True)`

</details>

<details id="get-apimapexport">
<summary>GET `/api/map/export`</summary>

Export `config-nebula.yaml` as topology map (nodes/access_links/cloud).

```bash
curl http://127.0.0.1:3000/api/map/export
```

**Response:**
```json
{
  "nodes": [
    {"id": "RU", "label": "RU", "type": "lighthouse", "ip_nebula": "10.0.0.1/24", "ipv6_nebula": "fd00::1/64", "port_nebula": "4242", "groups": ["home"], "is_lh": true, "is_relay": false, "ssh_target": "root@85.140.x.x", "is_local": false, "services": [{"group": "llm", "ports": "11434", "proto": "tcp"}], "admin_access": true, ...}
  ],
  "access_links": [{"id": "a1b2c3d4", "from": "RU", "to": "ASUS", "action": "allow", "ports": "any", "proto": "any"}],
  "cloud": {"visible": true, "x": 100, "y": 200, "name": "Internet"}
}
```

**Response `404`:** `{"detail": "config-nebula.yaml not found"}`

</details>

<details id="post-apimapimport">
<summary>POST `/api/map/import`</summary>

Import topology map data into `config-nebula.yaml`.

**Body:** `{"nodes": [...], "access_links": [...], "cloud": {...}}`

Поле узла `advertised_routes` — список CIDR подсетей за узлом-шлюзом (unsafe_routes). Нормализуется через `ip_network(strict=False)`; валидатор требует `nebula_ip` у узла с advertised_routes.

Поля узла `services` — список сервисов, которые узел ОТКРЫВАЕТ: `{group, ports, proto}`. `group` — имя сервис-группы (группа сертификата Nebula, `[a-zA-Z0-9_-]`); `ports` — `any` или числа через запятую; `proto` — `any/tcp/udp/icmp`. Узел с сервисом `{group: "llm", ports: "11434", proto: "tcp"}` получает в firewall правило `group: llm → 11434/tcp` — доступ только этой группе и только на этот порт. Поле `admin_access` (bool, по умолчанию `true`) — флаг админ-доступа: `false` отключает на узле правило `group: admin → any`. Общие `groups` узла больше НЕ дают доступ `group: g → any` (фикс «все ко всем») — доступ только через сервисы (`services`) или явные связи (`access_links`).

```bash
curl -X POST http://127.0.0.1:3000/api/map/import \
  -H 'Content-Type: application/json' \
  -d '{"nodes": [{"label": "llm-srv", "type": "server", "ip_nebula": "10.0.0.10/24", "port_nebula": "4242", "groups": ["user"], "services": [{"group": "llm", "ports": "11434", "proto": "tcp"}], "admin_access": true}], "access_links": []}'
```

**Response:** `{"ok": true, "lighthouses": 0, "hosts": 1}`
**Response `400`:** `{"detail": "Имя узла содержит кириллицу: '...'..."}`
**Response `400`:** `{"detail": "Validation error: ..."}`
**Response `400`:** `{"detail": "... _map_id '...': допустимы только [a-zA-Z0-9_-]"}` — `_map_id` уходит в onclick-атрибуты UI сырой интерполяцией, id с кавычками/спецсимволами отклоняется валидатором (единая точка всех путей записи).
**Response `400`:** `{"detail": "Validation error: host 'X': узел типа 'router' обязан иметь Local IP"}` / `"... обязан иметь Nebula IP"` / `"... local IP Y уже занят узлом 'Z' — дубли запрещены"` — узел обязан иметь IP своего класса (локальный класс router/switch/firewall/ap/other/printer/storage → ip_local; небула-класс server/pc/phone → nebula_ip; internet — IP нет вовсе), дубли local IP внутри сети запрещены.
**Response `404`:** `{"detail": "config-nebula.yaml not found"}`

</details>

<details id="get-apienvget">
<summary>GET `/api/env/get`</summary>

Get value of a whitelisted env var from `.env` file.

**Query param:**

| Param | Required | Description |
|-------|----------|-------------|
| `key` | Yes | Env var name. Whitelisted: `NEBULA_CA_PASSPHRASE`, `NEBULA_MANAGER_API_TOKEN`, `NEBULA_MANAGER_TOKEN_EXPIRES_AT`, `ALLOW_ENV_EDIT`, `ALLOW_SHUTDOWN`, `ALLOW_DEPLOY`, `ALLOW_NETWORKS` |

```bash
curl "http://127.0.0.1:3000/api/env/get?key=NEBULA_MANAGER_API_TOKEN"
```

**Response:** `{"is_set": true}` or `{"is_set": false}`

</details>

<details id="post-apienvset">
<summary>POST `/api/env/set`</summary>

Set CA passphrase in `.env` file.

**Body:** `{"key": "NEBULA_CA_PASSPHRASE", "value": "secret"}`

```bash
curl -X POST http://127.0.0.1:3000/api/env/set \
  -H 'Content-Type: application/json' \
  -d '{"key": "NEBULA_CA_PASSPHRASE", "value": "secret"}'
```

**Response:** `{"ok": true, "message": "NEBULA_CA_PASSPHRASE set in .env"}`
**Response `400`:** `{"detail": "key and value required"}`
**Response `403`:** `{"detail": "Unauthorized env key"}`
**Response `403` (если ALLOW_ENV_EDIT=false):** `{"detail": "Environment editing is disabled. Set ALLOW_ENV_EDIT=true in .env"}`

</details>

<details id="get-apienvtoken-status">
<summary>GET `/api/env/token-status`</summary>

Check API token expiration status.

```bash
curl http://127.0.0.1:3000/api/env/token-status
```

**Response:**
```json
{
  "has_token": true,
  "expires_at": 1798964601,
  "days_remaining": 29,
  "expired": false
}
```

**Response (no token):** `{"has_token": false}`
**Response (no expiry):** `{"has_token": true, "expires_at": null, "days_remaining": null}`

</details>

<details id="post-apibackupcreate">
<summary>POST `/api/backup/create`</summary>

Create backup of `output/` + `config-nebula.yaml` + a consistent SQLite `nebula.db` snapshot (backup API, WAL-safe) as **tar.gz file**.

**Response:**

| Header | Value |
|--------|-------|
| `Content-Type` | `application/gzip` |
| `Content-Disposition` | `attachment; filename="nebula-backup-YYYYMMDD-HHMMSS.tar.gz"` |

```bash
curl -o backup.tar.gz -X POST http://127.0.0.1:3000/api/backup/create
```

</details>

<details id="get-apiansible-inventory">
<summary>GET `/api/ansible-inventory`</summary>

Get Ansible dynamic inventory as JSON.

```bash
curl http://127.0.0.1:3000/api/ansible-inventory
```

**Response:**
```json
{
  "_meta": {"hostvars": {...}},
  "Nebula": {"hosts": [...], "vars": {...}},
  "all": {"children": ["Nebula"]}
}
```

**Response `404`:** `{"detail": "config-nebula.yaml not found"}`

</details>

<details id="get-apiansible-inventorydownload">
<summary>GET `/api/ansible-inventory/download`</summary>

Download Ansible inventory as `ansible_inventory.json` file.

**Response headers:**

| Header | Value |
|--------|-------|
| `Content-Type` | `application/json` |
| `Content-Disposition` | `attachment; filename="ansible_inventory.json"` |

```bash
curl -o ansible_inventory.json http://127.0.0.1:3000/api/ansible-inventory/download
```
**Response `404`:** `{"detail": "config-nebula.yaml not found"}`

</details>

<details id="post-apishutdown">
<summary>POST `/api/shutdown`</summary>

Stop the server.

```bash
curl -X POST http://127.0.0.1:3000/api/shutdown
```

**Response:** `{"ok": true, "message": "Shutting down..."}`
**Response `403` (если ALLOW_SHUTDOWN=false):** `{"detail": "Shutdown is disabled. Set ALLOW_SHUTDOWN=true in .env"}`

</details>

<details id="get-apishutdown-status">
<summary>GET `/api/shutdown-status`</summary>

Check if shutdown button should be visible (reads `ALLOW_SHUTDOWN` from `.env`).

```bash
curl http://127.0.0.1:3000/api/shutdown-status
```

**Response:** `{"allow_shutdown": true}` or `{"allow_shutdown": false}`

</details>

<details id="get-apiflags-status">
<summary>GET `/api/flags-status`</summary>

Состояние опциональных кнопок тулбара: читает `ALLOW_DEPLOY` и `ALLOW_NETWORKS` из `.env` (дефолт обоих — `false`). Доступен любой аутентифицированной роли (не серверный).

```bash
curl http://127.0.0.1:3000/api/flags-status
```

**Response:** `{"allow_deploy": true, "allow_networks": true}`

- `ALLOW_DEPLOY=false` → `POST /api/deploy/push` (массовый деплой) = 403; кнопка Deploy скрывается в UI. Индивидуальный `POST /api/deploy/deploy-single` НЕ гейтится.
- `ALLOW_NETWORKS=false` → `POST /api/networks` (создание сети) = 403; кнопка Networks скрывается в UI. `DELETE /api/networks/{name}` НЕ гейтится.

</details>

<details id="post-apiauthrotate">
<summary>POST `/api/auth/rotate`</summary>

Rotate API token. Requires valid API token (authenticated).

```bash
curl -X POST http://127.0.0.1:3000/api/auth/rotate
```

**Response:**
```json
{
  "ok": true,
  "message": "Token rotated",
  "new_token": "generated-token-string"
}
```

**Response `403`:** `{"detail": "Unauthorized"}` (если токен невалиден)

</details>

<details id="get-apitokens">
<summary>GET `/api/tokens`</summary>

Список токенов админов сетей (только супер-админ). Открытый текст токенов не хранится и не возвращается — только sha256-хэши.

```bash
curl -H "X-API-Token: <super-token>" http://127.0.0.1:3000/api/tokens
```

**Response:**
```json
{"tokens": [{"hash8": "a1b2c3d4", "network": "office", "expires_at": 1767000000, "created": 1764400000}]}
```

**Response `403`:** `{"detail": "super-admin required"}` (запрос от админа сети)

</details>

<details id="post-apitokens">
<summary>POST `/api/tokens`</summary>

Выдать токен админу сети (только супер-админ). Открытый текст возвращается ОДИН раз — в этом ответе; хранится только его sha256-хэш (таблица `tokens` в `nebula.db`).

```bash
curl -X POST -H "X-API-Token: <super-token>" -H "Content-Type: application/json" \
  -d '{"network": "office", "ttl_days": 30}' \
  http://127.0.0.1:3000/api/tokens
```

**Response:**
```json
{"network": "office", "note": "shown once — save it now", "token": "***"}
```

Имя сети: `[a-zA-Z0-9_-]+`, 1-15 символов (лимит IFNAMSIZ=16). `ttl_days`: 1-3650 (по умолчанию 30).

**Важно:** сеть `default` — сеть супер-админа; админ-токены выдаются только для именованных сетей. Запрос с `network: "default"` → `400`. Legacy-токены, привязанные к `default`, отклоняются при аутентификации (`401`).

**Response `400`:** невалидное имя сети, `ttl_days` или `network: "default"`.
**Response `403`:** `{"detail": "super-admin required"}`.

</details>

<details id="delete-apitokenshash8">
<summary>DELETE `/api/tokens/{hash8}`</summary>

Отозвать токен по 8-символьному префиксу sha256-хэша (только супер-админ).

```bash
curl -X DELETE -H "X-API-Token: <super-token>" http://127.0.0.1:3000/api/tokens/a1b2c3d4
```

**Response:** `{"ok": true}`
**Response `404`:** `{"detail": "token not found"}` (хэш не найден или неоднозначен)

</details>

<details id="get-apinetworks">
<summary>GET `/api/networks`</summary>

Список сетей. Супер-админ видит все (все сети в `nebula.db`); админ сети — только свою.

```bash
curl -H "X-API-Token: <token>" http://127.0.0.1:3000/api/networks
```

**Response:**
```json
{"role": "super", "networks": ["default", "office", "guest"], "net_names": {"default": "nebula-net", "office": "MyOffice", "guest": "guest"}}
```

`net_names` — отображаемое имя каждой сети (`net-name` из её конфига; fallback — внутреннее имя). Кнопки переключения сетей в UI показывают именно это имя.

</details>

<details id="post-apinetworks">
<summary>POST `/api/networks`</summary>

Создать сеть: запись в `nebula.db` + YAML-артефакт `networks/<имя>.yaml` (уникальное имя `[a-zA-Z0-9_-]+`).

```bash
curl -X POST -H "X-API-Token: <token>" -H "Content-Type: application/json" \
  -d '{"name": "office"}' http://127.0.0.1:3000/api/networks
```

**Response:** `{"ok": true, "name": "office"}`

- Дубль существующей сети → `409`; имя `default` → `409` (зарезервировано).
- Админ сети может создать только сеть, привязанную к его токену (иначе `403`).
- **Response `403` (если `ALLOW_NETWORKS=false` в `.env`):** `{"detail": "Network creation is disabled. Set ALLOW_NETWORKS=true in .env"}` — создание сетей опционально; `DELETE /api/networks/{name}` этим флагом НЕ гейтится.

</details>

<details id="delete-apinetworksname">
<summary>DELETE `/api/networks/{name}`</summary>

Удалить сеть (только супер-админ): запись в `nebula.db` (узлы/связи — FK-каскад) + артефакт `networks/<name>.yaml` + `output/<name>/`. Сеть `default` не удаляется (`409`). Токены, привязанные к сети, вычищаются (таблица `tokens` в `nebula.db`) — счётчик в ответе.

```bash
curl -X DELETE -H "X-API-Token: <super-token>" http://127.0.0.1:3000/api/networks/office
```

**Response:** `{"ok": true, "name": "office", "tokens_purged": 1}` · **404:** сеть не найдена · **403:** не супер-админ

</details>

<details id="get-apiping">
<summary>GET `/api/ping`</summary>

Пингует все IPv4-адреса из карточек узлов (nebula ipv4, public, local) через бинарник `fast_ping` в корне проекта. Бинарник собирается установщиком (`install.sh`) из `fast_ping.c`.

```bash
curl http://127.0.0.1:3000/api/ping
```

**Response:**
```json
{"results": {"192.168.10.105": "up", "203.0.113.10": "down"}}
```

`up` — адрес доступен (ONLINE), `down` — недоступен (OFFLINE/ERROR). Пустой объект — нет адресов в конфиге или fast_ping не собран.

**Response `503`:** `{"detail": "fast_ping not built — run install.sh"}` (бинарник отсутствует)

Таймаут всего вызова fast_ping — 5 секунд; при превышении возвращается `{"results": {}, "error": "fast_ping timeout"}`.

</details>

---