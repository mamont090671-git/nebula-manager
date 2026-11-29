# nebula-manager

Visual topology editor and deployment manager for [Nebula VPN](https://github.com/slackhq/nebula).

[![CI passing](https://img.shields.io/github/actions/workflow/status/mamont090671-git/nebula-manager/ci.yml?branch=master&label=CI&logo=github)](https://github.com/mamont090671-git/nebula-manager/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![ruff](https://img.shields.io/badge/lint-ruff-ff69b4.svg)](https://github.com/astral-sh/ruff)

## Features

### Topology Editor
- 100000×100000px canvas, pannable and zoomable
- Nodes draggable to negative coordinates
- Connections with **auto-closest edge** selection (no loops when dragging)
- Dynamic card sizing (reads DOM `offsetWidth/Height`, no hardcoded values)
- Node CRUD (servers, routers, PCs, phones, etc.)
- Link CRUD (physical, WiFi, virtual)
- Minimap for navigation
- **Node names:** ASCII-only (a-z, A-Z, 0-9, -, _) — Cyrillic rejected
- **Physical devices** (printer/phone/storage): "IP only" badge, no deploy, no config.yaml generated
- Auto-transliteration of Cyrillic node labels on map load

### Nebula Config & Deploy
- Generate `config-nebula.yaml` from map
- Import `config-nebula.yaml` into map
- Config validation (CIDR, port, ssh_target, blocklist)
- CA certificate generation
- Host certificate generation (node.crt/node.key)
- Expiring certificate renewal
- SSH config deployment to servers — skips physical devices
- Ansible dynamic inventory
- Systemd service templates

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

## Usage

### 1. Create network map
- Add nodes via `＋ Node`
- Connect links via `🔗 Link`
- Configure IP, groups, SSH target
- **Node name:** only a-z, A-Z, 0-9, -, _ (Cyrillic not allowed)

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

### 4. Generate CA
```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca
```

### 5. Generate host certificates
```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-host-certs
```

### 6. Deploy
```bash
# Dry-run
curl -X POST http://127.0.0.1:3000/api/deploy/dry-run

# Push
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

### 7. Ansible inventory
```bash
curl http://127.0.0.1:3000/api/ansible-inventory
curl -o inventory.json http://127.0.0.1:3000/api/ansible-inventory/download
```

## REST API

| Method | URL | Description |
|--------|-----|-------------|
| GET | `/api/config` | Get config-nebula.yaml |
| POST | `/api/config` | Save config-nebula.yaml |
| POST | `/api/config/validate` | Validate config |
| GET | `/api/config/template` | Get config template |
| POST | `/api/config/generate` | Generate configs |
| POST | `/api/certs/generate-ca` | Generate CA |
| POST | `/api/certs/generate-host-certs` | Generate host certs |
| GET | `/api/certs/status` | Certificate status |
| POST | `/api/certs/renew-expiring` | Renew expiring certs |
| GET | `/api/certs/download-ca` | Download CA |
| POST | `/api/deploy/dry-run` | Dry-run deploy |
| POST | `/api/deploy/push` | Deploy |
| GET | `/api/ansible-inventory` | Ansible inventory JSON |
| GET | `/api/ansible-inventory/download` | Download inventory |
| POST | `/api/map/import` | Import map → config |
| GET | `/api/map/export` | Export config → map |
| GET | `/api/config/export` | Download config-nebula.yaml |
| POST | `/api/config/import` | Upload config-nebula.yaml |

## Project Structure

```
nebula-manager/
├── main.py                    # FastAPI application
├── config/
│   ├── __init__.py
│   ├── generator.py           # Config template rendering
│   ├── validator.py           # config-nebula.yaml validation
│   ├── inventory.py           # Ansible dynamic inventory
│   └── deployer.py            # SSH deploy logic
├── templates/
│   ├── config.yaml            # Nebula config template
│   └── nebula.service         # systemd unit template
├── for-all/                   # nebula/nebula-cert binaries
├── output/                    # Generated configs + certs
├── public/                    # Web interface
├── tests/
│   ├── __init__.py
│   ├── test_validator.py      # Validation tests
│   ├── test_generator.py      # Generation tests
│   ├── test_deployer.py       # Deploy tests
│   ├── test_inventory.py      # Inventory tests
│   └── test_config_mapping.py # Data mapping tests
├── config-nebula.example.yaml # Example master config
├── requirements.txt
├── pyproject.toml
├── .gitignore
├── README.md
└── LICENSE
```

## Tests

```bash
pytest tests/ -v
```

## License

MIT License — see [LICENSE](LICENSE).
