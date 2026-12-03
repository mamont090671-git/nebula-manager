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

Full documentation: [docs/api/](api/README.md)

| # | Method | Endpoint | Description |
|---|--------|----------|-------------|
| 1 | GET | `/api/config` | Get master config |
| 2 | POST | `/api/config` | Save master config |
| 3 | POST | `/api/config/validate` | Validate config |
| 4 | GET | `/api/config/template` | Get config template |
| 5 | POST | `/api/config/generate` | Generate configs + certs |
| 6 | GET | `/api/config/export` | Download config-nebula.yaml |
| 7 | POST | `/api/config/import` | Upload config-nebula.yaml |
| 8 | POST | `/api/certs/generate-ca` | Generate CA |
| 9 | POST | `/api/certs/generate-host-certs` | Generate host certs |
| 10 | GET | `/api/certs/status` | Certificate status |
| 11 | GET | `/api/certs/ca-key-status` | CA key encrypted status |
| 12 | GET | `/api/certs/renew-expiring` | Renew expiring certs |
| 13 | GET | `/api/certs/download-ca` | Download CA |
| 14 | POST | `/api/deploy/dry-run` | Dry-run deploy |
| 15 | POST | `/api/deploy/push` | Deploy to all nodes |
| 16 | POST | `/api/deploy/deploy-single` | Deploy to a single node |
| 17 | POST | `/api/deploy/remove` | Remove Nebula from a node |
| 18 | GET | `/api/ansible-inventory` | Ansible inventory JSON |
| 19 | GET | `/api/ansible-inventory/download` | Download inventory |
| 20 | POST | `/api/map/import` | Import map → config |
| 21 | GET | `/api/map/export` | Export config → map |
| 22 | POST | `/api/backup/create` | Download backup as tar.gz |
| 23 | GET | `/api/env/get` | Get environment variables |
| 24 | POST | `/api/env/set` | Set environment variables |
| 25 | POST | `/api/shutdown` | Shutdown server |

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
