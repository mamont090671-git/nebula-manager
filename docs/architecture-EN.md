# Architecture

🌐 **Language:** [Русский](architecture.md) | English · [README](../README-EN.md)

> Project structure, configuration, security, write locking, Docker.

## Pipeline

```mermaid
flowchart LR
    A[Web Topology Editor] -->|POST /api/map/import| B[config-nebula.yaml]
    B --> C{Validator & Generator}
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
├── config-nebula.yaml         # Master config of the default network (not committed)
├── networks/                  # Extra network configs: networks/<network-name>.yaml (not committed)
├── data/                      # State in the Docker layout (not committed): config/tokens/.env/networks
├── tokens.yaml                # Hashes of network admin tokens (not committed)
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
├── README.md
├── README-EN.md
└── LICENSE
```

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
- **Config backup:** auto-backup before writes, auto-restore on startup
- **Security flags:** `ALLOW_ENV_EDIT=false` — disable POST `/api/env/set` (SSH only); `ALLOW_SHUTDOWN=false` — disable POST `/api/shutdown` (SSH only)
- **Optional toolbar buttons:** `ALLOW_DEPLOY=false` — disable bulk deploy POST `/api/deploy/push` (Deploy button hidden; individual deploy from a node card is NOT gated); `ALLOW_NETWORKS=false` — disable network creation POST `/api/networks` (Networks button hidden; network deletion is NOT gated). Both default to `true`. State: GET `/api/flags-status`.

### Private CA Key Storage

The root CA key (`ca.key`) is the most critical single point of failure in Nebula: its compromise allows issuing a trusted certificate for any node in the network.

**At rest (on disk):**
- `output/ca/` — mode 0700, `ca.key` — 0600 (owner read/write only); permissions are hardened automatically at startup and after every generation (`secure_output_dir`)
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
