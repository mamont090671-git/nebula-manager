# Architecture

🌐 **Language:** [Русский](architecture.md) | English · [README](../README.md)

> Project structure, configuration, security, write locking.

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
├── data/                      # State (not committed): nebula.db (+ -wal/-shm), .env, .write.lock
├── tokens.yaml                # Legacy token-hash file — no longer read (tokens live in nebula.db; not committed)
├── enable-auth.sh             # API token management
├── install.sh                 # Auto-installer (Python, pip, venv, .env)
├── run.sh                     # Run with source .env + activate venv
├── .env.example               # Configuration template
├── .gitignore                 # git exclusions
├── .github/workflows/         # CI (pytest matrix 3.11–3.14)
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
| `NEBULA_MANAGER_DATA_DIR` | project root | Directory for mutable state (nebula.db + -wal/-shm, .env, .write.lock). |
| `NEBULA_MANAGER_API_TOKEN` | (empty) | API token (auto-generated on first run) |
| `NEBULA_CA_PASSPHRASE` | (empty) | CA certificate passphrase |
| `ALLOW_ENV_EDIT` | `true` | Allow POST `/api/env/set` |
| `ALLOW_SHUTDOWN` | `true` | Allow POST `/api/shutdown` |
| `ALLOW_DEPLOY` | `false` | Allow bulk deploy POST `/api/deploy/push` (Deploy button) |
| `ALLOW_NETWORKS` | `false` | Allow network creation POST `/api/networks` (Networks button) |

The `ALLOW_*` values in the «Default» column come from the generated `.env` (`.env.example` / install.sh): ENV_EDIT/SHUTDOWN=`true`, DEPLOY/NETWORKS=`false`. If a key is absent from `.env`, the code fallback (`_load_bool`) is `false` for all four flags (fail-closed).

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

**External KMS/Vault:** there is NO support for external key stores (HashiCorp Vault, cloud KMS) — the passphrase lives in `.env`/the process environment. Recommendation for strict requirements: keep `.env` on an encrypted volume (LUKS) and restrict access to the project directory.

**Passphrase compromise:** the only way out is a full CA rotation (the dual-CA scenario above); an encrypted key without its passphrase is not recoverable.

### Privilege Isolation (fast_ping)

`fast_ping` is a separate compiled binary (from `fast_ping.c`) for ICMP pinging of nodes. The entire FastAPI process runs WITHOUT root privileges:

- The binary tries `SOCK_DGRAM` ICMP (the unprivileged path, works when `net.ipv4.ping_group_range` covers the process GID) and falls back to `SOCK_RAW`, which requires `CAP_NET_RAW`
- The minimal capability is attached ONLY to the binary file: `setcap cap_net_raw+ep fast_ping` (install.sh applies it automatically when run as root). The manager process receives no capabilities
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
- systemd service creation (`nebula-<node-name>.service` — the unit is named after the NODE, not the network; no internal network name in names)
- Deploy to all nodes (`POST /api/deploy`) or single node
- Remove Nebula from node (`POST /api/deploy/remove`): stop → rm binaries/files/service → daemon-reload
- Ansible dynamic inventory
- Relay servers (nebula-IP)
- CA key delivery via file (`in_pub` — path to `.pub`/`.pem` file, passed to `nebula-cert sign -in-pub`)
- Auto-pack `output/<network>/<node>/<node>.tar.gz` for all nodes (config + ca.crt + certs; + `deploy.sh` only for nodes without SSH target)
- Dry-run deploy (`POST /api/deploy/dry-run`) and Push (`POST /api/deploy/push`)
- Deploy single node (`POST /api/deploy/deploy-single`)
- **Advertised Routes (unsafe_routes):** node modal field — CIDR list of subnets behind the gateway node. The generator automatically: inserts them into `tun.unsafe_routes` of ALL other nodes' configs (via = gateway nebula-IP), adds `-unsafe-networks` to the gateway certificate; `local_cidr` firewall rules (required since Nebula v1.10.0) are generated only for the group from `subnet_access_group`
- **Subnet access group:** node modal field (next to Advertised Routes) — the name of the group whose members get full access (any port) to all advertised subnets of the gateway. The generator adds a `local_cidr` firewall rule for that group per advertised subnet (the standard Nebula `group` + `local_cidr` pairing)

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

## Logging

The application uses Python's standard `logging` module.

### Logging levels

- **INFO**: normal operations (network creation, deploy, config generation, token creation)
- **WARNING**: validation errors, access attempts with insufficient privileges, disabled features
- **ERROR**: exceptions, operation failures

### What is logged

- All API requests (method, path, parameters)
- Critical operations:
  - Network creation/deletion (`api/networks.py`)
  - Token creation/revocation (`api/tokens.py`)
  - CA and certificate generation (`api/certs.py`)
  - Deploy to nodes (`api/deploy.py`)
  - Configuration generation (`api/config.py`)
  - Shutdown and token rotation (`api/misc.py`)
- Configuration validation errors (`config/validator.py`)
- Configuration save errors (`api/shared.py`)

### What is NOT logged

- Tokens, passwords, private keys
- Full request bodies (only parameters: network name, token hash8)
- Configuration contents (only validation facts)

### Log examples

```
2026-12-19 10:30:15 [INFO] api.networks: Creating network: user=super, network=default
2026-12-19 10:30:15 [INFO] api.networks: Network created successfully: test-net
2026-12-19 10:31:22 [WARNING] config.validator: Validation failed: no lighthouses in config
2026-12-19 10:32:45 [INFO] api.tokens: Token creation request: user=super, network=test-net, ttl_days=30
2026-12-19 10:32:45 [INFO] api.tokens: Token created successfully: network=test-net
```

### Logging configuration

Logging is configured in `main.py` (a single point for the whole application): `RotatingFileHandler`
writes to `nebula-manager.log` (rotation: 10 MB × 5 backups), `StreamHandler` mirrors entries to
the console. The level comes from the `NEBULA_MANAGER_LOG_LEVEL` environment variable (default `INFO`):

```python
LOG_LEVEL = os.getenv("NEBULA_MANAGER_LOG_LEVEL", "INFO").upper()

file_handler = RotatingFileHandler(
    LOG_FILE,  # nebula-manager.log
    maxBytes=10 * 1024 * 1024,  # 10 MB
    backupCount=5,
    encoding="utf-8",
)
console_handler = logging.StreamHandler()

root_logger = logging.getLogger()
root_logger.setLevel(LOG_LEVEL)
root_logger.addHandler(file_handler)
root_logger.addHandler(console_handler)
```

Both handlers use the format: `%(asctime)s [%(levelname)s] %(name)s: %(message)s`
(`datefmt=%Y-%m-%d %H:%M:%S`). The level is set via `NEBULA_MANAGER_LOG_LEVEL` in `.env`
(DEBUG | INFO | WARNING | ERROR | CRITICAL). File rotation is built-in (`RotatingFileHandler`) —
no external `logrotate` needed.

