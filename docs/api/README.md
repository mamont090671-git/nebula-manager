# Nebula Manager REST API

Server: `http://127.0.0.1:3000`

## Содержание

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
  - [POST /api/certs/generate-host-certs](#post-apicertsgenerate-host-certs)
  - [GET /api/certs/status](#get-apicertsstatus)
  - [GET /api/certs/ca-key-status](#get-apicertsca-key-status)
  - [GET /api/certs/renew-expiring](#get-apicerts-renew-expiring)
  - [GET /api/certs/download-ca](#get-apicertsdownload-ca)
- [Деплой](#deploy)
  - [GET /api/deploy](#get-apideploy)
  - [POST /api/deploy](#post-apideploy)
  - [GET /api/deploy/ssh](#get-apideployssh)
  - [POST /api/deploy/ssh](#post-apideployssh)
- [Карта топологии](#topology-map)
  - [GET /api/map](#get-apimap)
  - [POST /api/map](#post-apimap)
- [Окружение](#environment)
  - [GET /api/env](#get-apienv)
  - [POST /api/env](#post-apienv)
- [Бэкап, инвентарь и прочее](#backup-inventory--misc)
  - [POST /api/backup/create](#post-apibackupcreate)
  - [GET /api/backup/list](#get-apibackuplist)
  - [POST /api/backup/restore](#post-apibackuprestore)
  - [GET /api/inventory](#get-apiinventory)
  - [POST /api/shutdown](#post-apishutdown)

[English version](README-EN.md)

## Авторизация

Все эндпоинты требуют API-токен (if enabled via `NEBULA_MANAGER_API_TOKEN`):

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


<details id="get-apideploy">
<summary>GET `/api/deploy`</summary>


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


</details>

---


<details id="post-apideploy">
<summary>POST `/api/deploy`</summary>


Generate configs + certificates and deploy to all reachable nodes (same as `POST /api/config/generate` + deploy).

```bash
curl -X POST http://127.0.0.1:3000/api/deploy   -H 'Content-Type: application/json'   -d '{"passphrase": "secret"}'
```

**Response:**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS"],
  "packed_no_ssh": ["Tel"],
  "deploy_results": {
    "RU": {"status": "success", "output": "deploy.sh copied, permissions set, deploy.sh executed"},
    "ASUS": {"status": "success", "output": "..."}
  },
  "errors": []
}
```

**Result:** configs, certs, deploy.sh created and deployed to SSH-able nodes. tar.gz packed for nodes without SSH target.

---


</details>

---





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
curl -X POST http://127.0.0.1:3000/api/deploy/deploy-single   -H 'Content-Type: application/json'   -d '{"node": "FL-hysteria"}'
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


<details id="get-apimap">
<summary>GET `/api/map`</summary>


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


</details>

---


<details id="post-apimap">
<summary>POST `/api/map`</summary>


Generate topology map from config.

```bash
curl -X POST http://127.0.0.1:3000/api/map -H 'Content-Type: application/json'
```

**Response:** same as GET `/api/map`.

---


</details>

---


<details id="get-apienv">
<summary>GET `/api/env`</summary>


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


</details>

---


<details id="post-apienv">
<summary>POST `/api/env`</summary>


Same as GET.

```bash
curl -X POST http://127.0.0.1:3000/api/env -H 'Content-Type: application/json'
```

---


</details>

---


<details id="post-apibackupcreate">
<summary>POST `/api/backup/create`</summary>


Create backup of `config-nebula.yaml`.

```bash
curl -X POST http://127.0.0.1:3000/api/backup/create
```

**Response:**
```json
{"ok": true, "backup": "config-nebula.yaml.20240101_120000.bak", "path": "/home/mamont/workspace/nebula-manager/config-nebula.yaml.20240101_120000.bak"}
```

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


<details id="get-apiinventory">
<summary>GET `/api/inventory`</summary>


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


</details>

---


<details id="post-apishutdown">
<summary>POST `/api/shutdown`</summary>


Stop the server.

```bash
curl -X POST http://127.0.0.1:3000/api/shutdown
```

**Response:** `{"message": "Server shutting down..."}`
**Response `401` (if auth enabled):** `{"error": "unauthorized"}`

</details>

---
