# nebula-manager

Visual topology editor and deployment manager for [Nebula VPN](https://github.com/slackhq/nebula).

🌐 **Language:** [Русский](README.md) | English

[![CI](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![ruff](https://img.shields.io/badge/lint-ruff-ff69b4.svg)](https://github.com/astral-sh/ruff)

<table>
  <tr>
    <td align="center"><b>Topology Map</b><br><img src="screenshots/XXX-0.png" width="420"></td>
    <td align="center"><b>Link Editor</b><br><img src="screenshots/XXX-1.png" width="420"></td>
  </tr>
</table>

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
- SSH config deployment to servers with `nebula -test` validation
- Nebula binary deploy (auto arch detection, download from GitHub Releases)
- systemd service creation (`nebula.service`)
- Config auto-backup before writes
- Deploy to all nodes (`POST /api/deploy/push`) or single node (`POST /api/deploy/deploy-single`)
- Remove Nebula from node (`POST /api/deploy/remove`): stop → rm binaries/files/service → daemon-reload
- Ansible dynamic inventory
- Relay servers (nebula-IP)
- CA key delivery via file (`in_pub` — path to `.pub`/`.pem` file, passed to `nebula-cert sign -in-pub`)

### Security
- **API token:** `NEBULA_MANAGER_API_TOKEN` env → Bearer/X-API-Token
- **File permissions:** `output/` → 0700, `*.key` → 0600, configs → 0644
- **CA encryption:** `NEBULA_CA_PASSPHRASE` env or `passphrase` in request body → `nebula-cert ca -encrypt`
- **Config backup:** auto-backup before writes, auto-restore on startup

### UI
- CA certificate expiry display in toolbar (date, days remaining, color coding)
- Separate Lighthouse and Relay checkboxes per node
- Relay servers auto-computed from nodes with relay flag
- Edit/Delete buttons on node cards (hover)
- Edit button on link line (hover)
- Two link labels — one at each end of the line
- Cellular link type — 4th type (yellow dashed line)
- 9 connection points per card (4 edges + 4 corners)
- Deploy/remove logging to server console (print+flush)

## Installation

```bash
# Dependencies
pip install -r requirements.txt

# (optional) Place nebula-cert in for-all/ or PATH
# https://github.com/slackhq/nebula/releases
```

## Running

```bash
# Development
python main.py

# Production
uvicorn main:app --host 127.0.0.1 --port 3000
```

Server on `http://127.0.0.1:3000` (localhost only).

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

| Volume | Purpose |
|--------|---------|
| `config-nebula.yaml` | Master config (writable via truncate+write) |
| `output/` | Certificates + generated configs (0700) |
| `for-all/` | Nebula binaries |
| `.env` | Secrets (API token, CA passphrase via `NEBULA_CA_PASSPHRASE`) |

### Without docker-compose

```bash
docker build --build-arg TARGETARCH=amd64 -t nebula-manager .
docker run -p 3000:3000 \\
  -v $(pwd)/config-nebula.yaml:/app/config-nebula.yaml \
  -v $(pwd)/output:/app/output \\
  -v $(pwd)/for-all:/app/for-all \\
  -v $(pwd)/.env:/app/.env:ro \\
  -e NEBULA_MANAGER_API_TOKEN=\\$NEBULA_MANAGER_API_TOKEN \\
  nebula-manager
```

### SSH Keys for Deploy

For `POST /api/deploy/push` the container needs SSH keys. OpenSSH looks for keys in `$HOME/.ssh/` — HOME is set to `/app` (user `nebula`), so:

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

```bash
# Set token (when exposing to untrusted network)
export NEBULA_MANAGER_API_TOKEN="your-secret-token"
```

API token supported via two methods:
- Header `Authorization: Bearer <token>`
- Header `X-API-Token: <token>`

**Default (token not set):** authentication disabled.

## Usage

### 1. Create network map
- Add nodes via `＋ Node`
- Connect links via `🔗 Link`
- Configure IP, groups, SSH target
- **Node name:** only a-z, A-Z, 0-9, -, _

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

#### Deploy to a single node
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/deploy-single \
  -H 'Content-Type: application/json' \
  -d '{"node": "FL-hysteria"}'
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
curl -o inventory.json http://127.0.0.1:3000/api/ansible-inventory/download
```

## REST API

All endpoints require API token (if enabled): `X-API-Token: <token>` or `Authorization: Bearer <token>`.

| # | Method | Endpoint | Description |
|---|--------|----------|-------------|
| 1 | **GET** | `/api/config` | Get master config `config-nebula.yaml` |
| | | | ```bash |
| | | | curl http://127.0.0.1:3000/api/config |
| | | | # → 200 OK → YAML object (without ca_passphrase) |
| | | | # → 404 — file not found |
| | | | ``` |
| 2 | **POST** | `/api/config` | Save master config |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/config \ |
| | | |   -H 'Content-Type: application/json' \ |
| | | |   -d '{"net-name": "nebula-net", "lighthouse": {}, "hosts": {}}' |
| | | | # → {"ok": true, "message": "Config saved"} |
| | | | # → 400 — validation failed |
| | | | ``` |
| 3 | **POST** | `/api/config/validate` | Validate config |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/config/validate \ |
| | | |   -H 'Content-Type: application/json' \ |
| | | |   -d '{"net-name": "nebula-net"}' |
| | | | # → {"valid": true, "error": null} |
| | | | # if body omitted — reads config-nebula.yaml |
| | | | ``` |
| 4 | **GET** | `/api/config/template` | Get config template |
| | | | ```bash |
| | | | curl http://127.0.0.1:3000/api/config/template |
| | | | # → {"template": "..."} — contents of templates/config.yaml |
| | | | ``` |
| 5 | **POST** | `/api/config/generate` | Generate configs + certs for all nodes |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/config/generate \ |
| | | |   -H 'Content-Type: application/json' \ |
| | | |   -d '{"passphrase": "secret"}' |
| | | | # → {"lighthouses": ["RU"], "hosts": ["ASUS","GPD-WIN-4"], "errors": []} |
| | | | # downloads nebula-cert v1.12.0 if not in for-all/ |
| | | | ``` |
| 6 | **GET** | `/api/config/export` | Download `config-nebula.yaml` as file |
| | | | ```bash |
| | | | curl -o config-nebula.yaml http://127.0.0.1:3000/api/config/export |
| | | | # → Content-Disposition: attachment; filename="config-nebula.yaml" |
| | | | ``` |
| 7 | **POST** | `/api/config/import` | Upload `config-nebula.yaml` (multipart) |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/config/import \ |
| | | |   -F 'file=@config-nebula.yaml' |
| | | | # → {"ok": true, "message": "Config imported"} |
| | | | ``` |
| 8 | **POST** | `/api/certs/generate-ca` | Generate CA certificate |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/certs/generate-ca \ |
| | | |   -H 'Content-Type: application/json' \ |
| | | |   -d '{"passphrase": "secret"}' |
| | | | # → {"ok": true, "ca_dir": "...", "encrypted": true} |
| | | | # if CA exists: {"ok": true, "exists": true} |
| | | | ``` |
| 9 | **POST** | `/api/certs/generate-host-certs` | Sign host certs for all nodes |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/certs/generate-host-certs \ |
| | | |   -H 'Content-Type: application/json' \ |
| | | |   -d '{"passphrase": "secret"}' |
| | | | # → {"success": ["RU","ASUS","GPD-WIN-4","GPD-WIN-5"], "failed": []} |
| | | | ``` |
| 10 | **GET** | `/api/certs/status` | Status of all certificates |
| | | | ```bash |
| | | | curl http://127.0.0.1:3000/api/certs/status |
| | | | # → {"ca": {"notAfter": "2027-01-01T00:00:00Z"}, "hosts": [...]} |
| | | | ``` |
| 11 | **GET** | `/api/certs/ca-key-status` | Check if CA key is encrypted |
| | | | ```bash |
| | | | curl http://127.0.0.1:3000/api/certs/ca-key-status |
| | | | # → {"exists": true, "encrypted": true} |
| | | | ``` |
| 12 | **GET** | `/api/certs/renew-expiring` | Certificates expiring within N days |
| | | | ```bash |
| | | | curl 'http://127.0.0.1:3000/api/certs/renew-expiring?days=30' |
| | | | # → {"expiring": 2, "certs": [...]} |
| | | | ``` |
| 13 | **GET** | `/api/certs/download-ca` | Download CA certificate (tar.gz) |
| | | | ```bash |
| | | | curl -o ca-certs.tar.gz http://127.0.0.1:3000/api/certs/download-ca |
| | | | # → application/gzip with ca.crt inside |
| | | | ``` |
| 14 | **POST** | `/api/deploy/dry-run` | Preview what would be deployed |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/deploy/dry-run |
| | | | # → {"would_deploy": [{"node":"RU","host":"1.2.3.4","files":["config.yaml","node.crt","node.key"]}], "would_skip": [], "errors": []} |
| | | | ``` |
| 15 | **POST** | `/api/deploy/push` | Deploy configs to all nodes with `ssh_target` |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/deploy/push |
| | | | # → result of deploy_configs() (success/failed per node) |
| | | | ``` |
| 16 | **POST** | `/api/deploy/deploy-single` | Deploy to a single node |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/deploy/deploy-single \ |
| | | |   -H 'Content-Type: application/json' \ |
| | | |   -d '{"node": "RU"}' |
| | | | # → {"ok": true, "message": "..."} |
| | | | ``` |
| 17 | **POST** | `/api/deploy/remove` | Remove Nebula from a node |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/deploy/remove \ |
| | | |   -H 'Content-Type: application/json' \ |
| | | |   -d '{"node": "RU"}' |
| | | | # → {"ok": true, "message": "Nebula removed from RU"} |
| | | | ``` |
| 18 | **GET** | `/api/ansible-inventory` | Ansible inventory as JSON |
| | | | ```bash |
| | | | curl http://127.0.0.1:3000/api/ansible-inventory |
| | | | # → {"all": {"hosts": {...}, "children": {...}}} |
| | | | ``` |
| 19 | **GET** | `/api/ansible-inventory/download` | Download inventory as JSON file |
| | | | ```bash |
| | | | curl -o inventory.json http://127.0.0.1:3000/api/ansible-inventory/download |
| | | | # → Content-Disposition: attachment; filename="ansible_inventory.json" |
| | | | ``` |
| 20 | **POST** | `/api/backup/create` | Create backup of `output/` + `config-nebula.yaml` |
| | | | ```bash |
| | | | curl -o backup.tar.gz -X POST http://127.0.0.1:3000/api/backup/create |
| | | | # → nebula-backup-YYYYMMDD-HHMMSS.tar.gz |
| | | | ``` |
| 21 | **GET** | `/api/env/get` | Check if ENV key is set |
| | | | ```bash |
| | | | curl 'http://127.0.0.1:3000/api/env/get?key=NEBULA_CA_PASSPHRASE' |
| | | | # → {"is_set": true} or {"is_set": false} |
| | | | ``` |
| 22 | **POST** | `/api/env/set` | Set ENV key in `.env` |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/env/set \ |
| | | |   -H 'Content-Type: application/json' \ |
| | | |   -d '{"key": "NEBULA_CA_PASSPHRASE", "value": "secret"}' |
| | | | # → {"ok": true, "message": "NEBULA_CA_PASSPHRASE set in .env"} |
| | | | ``` |
| 23 | **POST** | `/api/map/import` | Import map (nodes/links) → config-nebula.yaml |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/map/import \ |
| | | |   -H 'Content-Type: application/json' \ |
| | | |   -d '{"nodes": [...], "links": [...], "cloud": {...}}' |
| | | | # → {"ok": true, "lighthouses": 1, "hosts": 3} |
| | | | ``` |
| 24 | **GET** | `/api/map/export` | Export config → map (nodes/links) |
| | | | ```bash |
| | | | curl http://127.0.0.1:3000/api/map/export |
| | | | # → {"nodes": [...], "links": [...], "cloud": {...}} |
| | | | ``` |
| 25 | **POST** | `/api/shutdown` | Stop server (SIGTERM) |
| | | | ```bash |
| | | | curl -X POST http://127.0.0.1:3000/api/shutdown |
| | | | # → {"ok": true, "message": "Shutting down..."} |
| | | | # server dies in ~1s |
| | | | ``` |

25 endpoints

## Project Structure

```
nebula-manager/
├── main.py                    # FastAPI application
├── api/                       # APIRouter modules
│   ├── __init__.py
│   ├── shared.py              # Shared constants and helpers
│   ├── config.py              # Config CRUD + generate
│   ├── certs.py               # Certificates
│   ├── deploy.py              # Deploy
│   ├── map.py                 # Topology map
│   ├── env.py                 # Environment variables
│   └── misc.py                # Backup, inventory, shutdown
├── config/
│   ├── __init__.py
│   ├── generator.py           # Config template rendering
│   ├── validator.py           # config-nebula.yaml validation
│   ├── inventory.py           # Ansible dynamic inventory
│   ├── deployer.py            # SSH deploy logic
│   └── security.py            # API auth + file permissions
├── templates/
│   ├── config.yaml            # Nebula config template
│   └── nebula.service         # systemd unit template
├── public/                    # Web interface
├── tests/
│   ├── __init__.py
│   ├── test_validator.py      # Validation tests
│   ├── test_generator.py      # Generation tests
│   ├── test_deployer.py       # Deploy tests
│   ├── test_inventory.py      # Inventory tests
│   ├── test_api.py            # API tests
│   ├── test_api_integration.py # Integration tests
│   └── test_config_mapping.py # Data mapping tests
├── docs/                      # Plans and reports
├── screenshots/               # UI screenshots
├── for-all/                   # nebula/nebula-cert binaries
├── output/                    # Generated configs + certs (0700)
├── config-nebula.yaml         # Master config (not committed)
├── enable-auth.sh             # API token management
├── Dockerfile                 # Docker image
├── docker-compose.yml         # Docker Compose
├── .dockerignore              # Docker exclusions
├── pyproject.toml             # deps + ruff + pytest
├── requirements.txt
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
