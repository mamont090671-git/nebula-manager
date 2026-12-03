# Конфигурация

## GET `/api/config`

Получить master-конфиг `config-nebula.yaml`.

**Запрос:**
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

**Ответ `404`:**
```json
{"detail": "config-nebula.yaml not found"}
```

---

## POST `/api/config`

Сохранить master-конфиг. Автоматически валидирует и делает бэкап.

**Запрос:**
```bash
curl -X POST http://127.0.0.1:3000/api/config \
  -H 'Content-Type: application/json' \
  -d '{
    "net-name": "nebula-net",
    "lighthouse": {
      "RU": {
        "groups": "home",
        "nebula_ip": {"ipv4": "10.0.0.1/24", "ipv6": "fd00::1/64"},
        "port": "4242",
        "ssh_target": "user@1.2.3.4:22",
        "am_lighthouse": true
      }
    },
    "hosts": {},
    "relay_servers": ["10.0.0.1"],
    "blocklist": []
  }'
```

**Ответ `200 OK`:**
```json
{"ok": true, "message": "Config saved"}
```

**Ответ `400` — валидация не прошла:**
```json
{"detail": "Validation error: hosts.RU: nebula_ip.ipv4 format invalid"}
```

---

## POST `/api/config/validate`

Валидация конфига. Если тело не передано — читает `config-nebula.yaml`.

**Запрос (с телом):**
```bash
curl -X POST http://127.0.0.1:3000/api/config/validate \
  -H 'Content-Type: application/json' \
  -d '{"net-name": "nebula-net"}'
```

**Запрос (без тела — читает файл):**
```bash
curl -X POST http://127.0.0.1:3000/api/config/validate
```

**Ответ:**
```json
{"valid": true, "error": null}
```
или
```json
{"valid": false, "error": "hosts.RU: nebula_ip.ipv4 format invalid"}
```

---

## GET `/api/config/template`

Получить шаблон конфига (`templates/config.yaml`).

**Запрос:**
```bash
curl http://127.0.0.1:3000/api/config/template
```

**Ответ `200 OK`:**
```json
{
  "template": "listen:\n  addr: {{LISTEN_HOST}}:{{LISTEN_PORT}}\n  ... (полный шаблон Nebula config)"
}
```

**Ответ `404`:**
```json
{"detail": "Template not found"}
```

---

## POST `/api/config/generate`

Сгенерировать конфиги + сертификаты для всех узлов.

**Шаги:**
1. Загружает `config-nebula.yaml`
2. Назначает IP через `IPAllocator` (если есть `ip_suffix`)
3. Скачивает `nebula-cert` v1.12.0 из GitHub если нет в `for-all/`
4. Генерирует CA если нет `output/ca/ca.crt`
5. Подписывает host-сертификаты
6. Рендерит `config.yaml` для каждого узла через шаблон
7. Создаёт `deploy.sh` для узлов с `ssh_target`
8. Копирует `ca.crt` на узлы

**Запрос:**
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

**С предупреждениями:**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS"],
  "errors": [],
  "warnings": ["Узел 'GPD-WIN-4' имеет IP, но без ip_suffix"]
}
```

---

## GET `/api/config/export`

Скачать `config-nebula.yaml` как файл.

**Запрос:**
```bash
curl -o config-nebula.yaml http://127.0.0.1:3000/api/config/export
```

**Заголовки ответа:**
```
Content-Disposition: attachment; filename="config-nebula.yaml"
Content-Type: text/yaml
```

---

## POST `/api/config/import`

Загрузить `config-nebula.yaml` (multipart/form-data).

**Запрос:**
```bash
curl -X POST http://127.0.0.1:3000/api/config/import \
  -F 'file=@config-nebula.yaml'
```

**Ответ `200 OK`:**
```json
{"ok": true, "message": "Config imported"}
```

**Ответ `400` — невалидный YAML:**
```json
{"detail": "Invalid YAML: mapping values are not allowed here"}
```

**Ответ `400` — валидация не прошла:**
```json
{"detail": "Validation error: hosts.RU: nebula_ip.ipv4 format invalid"}
```
