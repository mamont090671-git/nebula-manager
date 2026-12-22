# Architecture

🌐 **Language:** [Русский](architecture.md) | English · [README](../README.md)

> Project structure, configuration, security, write locking, Docker.

## Pipeline

```mermaid
flowchart LR
    A[Web Topology Editor] -->|POST /api/map/import| B[(nebula.db — SQLite, source)]
    B --> C{Validator & Generator}
    B -->|GET /api/config/export — rendered on the fly| G[YAML export — no file on disk]
    C -->|nebula-cert| D[CA + Node Certs]
    C -->|Templates| E[Node Configs + systemd]
    D & E -->|SSH / Dry-run| F[Remote Nebula Hosts]
```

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
│   ├── networks.py            # Network registry (CRUD, SQLite)
│   ├── db.py                  # SQLite: connection + PRAGMA + schema init
│   ├── repository.py          # Repository: networks/nodes/links/tokens (CRUD, retry on lock)
│   └── migrations/            # DB SQL schema (001_init.sql)
├── config/
│   ├── __init__.py
│   ├── generator.py           # Config template rendering
│   ├── validator.py           # Network config validation (DB)
│   ├── inventory.py           # Ansible dynamic inventory
│   ├── deployer.py            # SSH deploy logic
│   ├── security.py            # API auth + file permissions
│   ├── server_config.py       # get_host(), get_port() from .env
│   ├── arch_map.py            # Architecture mapping (binary URLs)
│   ├── ip_allocator.py        # IP address allocator
├── templates/
│   ├── config.yaml            # Nebula config template
│   ├── deploy.sh              # Deploy script template (dual-mode: manual/push; contains the systemd unit)
│   └── gateway-setup.sh       # Gateway node OS-setup template (ip_forward + firewall)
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
├── nebula.db                  # SQLite — the single storage for networks/nodes/links/tokens (not committed)
├── data/                      # State in the Docker layout (not committed): nebula.db (+ -wal/-shm), .env, .write.lock
├── tokens.yaml                # Legacy token-hash file — no longer read (tokens live in nebula.db; not committed)
├── enable-auth.sh             # API token management
├── install.sh                 # Auto-installer (Python, pip, venv, .env)
├── run.sh                     # Run with source .env + activate venv
├── .env.example               # Configuration template
├── Dockerfile                 # Docker image
├── docker-compose.yml         # Docker Compose (pull from GHCR)
├── docker-compose.dev.yml     # Docker Compose override (build from source)
├── .dockerignore              # Docker exclusions
├── .gitignore                 # git exclusions
├── .github/workflows/         # CI (pytest matrix 3.11–3.14) + docker publish
├── pyproject.toml             # deps + ruff + pytest
├── fast_ping.c                # fast_ping source (binary is gitignored)
├── README.md                # English (primary)
├── README-RU.md             # Russian
└── LICENSE
```

## Configuration (.env)

`.env` file in project root:

| Variable | Default | Description |
|----------|---------|-------------|
| `NEBULA_MANAGER_HOST` | `127.0.0.1` | Server bind address |
| `NEBULA_MANAGER_PORT` | `3000` | Server port |
| `NEBULA_MANAGER_DATA_DIR` | project root | Directory for mutable state (nebula.db + -wal/-shm, .env, .write.lock). In Docker mount directories only: `./data:/app/data` + this env → `/app/data` |
| `NEBULA_MANAGER_API_TOKEN` | (empty) | API token (auto-generated on first run) |
| `NEBULA_CA_PASSPHRASE` | (empty) | CA certificate passphrase |
| `ALLOW_ENV_EDIT` | `true` | Allow POST `/api/env/set` |
| `ALLOW_SHUTDOWN` | `true` | Allow POST `/api/shutdown` |
| `ALLOW_DEPLOY` | `false` | Allow bulk deploy POST `/api/deploy/push` (Deploy button) |
| `ALLOW_NETWORKS` | `false` | Allow network creation POST `/api/networks` (Networks button) |

The `ALLOW_*` values in the «Default» column come from the generated `.env` (entrypoint.sh / `.env.example` / install.sh): ENV_EDIT/SHUTDOWN=`true`, DEPLOY/NETWORKS=`false`. If a key is absent from `.env`, the code fallback (`_load_bool`) is `false` for all four flags (fail-closed).

Template: `.env.example`

## Configuration

- **Host/Port:** `NEBULA_MANAGER_HOST` / `NEBULA_MANAGER_PORT` from `.env` (no hardcoded values)
- **Auto-install:** `install.sh` — Python, pip, venv, .env, token, fast_ping build (gcc + -lm)
- **Run:** `run.sh` — source .env + activate venv + uvicorn
- **Template:** `.env.example` — all variables with defaults
- **server_config.py:** `get_host()`, `get_port()` — read .env
- **Two-level write locking:** config writes are atomic (tmp + fsync + rename); concurrent writes are serialized by a threading lock (threads of one uvicorn process) AND fcntl.flock(LOCK_EX) on `.write.lock` (separate processes — safe with `--workers > 1` and when two instances run at once; the kernel releases the lock when a process dies). Without fcntl (Windows) / on read-only fs — best-effort degradation with a stderr warning.

## Security

- **API token:** `NEBULA_MANAGER_API_TOKEN` env → Bearer/X-API-Token
- **File permissions:** `output/` → 0700, `*.key` → 0600, configs → 0644
- **CA encryption:** `NEBULA_CA_PASSPHRASE` env or `passphrase` in request body → `nebula-cert ca -encrypt`
- **State storage:** SQLite `nebula.db` (WAL) — the single storage for networks/nodes/links/tokens; transactional writes; backup via `POST /api/backup/create`
- **Security flags:** `ALLOW_ENV_EDIT=false` — disable POST `/api/env/set` (SSH only); `ALLOW_SHUTDOWN=false` — disable POST `/api/shutdown` (SSH only)
- **Optional toolbar buttons:** `ALLOW_DEPLOY=false` — disable bulk deploy POST `/api/deploy/push` (Deploy button hidden; individual deploy from a node card is NOT gated); `ALLOW_NETWORKS=false` — disable network creation POST `/api/networks` (Networks button hidden; network deletion is NOT gated). Both default to `false`. State: GET `/api/flags-status`.

### Private CA Key Storage

The root CA key (`ca.key`) is the most critical single point of failure in Nebula: its compromise allows issuing a trusted certificate for any node in the network.

**At rest (on disk):**
- `output/<network>/ca/` — mode 0700, `ca.key` — 0600 (owner read/write only); permissions are hardened automatically at startup and after every generation (`secure_output_dir`)
- Encryption at rest: `nebula-cert ca -encrypt` — the key is stored encrypted (`ENCRYPTED` marker on the first line); the passphrase is set via `NEBULA_CA_PASSPHRASE` (env / `.env` 0600 / POST `/api/env/set` when `ALLOW_ENV_EDIT=true`) or the `passphrase` field in the request body; the passphrase never lands in configs or YAML
- Encryption status: GET `/api/certs/ca-key-status` (whether the key is encrypted)
- If the key is encrypted but no passphrase is provided — certificate signing stops with an explicit error (the passphrase is not recoverable — store it safely)
- Key/CA rotation without downtime: the dual-CA scenario (POST `/api/certs/rotate-prepare` → `rotate-deploy` trust/certs → `rotate-finish`); the old key moves to `ca_v1.key.bak`

**External KMS/Vault:** there is NO support for external key stores (HashiCorp Vault, cloud KMS) — the passphrase lives in `.env`/the process environment. Recommendation for strict requirements: keep `.env` on an encrypted volume (LUKS) and restrict access to the project directory; injecting the secret via the container environment (`docker compose` environment) provides an equivalent protection level.

**Passphrase compromise:** the only way out is a full CA rotation (the dual-CA scenario above); an encrypted key without its passphrase is not recoverable.

### Privilege Isolation (fast_ping)

`fast_ping` is a separate compiled binary (from `fast_ping.c`) for ICMP pinging of nodes. The entire FastAPI process runs WITHOUT root privileges:

- The binary tries `SOCK_DGRAM` ICMP (the unprivileged path, works when `net.ipv4.ping_group_range` covers the process GID) and falls back to `SOCK_RAW`, which requires `CAP_NET_RAW`
- The minimal capability is attached ONLY to the binary file: `setcap cap_net_raw+ep fast_ping` (install.sh applies it automatically when run as root; the Dockerfile — at build time). The manager process receives no capabilities
- Docker: the container runs as the unprivileged user `nebula`; `cap_add: [NET_RAW]` in `docker-compose.yml` is needed for the raw-socket fallback path inside the container
- Without caps and without a suitable `ping_group_range`: `/api/ping` returns a socket error for every address (the UI keeps working — pinging is decorative); building fast_ping is optional, and if it is missing the endpoint answers 503
- Check: `getcap fast_ping` → expected `fast_ping cap_net_raw=ep`

## Topology Editor

- 100000x100000px canvas, pannable and zoomable
- Nodes draggable to negative coordinates
- Connections with **auto-closest edge/corner** selection (9 connection points)
- Dynamic card sizing (reads DOM `offsetWidth/Height`)
- Node CRUD (servers, routers, PCs, phones, etc.)
- Link CRUD (physical, WiFi, virtual, **cellular**)
- **Link labels:** two separate fields — source label and target label
- Edit button on link line on hover
- Minimap for navigation
- **Node names:** ASCII-only (a-z, A-Z, 0-9, -, _)
- Nodes without a nebula IP: yellow "Net device" badge on the card; card deploy unavailable without a nebula IP
- **Internet Cloud** (type "Internet"): draggable cloud card with rename, delete, and 9 connection points

## UI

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

## Nebula Config & Deploy

- The network master config is stored in SQLite `nebula.db` (the single storage); the YAML export is rendered on the fly from the DB, no file is created on disk
- Config validation (CIDR, port, ssh_target, blocklist)
- CA certificate generation **with optional key encryption** (v2)
- Host certificate generation (node.crt/node.key)
- SSH config deployment: fire-and-forget — the manager creates a private staging dir `/tmp/nebula-stage-<node>/` (0700) on the node, puts the archive+script into it and launches it detached (the dir is not deleted, it is overwritten on every deploy); the node itself detects arch and installs nebula v1.12.0 binaries; it checks binary versions (`nebula -version`) and skips the download when the right version is already installed
- systemd service creation (`nebula-<network-name>.service`; the default network gets `nebula-default.service`)
- Deploy to all nodes (`POST /api/deploy`) or single node
- Remove Nebula from node (`POST /api/deploy/remove`): stop → rm binaries/files/service → daemon-reload
- Ansible dynamic inventory
- Relay servers (nebula-IP)
- CA key delivery via file (`in_pub` — path to `.pub`/`.pem` file, passed to `nebula-cert sign -in-pub`)
- Auto-pack `output/<network>/<node>/<node>.tar.gz` for all nodes (config + ca.crt + certs; + `deploy.sh` only for nodes without SSH target)
- Dry-run deploy (`POST /api/deploy/dry-run`) and Push (`POST /api/deploy/push`)
- Deploy single node (`POST /api/deploy/deploy-single`)
- **Advertised Routes (unsafe_routes):** node modal field — CIDR list of subnets behind the gateway node. The generator automatically: inserts them into `tun.unsafe_routes` of ALL other nodes' configs (via = gateway nebula-IP), adds `-unsafe-networks` to the gateway certificate and `local_cidr` firewall rules (required since Nebula v1.10.0)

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

## Docker

### Quick Start

`docker-compose.yml` pulls the ready multi-arch image `ghcr.io/mamont090671-git/nebula-manager:latest` from GHCR — no fast_ping.c compilation and no source download needed:

```bash
docker compose up -d
```

On a `vX.Y.Z` tag release the workflow updates the `latest` tag in parallel (the version is pinned by the `vX.Y.Z` tag).

### Build from source

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

`docker-compose.dev.yml` overrides `image` with the local `nebula-manager:dev` and adds `build:` from the repository root.

### Volume Mounts

Mount **directories only** — single-file bind mounts break atomic writes: `os.replace` over a mount point gives EBUSY «Device or resource busy» (the kernel forbids rename over a mount point). All mutable network state lives in `./data/`:

| Volume | Purpose |
|--------|---------|
| `./data/` | All mutable state: `nebula.db` (the single storage, + `-wal`/`-shm`), `.env`, `.write.lock` (mounted as a whole directory → rename is atomic) |
| `output/` | Certificates + generated configs (0700) |
| `for-all/` | Nebula binaries |

The state directory is set via the `NEBULA_MANAGER_DATA_DIR` env (compose already sets `/app/data`; default is the project root, native runs are unaffected). If the state lived in the project root (old layout) — move it to `data/`: `mkdir -p data && mv nebula.db* .env data/`.

### Directory permissions (IMPORTANT)

The container runs as unprivileged user `nebula` with **UID 999**. If host directories are owned by root (or another UID) — the container cannot write to them, and data will be lost on restart.

**Before first run** create directories and set ownership:

```bash
# Create directories on host
sudo mkdir -p /opt/nebula-manager-data /opt/nebula-manager-output

