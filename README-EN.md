# nebula-manager

Visual topology editor and deployment manager for [Nebula VPN](https://github.com/slackhq/nebula).

🌐 **Language:** [Русский](README.md) | English

[![CI](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![ruff](https://img.shields.io/badge/lint-ruff-ff69b4.svg)](https://github.com/astral-sh/ruff)

<table>
  <tr>
    <td align="center"><b>Topology Map</b><br><img src="screenshots/topology-map.png" width="420"></td>
    <td align="center"><b>Node Editor</b><br><img src="screenshots/node-editor.png" width="420"></td>
  </tr>
</table>

> **Topology Editor** — visual editor for Nebula network with 100000×100000px canvas, draggable nodes and connections.
> **Deploy** — config/cert generation and automatic deployment to remote hosts.

## Table of Contents

- [Pipeline](#pipeline)
- [Features](#features)
- [Installation](#installation)
- [Running](#running)
- [Docker](#docker)
- [Authentication](#authentication)
- [Usage](#usage)
- [REST API](#rest-api)
- [Project Structure](#project-structure)
- [Tests](#tests)
- [License](#license)

## Pipeline

```mermaid
flowchart LR
    A[Web Topology Editor] -->|POST /api/map/import| B[config-nebula.yaml]
    B --> C{Validator & Generator}
    C -->|nebula-cert| D[CA + Node Certs]
    C -->|Templates| E[Node Configs + systemd]
    D & E -->|SSH / Dry-run| F[Remote Nebula Hosts]
```

## Features

### Topology Editor
- 100000×100000px canvas, pannable and zoomable
- Nodes draggable to negative coordinates
- Connections with **auto-closest edge/corner** selection (9 connection points)
- Dynamic card sizing (reads DOM `offsetWidth/Height`)
- Node CRUD (servers, routers, PCs, phones, etc.)
- Link CRUD (physical, WiFi, virtual, **cellular**)
- **Link labels:** two separate fields — source label and target label
- Edit button on link line on hover
- Minimap for navigation
- **Node names:** ASCII-only (a-z, A-Z, 0-9, -, _)
- **Physical devices** (printer/phone/storage): "IP only" badge, no deploy
- **Internet Cloud** (type "Internet"): draggable cloud card with rename, delete, and 9 connection points

### Nebula Config & Deploy
- Generate `config-nebula.yaml` from map
- Config validation (CIDR, port, ssh_target, blocklist)
- CA certificate generation **with optional key encryption** (v2)
- Host certificate generation (node.crt/node.key)
- SSH config deployment: fire-and-forget — the manager creates a private staging dir `/tmp/nebula-stage-<node>/` (0700) on the node, puts the archive+script into it and launches it detached (the dir is not deleted, it is overwritten on every deploy); the node itself detects arch and installs nebula v1.12.0 binaries; it checks binary versions (`nebula -version`) and skips the download when the right version is already installed
- systemd service creation (`nebula-<network-name>.service`; the default network gets `nebula-default.service`)
- Config auto-backup before writes
- Deploy to all nodes (`POST /api/deploy`) or single node
- Remove Nebula from node (`POST /api/deploy/remove`): stop → rm binaries/files/service → daemon-reload
- Ansible dynamic inventory
- Relay servers (nebula-IP)
- CA key delivery via file (`in_pub` — path to `.pub`/`.pem` file, passed to `nebula-cert sign -in-pub`)
- Auto-pack `output/<node>/<node>.tar.gz` for all nodes (config + ca.crt + certs; + `deploy.sh` only for nodes without SSH target)
- Dry-run deploy (`POST /api/deploy/dry-run`) and Push (`POST /api/deploy/push`)
- Deploy single node (`POST /api/deploy/deploy-single`)
- **Advertised Routes (unsafe_routes):** node modal field — CIDR list of subnets behind the gateway node. The generator automatically: inserts them into `tun.unsafe_routes` of ALL other nodes' configs (via = gateway nebula-IP), adds `-unsafe-networks` to the gateway certificate and `local_cidr` firewall rules (required since Nebula v1.10.0)

### Gateway node: what happens automatically on deploy
When deploying a node with Advertised Routes filled in, **full OS configuration happens with zero manual steps** (`gateway-setup.sh`, packed into the node archive, run from `deploy.sh` step 6.5 as root):
1. **IP forwarding:** `net.ipv4.ip_forward=1` immediately + persistence via `/etc/sysctl.d/99-nebula-gateway.conf`
2. **Firewall manager auto-detection ON THE TARGET NODE** (order: ufw → firewalld → nftables → iptables → warning): the script detects what is installed on the node and applies rules for that variant:
   - **ufw:** `ufw route allow in on <dev> out on <wan> from <overlay> to <CIDR>` + `ufw reload`
   - **firewalld (RHEL family):** detected via `systemctl is-active firewalld`; rules use the native `firewall-cmd --direct --passthrough` (MASQUERADE + FORWARD ACCEPT + conntrack established) — stored in firewalld config and survive `firewall-cmd --reload`, no conflict with raw `nft -f`
   - **nftables:** declarative `/etc/nftables-nebula.conf` (table `nebula_routing`: nat postrouting masquerade + filter forward accept) → `nft -f`
   - **iptables:** `-t nat POSTROUTING MASQUERADE` + `FORWARD` conntrack/accept rules
3. **WAN interface auto-detected** (node's default route)
4. **Idempotency:** re-deploy does not duplicate rules (`ufw status` / `iptables -C` checks / nft table flush+rewrite)
5. **Persistence:** systemd oneshot unit `nebula-gateway-os.service` (self-install to `/usr/local/sbin/nebula-gateway-os.sh`) — rules survive reboot

Limitations: OS automation is IPv4-only (v6 unsafe_routes work at the nebula level, v6 OS forwarding is configured separately); subnet→overlay direction (subnet device initiates connection into overlay) requires additional rules on subnet devices — out of scope.

### Nodes without SSH target: archive = full automation

Nodes without `ssh_target` (cannot be deployed over SSH) get `deploy.sh` in their archive — the **"unpack → `sudo bash deploy.sh` → forget"** scenario. The script:
- detects the launch mode automatically: **manual** (files next to the script — user unpacked the archive) or **push** (archive in the private staging dir `/tmp/nebula-stage-<node>/` — scp'ed by the manager); running as an unprivileged user gives a clear "run as root" error;
- detects the node architecture (`uname -m`) and downloads nebula v1.12.0 binaries (skips download if the required version is already installed);
- installs config into `/etc/nebula-<network-name>/` (path derived from the network name; identical for all nodes of a network), creates and enables `nebula-<network-name>.service`;
- if the node is a gateway (advertised_routes filled in), runs `gateway-setup.sh`: ip_forward + firewall (ufw/firewalld/nftables/iptables — auto-detected on the node) + persistence via `nebula-gateway-os.service`.

### Security
- **API token:** `NEBULA_MANAGER_API_TOKEN` env → Bearer/X-API-Token
- **File permissions:** `output/` → 0700, `*.key` → 0600, configs → 0644
- **CA encryption:** `NEBULA_CA_PASSPHRASE` env or `passphrase` in request body → `nebula-cert ca -encrypt`
- **Config backup:** auto-backup before writes, auto-restore on startup
- **Security flags:** `ALLOW_ENV_EDIT=false` — disable POST `/api/env/set` (SSH only); `ALLOW_SHUTDOWN=false` — disable POST `/api/shutdown` (SSH only)
- **Optional toolbar buttons:** `ALLOW_DEPLOY=false` — disable bulk deploy POST `/api/deploy/push` (Deploy button hidden; individual deploy from a node card is NOT gated); `ALLOW_NETWORKS=false` — disable network creation POST `/api/networks` (Networks button hidden; network deletion is NOT gated). Both default to `true`. State: GET `/api/flags-status`.

#### Group-based access control (ACL)

The generator builds `firewall.inbound` for each node's config from its Groups (Groups field in the UI):

| Node role | Inbound rules |
|-----------|------------------|
| Regular node (groups: `home`) | any port from peers with group `home` + from group `admin` |
| Admin node (groups contains `admin`) | any port from peers with its groups (`admin`, …) |
| Lighthouse | any port only from group `admin`; from everyone else — only 80/443 tcp |

- **Admin** = a node whose Groups contain `admin`. It has access to all nodes in the network (any port); inbound to it is allowed only from peers with its permitted groups.
- **Regular↔regular** access requires at least one shared group (any port). Nodes with disjoint groups are isolated (Nebula firewall: default deny).
- **Lighthouse:** SSH (22) is admin-only; HTTP/HTTPS (80/443) is open to all network nodes; other ports are closed to everyone except admin.
- **Outbound is not filtered** (allow-any) — access control happens on the receiving side.
- ⚠️ **Breaking change:** before ACL was enabled, inbound was allow-all on every node. After deploying the new configs, connections between nodes without shared groups will stop working.
- Default: a node without groups gets its certificate signed with group `home` — all groupless nodes see each other. Set explicit unique groups for isolation.

### Multiple Networks and Roles (multi-network + RBAC)

The manager supports multiple independent Nebula overlay networks. Each network is isolated: its own master config, tokens, CA, and output artifacts directory.

**Single lighthouse:** there is ONE lighthouse — the machine running this application. The lighthouse public IP and ssh host are identical across all networks; lighthouses of different networks differ only in nebula IP and port (set by the super-admin). The deploy folder for a new network's config on the lighthouse is `/etc/nebula-<network-name>`; the lighthouse `ssh_target` is not modifiable by a network admin.

**Unique network ports:** each network's lighthouse listen port is unique — two networks on one machine cannot share one UDP port (`bind: address already in use`). The super-admin network (default) keeps port 4242; every new network automatically gets the first free port (4243, 4244, …); manual ports are respected. Duplicate ports across existing networks are migrated automatically at server start (idempotent, backup `networks/<name>.yaml.bak`). Each network's systemd service is named `nebula-<network-name>.service`; the legacy `nebula.service` unit is removed by the deploy.sh migration on the next deploy.

**HARD BAN on overlay-subnet overlap + unique names:** overlay subnets of DIFFERENT networks on one lighthouse must not overlap — identical subnets on different TUN interfaces (`nebula-<network-name>.service`) cause a kernel routing-table conflict. Checked at `POST /api/networks` (creation) and on ANY config save (single write point `save_validated_config`: save_config, import_config, import_map) — `ipaddress.ip_network.overlaps()` between `base_ipv4`/`base_ipv6`/`nebula_ip` of all nodes of the new/saved network and all OTHER networks; overlap → 400 with «HARD BAN: overlay-subnet overlap — <my subnet> ↔ network '<name>': <their subnet>» and a recommendation to choose a different subnet. `0.0.0.0`/`::` (the «address unassigned» fallback, no anchor) does not count as an overlay subnet. Network names are unique CASE-INSENSITIVELY: a duplicate (`office` and `OFFICE`) → 409.
- **Hard ban on duplicate ip_suffix:** `ip_suffix` is unique within a network — two nodes with the same suffix get the same nebula IP (base+suffix), breaking overlay routing. Checked at the single validation point (`ConfigValidator.validate`, covers `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`): a duplicate → 400 «ip_suffix=N already used by node 'X'». UI: the IP Suffix field in the node creation form is prefilled with max(existing)+1; entering a taken suffix or overflowing 1-254 blocks the save with an error.
- **Mandatory IP by node type class + duplicate local IP ban:** every node must carry an IP of its class: local class (router/switch/firewall/ap/other/printer/storage) → `ip_local`; nebula class (server/pc/phone + legacy/unknown type) → `nebula_ip`; internet has no IP at all. Duplicate `ip_local` within a network is banned. Checked at the single validation point (covers `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`): a violation → 400. UI: errors are shown INSIDE the node modal (the toolbar is covered by its overlay); an empty IP Suffix field is auto-filled with max(existing)+1 on save; with type internet the IP fields are hidden. Existing configs are not migrated — the rule fires on the next save of a network.

**dev = <net-name>:** the TUN interface name (tun.dev) = the network's DISPLAY name (net-name), WITHOUT the `nebula-` prefix. The default network has net-name = `nebula-net` → dev = `nebula-net` (NOT `nebula-default`); for net-x/net-y the net-name equals the internal name → dev = `net-x`/`net-y`. The network name is limited to 15 characters at creation (IFNAMSIZ=16: the Linux kernel limits TUN interface names to 15 characters, and tun.dev = <net-name> = the network name); a longer name is rejected with 400. Dev names of existing networks are migrated automatically at server start (idempotent); POST /api/config forces dev on the server.

**Storage:**
- Network `default` — the existing `config-nebula.yaml` in the project root (original + `.bak` + `.config-protected` untouched).
- Each new network — `networks/<network-name>.yaml` (directory 0700, gitignored). Network name = file name: `[a-zA-Z0-9_-]+`, 1–15 chars (IFNAMSIZ=16 limit, see «dev = <net-name>» above); the name `ca` is reserved.
- Network tokens — `tokens.yaml` (0600, gitignored): only sha256 hashes are stored; the plaintext token is shown ONCE in the issuance response.

**Output artifacts:**
- Network `default` — flat layout `output/<node>/` (live data is not migrated).
- Named network — `output/<network-name>/<node>/` + its own CA at `output/<network-name>/ca/`.

**Roles:**
- **Super-admin** (global `NEBULA_MANAGER_API_TOKEN`): sees all networks; the UI shows the network tab bar and the «Networks» button (create/delete networks, issue/revoke network tokens).
- **Network admin** (token issued via `POST /api/tokens`): sees only their network; tabs hidden; lighthouse is read-only.

**Network-admin restrictions (enforced on the backend; UI hiding is cosmetic only):**
- Admin tokens are issued ONLY for named networks: `POST /api/tokens` with network `default` → 400; a token bound to `default` (legacy entry in `tokens.yaml`) is rejected at authentication → 401. The `default` network belongs to the super-admin; there is no admin token for it.
- The master config `lighthouse` section is ALWAYS taken from storage: `POST /api/config`, `POST /api/config/import`, `POST /api/map/import` ignore the admin's payload `lighthouse`.
- `POST /api/deploy/deploy-single` and `POST /api/deploy/remove` for a lighthouse node → 403; `POST /api/deploy/push` and dry-run skip lighthouses with reason `lighthouse — super-admin only`.
- `GET /api/config/export-node/{lighthouse}` → 403; generation does not touch the lighthouse.
- Server endpoints (`/api/env/set`, `/api/tokens`, `/api/backup/*`, `/api/ansible-inventory*`, `/api/shutdown`, `/api/auth/rotate`) → 403.

**API scoping:** any network endpoint is available with the prefix `/api/net/<network-name>/...` (e.g. `/api/net/office/config`). The middleware rewrites the path and puts the network into a ContextVar — sync and async handlers see it identically. Foreign network for an admin → 403, invalid name → 400.

**Docker:** volumes `./networks:/app/networks` and `./tokens.yaml:/app/tokens.yaml` are mounted in `docker-compose.yml`; recreating the container without these mounts loses network data and tokens.

### UI
- CA certificate expiry display in toolbar (date, days remaining, color coding)
- Separate Lighthouse and Relay checkboxes per node
- Relay servers auto-computed from nodes with relay flag
- Edit/Delete buttons on node cards (hover)
- Edit button on link line (hover)
- Two link labels — one at each end of the line
- Cellular link type — 4th type (yellow line)
- Link line style follows node online status: both endpoints online — solid line, any endpoint offline — dashed (refreshed every 60s via `GET /api/ping`; link type affects color only)
- 9 connection points per card (4 edges + 4 corners)
- Deploy/remove logging to server console (print+flush)
- Archive download button (S) on node cards without SSH target (the archive contains `deploy.sh`: unpack → `sudo bash deploy.sh` → forget)
- D/R buttons hidden on node cards without SSH target (except the local node — the machine running the manager; detected automatically by its IPv4)
- Tooltip with all node IPs on card hover (nebula v4, nebula v6, public, local)
- Node ping every minute via fast_ping: reachable IPv4 addresses highlighted green (`GET /api/ping`)

### Configuration
- **Host/Port:** `NEBULA_MANAGER_HOST` / `NEBULA_MANAGER_PORT` from `.env` (no hardcoded values)
- **Auto-install:** `install.sh` — Python, pip, venv, .env, token, fast_ping build (gcc + -lm)
- **Run:** `run.sh` — source .env + activate venv + uvicorn
- **Template:** `.env.example` — all variables with defaults
- **server_config.py:** `get_host()`, `get_port()` — read .env
- **Two-level write locking:** config writes are atomic (tmp + fsync + rename); concurrent writes are serialized by a threading lock (threads of one uvicorn process) AND fcntl.flock(LOCK_EX) on `.write.lock` (separate processes — safe with `--workers > 1` and when two instances run at once; the kernel releases the lock when a process dies). Without fcntl (Windows) / on read-only fs — best-effort degradation with a stderr warning.

## Installation

```bash
# Auto-installer (recommended)
chmod +x install.sh
./install.sh

# Or manual
pip install -e .
cp .env.example .env
# Fill .env, then:
./run.sh
```

## Running

```bash
# Via run.sh (recommended)
./run.sh

# Or manual
python main.py

# Production
uvicorn main:app --host "$NEBULA_MANAGER_HOST" --port "$NEBULA_MANAGER_PORT"
```

Server on `http://$NEBULA_MANAGER_HOST:$NEBULA_MANAGER_PORT` (default `127.0.0.1:3000`).

## Configuration (.env)

`.env` file in project root:

| Variable | Default | Description |
|----------|---------|-------------|
| `NEBULA_MANAGER_HOST` | `127.0.0.1` | Server bind address |
| `NEBULA_MANAGER_PORT` | `3000` | Server port |
| `NEBULA_MANAGER_DATA_DIR` | project root | Directory for mutable state (config-nebula.yaml, tokens.yaml, .env, networks/, .write.lock). In Docker mount directories only: `./data:/app/data` + this env → `/app/data` |
| `NEBULA_MANAGER_API_TOKEN` | (empty) | API token (auto-generated on first run) |
| `NEBULA_CA_PASSPHRASE` | (empty) | CA certificate passphrase |
| `ALLOW_ENV_EDIT` | `false` | Allow POST `/api/env/set` |
| `ALLOW_SHUTDOWN` | `false` | Allow POST `/api/shutdown` |
| `ALLOW_DEPLOY` | `true` | Allow bulk deploy POST `/api/deploy/push` (Deploy button) |
| `ALLOW_NETWORKS` | `true` | Allow network creation POST `/api/networks` (Networks button) |

Template: `.env.example`

## Docker

### Quick Start

```bash
docker compose up -d
```

### Build

```bash
docker compose build
```

### Volume Mounts

Mount **directories only** — single-file bind mounts break atomic writes: `os.replace` over a mount point gives EBUSY «Device or resource busy» (the kernel forbids rename over a mount point). All mutable network state lives in `./data/`:

| Volume | Purpose |
|--------|---------|
| `./data/` | All mutable state: `config-nebula.yaml`, `tokens.yaml`, `.env`, `networks/`, `.write.lock` (mounted as a whole directory → rename is atomic) |
| `output/` | Certificates + generated configs (0700) |
| `for-all/` | Nebula binaries |

The state directory is set via the `NEBULA_MANAGER_DATA_DIR` env (compose already sets `/app/data`; default is the project root, native runs are unaffected). Migration from the old layout (state in the project root): `mkdir -p data && mv config-nebula.yaml tokens.yaml .env networks data/`.

### Without docker-compose

```bash
docker build --build-arg TARGETARCH=amd64 --build-arg NEBULA_MANAGER_PORT=3000 -t nebula-manager .
docker run -p 3000:3000 \
  -v $(pwd)/data:/app/data \
  -v $(pwd)/output:/app/output \
  -v $(pwd)/for-all:/app/for-all \
  -e NEBULA_MANAGER_DATA_DIR=/app/data \
  -e NEBULA_MANAGER_API_TOKEN=\$NEBULA_MANAGER_API_TOKEN \
  -e NEBULA_MANAGER_HOST=\$NEBULA_MANAGER_HOST \
  -e NEBULA_MANAGER_PORT=\$NEBULA_MANAGER_PORT \
  nebula-manager
```

### SSH Keys for Deploy

For `POST /api/deploy` the container needs SSH keys. OpenSSH looks for keys in `$HOME/.ssh/` — HOME is set to `/app` (user `nebula`), so:

```yaml
# In docker-compose.yml:
volumes:
  - ~/.ssh:/app/.ssh:ro
```

**Important: permissions and UID.** OpenSSH rejects keys if the file owner UID doesn't match the container's UID. Solutions:
- Match UID: `docker run --user $(id -u):$(id -g) ...`
- Or set permissions: `chmod 600 ~/.ssh/id_*` and `chmod 700 ~/.ssh`

The container will automatically pick up `~/.ssh/id_ed25519` / `~/.ssh/id_rsa`.
Host keys for new servers are written to `/tmp/nebula_known_hosts` (not the read-only volume).

## Authentication

**Default — enabled.** On first run, if `NEBULA_MANAGER_API_TOKEN` is not set — a random token is auto-generated with 30-day expiry, written to `.env` (0600 permissions).

To configure manually — on the server:
```bash
# Via script (auto-restarts the server):
./enable-auth.sh --enable "my-secret-token"

# Or manually (token written to .env):
export NEBULA_MANAGER_API_TOKEN="my-secret-token"
```

Check status: `./enable-auth.sh --status`

After that, a token modal will appear in the browser on login — enter the same token.

Renew: `./enable-auth.sh --rotate`

## Usage

> **Order:** first node → export → other nodes → auto.

### Step 1: First Node (Lighthouse)

Click `+ Node` → fill:

1. **Name** → `mh`
2. **Type** → `Server`
3. **Nebula Port** → `1194`
4. **IP Suffix** → `101` (required! validator requires 1-254)
5. **Public IP** → `85.140.x.x` (if available — needed for lighthouse/relay static_hosts; the validator does not require it)
6. **Groups** → `home,ssh,ssh_lan`
7. **Lighthouse** → ✓
8. **Relay** → ✓
9. **SSH target** → `root@85.140.x.x`
10. **Description** → (optional)

**DO NOT fill:** Nebula IP, IPv6 Nebula, Base IPv4, Base IPv6, Local IP, IP Suffix (auto), IPv4, IPv6, Network.
**DO NOT check:** Use relays (a relay node doesn't need relay itself).

Click `Save`.

> **Note:** config-nebula.yaml is created automatically when saving the first node.

### Step 2: Other nodes (auto-fill)

Click `+ Node` → fill:

1. **Name** → `fl-hysteria`
2. **Public IP** → `85.140.y.y` (if available — not all nodes have a public IP)
3. **SSH target** → `root@85.140.y.y` (optional but recommended)
4. **Lighthouse** → ✓ (if also lighthouse)
5. **Relay** → ✓ (if relay)

**Auto from config-nebula.yaml:**

| Auto | From |
|------|------|
| Base IPv4 | from lighthouse |
| Base IPv6 | from lighthouse |
| IP Suffix | suffix_lh + 1 |
| Nebula IP | Base IPv4 + Suffix |
| IPv6 Nebula | Base IPv6 + Suffix |
| Nebula Port | lighthouse port |

### 2. Export to config-nebula.yaml
```bash
curl -X POST http://127.0.0.1:3000/api/map/import \
  -H 'Content-Type: application/json' \
  -d '{"nodes": [...], "links": [...]}'
```

### 3. Generate configs
```bash
curl -X POST http://127.0.0.1:3000/api/config/generate
```

### 4. Generate CA with encryption
```bash
# Passphrase via ENV only (never in YAML!)
export NEBULA_CA_PASSPHRASE="my-secret"
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca
```

Result: `{"ok": true, "ca_dir": "...", "encrypted": true}`

### 5. Deploy

#### Deploy to all nodes
```bash
# Dry-run
curl -X POST http://127.0.0.1:3000/api/deploy/dry-run

# Push
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

#### Remove Nebula from a node
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/remove \
  -H 'Content-Type: application/json' \
  -d '{"node": "FL-hysteria"}'
```

### 6. Ansible inventory
```bash
curl http://127.0.0.1:3000/api/ansible-inventory
```

## REST API

[Detailed Russian documentation](docs/api/README.md) | [English documentation](docs/api/README-EN.md)

### Summary table

| # | Method | Endpoint | Description |
|---|--------|----------|-------------|
| 1 | GET | `/api/config` | Get master config |
| 2 | POST | `/api/config` | Save master config |
| 3 | POST | `/api/config/validate` | Validate config |
| 4 | GET | `/api/config/template` | Get config template |
| 5 | POST | `/api/config/generate` | Generate configs + certs + tar.gz (packed_no_ssh) |
| 6 | GET | `/api/config/export` | Download config-nebula.yaml |
| 7 | GET | `/api/config/export-node/{node_name}` | Download node tar.gz archive |
| 8 | POST | `/api/config/import` | Upload config-nebula.yaml |
| 9 | POST | `/api/certs/generate-ca` | Generate CA |
| 10 | POST | `/api/certs/generate-host-certs` | Generate host certs |
| 11 | GET | `/api/certs/status` | Certificate status |
| 12 | GET | `/api/certs/ca-key-status` | CA key encrypted status |
| 13 | GET | `/api/certs/expiring` | Expiring certificates |
| 14 | GET | `/api/certs/download-ca` | Download CA |
| 15 | POST | `/api/deploy/dry-run` | Dry-run deploy |
| 16 | POST | `/api/deploy/push` | Deploy all nodes |
| 17 | POST | `/api/deploy/deploy-single` | Deploy single node |
| 18 | POST | `/api/deploy/remove` | Remove Nebula from node |
| 19 | GET | `/api/map/export` | Topology map (JSON) |
| 20 | POST | `/api/map/import` | Import map → config |
| 21 | GET | `/api/env/get` | Server environment (key in query) |
| 22 | POST | `/api/env/set` | Update env variables |
| 23 | GET | `/api/env/token-status` | API token expiration status |
| 24 | POST | `/api/backup/create` | Create backup |
| 25 | GET | `/api/ansible-inventory` | Node inventory |
| 26 | GET | `/api/ansible-inventory/download` | Download inventory (JSON) |
| 27 | GET | `/api/shutdown-status` | Check shutdown availability |
| 28 | POST | `/api/shutdown` | Shutdown server |
| 29 | POST | `/api/auth/rotate` | Rotate API token (requires valid token) |
| 30 | GET | `/api/ping` | Ping all node IPv4 addresses (fast_ping) |
| 31 | GET | `/api/tokens` | List network tokens (super-admin only) |
| 32 | POST | `/api/tokens` | Issue a network admin token (super-admin only) |
| 33 | DELETE | `/api/tokens/{hash8}` | Revoke a token (super-admin only) |
| 34 | GET | `/api/networks` | List networks (super: all; network admin: own) |
| 35 | POST | `/api/networks` | Create network `networks/<name>.yaml` |
| 36 | DELETE | `/api/networks/{name}` | Delete network (super-admin only) |
| 37 | GET | `/api/flags-status` | Optional toolbar buttons state (ALLOW_DEPLOY/ALLOW_NETWORKS) |

## Project Structure

```
nebula-manager/
├── main.py                    # FastAPI application
├── api/                       # APIRouter modules
│   ├── __init__.py
│   ├── shared.py              # Shared constants and helpers
│   ├── config.py              # Config CRUD + generate + export-node
│   ├── certs.py               # Certificates
│   ├── deploy.py              # Deploy
│   ├── map.py                 # Topology map
│   ├── env.py                 # Environment variables
│   ├── misc.py                # Backup, inventory, shutdown
│   ├── ping.py                # Node ping (fast_ping)
│   ├── tokens.py              # Network admin tokens (super-admin)
│   └── networks.py            # Network registry (CRUD networks/<name>.yaml)
├── config/
│   ├── __init__.py
│   ├── generator.py           # Config template rendering
│   ├── validator.py           # config-nebula.yaml validation
│   ├── inventory.py           # Ansible dynamic inventory
│   ├── deployer.py            # SSH deploy logic
│   ├── security.py            # API auth + file permissions
│   ├── server_config.py       # get_host(), get_port() from .env
│   ├── arch_map.py            # Architecture mapping (binary URLs)
│   ├── ip_allocator.py        # IP address allocator
├── templates/
│   ├── config.yaml            # Nebula config template
│   ├── deploy.sh              # Deploy script template (dual-mode: manual/push)
│   ├── gateway-setup.sh       # Gateway node OS-setup template (ip_forward + firewall)
│   └── nebula.service         # systemd unit template
├── public/                    # Web interface
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_validator.py
│   ├── test_generator.py
│   ├── test_deployer.py
│   ├── test_inventory.py
│   ├── test_ip_allocator.py
│   ├── test_api.py
│   ├── test_api_integration.py
│   ├── test_api_ping.py
│   ├── test_config_mapping.py
│   ├── test_map_local.py
│   ├── test_unsafe_routes.py
│   ├── test_rbac.py
│   ├── test_networks.py
│   ├── test_atomic_writes.py
│   ├── test_docs_hygiene.py
│   ├── test_flags.py
│   ├── test_lighthouse_readonly.py
│   ├── test_output_per_network.py
│   └── test_scoping.py
├── docs/                      # API documentation
├── screenshots/               # README screenshots
├── for-all/                   # nebula/nebula-cert binaries
├── output/                    # Generated configs + certs (0700)
├── config-nebula.yaml         # Master config of the default network (not committed)
├── networks/                  # Extra network configs: networks/<network-name>.yaml (not committed)
├── data/                      # State in the Docker layout (not committed): config/tokens/.env/networks
├── tokens.yaml                # Hashes of network admin tokens (not committed)
├── enable-auth.sh             # API token management
├── install.sh                 # Auto-installer (Python, pip, venv, .env)
├── run.sh                     # Run with source .env + activate venv
├── .env.example               # Configuration template
├── Dockerfile                 # Docker image
├── docker-compose.yml         # Docker Compose
├── .dockerignore              # Docker exclusions
├── .gitignore                 # git exclusions
├── .github/workflows/         # CI (pytest matrix 3.11–3.14) + docker publish
├── pyproject.toml             # deps + ruff + pytest
├── fast_ping.c                # fast_ping source (binary is gitignored)
├── README.md
├── README-EN.md
└── LICENSE
```

## Tests

```bash
pytest tests/ -v
```

## License

MIT License — see [LICENSE](LICENSE).
