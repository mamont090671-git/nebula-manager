# Nebula Manager REST API

Server: `http://127.0.0.1:3000`

🌐 **[Русская версия](README.md)** | English

## Table of Contents

- [Configuration](#configuration)
  - [GET /api/config](#get-apiconfig)
  - [POST /api/config](#post-apiconfig)
  - [POST /api/config/validate](#post-apiconfigvalidate)
  - [GET /api/config/template](#get-apiconfigtemplate)
  - [POST /api/config/generate](#post-apiconfiggenerate)
  - [GET /api/config/export](#get-apiconfigexport)
  - [GET /api/config/export-node/{node_name}](#get-apiconfigexport-node-name)
  - [POST /api/config/import](#post-apiconfigimport)
- [Certificates](#certificates)
  - [POST /api/certs/generate-ca](#post-apicertsgenerate-ca)
  - [POST /api/certs/generate-host-certs](#post-apicertsgenerate-host-certs)
  - [GET /api/certs/status](#get-apicertsstatus)
  - [GET /api/certs/ca-key-status](#get-apicertsca-key-status)
  - [GET /api/certs/renew-expiring](#get-apicerts-renew-expiring)
  - [GET /api/certs/download-ca](#get-apicertsdownload-ca)
- [Deploy](#deploy)
  - [POST /api/deploy/dry-run](#post-apideploydry-run)
  - [POST /api/deploy/push](#post-apideploypush)
  - [POST /api/deploy/remove](#post-apideployremove)
  - [POST /api/deploy/deploy-single](#post-apideploydeploy-single)
  - [GET /api/deploy/ssh](#get-apideployssh)
  - [POST /api/deploy/ssh](#post-apideployssh)
- [Topology Map](#topology-map)
  - [GET /api/map/export](#get-apimapexport)
  - [POST /api/map/import](#post-apimapimport)
- [Environment](#environment)
  - [GET /api/env/get](#get-apienvget)
  - [POST /api/env/set](#post-apienvset)
  - [GET /api/env/token-status](#get-apienvtoken-status)
- [Backup, Inventory & Misc](#backup-inventory--misc)
  - [POST /api/backup/create](#post-apibackupcreate)
  - [GET /api/backup/list](#get-apibackuplist)
  - [POST /api/backup/restore](#post-apibackuprestore)
  - [GET /api/ansible-inventory](#get-apiansible-inventory)
  - [GET /api/ansible-inventory/download](#get-apiansible-inventorydownload)
  - [POST /api/shutdown](#post-apishutdown)
  - [GET /api/shutdown-status](#get-apishutdown-status)
  - [POST /api/auth/rotate](#post-apiauthrotate)

[Русская версия / Russian version](README-ru.md)

## Authentication

All endpoints require API token (if enabled via `NEBULA_MANAGER_API_TOKEN`):

```bash
curl -H 'X-API-Token: <token>' http://127.0.0.1:3000/api/config
```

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

**Response `404`:** `{"detail": "config-nebula.yaml not found"}`

---


</details>

---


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

---


</details>

---


<details id="post-apiconfigvalidate">
<summary>POST `/api/config/validate`</summary>


Validate config. If body omitted, reads `config-nebula.yaml`.

```bash
curl -X POST http://127.0.0.1:3000/api/config/validate
```

**Response:** `{"valid": true, "error": null}` or `{"valid": false, "error": "..."}`

---


</details>

---


<details id="get-apiconfigtemplate">
<summary>GET `/api/config/template`</summary>


Get config template (`templates/config.yaml`).

```bash
curl http://127.0.0.1:3000/api/config/template
```

**Response:** `{"template": "..."}`
**Response `404`:** `{"detail": "Template not found"}`

---


</details>

---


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
7. Create `deploy.sh` for nodes with `ssh_target`
8. Copy `ca.crt` to nodes
9. Pack `output/<node>/<node>.tar.gz` for nodes without `ssh_target`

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

---


</details>

---


<details id="get-apiconfigexport">
<summary>GET `/api/config/export`</summary>


Download `config-nebula.yaml` as file.

```bash
curl -o config-nebula.yaml http://127.0.0.1:3000/api/config/export
```

**Response headers:** `Content-Disposition: attachment; filename="config-nebula.yaml"`

---


</details>

---


<details id="get-apiconfigexport-node-name">
<summary>GET `/api/config/export-node/{node_name}`</summary>


Download deployment archive (`node_name.tar.gz`) for a node without SSH target.

```bash
curl -o RU-nebula.tar.gz http://127.0.0.1:3000/api/config/export-node/RU
```

**Response:** archive `node_name-nebula.tar.gz` containing `config.yaml`, `node.crt`, `node.key`, `ca.crt`, `deploy.sh`

**Response `404`:** `{"detail": "Archive for 'NODE_NAME' not found. Run /api/config/generate first."}`

---


</details>

---


<details id="post-apiconfigimport">
<summary>POST `/api/config/import`</summary>


Upload `config-nebula.yaml` (multipart/form-data).

```bash
curl -X POST http://127.0.0.1:3000/api/config/import -F 'file=@config-nebula.yaml'
```

**Response `200 OK`:** `{"ok": true, "message": "Config imported"}`
**Response `400`:** `{"detail": "Invalid YAML: ..."}` or `{"detail": "Validation error: ..."}`

---


</details>

---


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

---


</details>

---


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

---


</details>

---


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

---


</details>

---


<details id="get-apicertsca-key-status">
<summary>GET `/api/certs/ca-key-status`</summary>


Check if CA key is encrypted.

```bash
curl http://127.0.0.1:3000/api/certs/ca-key-status
```

**Response:** `{"exists": true, "encrypted": true}` or `{"exists": true, "encrypted": false}` or `{"exists": false}`

---


</details>

---


<details id="get-apicertsrenew-expiring">
<summary>GET `/api/certs/renew-expiring`</summary>


Certificates expiring within N days (default 30).

```bash
curl 'http://127.0.0.1:3000/api/certs/renew-expiring?days=30'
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

---


</details>

---


<details id="get-apicertsdownload-ca">
<summary>GET `/api/certs/download-ca`</summary>


Download CA certificate only (ca.key stays on server).

```bash
curl -o ca-certs.tar.gz http://127.0.0.1:3000/api/certs/download-ca
```

**Response:** archive `ca-certs.tar.gz` containing `ca.crt`

---


</details>

---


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

---


</details>

---


<details id="post-apideploypush">
<summary>POST `/api/deploy/push`</summary>


Deploy configs to all nodes with `ssh_target`.

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

**Response:** same as `POST /api/deploy` (generate + deploy).

---


</details>

---


<details id="post-apideploydeploy-single">
<summary>POST `/api/deploy/deploy-single`</summary>


Deploy Nebula configs to a single node.

**Body:** `{"node": "FL-hysteria"}`

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/deploy-single \
  -H 'Content-Type: application/json' \
  -d '{"node": "FL-hysteria"}'
```

**Response:** `{"ok": true, "message": "..."}`
**Response `400`:** `{"detail": "no ssh_target"}` or `{"detail": "invalid ssh_target"}`

---


</details>

---


<details id="get-apideployssh">
<summary>GET `/api/deploy/ssh`</summary>


Test SSH connectivity to all nodes.

```bash
curl http://127.0.0.1:3000/api/deploy/ssh
```

**Response:**
```json
{
  "results": {
    "RU": {"reachable": true, "output": "ssh connection ok", "elapsed": "0.05s"},
    "ASUS": {"reachable": false, "output": "ssh: host unreachable", "elapsed": "30.00s"}
  }
}
```

---


</details>

---


<details id="post-apideployssh">
<summary>POST `/api/deploy/ssh`</summary>


Test SSH connectivity.

**Body (optional):** `{"timeout": 60}` — SSH timeout in seconds (default 30).

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/ssh -H 'Content-Type: application/json'
```

**Response:** same as GET `/api/deploy/ssh`.

---


</details>

---


<details id="get-apimapexport">
<summary>GET `/api/map/export`</summary>


Export `config-nebula.yaml` as topology map (nodes/links/cloud).

```bash
curl http://127.0.0.1:3000/api/map/export
```

**Response:**
```json
{
  "nodes": [
    {"id": "RU", "label": "RU", "type": "lighthouse", "ip_nebula": "10.0.0.1/24", "ipv6_nebula": "fd00::1/64", "port_nebula": "4242", "groups": ["home"], "is_lh": true, "is_relay": false, "ssh_target": "root@85.140.x.x", ...}
  ],
  "links": [{"source": "RU", "target": "ASUS", "type": "physical"}],
  "cloud": {"visible": true, "x": 100, "y": 200, "name": "Internet"}
}
```

**Response `404`:** `{"detail": "config-nebula.yaml not found"}`

---


<details id="post-apimapimport">
<summary>POST `/api/map/import`</summary>


Import topology map data into `config-nebula.yaml`.

**Body:** `{"nodes": [...], "links": [...], "cloud": {...}}`

```bash
curl -X POST http://127.0.0.1:3000/api/map/import \
  -H 'Content-Type: application/json' \
  -d '{"nodes": [{"label": "RU", "type": "lighthouse", "ip_nebula": "10.0.0.1/24", "port_nebula": "4242", "groups": ["home"], "is_lh": true, "ssh_target": "root@85.140.x.x"}], "links": []}'
```

**Response:** `{"ok": true, "lighthouses": 1, "hosts": 0}`
**Response `400`:** `{"detail": "Node name contains Cyrillic: '...'..."}`
**Response `400`:** `{"detail": "Validation error: ..."}`
**Response `404`:** `{"detail": "config-nebula.yaml not found"}`

---

---


<details id="get-apienvget">
<summary>GET `/api/env/get`</summary>


Get value of a whitelisted env var from `.env` file.

**Query param:** `key` (required)

```bash
curl "http://127.0.0.1:3000/api/env/get?key=NEBULA_MANAGER_API_TOKEN"
```

**Response:** `{"is_set": true}` or `{"is_set": false}`

---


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

---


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

---

---


<details id="post-apibackupcreate">
<summary>POST `/api/backup/create`</summary>


Create backup of `output/` + `config-nebula.yaml` as **tar.gz file**.

```bash
curl -o backup.tar.gz -X POST http://127.0.0.1:3000/api/backup/create
```

**Response:** `application/gzip` file `nebula-backup-YYYYMMDD-HHMMSS.tar.gz`

---


</details>

---


<details id="get-apibackuplist">
<summary>GET `/api/backup/list`</summary>


List backups.

```bash
curl http://127.0.0.1:3000/api/backup/list
```

**Response:** `{"backups": ["config-nebula.yaml.20240101_120000.bak", ...]}` or `{"backups": []}`

---


</details>

---


<details id="post-apibackuprestore">
<summary>POST `/api/backup/restore`</summary>


Restore from backup.

**Body:** `{"backup": "config-nebula.yaml.20240101_120000.bak"}`

```bash
curl -X POST http://127.0.0.1:3000/api/backup/restore \
  -H 'Content-Type: application/json' \
  -d '{"backup": "config-nebula.yaml.20240101_120000.bak"}'
```

**Response:** `{"ok": true, "message": "Backup restored"}`
**Response:** `{"detail": "Backup not found"}`

---


</details>

---


<details id="get-apiansible-inventory">
<summary>GET `/api/ansible-inventory`</summary>


Get Ansible dynamic inventory as JSON.

```bash
curl http://127.0.0.1:3000/api/ansible-inventory
```

**Response:**
```json
{
  "all": {
    "children": {
      "lighthouses": {"hosts": {"RU": {}}},
      "hosts": {"hosts": {"ASUS": {}}}
    }
  }
}
```

**Response `404`:** `{"detail": "config-nebula.yaml not found"}`

---


<details id="get-apiansible-inventorydownload">
<summary>GET `/api/ansible-inventory/download`</summary>


Download Ansible inventory as `ansible_inventory.json` file.

```bash
curl -o ansible_inventory.json http://127.0.0.1:3000/api/ansible-inventory/download
```

**Response:** `application/json` file `ansible_inventory.json`
**Response `404`:** `{"detail": "config-nebula.yaml not found"}`

---

---


</details>

---


<details id="post-apishutdown">
<summary>POST `/api/shutdown`</summary>


Stop the server.

```bash
curl -X POST http://127.0.0.1:3000/api/shutdown
```

**Response:** `{"ok": true, "message": "Shutting down..."}`
**Response `403` (если ALLOW_SHUTDOWN=false):** `{"detail": "Shutdown is disabled. Set ALLOW_SHUTDOWN=true in .env"}`

</details>

---


<details id="get-apishutdown-status">
<summary>GET `/api/shutdown-status`</summary>


Check if shutdown button should be visible (reads `ALLOW_SHUTDOWN` from `.env`).

```bash
curl http://127.0.0.1:3000/api/shutdown-status
```

**Response:** `{"allow_shutdown": true}` or `{"allow_shutdown": false}`

---


</details>

---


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

---
