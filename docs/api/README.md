# Nebula Manager REST API

Сервер: `http://127.0.0.1:3000`

## Содержание

- [Конфигурация](#конфигурация)
  - [GET /api/config](#get-apiconfig)
  - [POST /api/config](#post-apiconfig)
  - [POST /api/config/validate](#post-apiconfigvalidate)
  - [GET /api/config/template](#get-apiconfigtemplate)
  - [POST /api/config/generate](#post-apiconfiggenerate)
  - [GET /api/config/export](#get-apiconfigexport)
  - [POST /api/config/import](#post-apiconfigimport)
- [Сертификаты](#сертификаты)
  - [POST /api/certs/generate-ca](#post-apicertsgenerate-ca)
  - [POST /api/certs/generate-host-certs](#post-apicertsgenerate-host-certs)
  - [GET /api/certs/status](#get-apicertsstatus)
  - [GET /api/certs/ca-key-status](#get-apicertsca-key-status)
  - [GET /api/certs/renew-expiring](#get-apicerts-renew-expiring)
  - [GET /api/certs/download-ca](#get-apicertsdownload-ca)
- [Деплой](#деплой)
  - [GET /api/deploy](#get-apideploy)
  - [POST /api/deploy](#post-apideploy)
  - [GET /api/deploy/ssh](#get-apideployssh)
  - [POST /api/deploy/ssh](#post-apideployssh)
- [Карта топологии](#карта-топологии)
  - [GET /api/map](#get-apimap)
  - [POST /api/map](#post-apimap)
- [Окружение](#окружение)
  - [GET /api/env](#get-apienv)
  - [POST /api/env](#post-apienv)
- [Бэкап, инвентарь и прочее](#бэкап-инвентарь-и-прочее)
  - [POST /api/backup/create](#post-apibackupcreate)
  - [GET /api/backup/list](#get-apibackuplist)
  - [POST /api/backup/restore](#post-apibackuprestore)
  - [GET /api/inventory](#get-apiinventory)
  - [POST /api/shutdown](#post-apishutdown)

## Авторизация

Все эндпоинты требуют API-токен (если включён через `NEBULA_MANAGER_API_TOKEN`):

```bash
curl -H 'X-API-Token: <token>' http://127.0.0.1:3000/api/config
```

---

<details>
<summary>Конфигурация</summary>

<a id="get-apiconfig"></a>
### GET `/api/config`

Получить мастер-конфиг `config-nebula.yaml`.

```bash
curl http://127.0.0.1:3000/api/config
```

**Ответ `200 OK`:**
```json
{
  "net-name": "nebula-net",
  "lighthouse": {
    "RU": {
      "groups": "home",
      "nebula_ip": {"ipv4": "10.0.0.1/24", "ipv6": "fd00::1/64"},
      "port": "4242",
      "ssh_target": "user@1.2.3.4:22",
      "am_lighthouse": true,
      "am_relay": false,
      "_deployable": true
    }
  },
  "hosts": {
    "ASUS": {
      "groups": "home",
      "nebula_ip": {"ipv4": "10.0.0.2/24"},
      "port": "4242",
      "ssh_target": "user@5.6.7.8:22",
      "am_relay": false,
      "_deployable": true
    }
  },
  "relay_servers": ["10.0.0.1"],
  "blocklist": []
}
```

**Ответ `404`:** `{"detail": "config-nebula.yaml not found"}`

---

<a id="post-apiconfig"></a>
### POST `/api/config`

Сохранить мастер-конфиг. Автоматическая валидация + бэкап.

```bash
curl -X POST http://127.0.0.1:3000/api/config \
  -H 'Content-Type: application/json' \
  -d '{"net-name": "nebula-net", "lighthouse": {"RU": {"groups": "home"}}, "hosts": {}}'
```

**Ответ `200 OK`:** `{"ok": true, "message": "Config saved"}`
**Ответ `400`:** `{"detail": "Validation error: ..."}`

---

<a id="post-apiconfigvalidate"></a>
### POST `/api/config/validate`

Валидация конфига. Если тело не передано — читает `config-nebula.yaml`.

```bash
curl -X POST http://127.0.0.1:3000/api/config/validate
```

**Ответ:** `{"valid": true, "error": null}` или `{"valid": false, "error": "..."}`

---

<a id="get-apiconfigtemplate"></a>
### GET `/api/config/template`

Получить шаблон конфига (`templates/config.yaml`).

```bash
curl http://127.0.0.1:3000/api/config/template
```

**Ответ:** `{"template": "..."}`
**Ответ `404`:** `{"detail": "Template not found"}`

---

<a id="post-apiconfiggenerate"></a>
### POST `/api/config/generate`

Сгенерировать конфиги + сертификаты для всех узлов.

**Шаги:**
1. Загрузить `config-nebula.yaml`
2. Назначить IP через `IPAllocator` (если есть `ip_suffix`)
3. Скачать `nebula-cert` v1.12.0 с GitHub, если нет в `for-all/`
4. Сгенерировать CA, если `output/ca/ca.crt` отсутствует
5. Подписать host-сертификаты
6. Отрендерить `config.yaml` для каждого узла по шаблону
7. Создать `deploy.sh` для узлов с `ssh_target`
8. Скопировать `ca.crt` на узлы

```bash
curl -X POST http://127.0.0.1:3000/api/config/generate \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "secret"}'
```

**Ответ:**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS", "GPD-WIN-4", "GPD-WIN-5"],
  "errors": []
}
```

---

<a id="get-apiconfigexport"></a>
### GET `/api/config/export`

Скачать `config-nebula.yaml` как файл.

```bash
curl -o config-nebula.yaml http://127.0.0.1:3000/api/config/export
```

**Заголовки ответа:** `Content-Disposition: attachment; filename="config-nebula.yaml"`

---

<a id="post-apiconfigimport"></a>
### POST `/api/config/import`

Загрузить `config-nebula.yaml` (multipart/form-data).

```bash
curl -X POST http://127.0.0.1:3000/api/config/import -F 'file=@config-nebula.yaml'
```

**Ответ `200 OK`:** `{"ok": true, "message": "Config imported"}`
**Ответ `400`:** `{"detail": "Invalid YAML: ..."}` или `{"detail": "Validation error: ..."}`

</details>

---

<details>
<summary>Сертификаты</summary>

<a id="post-apicertsgenerate-ca"></a>
### POST `/api/certs/generate-ca`

Сгенерировать CA-сертификат.

**Тело:** `{"passphrase": "secret"}` (необязательно)

```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca \
  -H 'Content-Type: application/json'
```

**Ответ (новый CA):**
```json
{"ok": true, "ca_dir": "...", "encrypted": true}
```
**Ответ (уже есть):** то же + `"exists": true`
**Ответ `500`:** `{"detail": "nebula-cert not found. Install in for-all/ or PATH."}`

**Результат:** `output/ca/ca.crt` и `output/ca/ca.key`

---

<a id="post-apicertsgenerate-host-certs"></a>
### POST `/api/certs/generate-host-certs`

Подписать сертификаты для всех узлов (lighthouse + hosts).

```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-host-certs \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "secret"}'
```

**Ответ:**
```json
{
  "success": ["RU", "ASUS", "GPD-WIN-4", "GPD-WIN-5"],
  "failed": []
}
```

**Результат:** для каждого узла — `output/<NODE>/node.crt` и `output/<NODE>/node.key`

---

<a id="get-apicertsstatus"></a>
### GET `/api/certs/status`

Статус всех сертификатов (CA + host).

```bash
curl http://127.0.0.1:3000/api/certs/status
```

**Ответ:**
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

**Ответ `404`:** `{"detail": "CA not found"}`

---

<a id="get-apicertsca-key-status"></a>
### GET `/api/certs/ca-key-status`

Проверить, зашифрован ли ключ CA.

```bash
curl http://127.0.0.1:3000/api/certs/ca-key-status
```

**Ответ:** `{"exists": true, "encrypted": true}` или `{"exists": true, "encrypted": false}` или `{"exists": false}`

---

<a id="get-apicertsrenew-expiring"></a>
### GET `/api/certs/renew-expiring`

Сертификаты, истекающие в течение N дней (по умолчанию 30).

```bash
curl 'http://127.0.0.1:3000/api/certs/renew-expiring?days=30'
```

**Ответ:**
```json
{
  "expiring": 2,
  "certs": [
    {"name": "ASUS", "node": "ASUS", "notAfter": "2026-12-15T00:00:00Z", "daysLeft": 12, "expired": false, "expiring_soon": true}
  ]
}
```

---

<a id="get-apicertsdownload-ca"></a>
### GET `/api/certs/download-ca`

Скачать только CA-сертификат (ca.key остаётся на сервере).

```bash
curl -o ca-certs.tar.gz http://127.0.0.1:3000/api/certs/download-ca
```

**Ответ:** архив `ca-certs.tar.gz` содержащий `ca.crt`

</details>

---

<details>
<summary>Деплой</summary>

<a id="get-apideploy"></a>
### GET `/api/deploy`

Получить результаты деплоя (от последней генерации).

```bash
curl http://127.0.0.1:3000/api/deploy
```

**Ответ:**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS"],
  "errors": [],
  "generated": true,
  "deploy_sh": "/home/mamont/workspace/nebula-manager/deploy.sh"
}
```

---

<a id="post-apideploy"></a>
### POST `/api/deploy`

Сгенерировать deploy.sh и задеплоить на все достижимые узлы.

```bash
curl -X POST http://127.0.0.1:3000/api/deploy \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "secret"}'
```

**Ответ:**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS"],
  "deploy_results": {
    "RU": {"status": "success", "output": "deploy.sh copied, permissions set, deploy.sh executed"},
    "ASUS": {"status": "success", "output": "..."}
  },
  "errors": []
}
```

**Результат:** deploy.sh создан с конфигами, сертификатами и CA. Задеплоен на SSH-доступные узлы.

---

<a id="get-apideployssh"></a>
### GET `/api/deploy/ssh`

Проверить SSH-соединение со всеми узлами.

```bash
curl http://127.0.0.1:3000/api/deploy/ssh
```

**Ответ:**
```json
{
  "results": {
    "RU": {"reachable": true, "output": "ssh connection ok", "elapsed": "0.05s"},
    "ASUS": {"reachable": false, "output": "ssh: host unreachable", "elapsed": "30.00s"}
  }
}
```

---

<a id="post-apideployssh"></a>
### POST `/api/deploy/ssh`

Проверить SSH-соединение.

**Тело (необязательно):** `{"timeout": 60}` — таймаут SSH в секундах (по умолчанию 30).

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/ssh -H 'Content-Type: application/json'
```

**Ответ:** то же, что GET `/api/deploy/ssh`.

</details>

---

<details>
<summary>Карта топологии</summary>

<a id="get-apimap"></a>
### GET `/api/map`

Получить карту топологии в формате JSON.

```bash
curl http://127.0.0.1:3000/api/map
```

**Ответ:**
```json
{
  "lighthouses": [{"name": "RU", "nebula_ip": "10.0.0.1/24", "groups": "home"}],
  "hosts": [
    {"name": "ASUS", "nebula_ip": "10.0.0.2/24", "groups": "home"},
    {"name": "GPD-WIN-4", "nebula_ip": "10.0.0.3/24", "groups": "home"}
  ]
}
```

<a id="post-apimap"></a>
### POST `/api/map`

Сгенерировать карту топологии из конфига.

```bash
curl -X POST http://127.0.0.1:3000/api/map -H 'Content-Type: application/json'
```

**Ответ:** то же, что GET `/api/map`.

</details>

---

<details>
<summary>Окружение</summary>

<a id="get-apienv"></a>
### GET `/api/env`

Получить окружение сервера (пути, расположение конфига и т.д.).

```bash
curl http://127.0.0.1:3000/api/env
```

**Ответ:**
```json
{
  "config_file": "/home/mamont/workspace/nebula-manager/config-nebula.yaml",
  "config_dir": "/home/mamont/workspace/nebula-manager",
  "output_dir": "/home/mamont/workspace/nebula-manager/output",
  "certs_dir": "/home/mamont/workspace/nebula-manager/output/ca",
  "nebula_cert_path": "/home/mamont/workspace/nebula-manager/for-all/nebula-cert",
  "config_exists": true,
  "ca_exists": true,
  "config_nebula_exists": true
}
```

<a id="post-apienv"></a>
### POST `/api/env`

То же, что GET.

```bash
curl -X POST http://127.0.0.1:3000/api/env -H 'Content-Type: application/json'
```

</details>

---

<details>
<summary>Бэкап, инвентарь и прочее</summary>

<a id="post-apibackupcreate"></a>
### POST `/api/backup/create`

Создать бэкап `config-nebula.yaml`.

```bash
curl -X POST http://127.0.0.1:3000/api/backup/create
```

**Ответ:**
```json
{"ok": true, "backup": "config-nebula.yaml.20240101_120000.bak", "path": "/home/mamont/workspace/nebula-manager/config-nebula.yaml.20240101_120000.bak"}
```

---

<a id="get-apibackuplist"></a>
### GET `/api/backup/list`

Список бэкапов.

```bash
curl http://127.0.0.1:3000/api/backup/list
```

**Ответ:** `{"backups": ["config-nebula.yaml.20240101_120000.bak", ...]}` или `{"backups": []}`

---

<a id="post-apibackuprestore"></a>
### POST `/api/backup/restore`

Восстановить из бэкапа.

**Тело:** `{"backup": "config-nebula.yaml.20240101_120000.bak"}`

```bash
curl -X POST http://127.0.0.1:3000/api/backup/restore \
  -H 'Content-Type: application/json' \
  -d '{"backup": "config-nebula.yaml.20240101_120000.bak"}'
```

**Ответ:** `{"ok": true, "message": "Backup restored"}`
**Ответ:** `{"detail": "Backup not found"}`

---

<a id="get-apiinventory"></a>
### GET `/api/inventory`

Инвентарь всех узлов (hosts + lighthouses).

```bash
curl http://127.0.0.1:3000/api/inventory
```

**Ответ:**
```json
{
  "lighthouses": [{"name": "RU", "nebula_ip": "10.0.0.1/24", "groups": "home", "am_relay": false, "_deployable": true}],
  "hosts": [{"name": "ASUS", "nebula_ip": "10.0.0.2/24", "groups": "home", "am_relay": false, "_deployable": true}]
}
```

---

<a id="post-apishutdown"></a>
### POST `/api/shutdown`

Остановить сервер.

```bash
curl -X POST http://127.0.0.1:3000/api/shutdown
```

**Ответ:** `{"message": "Server shutting down..."}`
**Ответ `401` (если включена авторизация):** `{"error": "unauthorized"}`

</details>
