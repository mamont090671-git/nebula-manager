# Nebula Manager REST API

Server: `http://127.0.0.1:3000`

**[Russian version](README.md)** | English

## Table of Contents

- [Summary table](#summary-table)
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
  - [POST /api/certs/generate-ca-v2](#post-apicertsgenerate-ca-v2)
  - [POST /api/certs/generate-host-certs](#post-apicertsgenerate-host-certs)
  - [GET /api/certs/status](#get-apicertsstatus)
  - [GET /api/certs/ca-key-status](#get-apicertsca-key-status)
  - [GET /api/certs/expiring](#get-apicertsexpiring)
  - [GET /api/certs/download-ca](#get-apicertsdownload-ca)
  - [POST /api/certs/rotate-prepare](#post-apicertsrotate-prepare)
  - [POST /api/certs/rotate-deploy](#post-apicertsrotate-deploy)
  - [POST /api/certs/rotate-finish](#post-apicertsrotate-finish)
- [Deploy](#deploy)
  - [POST /api/deploy/dry-run](#post-apideploydry-run)
  - [POST /api/deploy/push](#post-apideploypush)
  - [POST /api/deploy/remove](#post-apideployremove)
  - [POST /api/deploy/deploy-single](#post-apideploydeploy-single)
- [Topology Map](#topology-map)
  - [GET /api/map/export](#get-apimapexport)
  - [GET /api/map/export-all](#get-apimapexportall)
  - [POST /api/map/import](#post-apimapimport)
- [Node](#node)
  - [GET /api/node/{name}/system-info](#get-node-system-info)
- [Environment](#environment)
  - [GET /api/env/get](#get-apienvget)
  - [POST /api/env/set](#post-apienvset)
  - [GET /api/env/token-status](#get-apienvtoken-status)
- [Inventory & Misc](#inventory--misc)
  - [POST /api/backup/create](#post-apibackupcreate)
  - [GET /api/ansible-inventory](#get-apiansible-inventory)
  - [GET /api/ansible-inventory/download](#get-apiansible-inventorydownload)
  - [POST /api/shutdown](#post-apishutdown)
  - [GET /api/shutdown-status](#get-apishutdown-status)
  - [GET /api/flags-status](#get-apiflags-status)
  - [POST /api/auth/rotate](#post-apiauthrotate)
- [Network tokens (super-admin only)](#tokens)
  - [GET /api/tokens](#get-apitokens)
  - [POST /api/tokens](#post-apitokens)
  - [DELETE /api/tokens/{hash8}](#delete-apitokenshash8)
- [Network registry](#networks)
  - [GET /api/networks](#get-apinetworks)
  - [POST /api/networks](#post-apinetworks)
  - [DELETE /api/networks/{name}](#delete-apinetworksname)
  - [POST /api/networks/{name}/block](#post-apinetworksnameblock)
  - [POST /api/networks/{name}/unblock](#post-apinetworksnameunblock)
- [Global settings (super-admin only)](#settings)
  - [GET /api/settings](#get-apisettings)
  - [POST /api/settings](#post-apisettings)
- [GET /api/ping](#get-apiping)
- [Network scoping: /api/net/{network}/...](#network-scoping)

## Summary table

| # | Method | Endpoint | Description |
|---|--------|----------|-------------|
| 1 | GET | `/api/config` | Get master config |
| 2 | POST | `/api/config` | Save master config |
| 3 | POST | `/api/config/validate` | Validate config |
| 4 | GET | `/api/config/template` | Get config template |
| 5 | POST | `/api/config/generate` | Generate configs + certs + tar.gz (packed_no_ssh) |
| 6 | GET | `/api/config/export` | Download the network config YAML (rendered from the DB) |
| 7 | GET | `/api/config/export-node/{node_name}` | Download node tar.gz archive |
| 8 | POST | `/api/config/import` | Upload the network config YAML |
| 9 | POST | `/api/certs/generate-ca` | Generate CA |
| 10 | POST | `/api/certs/generate-ca-v2` | Generate CA v2 (for rotation) |
| 11 | POST | `/api/certs/generate-host-certs` | Generate host certs |
| 12 | GET | `/api/certs/status` | Certificate status |
| 13 | GET | `/api/certs/ca-key-status` | CA key encrypted status |
| 14 | GET | `/api/certs/expiring` | Expiring certificates |
| 15 | GET | `/api/certs/download-ca` | Download CA |
| 16 | POST | `/api/certs/rotate-prepare` | Prepare CA rotation (bundle + certs v2) |
| 17 | POST | `/api/certs/rotate-deploy` | Deploy CA rotation (phases: trust → certs) |
| 18 | POST | `/api/certs/rotate-finish` | Finish CA rotation (remove old CA) |
| 19 | POST | `/api/deploy/dry-run` | Dry-run deploy |
| 20 | POST | `/api/deploy/push` | Deploy all nodes |
| 21 | POST | `/api/deploy/deploy-single` | Deploy single node |
| 22 | POST | `/api/deploy/remove` | Remove Nebula from node |
| 23 | GET | `/api/map/export` | Topology map (JSON) |
| 24 | POST | `/api/map/import` | Import map → config |
| 25 | GET | `/api/env/get` | Server environment (key in query) |
| 26 | POST | `/api/env/set` | Update env variables |
| 27 | GET | `/api/env/token-status` | API token expiration status |
| 28 | POST | `/api/backup/create` | Create backup |
| 29 | GET | `/api/ansible-inventory` | Node inventory |
| 30 | GET | `/api/ansible-inventory/download` | Download inventory (JSON) |
| 31 | GET | `/api/shutdown-status` | Check shutdown availability |
| 32 | POST | `/api/shutdown` | Shutdown server |
| 33 | POST | `/api/auth/rotate` | Rotate API token (requires valid token) |
| 34 | GET | `/api/ping` | Ping all node IPv4 addresses (fast_ping) |
| 35 | GET | `/api/tokens` | List network tokens (super-admin only) |
| 36 | POST | `/api/tokens` | Issue a network admin token (super-admin only) |
| 37 | DELETE | `/api/tokens/{hash8}` | Revoke a token (super-admin only) |
| 38 | GET | `/api/networks` | List networks (super: all; network admin: own) |
| 39 | POST | `/api/networks` | Create network (a row in `nebula.db`) |
| 40 | DELETE | `/api/networks/{name}` | Delete network (super-admin only) |
| 41 | GET | `/api/flags-status` | Optional toolbar buttons state (ALLOW_DEPLOY/ALLOW_NETWORKS) |
| 42 | GET | `/api/settings` | Global settings + lighthouse list (super-admin only) |
| 43 | POST | `/api/settings` | Update global settings (super-admin only) |
| 44 | POST | `/api/networks/{name}/block` | Block a network: stop its service on the lighthouse + blocked flag (super-admin only) |
| 45 | POST | `/api/networks/{name}/unblock` | Unblock a network: start its service on the lighthouse + clear the flag (super-admin only) |
| 46 | GET | `/api/map/export-all` | Super-admin summary map: own network + admin-network cards (super-admin only) |
| 47 | GET | `/api/node/{name}/system-info` | SSH-based node OS detection: version, architecture, init system, root access |

---

## Authentication

All endpoints require API token (if enabled via `NEBULA_MANAGER_API_TOKEN`):

Exception: `GET /api/env/token-status` — public, no token required.

```bash
curl -H 'X-API-Token: <token>' http://127.0.0.1:3000/api/config
```

---

## Network scoping: /api/net/{network}/... {#network-scoping}

Any network endpoint is available with a network prefix: `/api/net/<network-name>/<path>`.

Middleware rewrites `/api/net/office/config` → `/api/config` and resolves the active network:

| Who | Old path `/api/config` | `/api/net/office/config` |
|-----|------------------------|---------------------------|
| Super-admin | network `default` | network `office` (or any valid name) |
| Network admin (token from DB) | FORCED to their network | only their network; foreign → 403 |

- Network name in path is validated: `[a-zA-Z0-9_-]+`, 1-15 chars (IFNAMSIZ=16 limit, tun.dev = <net-name>); otherwise 400.
- Network resources (config, map, certs, deploy, ping, networks) are scoped per network.
- Server endpoints — super-admin only (403 for network admin): `POST /api/env/set`, `POST /api/backup/create`, `GET /api/ansible-inventory*`, `POST /api/shutdown`, `GET /api/shutdown-status`, `POST /api/auth/rotate`, `/api/certs/rotate-*` (CA rotation), `/api/tokens/*`, `/api/settings` (global settings).
- `GET /api/networks` is available to both roles (filtered by identity).
- Storage: the single storage is SQLite `nebula.db` (networks, nodes, links, tokens); YAML files are no longer created — the YAML export is rendered on the fly from the DB (`GET /api/config/export`, no file on disk). Networks are created via `POST /api/networks`.
- **Lighthouse read-only for network admin:** the master config `lighthouse` section for a network admin is ALWAYS taken FROM STORAGE — `POST /api/config`, `POST /api/config/import` and `POST /api/map/import` forcibly ignore the admin's payload `lighthouse`. A network admin cannot modify the lighthouse `ssh_target` in any network. **Lighthouse am_relay forced:** lighthouse `am_relay` is ALWAYS `true` in every network — server-side enforcement at the single write point (`save_validated_config`); no write path (POST /api/config, POST /api/config/import, POST /api/map/import, any role) can disable the lighthouse relay. Host `am_relay` remains a choice (checkbox in the node modal).
- **Lighthouse is a black box for the network admin (privacy):** a network admin does NOT see the lighthouse's sensitive fields — `public_ip`, `ssh_target`, `ip_local`. They are blanked on every delivery path: `GET /api/map/export` (map), `GET /api/config` (`lighthouse` section), `GET /api/config/export` (YAML dump), `GET /api/ping` (ping targets — for an admin the lighthouse is pinged ONLY by its nebula address; public/local are never revealed in the result keys). The admin's only action toward the lighthouse is ping by nebula address. The super-admin sees all lighthouse fields.
- **Single lighthouse:** there is ONE lighthouse — the machine running this application. The lighthouse `public_ip` and ssh host are IDENTICAL across all networks; lighthouses of different networks differ only in nebula IP and port. On network creation (`POST /api/networks`) a placeholder lighthouse is seeded automatically: its `public_ip`/`ssh_target` come from the lighthouse selected in the global «lighthouse for new networks» setting (`POST /api/settings`, key `new_net_lighthouse`); when the setting is unset — from the first lighthouse with `public_ip` in the default network. The new network's config records the binding in `bound_lighthouse`; EXISTING networks are NOT re-bound when the setting changes. The deploy folder for a new network's config on the lighthouse is `/etc/nebula-<network-name>` (derived from the network name; `ssh_target` holds only `user@IP`).
- **Auto-addressing of new networks:** the placeholder lighthouse of a new network gets nebula addressing derived from the anchor (the super-admin network): the next FREE subnet of the same prefix (IPv4 /24, IPv6 /64) — `192.168.10.0/24 → 192.168.11.0/24`, `fd00:1234:5678:abcd:: → fd00:1234:5678:abce::`; collisions with existing networks are skipped. The new network's lighthouse host = base + anchor `ip_suffix` (same host number, different subnet). The placeholder also carries `base_ipv4`/`base_ipv6`. Without an anchor — `0.0.0.0/32` fallback.
- **Unique network ports + named services:** each network's lighthouse listen port is unique (two networks on one machine cannot share one UDP port). The super-admin network (default) keeps port 4242; every new network automatically gets the first free port (4243, 4244, …); manual ports of other networks are respected. Each network's systemd service is named `nebula-<network-name>.service` (deploy.sh rendering; the legacy `nebula.service` unit is removed by the deploy.sh migration on the next deploy; `POST /api/deploy/remove` stops the named service of the current network).
- **HARD BAN on overlay-subnet overlap + unique names:** overlay subnets of DIFFERENT networks on one lighthouse must not overlap — checked with `ipaddress.ip_network.overlaps()` at `POST /api/networks` and on ANY config save (single write point `save_validated_config`: save_config, import_config, import_map); subnet source: `base_ipv4`/`base_ipv6`/`nebula_ip` of all nodes (lighthouse + hosts) of each network. Overlap → 400 «HARD BAN: overlay-subnet overlap — <mine> ↔ network '<name>': <theirs>» + a recommendation to choose a different subnet. `0.0.0.0`/`::` (the no-anchor fallback) does not count as an overlay subnet. Network names are unique case-insensitively: a duplicate → 409.
- **Hard ban on duplicate ip_suffix:** `ip_suffix` is unique within a network — two nodes with the same suffix get the same nebula IP (base+suffix), breaking overlay routing. Checked at the single validation point (`ConfigValidator.validate`, covers `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`): a duplicate → 400 «ip_suffix=N already used by node 'X'». UI: the IP Suffix field in the node creation form is prefilled with max(existing)+1; entering a taken suffix or overflowing 1-254 blocks the save with an error.
- **Mandatory IP by node type class + duplicate local IP ban:** every node must carry an IP of its class: local class (`router`, `switch`, `firewall`, `ap`, `other`, `printer`, `storage`) → `ip_local` required; nebula class (`server`, `pc`, `phone` + legacy/unknown type) → `nebula_ip` required; type `internet` has no IP at all (the cloud is stored as `config["internet"]` x/y/name). Duplicate `ip_local` within a network is banned. Checked at the single validation point (`ConfigValidator.validate`, covers `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`): a violation → 400 «node of type 'X' must have a Local IP» / «... Nebula IP» / «local IP Y already used by node 'Z' — duplicates are banned». UI: errors are shown INSIDE the node modal (the `#node-error` block + a red field border — the toolbar is covered by the modal overlay); an empty IP Suffix field is auto-filled with max(existing)+1 on save; with type `internet` the modal IP fields are hidden. Existing configs are NOT migrated: the rule fires on the next save of a network.
- **Service and access-link port range:** `ports` in `services` and `access_links` — `any` or numbers 0-65535 (comma-separated list); a port out of range (e.g. `70000`) → 400 «port must be 0-65535» at the single validation point (`ConfigValidator.validate`, covers `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`). Otherwise an invalid Nebula firewall rule would be generated (silent breakage on the node side).
- **dev = <net-name>:** the TUN interface name (tun.dev) = the network's DISPLAY name (net-name), WITHOUT the `nebula-` prefix. The default network has net-name = `nebula-net` → dev = `nebula-net` (NOT `nebula-default`, NOT `nebula-nebula-net`); for net-x/net-y the net-name equals the internal name → dev = `net-x`/`net-y`. Dev is enforced server-side on every save: POST /api/config derives dev from the REQUEST-BODY net-name (on network rename dev follows the new net-name in the same save; the UI Dev field is readonly and mirrors Net Name). The network name is limited to 15 characters at creation (IFNAMSIZ=16: tun.dev = <net-name> = the TUN interface name).
- **Lighthouse deploy — super-admin only:** `POST /api/deploy/deploy-single` and `POST /api/deploy/remove` for a node from the `lighthouse` section → 403 for network admin; `POST /api/deploy/push` and dry-run skip lighthouses with reason `lighthouse — super-admin only`.
- **Generation for network admin:** `POST /api/config/generate` and `POST /api/certs/generate-host-certs` do not generate config/deploy.sh/gateway-setup/tar.gz and do not reissue certs for lighthouses; `GET /api/config/export-node/{node_name}` for a lighthouse → 403 for network admin.
- **Per-network output:** artifacts are isolated per network — EVERY network writes `output/<net-name>/<node>/` and its own CA at `output/<net-name>/ca/`; the folder name is the network's DISPLAY name (net-name), not the internal identifier (the super-admin network has internal name «default» but its folder is by net-name, e.g. `output/net-homelab/`; there is no «default» among the output folders); the flat `output/<node>/` root no longer exists. The network name «ca» is reserved (400); a name colliding with an existing `output/<name>` directory is rejected (409).
- **Node config pki paths = /etc/nebula-<net-name>/:** ALL nodes of one network share the SAME deploy path `/etc/nebula-<net-name>/`, where `<net-name>` is the network's DISPLAY name (the `net-name` field of the config), not the internal name. The default network has `net-name: nebula-net` → path `/etc/nebula-nebula-net/`; for net-x/net-y the net-name equals the internal name. `ssh_target` holds only `<user>@IP` (path removed from the input field; the validator requires the `user@IP` format). The single helper `node_remote_dir(net_name)` (config/generator.py) + `shared.current_net_name()` feed the pki paths (`{{REMOTE_DIR}}`) and `NEBULA_DIR` in deploy.sh. NOTE: `tun.dev` = net-name (see above); the systemd service name is `nebula-<node-name>.service` (after the NODE, not the network); no internal network name remains in any name.

---

<details id="get-apiconfig">
<summary>GET `/api/config`</summary>

Get the network master config (from the DB).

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
      "ssh_target": "user@1.2.3.4",
      "am_lighthouse": true,
      "am_relay": true,
      "_deployable": true
    }
  },
  "hosts": {
    "ASUS": {
      "groups": "home",
      "nebula_ip": {"ipv4": "10.0.0.2/24"},
      "port": "4242",
      "ssh_target": "user@5.6.7.8",
      "am_relay": false,
      "_deployable": true
    }
  },
  "relay_servers": ["10.0.0.1"],
  "blocklist": []
}
```

**Response `404`:** `{"detail": "Network config not found"}`

</details>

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

`net-name` validation: `[a-zA-Z0-9_-]`, 1-15 chars — net-name becomes `tun.dev` (kernel IFNAMSIZ=16 limit) and the deploy path `/etc/nebula-<net-name>`; spaces, Cyrillic, dot, slash or >15 chars → 400.

</details>

<details id="post-apiconfigvalidate">
<summary>POST `/api/config/validate`</summary>

Validate config. If body omitted, reads the network config from the DB.

**Body:** optional — JSON config object. If omitted, reads from storage (DB).

```bash
curl -X POST http://127.0.0.1:3000/api/config/validate \
  -H 'Content-Type: application/json' \
  -d '{"net-name": "test"}'
```

**Response:** `{"valid": true, "error": null}` or `{"valid": false, "error": "..."}`

</details>

<details id="get-apiconfigtemplate">
<summary>GET `/api/config/template`</summary>

Get config template (`templates/config.yaml`).

```bash
curl http://127.0.0.1:3000/api/config/template
```

**Response:** `{"template": "..."}`
**Response `404`:** `{"detail": "Template not found"}`

</details>

<details id="post-apiconfiggenerate">
<summary>POST `/api/config/generate`</summary>

Generate configs + certificates for all nodes.

**Steps:**
1. Load the network config from the DB
2. Assign IPs via `IPAllocator` (if `ip_suffix` present)
3. Download `nebula-cert` v1.12.0 from GitHub if not in `for-all/`
4. Generate CA if `output/ca/ca.crt` missing
5. Sign host certificates
6. Render `config.yaml` for each node via template
7. Create `deploy.sh` for all deployable nodes (device types skipped; `NEBULA_DIR=/etc/nebula-<network-name>` — derived from the network name, identical for all nodes of a network)
8. Copy `ca.crt` to nodes
9. Pack `output/<node>/<node>.tar.gz` for all nodes (config.yaml, ca.crt, node.crt, node.key; + gateway-setup.sh for gateway nodes; + deploy.sh only for nodes without `ssh_target`)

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

Note: `packed_no_ssh` now lists all nodes for which an archive was built (the key is kept for backward compatibility).

</details>

<details id="get-apiconfigexport">
<summary>GET `/api/config/export`</summary>

Download the network master config as YAML — rendered on the fly from SQLite `nebula.db` (the single storage; NO file is created on disk).

**Response headers:**

| Header | Value |
|--------|-------|
| `Content-Type` | `text/yaml` |
| `Content-Disposition` | `attachment; filename="config-nebula.yaml"` |

```bash
curl -o config-nebula.yaml http://127.0.0.1:3000/api/config/export
```

**Response `404`:** `{"detail": "Network config not found"}` (network not in the DB)

</details>

<details id="get-apiconfigexport-node-name">
<summary>GET `/api/config/export-node/{node_name}`</summary>

Download deployment archive for a node without SSH target.

**Path param:**

| Param | Description |
|-------|-------------|
| `node_name` | Node name (must match a hosts key of the network config) |

```bash
curl -o RU-nebula.tar.gz http://127.0.0.1:3000/api/config/export-node/RU
```

**Response:** archive `node_name-nebula.tar.gz` containing `config.yaml`, `ca.crt`, `node.crt`, `node.key` (+ `gateway-setup.sh` for gateway nodes, + `deploy.sh` for nodes without SSH target)

**Response `404`:** `{"detail": "Archive for 'NODE_NAME' not found. Run /api/config/generate first."}`

</details>

<details id="post-apiconfigimport">
<summary>POST `/api/config/import`</summary>

Upload the network config YAML (multipart/form-data); the data is validated and saved to the DB.

```bash
curl -X POST http://127.0.0.1:3000/api/config/import -F 'file=@config-nebula.yaml'
```

**Response `200 OK`:** `{"ok": true, "message": "Config imported"}`
**Response `400`:** `{"detail": "Invalid YAML: ..."}` or `{"detail": "Validation error: ..."}`

</details>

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

</details>

<details id="post-apicertsgenerate-ca-v2">
<summary>POST `/api/certs/generate-ca-v2`</summary>

Generate CA v2 certificate for rotation without downtime. Generates `ca_v2.crt`/`ca_v2.key` in the same directory, WITHOUT touching the current CA.

**Body:** `{"passphrase": "secret"}` (optional)

```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca-v2 \
  -H 'Content-Type: application/json'
```

**Response (new CA v2):**
```json
{"ok": true, "ca_dir": "...", "encrypted": true}
```
**Response (exists):** same + `"exists": true` (idempotency guard)
**Response `500`:** `{"detail": "nebula-cert not found. Install in for-all/ or PATH."}`

**Result:** `output/ca/ca_v2.crt` and `output/ca/ca_v2.key` (current `ca.crt`/`ca.key` untouched)

</details>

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

</details>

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

</details>

<details id="get-apicertsca-key-status">
<summary>GET `/api/certs/ca-key-status`</summary>

Check if CA key is encrypted.

```bash
curl http://127.0.0.1:3000/api/certs/ca-key-status
```

**Response:** `{"exists": true, "encrypted": true}` or `{"exists": true, "encrypted": false}` or `{"exists": false}`

</details>

<details id="get-apicertsexpiring">
<summary>GET `/api/certs/expiring`</summary>

Certificates expiring within N days (default 30).

```bash
curl 'http://127.0.0.1:3000/api/certs/expiring?days=30'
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

</details>

<details id="get-apicertsdownload-ca">
<summary>GET `/api/certs/download-ca`</summary>

Download CA certificate only (ca.key stays on server).

**Response headers:**

| Header | Value |
|--------|-------|
| `Content-Type` | `application/gzip` |
| `Content-Disposition` | `attachment; filename="ca-certs.tar.gz"` |

```bash
curl -o ca-certs.tar.gz http://127.0.0.1:3000/api/certs/download-ca
```

**Archive contents:** `ca.crt`

</details>

<details id="post-apicertsrotate-prepare">
<summary>POST `/api/certs/rotate-prepare`</summary>

Prepare CA rotation: create trust bundle + sign host certs with v2.

Steps:
1. Backup `ca.crt` → `ca.crt.v1.bak`
2. `ca.crt` = bundle (ca_v1 + ca_v2) — two PEM blocks
3. Generate host certs signed by v2: `{node}.crt.v2`/`{node}.key.v2`

```bash
curl -X POST http://127.0.0.1:3000/api/certs/rotate-prepare
```

**Response:**
```json
{
  "ok": true,
  "bundle_ready": true,
  "host_certs": {"success": ["RU", "ASUS"], "failed": []},
  "message": "Trust bundle prepared, 2 host certs signed with v2"
}
```
**Response (idempotency):** `{"ok": true, "bundle_ready": true, "message": "Trust bundle already prepared"}`
**Response `404`:** `{"detail": "CA not found. Generate CA first."}`
**Response `400`:** `{"detail": "CA v2 not found. Generate CA v2 first."}`

**Access:** super-admin only (network admin — 403).

**Result:** `output/ca/ca.crt` (bundle with 2 PEM blocks), `output/ca/ca.crt.v1.bak`, `output/<node>/<node>.crt.v2`, `output/<node>/<node>.key.v2`

</details>

<details id="post-apicertsrotate-deploy">
<summary>POST `/api/certs/rotate-deploy`</summary>

Deploy CA rotation: two phases (trust bundle → host certs).

Phases:
- `trust`: deploy ca.crt to all nodes + systemctl reload (without restart)
- `certs`: deploy ca.crt + {node}.crt.v2→{node}.crt + {node}.key.v2→{node}.key + restart

**Body:** `{"phase": "trust"}` or `{"phase": "certs"}`

```bash
curl -X POST http://127.0.0.1:3000/api/certs/rotate-deploy \
  -H 'Content-Type: application/json' \
  -d '{"phase": "trust"}'
```

**Response:**
```json
{
  "ok": true,
  "phase": "trust",
  "deploy_result": {"deployed": [...], "failed": [...], "skipped": [...]},
  "message": "Rotation phase 'trust' completed"
}
```
**Response `400`:** `{"detail": "phase must be 'trust' or 'certs'"}`
**Response `409`:** `{"detail": "Trust phase not completed. Run phase=trust first."}` (certs without trust)
**Response `403`:** super-admin only (network admin — 403); and when `ALLOW_DEPLOY=false` in `.env` — bulk deploy gate: `{"detail": "Bulk deploy is disabled (ALLOW_DEPLOY=false). CA rotation deploy is blocked."}`

**State:** `output/ca/rotation-state.json` tracks phase completion.

</details>

<details id="post-apicertsrotate-finish">
<summary>POST `/api/certs/rotate-finish`</summary>

Finish CA rotation: remove old CA from bundle, rotate keys.

Steps:
1. Check: certs phase completed (otherwise 409)
2. `ca.crt` keeps only ONE v2 block
3. `ca_v2.key` → `ca.key` (old key moves to `ca_v1.key.bak`)
4. Write `rotation-state.json` with `bak_cleanup_after` = now + 10 days

```bash
curl -X POST http://127.0.0.1:3000/api/certs/rotate-finish
```

**Response:**
```json
{
  "ok": true,
  "finished": true,
  "message": "CA rotation finished. Old CA removed from bundle. .bak files will be cleaned up after 10 days.",
  "bak_cleanup_after": "2026-12-28T12:00:00+00:00"
}
```
**Response `409`:** `{"detail": "Rotation already finished"}` (bundle already has 1 block)
**Response `409`:** `{"detail": "Certs phase not completed. Run phase=certs first."}`

**Access:** super-admin only (network admin — 403).

**Result:** `output/ca/ca.crt` (1 PEM block), `output/ca/ca.key` (v2 key), `output/ca/ca_v1.key.bak` (old key)

</details>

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

</details>

<details id="post-apideploypush">
<summary>POST `/api/deploy/push`</summary>

Deploy configs to all nodes with `ssh_target`. Wave deploy: wave 1 = regular nodes, wave 2 = lighthouses, wave 3 = admin nodes (`groups` contains `admin`). Waves are executed strictly sequentially, within a wave — in parallel. Nodes whose `_node_type` is a non-deploy type (`NO_DEPLOY_TYPES` = `PHYSICAL_TYPES` + `phone` in `config/generator.py`: printer, storage, switch, router-switch, access-point, phone) or have no Nebula IP (`nebula_ip` empty — checked directly from the node data, not via the derived `_deployable` flag, which can go stale until the next map save) are skipped (reason: `physical device — no nebula agent` / `no nebula IP`) — the same filter as `dry-run` (single source: `deploy_configs`). A `phone` node still gets `config.yaml`, `<node>.crt/.key`, `ca.crt` and its archive (it is a Nebula client) — only SSH deploy and `deploy.sh` are filtered out.

Fire-and-forget: the manager creates a private staging dir `/tmp/nebula-stage-<node>/` (0700) on the node, scp's the archive + script into it, launches the script detached (`setsid nohup ... &`) and forgets about it. The staging dir is NOT deleted after deploy (user decision): it is 0700 and overwritten on every deploy, so nothing accumulates. `deployed` in the response means **launched**, not "installed and verified" — check connectivity manually with ping.

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

**Response:**
```json
{
  "deployed": [{"node": "ASUS", "launched": true, "message": "launched on root@5.6.7.8 (fire-and-forget)"}],
  "failed": [{"node": "RU", "error": "prep root@h: Connection refused"}, {"node": "EU", "error": "scp /tmp/nebula-stage-EU/EU.tar.gz: ..."}],
  "skipped": [{"node": "Tel", "reason": "no ssh_target"}],
  "waves": [{"wave": 1, "nodes": ["ASUS"]}, {"wave": 3, "nodes": ["RU"]}]
}
```

**Response `403` (if `ALLOW_DEPLOY=false` in `.env`):** `{"detail": "Bulk deploy is disabled. Set ALLOW_DEPLOY=true in .env"}` — bulk deploy is optional; individual `POST /api/deploy/deploy-single` is NOT gated by this flag.
</details>

<details id="post-apideploydeploy-single">
<summary>POST `/api/deploy/deploy-single`</summary>

Deploy Nebula configs to a single node (button "D"). Fire-and-forget: scp archive + script into the node's private staging dir `/tmp/nebula-stage-<node>/` (0700), launch detached. The response `ok: true` means **launched**, not verified.

**Body:** `{"node": "FL-hysteria"}`

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/deploy-single \
  -H 'Content-Type: application/json' \
  -d '{"node": "FL-hysteria"}'
```

**Response:** `{"ok": true, "message": "launched on root@5.6.7.8 (fire-and-forget)"}`
**Response `400`:** `{"detail": "no ssh_target"}` (`ssh_target` format = `<user>@IP` is validated on config save)
**Response `500`:** `{"detail": "scp ...: ..."}` (node unavailable)
</details>

<details id="post-apideployremove">
<summary>POST `/api/deploy/remove`</summary>

Remove Nebula from a node: stop → rm binaries/files/service → daemon-reload.

**Body:** `{"node": "FL-hysteria"}`

```bash
curl -X POST http://127.0.0.1:3000/api/deploy/remove \
  -H 'Content-Type: application/json' \
  -d '{"node": "FL-hysteria"}'
```

**Response:** `{"ok": true, "message": "Nebula removed from FL-hysteria"}`

Logs to server console: `print(f"Remove: node={node} result={ok} msg={msg[:100]}", flush=True)`

</details>

<details id="get-apimapexport">
<summary>GET `/api/map/export`</summary>

Export the network config (from the DB) as topology map (nodes/access_links/cloud).

```bash
curl http://127.0.0.1:3000/api/map/export
```

**Response:**
```json
{
  "nodes": [
    {"id": "RU", "label": "RU", "type": "lighthouse", "ip_nebula": "10.0.0.1/24", "ipv6_nebula": "fd00::1/64", "port_nebula": "4242", "groups": ["home"], "is_lh": true, "is_relay": false, "ssh_target": "root@85.140.x.x", "is_local": false, "services": [{"group": "llm", "ports": "11434", "proto": "tcp"}], "admin_access": true, ...}
  ],
  "access_links": [{"id": "a1b2c3d4", "from": "RU", "to": "ASUS", "action": "allow", "ports": "any", "proto": "any"}],
  "cloud": {"visible": true, "x": 100, "y": 200, "name": "Internet"}
}
```

**Response `404`:** `{"detail": "Network config not found"}`
</details>

<details id="get-apimapexportall">
<summary>GET `/api/map/export-all`</summary>

Super-admin summary map: the FULL map of the own network (`default`) + the list of admin networks — one card each (name + address range + bound lighthouse + node count + blocked flag). Super-admin access only. There is no separate «Summary» button in the UI: the summary view IS the super-admin map — on its tab the admin networks are drawn as cards; clicking a card opens that network's map.

```bash
curl -H "X-API-Token: <super-token>" http://127.0.0.1:3000/api/map/export-all
```

**Response `200 OK`:**
```json
{
  "network": {"nodes": [...], "access_links": [...], "cloud": {...}, "routines": 4, "handshakes": {}},
  "admin_networks": [
    {"name": "office", "net_name": "office", "subnet": "192.168.11.0/24", "lighthouse": "RU", "nodes": 0, "blocked": false}
  ]
}
```

`network` — the full export of the own network (same format as `GET /api/map/export`). `admin_networks` — admin-network cards: `subnet` — the network's address range (from its lighthouse base_ipv4, /24 prefix); `lighthouse` — the lighthouse the network is bound to in the super-admin network (`bound_lighthouse`); `blocked` — the block flag. The `default` network is NOT included in `admin_networks`.

**Response `403`:** `{"detail": "super-admin required"}` (a network admin sees their own map via `GET /api/map/export`).

</details>

<details id="post-apimapimport">
<summary>POST `/api/map/import`</summary>

Import topology map data into the network config (DB — the single storage).

**Body:** `{"nodes": [...], "access_links": [...], "cloud": {...}}`

Node field `advertised_routes` — list of CIDR subnets behind the gateway node (unsafe_routes). Normalized via `ip_network(strict=False)`; the validator requires `nebula_ip` on a node with advertised_routes.

Node field `subnet_access_group` — the name of the group whose members get full access (any port) to all subnets in this gateway node's `advertised_routes`. The generator adds a firewall rule for that group with `local_cidr: <subnet>` for each advertised subnet (port/proto: any; the standard Nebula `group` + `local_cidr` pairing, required since v1.10.0). Optional; empty — no rule generated.

Node fields `services` — list of services the node OPENS: `{group, ports, proto}`. `group` — service group name (Nebula certificate group, `[a-zA-Z0-9_-]`); `ports` — `any` or comma-separated numbers; `proto` — `any/tcp/udp/icmp`. A node with service `{group: "llm", ports: "11434", proto: "tcp"}` gets firewall rule `group: llm → 11434/tcp` — access for that group only, on that port only. Field `admin_access` (bool, default `true`) — admin access flag: `false` disables the `group: admin → any` rule on the node. The node's shared `groups` no longer grant `group: g → any` access (the "everyone to everyone" fix) — access is only via services (`services`) or explicit links (`access_links`).

```bash
curl -X POST http://127.0.0.1:3000/api/map/import \
  -H 'Content-Type: application/json' \
  -d '{"nodes": [{"label": "llm-srv", "type": "server", "ip_nebula": "10.0.0.10/24", "port_nebula": "4242", "groups": ["user"], "services": [{"group": "llm", "ports": "11434", "proto": "tcp"}], "admin_access": true}], "access_links": []}'
```

**Response:** `{"ok": true, "lighthouses": 0, "hosts": 1}`
**Response `400`:** `{"detail": "Node name contains Cyrillic: '...'..."}`
**Response `400`:** `{"detail": "Validation error: ..."}`
**Response `400`:** `{"detail": "... _map_id '...': only [a-zA-Z0-9_-] allowed"}` — `_map_id` is interpolated raw into onclick attributes in the UI; ids with quotes/special chars are rejected by the validator (single choke point for all write paths).
**Response `400`:** `{"detail": "Validation error: host 'X': node of type 'router' must have a Local IP"}` / `"... must have a Nebula IP"` / `"... local IP Y already used by node 'Z' — duplicates are banned"` — a node must carry an IP of its class (local class router/switch/firewall/ap/other/printer/storage → ip_local; nebula class server/pc/phone → nebula_ip; internet has no IP at all), duplicate local IPs within a network are banned.

</details>


<details id="get-apienvget">
<summary>GET `/api/env/get`</summary>

Get value of a whitelisted env var from `.env` file.

**Query param:**

| Param | Required | Description |
|-------|----------|-------------|
| `key` | Yes | Env var name. Whitelisted: `NEBULA_CA_PASSPHRASE`, `NEBULA_MANAGER_API_TOKEN`, `NEBULA_MANAGER_TOKEN_EXPIRES_AT`, `ALLOW_ENV_EDIT`, `ALLOW_SHUTDOWN`, `ALLOW_DEPLOY`, `ALLOW_NETWORKS` |

```bash
curl "http://127.0.0.1:3000/api/env/get?key=NEBULA_MANAGER_API_TOKEN"
```

**Response:** `{"is_set": true}` or `{"is_set": false}`
</details>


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
</details>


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


</details>

<details id="post-apibackupcreate">
<summary>POST `/api/backup/create`</summary>

Create backup: a consistent SQLite `nebula.db` snapshot (backup API, WAL-safe) + `output/` as **tar.gz file** (the YAML config is NOT in the archive — it is not stored on disk).

**Response:**

| Header | Value |
|--------|-------|
| `Content-Type` | `application/gzip` |
| `Content-Disposition` | `attachment; filename="nebula-backup-YYYYMMDD-HHMMSS.tar.gz"` |

```bash
curl -o backup.tar.gz -X POST http://127.0.0.1:3000/api/backup/create
```

</details>


<details id="get-apiansible-inventory">
<summary>GET `/api/ansible-inventory`</summary>

Get Ansible dynamic inventory as JSON.

```bash
curl http://127.0.0.1:3000/api/ansible-inventory
```

**Response:**
```json
{
  "_meta": {"hostvars": {...}},
  "Nebula": {"hosts": [...], "vars": {...}},
  "all": {"children": ["Nebula"]}
}
```

**Response `404`:** `{"detail": "Network config not found"}`
</details>


<details id="get-apiansible-inventorydownload">
<summary>GET `/api/ansible-inventory/download`</summary>

Download Ansible inventory as `ansible_inventory.json` file.

**Response headers:**

| Header | Value |
|--------|-------|
| `Content-Type` | `application/json` |
| `Content-Disposition` | `attachment; filename="ansible_inventory.json"` |

```bash
curl -o ansible_inventory.json http://127.0.0.1:3000/api/ansible-inventory/download
```
**Response `404`:** `{"detail": "Network config not found"}`


</details>

<details id="post-apishutdown">
<summary>POST `/api/shutdown`</summary>

Stop the server.

```bash
curl -X POST http://127.0.0.1:3000/api/shutdown
```

**Response:** `{"ok": true, "message": "Shutting down..."}`
**Response `403` (если ALLOW_SHUTDOWN=false):** `{"detail": "Shutdown is disabled. Set ALLOW_SHUTDOWN=true in .env"}`

</details>

<details id="get-apishutdown-status">
<summary>GET `/api/shutdown-status`</summary>

Check if shutdown button should be visible (reads `ALLOW_SHUTDOWN` from `.env`).

```bash
curl http://127.0.0.1:3000/api/shutdown-status
```

**Response:** `{"allow_shutdown": true}` or `{"allow_shutdown": false}`

</details>

<details id="get-apiflags-status">
<summary>GET `/api/flags-status`</summary>

State of the optional toolbar buttons: reads `ALLOW_DEPLOY` and `ALLOW_NETWORKS` from `.env` (both default to `false`). Accessible to any authenticated role (not server-only).

```bash
curl http://127.0.0.1:3000/api/flags-status
```

**Response:** `{"allow_deploy": true, "allow_networks": true}`

- `ALLOW_DEPLOY=false` → `POST /api/deploy/push` (bulk deploy) = 403; the Deploy button is hidden in the UI. Individual `POST /api/deploy/deploy-single` is NOT gated.
- `ALLOW_NETWORKS=false` → `POST /api/networks` (create network) = 403; the Networks button is hidden in the UI. `DELETE /api/networks/{name}` is NOT gated.

</details>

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

<details id="get-apitokens">
<summary>GET `/api/tokens`</summary>

List of network admin tokens (super-admin only). Plaintext tokens are never stored or returned — only sha256 hashes.

```bash
curl -H "X-API-Token: <super-token>" http://127.0.0.1:3000/api/tokens
```

**Response:**
```json
{"tokens": [{"hash8": "a1b2c3d4", "network": "office", "expires_at": 1767000000, "created": 1764400000}]}
```

**Response `403`:** `{"detail": "super-admin required"}` (request from a network admin)

</details>

<details id="post-apitokens">
<summary>POST `/api/tokens`</summary>

Issue a token for a network admin (super-admin only). The plaintext token is returned ONCE — in this response; only its sha256 hash is stored (the `tokens` table in `nebula.db`).

```bash
curl -X POST -H "X-API-Token: <super-token>" -H "Content-Type: application/json" \
  -d '{"network": "office", "ttl_days": 30}' \
  http://127.0.0.1:3000/api/tokens
```

**Response:**
```json
{"network": "office", "note": "shown once — save it now", "token": "***"}
```

Network name: `[a-zA-Z0-9_-]+`, 1-15 chars (IFNAMSIZ=16 limit). `ttl_days`: 1-3650 (default 30).

**Important:** the `default` network belongs to the super-admin; admin tokens are issued only for named networks. A request with `network: "default"` → `400`. Legacy tokens bound to `default` are rejected at authentication (`401`).

**Response `400`:** invalid network name, `ttl_days`, or `network: "default"`.
**Response `403`:** `{"detail": "super-admin required"}`.

</details>

<details id="delete-apitokenshash8">
<summary>DELETE `/api/tokens/{hash8}`</summary>

Revoke a token by its 8-char sha256 hash prefix (super-admin only).

```bash
curl -X DELETE -H "X-API-Token: <super-token>" http://127.0.0.1:3000/api/tokens/a1b2c3d4
```

**Response:** `{"ok": true}`
**Response `404`:** `{"detail": "token not found"}` (hash not found or ambiguous)

</details>

<details id="get-apinetworks">
<summary>GET `/api/networks`</summary>

List of networks. Super-admin sees all (all networks in `nebula.db`); a network admin sees only their own.

```bash
curl -H "X-API-Token: <token>" http://127.0.0.1:3000/api/networks
```

**Response:**
```json
{"role": "super", "networks": ["default", "office", "guest"], "net_names": {"default": "nebula-net", "office": "MyOffice", "guest": "guest"}, "blocked": ["office"]}
```

`net_names` — display name of each network (`net-name` from its config; fallback — internal name). The UI network-switch buttons show exactly this name. `blocked` — list of blocked networks (`blocked` flag in the network config; set by the super-admin via `POST /api/networks/{name}/block`).

</details>

<details id="post-apinetworks">
<summary>POST `/api/networks`</summary>

Create a network: a row in `nebula.db` (unique name `[a-zA-Z0-9_-]+`). Right at creation the scaffold is generated: the CA + lighthouse certificate and `config.yaml` land in `output/<net-name>/` — no separate Generate press needed.

```bash
curl -X POST -H "X-API-Token: <token>" -H "Content-Type: application/json" \
  -d '{"name": "office"}' http://127.0.0.1:3000/api/networks
```

**Response:** `{"ok": true, "name": "office", "scaffold": {"lighthouses": ["office"], "hosts": [], "errors": []}}`

- Duplicate network → `409`; name `default` → `409` (reserved).
- A network admin can create only the network bound to their token (otherwise `403`).
- **A scaffold generation failure does NOT roll back creation:** the network is written to `nebula.db`, the response carries `scaffold: {"error": "..."}` — retry generation via Generate.
- **Response `403` (if `ALLOW_NETWORKS=false` in `.env`):** `{"detail": "Network creation is disabled. Set ALLOW_NETWORKS=true in .env"}` — network creation is optional; `DELETE /api/networks/{name}` is NOT gated by this flag.

</details>

<details id="delete-apinetworksname">
<summary>DELETE `/api/networks/{name}`</summary>

Delete a network (super-admin only): the row in `nebula.db` (nodes/links — FK cascade) + the `output/<name>/` directory. The `default` network cannot be deleted (`409`). Tokens bound to the network are purged (the `tokens` table in `nebula.db`) — count in the response.

```bash
curl -X DELETE -H "X-API-Token: <super-token>" http://127.0.0.1:3000/api/networks/office
```

**Response:** `{"ok": true, "name": "office", "tokens_purged": 1}` · **404:** network not found · **403:** not super-admin

</details>

<details id="post-apinetworksnameblock">
<summary>POST `/api/networks/{name}/block`</summary>

Block an admin network (super-admin only): stop the lighthouse's service `nebula-<lighthouse-node-name>.service` ON THE NETWORK'S LIGHTHOUSE — nodes lose connectivity — and set the `blocked` flag in the network config (DB; survives restart).

The service is controlled on the lighthouse: via ssh (when the lighthouse `ssh_target` is set) or LOCALLY (lighthouse = the manager machine). The `default` network cannot be blocked (409).

```bash
curl -X POST -H "X-API-Token: <super-token>" http://127.0.0.1:3000/api/networks/office/block
```

**Response `200 OK`:** `{"ok": true, "name": "office", "blocked": true, "service": "stopped"}` — `service: "absent"` when the unit is not found (the network was not running anyway — the block is achieved).
**Errors:** **403** not super-admin · **404** network not found · **409** the `default` network · **502** the service command failed (the flag is NOT set).

Unblock: `POST /api/networks/{name}/unblock`. Network deletion is unchanged: `DELETE /api/networks/{name}`.

</details>

<details id="post-apinetworksnameunblock">
<summary>POST `/api/networks/{name}/unblock`</summary>

Unblock a network (super-admin only): start the lighthouse's service `nebula-<lighthouse-node-name>.service` on its lighthouse (via ssh or locally — see block) and clear the `blocked` flag.

```bash
curl -X POST -H "X-API-Token: <super-token>" http://127.0.0.1:3000/api/networks/office/unblock
```

**Response `200 OK`:** `{"ok": true, "name": "office", "blocked": false, "service": "started"}`
**Errors:** **403** not super-admin · **404** network not found · **409** the `default` network OR the service unit is not found (the network is not deployed — deploy it first) · **502** the service command failed.

</details>

<details id="get-apisettings">
<summary>GET `/api/settings`</summary>

Global super-admin settings (key-value in `nebula.db`, the `settings` table) + the list of available lighthouses — lighthouse nodes in the super-admin network (`default`). Super-admin access only.

```bash
curl -H "X-API-Token: <super-token>" http://127.0.0.1:3000/api/settings
```

**Response `200 OK`:**
```json
{
  "new_net_lighthouse": "lh-2",
  "ping_interval": "30000",
  "lighthouses": [
    {"name": "RU", "public_ip": "203.0.113.10"},
    {"name": "lh-2", "public_ip": "203.0.113.11"}
  ]
}
```

`new_net_lighthouse` — the name of the lighthouse in the super-admin network on which NEW networks are created (empty string — the setting is unset, new networks get auto-derivation). EXISTING networks are NOT re-bound: the setting takes effect only at network creation.

`ping_interval` — node ping interval in milliseconds (5000-300000, default 30000 = 30 sec).

**Response `403`:** `{"detail": "super-admin required"}` (network admin)

</details>

<details id="post-apisettings">
<summary>POST `/api/settings`</summary>

Update global settings (super-admin only). Body: `{"new_net_lighthouse": "<lighthouse name>", "ping_interval": "<number>"}` — an empty string resets the setting (new networks go back to auto-derivation; ping_interval — to default 30000). The lighthouse name must exist in the `lighthouse` section of the `default` network — otherwise 400. `ping_interval` — number 5000-300000 ms, otherwise 400.

```bash
curl -X POST -H "X-API-Token: <super-token>" -H "Content-Type: application/json" \
  -d '{"new_net_lighthouse": "lh-2", "ping_interval": "45000"}' http://127.0.0.1:3000/api/settings
```

**Response `200 OK`:** `{"ok": true, "new_net_lighthouse": "lh-2", "ping_interval": "45000"}` · **400:** lighthouse not found in the super-admin network or ping_interval out of range 5000-300000 · **403:** not super-admin

On network creation (`POST /api/networks`) the new network's placeholder lighthouse takes `public_ip`/`ssh_target` from the selected lighthouse; the network config records `bound_lighthouse` (which lighthouse the network is bound to).

</details>

<details id="get-apiping">
<summary>GET `/api/ping`</summary>

Pings all IPv4 addresses from node cards (nebula ipv4, public, local) via the `fast_ping` binary in the project root. The binary is built by the installer (`install.sh`) from `fast_ping.c`.

```bash
curl http://127.0.0.1:3000/api/ping
```

**Response:**
```json
{"results": {"192.168.10.105": "up", "203.0.113.10": "down"}}
```

`up` — address reachable (ONLINE), `down` — unreachable (OFFLINE/ERROR). Empty object — no addresses in config or fast_ping not built.

**Response `503`:** `{"detail": "fast_ping not built — run install.sh"}` (binary missing)

Total fast_ping call timeout is 5 seconds; on expiry returns `{"results": {}, "error": "fast_ping timeout"}`.

</details>

---
<details id="get-node-system-info">
<summary>GET `/api/node/{name}/system-info`</summary>

SSH-based node OS detection: OS version, architecture, init system, root access.

```bash
curl -H "X-API-Token: <token>" http://127.0.0.1:3000/api/node/my-node/system-info
```

**Response `200 OK`:**
```json
{
  "os": "Ubuntu 24.04.1 LTS",
  "arch": "x86_64",
  "init_system": "systemd",
  "supported": true,
  "has_root": true,
  "warnings": []
}
```

**Fields:**
- `os` — OS version from `/etc/os-release` (PRETTY_NAME) or `uname -s`
- `arch` — CPU architecture (`uname -m`)
- `init_system` — `systemd` | `openwrt` | `unknown`
- `supported` — whether deployment is supported (`systemd` or `openwrt`)
- `has_root` — root access available (`id -u == 0`)
- `warnings` — warnings (empty array if all ok)

**Response `404`:** node not found or network config not loaded  
**Response `200` with `{"error": "..."}`:** node has no `ssh_target` or SSH error

</details>

---
