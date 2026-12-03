# Бэкап и инвентарь

## POST `/api/backup/create`

Создать бэкап `output/` + `config-nebula.yaml` как tar.gz.

**Запрос:**
```bash
curl -X POST http://127.0.0.1:3000/api/backup/create \
  -o backup.tar.gz
```

**Ответ:**
```
Content-Type: application/gzip
Content-Disposition: attachment; filename="nebula-backup-20261203-123456.tar.gz"
```

**Структура архива:**
```
config/config-nebula.yaml
output/RU/config.yaml
output/RU/node.crt
output/RU/node.key
output/ASUS/config.yaml
...
```

---

## GET `/api/ansible-inventory`

Получить Ansible dynamic inventory как JSON.

**Запрос:**
```bash
curl http://127.0.0.1:3000/api/ansible-inventory
```

**Ответ:**
```json
{
  "all": {
    "children": {
      "ungrouped": {}
    },
    "hosts": {
      "RU": {
        "ansible_host": "1.2.3.4",
        "ansible_user": "user",
        "ansible_port": 22,
        "nebula_ip": "10.0.0.1",
        "groups": "home"
      },
      "ASUS": {
        "ansible_host": "5.6.7.8",
        "ansible_user": "user",
        "ansible_port": 22,
        "nebula_ip": "10.0.0.2",
        "groups": "home"
      }
    }
  }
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

## GET `/api/ansible-inventory/download`

Скачать Ansible inventory как JSON-файл.

**Запрос:**
```bash
curl -o inventory.json http://127.0.0.1:3000/api/ansible-inventory/download
```

**Ответ:**
```
Content-Disposition: attachment; filename="ansible_inventory.json"
Content-Type: application/json
```

**Ответ `404`:**
```json
{"detail": "config-nebula.yaml not found"}
```

---

## POST `/api/shutdown`

Остановить сервер (SIGTERM).

**Запрос:**
```bash
curl -X POST http://127.0.0.1:3000/api/shutdown
```

**Ответ:**
```json
{"ok": true, "message": "Shutting down..."}
```

**Поведение:**
1. Отправляет SIGTERM самому себе
2. Возвращает ответ
3. Сервер останавливается через ~1 секунду
