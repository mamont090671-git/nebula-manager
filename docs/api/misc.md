# Backup, Inventory & Misc

## POST `/api/backup/create`

Create backup of `config-nebula.yaml`.

**Request:**
```bash
curl -X POST http://127.0.0.1:3000/api/backup/create
```

**Response:**
```json
{
  "ok": true,
  "backup": "config-nebula.yaml.20240101_120000.bak",
  "path": "/home/mamont/workspace/nebula-manager/config-nebula.yaml.20240101_120000.bak"
}
```

**Response (config not found):**
```json
{"detail": "config-nebula.yaml not found"}
```

---

## GET `/api/backup/list`

List backups.

**Request:**
```bash
curl http://127.0.0.1:3000/api/backup/list
```

**Response:**
```json
{
  "backups": [
    "config-nebula.yaml.20240101_120000.bak",
    "config-nebula.yaml.20231231_100000.bak"
  ]
}
```

**Response (no backups):**
```json
{"backups": []}
```

---

## POST `/api/backup/restore`

Restore from backup.

**Body:** `{"backup": "config-nebula.yaml.20240101_120000.bak"}`

**Request:**
```bash
curl -X POST http://127.0.0.1:3000/api/backup/restore \
  -H 'Content-Type: application/json' \
  -d '{"backup": "config-nebula.yaml.20240101_120000.bak"}'
```

**Response:**
```json
{
  "ok": true,
  "message": "Backup restored"
}
```

**Response (backup not found):**
```json
{"detail": "Backup not found"}
```

---

## GET `/api/inventory`

Get inventory of all nodes (hosts + lighthouses).

**Request:**
```bash
curl http://127.0.0.1:3000/api/inventory
```

**Response:**
```json
{
  "lighthouses": [
    {
      "name": "RU",
      "nebula_ip": "10.0.0.1/24",
      "groups": "home",
      "am_relay": false,
      "_deployable": true
    }
  ],
  "hosts": [
    {
      "name": "ASUS",
      "nebula_ip": "10.0.0.2/24",
      "groups": "home",
      "am_relay": false,
      "_deployable": true
    }
  ]
}
```

**Response `404`:**
```json
{"detail": "config-nebula.yaml not found"}
```

---

## POST `/api/shutdown`

Stop the server.

**Request:**
```bash
curl -X POST http://127.0.0.1:3000/api/shutdown
```

**Response:**
```json
{"message": "Server shutting down..."}
```

**Response `401` (if auth enabled):**
```json
{"error": "unauthorized"}
```
