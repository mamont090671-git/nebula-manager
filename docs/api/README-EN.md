# Nebula Manager REST API

Server: `http://127.0.0.1:3000`

## Table of Contents

- [Configuration](#configuration)
  - [GET /api/config](#get-apiconfig)
  - [POST /api/config](#post-apiconfig)
  - [POST /api/config/validate](#post-apiconfigvalidate)
  - [GET /api/config/template](#get-apiconfigtemplate)
  - [POST /api/config/generate](#post-apiconfiggenerate)
  - [GET /api/config/export](#get-apiconfigexport)
  - [POST /api/config/import](#post-apiconfigimport)
- [Certificates](#certificates)
  - [POST /api/certs/generate-ca](#post-apicertsgenerate-ca)
  - [POST /api/certs/generate-host-certs](#post-apicertsgenerate-host-certs)
  - [GET /api/certs/status](#get-apicertsstatus)
  - [GET /api/certs/ca-key-status](#get-apicertsca-key-status)
  - [GET /api/certs/renew-expiring](#get-apicert renew-expiring)
  - [GET /api/certs/download-ca](#get-apicertsdownload-ca)
- [Deploy](#deploy)
  - [GET /api/deploy](#get-apideploy)
  - [POST /api/deploy](#post-apideploy)
  - [GET /api/deploy/ssh](#get-apideployssh)
  - [POST /api/deploy/ssh](#post-apideployssh)
- [Topology Map](#topology-map)
  - [GET /api/map](#get-apimap)
  - [POST /api/map](#post-apimap)
- [Environment](#environment)
  - [GET /api/env](#get-apienv)
  - [POST /api/env](#post-apienv)
- [Backup, Inventory & Misc](#backup-inventory--misc)
  - [POST /api/backup/create](#post-apibackupcreate)
  - [GET /api/backup/list](#get-apibackuplist)
  - [POST /api/backup/restore](#post-apibackuprestore)
  - [GET /api/inventory](#get-apiinventory)
  - [POST /api/shutdown](#post-apishutdown)

[Русская версия / Russian version](README-ru.md)

## Authentication

All endpoints require API token (if enabled via `NEBULA_MANAGER_API_TOKEN`):

```bash
curl -H 'X-API-Token: <token>' http://127.0.0.1:3000/api/config
```

---

<details>
<summary>Configuration</summary>

<a id="get-apiconfig"></a>
### GET `/api/config`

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

<a id="post-apiconfig"></a>
### POST `/api/config`

Save master config. Auto-validates and creates backup.

```bash
curl -X POST http://127.0.0.1:3000/api/config \
  -H 'Content-Type: application/json' \
  -d '{"net-name": "nebula-net", "lighthouse": {"RU": {"groups": "home"}}, "hosts": {}}'
```

**Response `200 OK`:** `{"ok": true, "message": "Config saved"}`
**Response `400`:** `{"detail": "Validation error: ..."}`

---

<a id="post-apiconfigvalidate"></a>
### POST `/api/config/validate`

Validate config. If body omitted, reads `config-nebula.yaml`.

```bash
curl -X POST http://127.0.0.1:3000/api/config/validate
```

**Response:** `{"valid": true, "error": null}` or `{"valid": false, "error": "..."}`

---

<a id="get-apiconfigtemplate"></a>
### GET `/api/config/template`

Get config template (`templates/config.yaml`).

```bash
curl http://127.0.0.1:3000/api/config/template
```

**Response:** `{"template": "..."}`
**Response `404`:** `{"detail": "Template not found"}`

---

<a id="post-apiconfiggenerate"></a>
### POST `/api/config/generate`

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
  "errors": []
}
```

---

<a id="get-apiconfigexport"></a>
### GET `/api/config/export`

Download `config-nebula.yaml` as file.

```bash
curl -o config-nebula.yaml http://127.0.0.1:3000/api/config/export
```

**Response headers:** `Content-Disposition: attachment; filename="config-nebula.yaml"`

---

<a id="post-apiconfigimport"></a>
### POST `/api/config/import`

Upload `config-nebula.yaml` (multipart/form-data).

```bash
curl -X POST http://127.0.0.1:3000/api/config/import -F 'file=@config-nebula.yaml'
```

**Response `200 OK`:** `{"ok": true, "message": "Config imported"}`
**Response `400`:** `{"detail": "Invalid YAML: ..."}` or `{"detail": "Validation error: ..."}`

</details>

---

<details>
<summary>Certificates</summary>

<a id="post-apicertsgenerate-ca"></a>
### POST `/api/certs/generate-ca`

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

<a id="post-apicertsgenerate-host-certs"></a>
### POST `/api/certs/generate-host-certs`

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

<a id="get-apicertsstatus"></a>
### GET `/api/certs/status`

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

<a id="get-apicertsca-key-status"></a>
### GET `/api/certs/ca-key-status`

Check if CA key is encrypted.

```bash
curl http://127.0.0.1:3000/api/certs/ca-key-status
```

**Response:** `{"exists": true, "encrypted": true}` or `{"exists": true, "encrypted": false}` or `{"exists": false}`

---

<a id="get-apicertsrenew-expiring"></a>
### GET `/api/certs/renew-expiring`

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

<a id="get-apicertsdownload-ca"></a>
### GET `/api/certs/download-ca`

Download CA certificate only (ca.key stays on server).

```bash
curl -o ca-certs.tar.gz http://127.0.0.1:3000/api/certs/download-ca
```

**Response:** archive `ca-certs.tar.gz` containing `ca.crt`

</details>

---

<details>
<summary>Deploy</summary>

<a id="get-apideploy"></a>
### GET `/api/deploy`

Get deploy results (from last generate).

```bash
curl http://127.0.0.1:3000/api/deploy
```

**Response:**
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

Generate deploy.sh and deploy to all reachable nodes.

```bash
curl -X POST http://127.0.0.1:3000/api/deploy \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "secret"}'
```

**Response:**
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

**Result:** deploy.sh created with configs, certs, and CA cert. Deployed to SSH-able nodes.

---

<a id="get-apideployssh"></a>
### GET `/api/deploy/ssh`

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

<a id="post-apideployssh"></a>
### POST `/api/deploy/ssh`

Test SSH connectivity.

**Body (optional):** `{"timeout": 60}` — SSH timeout in seconds (default 30).

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/ssh -H 'Content-Type: application/json'
```

**Response:** same as GET `/api/deploy/ssh`.

</details>

---

<details>
<summary>Topology Map</summary>

<a id="get-apimap"></a>
### GET `/api/map`

Get topology map as JSON.

```bash
curl http://127.0.0.1:3000/api/map
```

**Response:**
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

Generate topology map from config.

```bash
curl -X POST http://127.0.0.1:3000/api/map -H 'Content-Type: application/json'
```

**Response:** same as GET `/api/map`.

</details>

---

<details>
<summary>Environment</summary>

<a id="get-apienv"></a>
### GET `/api/env`

Get server environment (paths, config file location, etc.).

```bash
curl http://127.0.0.1:3000/api/env
```

**Response:**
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

Same as GET.

```bash
curl -X POST http://127.0.0.1:3000/api/env -H 'Content-Type: application/json'
```

</details>

---

<details>
<summary>Backup, Inventory & Misc</summary>

<a id="post-apibackupcreate"></a>
### POST `/api/backup/create`

Create backup of `config-nebula.yaml`.

```bash
curl -X POST http://127.0.0.1:3000/api/backup/create
```

**Response:**
```json
{"ok": true, "backup": "config-nebula.yaml.20240101_120000.bak", "path": "/home/mamont/workspace/nebula-manager/config-nebula.yaml.20240101_120000.bak"}
```

---

<a id="get-apibackuplist"></a>
### GET `/api/backup/list`

List backups.

```bash
curl http://127.0.0.1:3000/api/backup/list
```

**Response:** `{"backups": ["config-nebula.yaml.20240101_120000.bak", ...]}` or `{"backups": []}`

---

<a id="post-apibackuprestore"></a>
### POST `/api/backup/restore`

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

<a id="get-apiinventory"></a>
### GET `/api/inventory`

Get inventory of all nodes (hosts + lighthouses).

```bash
curl http://127.0.0.1:3000/api/inventory
```

**Response:**
```json
{
  "lighthouses": [{"name": "RU", "nebula_ip": "10.0.0.1/24", "groups": "home", "am_relay": false, "_deployable": true}],
  "hosts": [{"name": "ASUS", "nebula_ip": "10.0.0.2/24", "groups": "home", "am_relay": false, "_deployable": true}]
}
```

---

<a id="post-apishutdown"></a>
### POST `/api/shutdown`

Stop the server.

```bash
curl -X POST http://127.0.0.1:3000/api/shutdown
```

**Response:** `{"message": "Server shutting down..."}`
**Response `401` (if auth enabled):** `{"error": "unauthorized"}`

</details>