# Set ownership to UID 999 (nebula user in container)
sudo chown -R 999:999 /opt/nebula-manager-data /opt/nebula-manager-output

# Permissions 700 — only owner can read/write
sudo chmod 700 /opt/nebula-manager-data /opt/nebula-manager-output
```

**Why 999:** the image creates a system user `nebula` (`useradd -r`), which gets the first available system UID — 999. Verify: `docker run --rm --entrypoint id ghcr.io/mamont090671-git/nebula-manager:latest` → `uid=999(nebula)`.

**If directories are owned by another UID** — the container cannot create `.env` and `nebula.db`. Logs will show: `[entrypoint] WARNING: no write permission`. Data will go to `/tmp` inside the container and be lost on restart.

### Running with Docker (terminal)

```bash
docker run -d \
  --name nebula-manager \
  --restart unless-stopped \
  -p 3000:3000 \
  --cap-add NET_RAW \
  -v /opt/nebula-manager-data:/app/data \
  -v /opt/nebula-manager-output:/app/output \
  -e NEBULA_MANAGER_DATA_DIR=/app/data \
  ghcr.io/mamont090671-git/nebula-manager:latest
```

On first start the container automatically:
- Creates `.env` with API token in `/opt/nebula-manager-data/.env`
- Creates `/opt/nebula-manager-output/<net-name>/ca/` and `/opt/nebula-manager-output/<net-name>/<node>/` for certificates and configs (one directory per network, keyed by the network's DISPLAY name net-name, not the internal identifier: the super-admin network has internal name «default» but its folder is by net-name, e.g. `net-homelab/`)

The network state (SQLite `nebula.db`) is created on the first save.

**API token** — in `/opt/nebula-manager-data/.env` (line `NEBULA_MANAGER_API_TOKEN=***

