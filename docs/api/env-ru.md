# Окружение

## GET `/api/env/get`

Проверить, установлен ли ENV-ключ в `.env`.

**Параметры:**
- `key` — имя переменной (обязательно)

**Запрос:**
```bash
curl 'http://127.0.0.1:3000/api/env/get?key=NEBULA_CA_PASSPHRASE'
```

**Ответ (установлен):**
```json
{"is_set": true}
```

**Ответ (не установлен):**
```json
{"is_set": false}
```

**Допустимые ключи:** `NEBULA_CA_PASSPHRASE`

---

## POST `/api/env/set`

Установить ENV-ключ в `.env`.

**Тело:**
```json
{
  "key": "NEBULA_CA_PASSPHRASE",
  "value": "my-secret-passphrase"
}
```

**Запрос:**
```bash
curl -X POST http://127.0.0.1:3000/api/env/set \
  -H 'Content-Type: application/json' \
  -d '{"key": "NEBULA_CA_PASSPHRASE", "value": "secret"}'
```

**Ответ:**
```json
{"ok": true, "message": "NEBULA_CA_PASSPHRASE set in .env"}
```

**Ответ `400` — нет key или value:**
```json
{"detail": "key and value required"}
```

**Ответ `403` — недопустимый ключ:**
```json
{"detail": "Unauthorized env key"}
```
