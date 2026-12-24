# Usage Scenario

🌐 **Language:** [Русский](usage.md) | English · [README](../README.md)

> Authentication and the step-by-step scenario: first node → others → generate → deploy.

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

> **Note:** the network state is saved to SQLite (`nebula.db`) — the single storage; no YAML files are created.

### Step 2: Other nodes (auto-fill)

Click `+ Node` → fill:

1. **Name** → `fl-hysteria`
2. **Public IP** → `85.140.y.y` (if available — not all nodes have a public IP)
3. **SSH target** → `root@85.140.y.y` (optional but recommended)
4. **Lighthouse** → ✓ (if also lighthouse)
5. **Relay** → ✓ (if relay)

**Auto-filled from the network state (DB):**

| Auto | From |
|------|------|
| Base IPv4 | from lighthouse |
| Base IPv6 | from lighthouse |
| IP Suffix | suffix_lh + 1 |
| Nebula IP | Base IPv4 + Suffix |
| IPv6 Nebula | Base IPv6 + Suffix |
| Nebula Port | lighthouse port |

### 2. Map import (topology → network config in DB)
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

> **Mandatory prerequisites for deploying from the UI** (`/api/deploy/push`, the «D» button / `/api/deploy/deploy-single`):
> 1. **`ssh_target` — ROOT only**: format `root@<ip>` (e.g. `root@85.140.x.x`). `deploy.sh` on the node checks `id -u` == 0; **a regular user will NOT work — the script exits immediately with «ERROR: запустите от root» and nothing gets installed**.
> 2. **The program does NOT prompt for a password**: `ssh`/`scp` are invoked non-interactively, so passwordless SSH access (key/agent/certificate) must already be set up on the manager host.
> 3. **«launched» ≠ «deployed»**: the deploy is fire-and-forget — the manager reports success without checking the result on the node. If `ssh_target` is a regular user, the deploy fails silently (no warning from the program). Verify on the node: the nebula service or `/run/nebula-deploy-status`.
>
> Without an `ssh_target` the node is skipped (`no ssh_target`); without SSH access the deploy fails with a connection error (`prep <host>: Connection refused`, `scp ...`).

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

### 7. Network Settings (routines, handshakes)

Open `Settings` button → configure:

- **Routines** (1-8, Linux only): packet processing threads per network. Default: 4. Maximum recommended: CPU cores / 2.
- **Handshakes tuning**:
  - `try_interval` — handshake interval with linear backoff (e.g. `100ms`, `1s`). Default: `100ms`.
  - `retries` (1-100) — number of attempts before timeout. Default: 10 (≈5.5s total).
  - `trigger_buffer` (1-65536) — buffer size for fast handshakes. Default: 64.
  - `query_buffer` (1-65536) — buffer size for lighthouse queries. Default: 1024.

### 8. Node Advanced Settings (advertise_addrs)

Edit node → check `Advanced Settings` → fill:

- **Advertise Addrs** — additional IP:port addresses announced to lighthouse (one per line).
  - Useful for: port forwarding (e.g. `203.0.113.42:5555`), multiple internet paths, static IP behind NAT.
  - Format: `ip:port` (port 0 = use real listening port).
  - Only for non-lighthouse nodes (lighthouse doesn't advertise).
