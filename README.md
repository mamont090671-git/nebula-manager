# nebula-manager

Visual topology editor and deployment manager for [Nebula VPN](https://github.com/slackhq/nebula).

🌐 **Language:** English | [Русский](README-RU.md)

[![CI](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/mamont090671-git/nebula-manager/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![ruff](https://img.shields.io/badge/lint-ruff-ff69b4.svg)](https://github.com/astral-sh/ruff)

<table>
  <tr>
    <td align="center"><b>Topology Map</b><br><img src="screenshots/map-overview.png" width="420"></td>
    <td align="center"><b>Node Editor</b><br><img src="screenshots/node-edit-modal.png" width="420"></td>
  </tr>
  <tr>
    <td align="center"><b>New Node</b><br><img src="screenshots/node-create-modal.png" width="420"></td>
    <td align="center"><b>Networks</b><br><img src="screenshots/networks-modal.png" width="420"></td>
  </tr>
  <tr>
    <td align="center"><b>Rotate CA</b><br><img src="screenshots/ca-rotate-modal.png" width="420"></td>
    <td align="center"><b>Rotate API Token</b><br><img src="screenshots/token-rotate-modal.png" width="420"></td>
  </tr>
  <tr>
    <td align="center"><b>Network Settings</b><br><img src="screenshots/network-settings-modal.png" width="420"></td>
    <td align="center"><b>Access Panel</b><br><img src="screenshots/access-panel.png" width="420"></td>
  </tr>
</table>

> **Topology Editor** — visual editor for Nebula networks with a 100000x100000px canvas, draggable nodes and connections.
> **Deploy** — config/cert generation and automatic deployment to remote hosts.
> **No runtime control plane** — unlike Tailscale/NetBird, Nebula runs on certificates and P2P tunnels; your lighthouse is just another node, and nebula-manager is a design/deploy tool, not a runtime dependency.

## How It Compares

| Feature | **nebula-manager** | Defined Networking | Nebula Commander | Tunnels |
|---------|:------------------:|:------------------:|:----------------:|:-------:|
| **Self-hosted** | ✅ Free, MIT | ❌ Managed ($1/host) | ✅ Self-host or $9/mo | ✅ Self-host free or $4-8/mo |
| **Visual topology editor** | ✅ Drag-and-drop canvas | ❌ List view only | ❌ List view only | ❌ |
| **Multi-network + RBAC** | ✅ Isolated networks, per-network admin tokens | ✅ Roles | ✅ OIDC + 2FA | ❌ |
| **CA rotation without downtime** | ✅ Dual-CA scenario | ✅ Automatic | ✅ Automatic | ❌ |
| **Gateway OS automation** | ✅ ip_forward + firewall (ufw/firewalld/nft/iptables) | ❌ | ❌ | ❌ |
| **Archive-based deploy** | ✅ "Unpack → run → forget" for SSH-less nodes | ❌ | ❌ | ❌ |
| **API endpoints** | 46 REST endpoints | Full REST API | Full REST API | Limited |
| **Cloud dependency** | None (pure self-hosted) | Requires Defined cloud | Optional cloud | Optional: self-host free, paid for public network |

> *Note: Tunnels (tunnels.is) is WireGuard-based — a different stack, not Nebula. The ❌ in Nebula-specific rows means "not applicable," not "worse."*

**Unique advantages:**
- **Visual topology editor** — drag-and-drop canvas with live ping status, not just a list
- **Gateway automation** — automatic ip_forward + firewall rules on deploy (no manual SSH)
- **Archive deploy** — nodes without SSH get a tar.gz with `deploy.sh`: unpack → run → forget
- **Multi-threading (routines)** — configure packet processing threads per network (Linux only, 1-8 threads, default 4)
- **Handshake tuning** — adjust handshake intervals, retries, and buffers per network (default: 100ms/10 retries)
- **Advertise addresses** — announce additional IP:port addresses for port forwarding and multiple internet paths
- **Summary map** — super-admin overview of every tenant network: cards with name, address range, bound lighthouse, node count and blocked status (`GET /api/map/export-all`)
- **Network blocking** — super-admin blocks/unblocks a tenant network by stopping/starting its lighthouse service over SSH (systemctl); the blocked state persists in the DB
- **Lighthouse privacy (black box)** — network admins get ping to the lighthouse but never its ssh_target / public IP / local IP — masked on every export path
- **Zero cloud dependency** — everything runs on your hardware, no external control plane

### Choosing between Tailscale / Headscale / NetBird

These are a different product class: full mesh VPN products with a control plane and client apps. Nebula is a decentralized overlay — certificates and P2P tunnels; a lighthouse (your own node) is only needed for handshake discovery — and nebula-manager is a design/deploy tool, not a runtime dependency.

| Category | Tailscale | Headscale | NetBird | **Nebula + nebula-manager** |
|----------|-----------|-----------|---------|-----------------------------|
| **Runtime control plane** | SaaS coordination server | Your own server (self-hosted) | Management Service (cloud or self-hosted) | **None: lighthouse = your own node, tunnels are P2P** |
| **License / ownership** | Personal $0 (up to 6 users, non-commercial), Standard $8/user/mo | BSD-3-Clause, you run the server | Client BSD-3, server AGPLv3 (since v0.53.0); paid cloud tiers | **MIT, fully yours, no accounts** |
| **Device onboarding** | Tailscale apps + SSO | Same Tailscale apps | NetBird apps + SSO | Certificate + config per device; manager automates it (SSH deploy, archive) |
| **Config granularity** | ACL policy file | ACL policy file | Policies / rules | **Full node config: firewall, routes, relays, handshake tuning** |
| **Deployment** | Client install + enrollment | Same | Same (+ setup keys for bulk) | **SSH deploy of configs + certs, gateway OS automation** |

*Pricing and licenses as of December 2026 — verify on official sites before deciding.*

**When to choose what:**
- **Tailscale / Headscale / NetBird** — when you need to quickly connect end-user devices (laptops, phones), managed DNS (MagicDNS), SSO, and minimal admin overhead. Tailscale is genuinely stronger here: one-click apps, MagicDNS, managed DERP relay network.
- **Nebula + nebula-manager** — when you don't want a runtime dependency on a vendor cloud or control plane, want full ownership of certificates and config, need fine-grained firewall/routing control, automated server deployment over SSH, multi-network with per-network admin tokens, and no per-seat billing.

## Quick Start

```bash
git clone https://github.com/mamont090671-git/nebula-manager && cd nebula-manager
./install.sh        # Python, pip, venv, .env, API token, fast_ping build
./run.sh            # start the server
```

Server: `http://127.0.0.1:3000`. The API token is generated on first run and written to `.env` (0600).

**Docker** (ready multi-arch image is pulled from GHCR, no build needed):

```bash
# 1. Create directories and set ownership (UID 999 = nebula user in container)
sudo mkdir -p /opt/nebula-manager-data /opt/nebula-manager-output
sudo chown -R 999:999 /opt/nebula-manager-data /opt/nebula-manager-output
sudo chmod 700 /opt/nebula-manager-data /opt/nebula-manager-output

# 2. Run the container
docker run -d --name nebula-manager --restart unless-stopped -p 3000:3000 --cap-add NET_RAW -v /opt/nebula-manager-data:/app/data -v /opt/nebula-manager-output:/app/output -e NEBULA_MANAGER_DATA_DIR=/app/data ghcr.io/mamont090671-git/nebula-manager:latest
```

On first start the container automatically creates `.env` with the API token in `/opt/nebula-manager-data/`; the network state (SQLite `nebula.db`) is created on the first save. The token is in the `.env` file (line `NEBULA_MANAGER_API_TOKEN=***

> **IMPORTANT:** the `--cap-add NET_RAW` flag is required for node ping. Without it `fast_ping` cannot create ICMP sockets and all nodes will show as OFFLINE. When running via Cockpit, add capability `NET_RAW` in the Capabilities/Advanced section.

Image: `ghcr.io/mamont090671-git/nebula-manager:latest` (on a `vX.Y.Z` tag release the `latest` tag is updated in parallel; the version is pinned by the `vX.Y.Z` tag). Build from source via override: `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build`.

**Full instructions** (Podman, SELinux, Cockpit, troubleshooting, security): [docs/architecture-EN.md](docs/architecture-EN.md) → section "Docker".

## Basic Scenario

1. Open the web UI, enter the API token (login modal).
2. `+ Node` → first node (Lighthouse): Name, Type=Server, Nebula Port, IP Suffix, Groups, SSH target. Saving the first node writes the network state to SQLite (`nebula.db`) — the single source of truth.
3. Other nodes: IPs are auto-filled from the lighthouse (Base IPv4/IPv6, IP Suffix = suffix_lh+1, Nebula IP).
4. Config/cert generation, deploy — via UI or REST API (details: [docs/usage-EN.md](docs/usage-EN.md)).

## Documentation

| Topic | File |
|-------|------|
| Usage scenario: authentication, first node, generation, deploy, Ansible | [docs/usage-EN.md](docs/usage-EN.md) |
| Architecture: project structure, configuration (.env), security, ACL, write locking, Docker | [docs/architecture-EN.md](docs/architecture-EN.md) |
| Multiple networks and roles: isolation, RBAC, scoping, storage, migrations | [docs/multi-network-EN.md](docs/multi-network-EN.md) |
| Gateway node and nodes without SSH: OS setup on deploy, gateway-setup.sh, archive automation | [docs/gateway-EN.md](docs/gateway-EN.md) |
| REST API: all 46 endpoints | [docs/api/README-EN.md](docs/api/README-EN.md) |

## Backups, Restore and Migrations

Network state lives in a SQLite database — `nebula.db` in the state directory (`data/` in Docker, the project root for native runs) — the single source of truth for all networks, nodes, links, and network admin tokens. The YAML files (`config-nebula.yaml`, `networks/*.yaml`) are no longer created: the DB is the only storage and input, and the YAML export (`GET /api/config/export`) is rendered on the fly from the DB (no file on disk), so editing YAML by hand has no effect — edit through the UI/API. `.env` holds the API token, CA passphrase, and flags.

**What to back up:**

| File | Contents |
|------|----------|
| `nebula.db` | **Source of truth** — networks, nodes, links, network admin tokens (SQLite, WAL) |
| `.env` | API token, CA passphrase, flags |
| `output/` | Generated configs + CA + node certificates |

**Automation:**
- Network state writes are transactional (SQLite, WAL): a crash never leaves a truncated database
- Atomic writes (tmp + fsync + rename) for `.env` and output files: a crash never leaves a truncated file

**Manual backup** (super-admin only): `POST /api/backup/create` — a tar.gz with a consistent `nebula.db` snapshot (SQLite backup API, WAL-safe) + the whole `output/` (no YAML config: it is not stored on disk). Restore: unpack the archive, put the files back, restart the server.

**Migrations on version updates:** the DB schema is applied idempotently at start (the first connection creates/updates the tables per `api/migrations/001_init.sql`). No manual steps are required on update; saving a copy of the state directory before updating is recommended.

## Tests

```bash
pytest tests/ -v
```

## License

MIT License — see [LICENSE](LICENSE).