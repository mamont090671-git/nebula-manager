# Сертификаты

## POST `/api/certs/generate-ca`

Сгенерировать CA-сертификат.

**Тело:** `{"passphrase": "secret"}` (необязательно, для шифрования CA key)

**Запрос (без шифрования):**
```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca \
  -H 'Content-Type: application/json'
```

**Запрос (с шифрованием):**
```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "my-secret"}'
```

**Ответ (сгенерирован новый):**
```json
{
  "ok": true,
  "ca_dir": "/home/mamont/workspace/nebula-manager/output/ca",
  "encrypted": true
}
```

**Ответ (CA уже существует):**
```json
{
  "ok": true,
  "ca_dir": "...",
  "encrypted": true,
  "exists": true
}
```

**Ответ `500` — nebula-cert не найден:**
```json
{"detail": "nebula-cert not found. Install in for-all/ or PATH."}
```

**Ответ `500` — ошибка генерации:**
```json
{"detail": "CA generation failed: ..."}
```

**Результат:** файлы `output/ca/ca.crt` и `output/ca/ca.key`

---

## POST `/api/certs/generate-host-certs`

Подписать сертификаты для всех узлов (lighthouse + hosts).

**Тело:** `{"passphrase": "secret"}` (если CA key зашифрован)

**Запрос:**
```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-host-certs \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "secret"}'
```

**Ответ (успех):**
```json
{
  "success": ["RU", "ASUS", "GPD-WIN-4", "GPD-WIN-5"],
  "failed": []
}
```

**Ответ (с ошибками):**
```json
{
  "success": ["RU", "ASUS"],
  "failed": [
    ["GPD-WIN-4", "invalid IPv6 'fd00::1:0::1' — regenerate config"],
    ["GPD-WIN-5", "timeout"]
  ]
}
```

**Результат:** для каждого узла — `output/<NODE>/node.crt` и `output/<NODE>/node.key`

---

## GET `/api/certs/status`

Статус всех сертификатов (CA + host).

**Запрос:**
```bash
curl http://127.0.0.1:3000/api/certs/status
```

**Ответ:**
```json
{
  "ca": {
    "notAfter": "2027-01-01T00:00:00Z"
  },
  "hosts": [
    {
      "name": "RU",
      "node": "RU",
      "notAfter": "2027-01-01T00:00:00Z",
      "daysLeft": 365,
      "expired": false,
      "expiring_soon": false
    },
    {
      "name": "ASUS",
      "node": "ASUS",
      "notAfter": "2026-12-15T00:00:00Z",
      "daysLeft": 12,
      "expired": false,
      "expiring_soon": true
    }
  ],
  "lighthouses": []
}
```

**Ответ `404` — CA не найден:**
```json
{"detail": "CA not found"}
```

---

## GET `/api/certs/ca-key-status`

Проверить, зашифрован ли CA key.

**Запрос:**
```bash
curl http://127.0.0.1:3000/api/certs/ca-key-status
```

**Ответ (key существует и зашифрован):**
```json
{"exists": true, "encrypted": true}
```

**Ответ (key не зашифрован):**
```json
{"exists": true, "encrypted": false}
```

**Ответ (key не существует):**
```json
{"exists": false}
```

---

## GET `/api/certs/renew-expiring`

Сертификаты, истекающие в N дней (по умолчанию 30).

**Запрос:**
```bash
curl 'http://127.0.0.1:3000/api/certs/renew-expiring?days=30'
```

**Ответ:**
```json
{
  "expiring": 2,
  "certs": [
    {
      "name": "ASUS",
      "node": "ASUS",
      "notAfter": "2026-12-15T00:00:00Z",
      "daysLeft": 12,
      "expired": false,
      "expiring_soon": true
    }
  ]
}
```

---

## GET `/api/certs/download-ca`

Скачать CA-сертификат (только `.crt`, ключ остаётся на сервере).

**Запрос:**
```bash
curl -o ca-certs.tar.gz http://127.0.0.1:3000/api/certs/download-ca
```

**Ответ:** архив `ca-certs.tar.gz` содержащий `ca.crt`

**Ответ `404`:**
```json
{"detail": "CA not found"}
```
