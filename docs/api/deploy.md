# Деплой

## POST `/api/deploy/dry-run`

Показать, что будет деплоиться. НЕ деплоит.

**Запрос:**
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/dry-run
```

**Ответ:**
```json
{
  "would_deploy": [
    {
      "node": "RU",
      "host": "1.2.3.4",
      "files": ["config.yaml", "node.crt", "node.key", "deploy.sh"],
      "remote_path": "/opt/nebula"
    }
  ],
  "would_skip": [
    {
      "node": "GPD-WIN-5",
      "reason": "physical device — no nebula agent"
    },
    {
      "node": "ROUTER-01",
      "reason": "no nebula IP (net device)"
    }
  ],
  "errors": []
}
```

**Ответ `404`:**
```json
{"detail": "config-nebula.yaml not found"}
```

**Ответ `400`:**
```json
{"detail": "Invalid config"}
```

---

## POST `/api/deploy/push`

Деплой конфигов на все узлы с `ssh_target`.

**Шаги:**
1. Загружает `config-nebula.yaml`
2. Для каждого узла с `ssh_target`:
   - Копирует `config.yaml`, `node.crt`, `node.key`, `ca.crt`
   - Копирует `deploy.sh`
   - Запускает `deploy.sh` на удалённой машине
   - Выполняет `nebula -test` для валидации
   - Рестартер systemd сервиса

**Запрос:**
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

**Ответ:**
```json
{
  "success": ["RU", "ASUS"],
  "failed": [
    ["GPD-WIN-4", "ssh connection timeout"]
  ]
}
```

**Ответ `404`:**
```json
{"detail": "config-nebula.yaml not found"}
```

---

## POST `/api/deploy/deploy-single`

Деплой на один узел.

**Тело:** `{"node": "RU"}`

**Запрос:**
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/deploy-single \
  -H 'Content-Type: application/json' \
  -d '{"node": "RU"}'
```

**Ответ:**
```json
{"ok": true, "message": "Deployed to RU: config.yaml, node.crt, node.key copied, nebula -test passed"}
```

**Ответ `400` — нет node:**
```json
{"detail": "missing 'node'}
```

**Ответ `404` — узел не найден:**
```json
{"detail": "Node 'UNKNOWN' not found"}
```

**Ответ `400` — нет ssh_target:**
```json
{"detail": "no ssh_target"}
```

**Ответ `500`:**
```json
{"detail": "nebula -test failed: ..."}
```

---

## POST `/api/deploy/remove`

Удалить Nebula с узла: стоп → удалить файлы → удалить сервис → daemon-reload.

**Тело:** `{"node": "RU"}`

**Запрос:**
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/remove \
  -H 'Content-Type: application/json' \
  -d '{"node": "RU"}'
```

**Ответ:**
```json
{"ok": true, "message": "Nebula removed from RU: stopped service, deleted files, removed systemd unit"}
```

**Ответ `400` — нет node:**
```json
{"detail": "missing 'node'}
```

**Ответ `404` — узел не найден:**
```json
{"detail": "Node 'UNKNOWN' not found"}
```

**Ответ `400` — нет ssh_target:**
```json
{"detail": "no ssh_target"}
```

**Ответ `500`:**
```json
{"detail": "ssh error: ..."}
```