### Running with Podman

Podman uses SELinux by default. If host directories are not labeled for containers — SELinux will block writes. Solutions:

**Option 1** — disable SELinux label for the volume (recommended):
```bash
sudo podman run -d \
  --name nebula-manager \
  --restart unless-stopped \
  -p 3000:3000 \
  --cap-add NET_RAW \
  --security-opt label=disable \
  -v /opt/nebula-manager-data:/app/data \
  -v /opt/nebula-manager-output:/app/output \
  -e NEBULA_MANAGER_DATA_DIR=/app/data \
  ghcr.io/mamont090671-git/nebula-manager:latest
```

**Option 2** — label directory for containers (if `semanage` is installed):
```bash
sudo semanage fcontext -a -t container_file_t "/opt/nebula-manager-data(/.*)?"
sudo restorecon -R /opt/nebula-manager-data
# Same for output
sudo semanage fcontext -a -t container_file_t "/opt/nebula-manager-output(/.*)?"
sudo restorecon -R /opt/nebula-manager-output
```

**Option 3** — shared label `:z`:
```bash
-v /opt/nebula-manager-data:/app/data:z
-v /opt/nebula-manager-output:/app/output:z
```

### Running via Cockpit

1. Open Cockpit → **Podman/Docker containers** → **Create container**
2. Fill in:
   - **Name:** `nebula-manager`
   - **Image:** `ghcr.io/mamont090671-git/nebula-manager:latest`
   - **Command:** leave empty
   - **Restart policy:** `Always`
3. **Ports** tab: Host `3000` → Container `3000`
4. **Volumes** tab (or **Integrations** → **Add volume**):
   - `/opt/nebula-manager-data` → `/app/data`
   - `/opt/nebula-manager-output` → `/app/output`
5. **Environment** tab: `NEBULA_MANAGER_DATA_DIR` = `/app/data`
6. **Capabilities:** add `NET_RAW` (required for node ping — without it all nodes will show OFFLINE)
7. Click **Create and Run**

**Important:** before creating the container, run the directory creation command with `chown 999:999` (see "Directory permissions" section). Cockpit does not create directories automatically and does not set the correct owner.

### Post-start verification

```bash
# Logs — should contain [entrypoint] lines
sudo podman logs nebula-manager
# or
docker logs nebula-manager

# Files on host
sudo ls -la /opt/nebula-manager-data/
# Expected: .env, nebula.db (+ -wal/-shm), .write.lock

sudo ls -la /opt/nebula-manager-output/
# Expected: ca/, <node-name>/
```

### Common issues

| Symptom | Cause | Solution |
|---------|-------|----------|
| `[entrypoint] WARNING: no write permission` | Directories not owned by UID 999 | `sudo chown -R 999:999 /opt/nebula-manager-data /opt/nebula-manager-output` |
| Files not appearing in host directories | Container writes to `/tmp` inside itself | Check `chown 999:999`, recreate container |
| `Permission denied` accessing directories as regular user | Directories with 700 permissions from UID 999 | Use `sudo` for reading, or `sudo chmod 755` |
| Podman: SELinux blocks writes | Directories not labeled for container | `--security-opt label=disable` or `:z` |
| `docker compose up` not working | No `docker-compose.yml` on host | Download: `wget https://raw.githubusercontent.com/mamont090671-git/nebula-manager/master/docker-compose.yml` |

### Security

**Why data should be on the host, not inside the container:**

1. **CA key** (`/opt/nebula-manager-output/<net-name>/ca/ca.key`; for the super-admin network — by its net-name, e.g. `/opt/nebula-manager-output/net-homelab/ca/ca.key`) — private key of the certificate authority. If compromised — can sign a certificate for any node in the mesh network and gain access to all traffic.
2. **API token** (`/opt/nebula-manager-data/.env`) — access to web UI and REST API.
3. **Network state** (`/opt/nebula-manager-data/nebula.db`) — topology, IP addresses, ports of all nodes.

When stored on the host:
- Container can be deleted/recreated — data remains
- Access to files controlled via Unix permissions on host
- Backup: simply copy directories
- If container is compromised — keys on host protected by root permissions

**Recommendations:**
- Keep `/opt/nebula-manager-output` with `700` permissions (only UID 999)
- Do not mount `~/.ssh` into container unless necessary
- Use `--cap-add NET_RAW` only if ping from container is needed
- Regular backups: `POST /api/backup/create` (super-admin)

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
