# Multiple Networks and RBAC

🌐 **Language:** [Русский](multi-network.md) | English · [README](../README.md)

> Network isolation, roles, ACL, scoping, storage, migrations.

## Multiple Networks and Roles (multi-network + RBAC)

The manager supports multiple independent Nebula overlay networks. Each network is isolated: its own master config, tokens, CA, and output artifacts directory.

**Single lighthouse:** there is ONE lighthouse — the machine running this application. The lighthouse public IP and ssh host are identical across all networks; lighthouses of different networks differ only in nebula IP and port (set by the super-admin). The deploy folder for a new network's config on the lighthouse is `/etc/nebula-<network-name>`; the lighthouse `ssh_target` is not modifiable by a network admin.

**Unique network ports:** each network's lighthouse listen port is unique — two networks on one machine cannot share one UDP port (`bind: address already in use`). The super-admin network (default) keeps port 4242; every new network automatically gets the first free port (4243, 4244, …); manual ports are respected. Each network's systemd service is named `nebula-<network-name>.service`; the legacy `nebula.service` unit is removed by the deploy.sh migration on the next deploy.

**HARD BAN on overlay-subnet overlap + unique names:** overlay subnets of DIFFERENT networks on one lighthouse must not overlap — identical subnets on different TUN interfaces (`nebula-<network-name>.service`) cause a kernel routing-table conflict. Checked at `POST /api/networks` (creation) and on ANY config save (single write point `save_validated_config`: save_config, import_config, import_map) — `ipaddress.ip_network.overlaps()` between `base_ipv4`/`base_ipv6`/`nebula_ip` of all nodes of the new/saved network and all OTHER networks; overlap → 400 with «HARD BAN: overlay-subnet overlap — <my subnet> ↔ network '<name>': <their subnet>» and a recommendation to choose a different subnet. `0.0.0.0`/`::` (the «address unassigned» fallback, no anchor) does not count as an overlay subnet. Network names are unique CASE-INSENSITIVELY: a duplicate (`office` and `OFFICE`) → 409.
- **Hard ban on duplicate ip_suffix:** `ip_suffix` is unique within a network — two nodes with the same suffix get the same nebula IP (base+suffix), breaking overlay routing. Checked at the single validation point (`ConfigValidator.validate`, covers `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`): a duplicate → 400 «ip_suffix=N already used by node 'X'». UI: the IP Suffix field in the node creation form is prefilled with max(existing)+1; entering a taken suffix or overflowing 1-254 blocks the save with an error.
- **Mandatory IP by node type class + duplicate local IP ban:** every node must carry an IP of its class: local class (router/switch/firewall/ap/other/printer/storage) → `ip_local`; nebula class (server/pc/phone + legacy/unknown type) → `nebula_ip`; internet has no IP at all. Duplicate `ip_local` within a network is banned. Checked at the single validation point (covers `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`): a violation → 400. UI: errors are shown INSIDE the node modal (the toolbar is covered by its overlay); an empty IP Suffix field is auto-filled with max(existing)+1 on save; with type internet the IP fields are hidden. Existing configs are not migrated — the rule fires on the next save of a network.
- **Service and access-link port range:** `ports` in `services` and `access_links` — `any` or numbers 0-65535 (comma-separated list); a port out of range (e.g. `70000`) → 400 «port must be 0-65535» at the single validation point (`ConfigValidator.validate`, covers `POST /api/config`, `POST /api/config/import`, `POST /api/map/import`). Otherwise an invalid Nebula firewall rule would be generated (silent breakage on the node side).

**dev = <net-name>:** the TUN interface name (tun.dev) = the network's DISPLAY name (net-name), WITHOUT the `nebula-` prefix. The default network has net-name = `nebula-net` → dev = `nebula-net` (NOT `nebula-default`); for net-x/net-y the net-name equals the internal name → dev = `net-x`/`net-y`. The network name is limited to 15 characters at creation (IFNAMSIZ=16: the Linux kernel limits TUN interface names to 15 characters, and tun.dev = <net-name> = the network name); a longer name is rejected with 400. Dev is enforced server-side on every save: POST /api/config derives dev from the request-body net-name.

**Storage:**
- The single storage — SQLite `nebula.db` in the state directory (`data/` in Docker, the project root for native runs): all networks (nodes, links, configs) and network admin tokens. The YAML files (`config-nebula.yaml`, `networks/*.yaml`) are NO LONGER created and NOT read as input; the YAML export (`GET /api/config/export`) is rendered on the fly from the DB — no file appears on disk (hand-editing YAML does not change state).
- Each network is a row in the `nebula.db` tables (including `default`). Network name: `[a-zA-Z0-9_-]+`, 1–15 chars (IFNAMSIZ=16 limit, see «dev = <net-name>» above); the name `ca` is reserved.
- Network tokens — the `tokens` table in `nebula.db` (only sha256 hashes are stored); the plaintext token is shown ONCE in the issuance response. `tokens.yaml` is no longer read (legacy file; tokens live only in the DB).

**Output artifacts:**
- Every network — its own directory `output/<net-name>/<node>/` + its own CA at `output/<net-name>/ca/`. The folder name is the network's DISPLAY name (net-name from its config), not the internal identifier: the super-admin network has internal name «default» but its folder is by net-name (e.g. `output/net-homelab/`); there is no «default» among the output folders. The flat `output/<node>/` root no longer exists.

**Roles:**
- **Super-admin** (global `NEBULA_MANAGER_API_TOKEN`): sees all networks; the UI shows the network tab bar and the «Networks» button (create/delete networks, issue/revoke network tokens).
- **Network admin** (token issued via `POST /api/tokens`): sees only their network; tabs hidden; lighthouse is read-only.

**Network-admin restrictions (enforced on the backend; UI hiding is cosmetic only):**
- Admin tokens are issued ONLY for named networks: `POST /api/tokens` with network `default` → 400; a token bound to `default` is rejected at authentication → 401. The `default` network belongs to the super-admin; there is no admin token for it.
- The master config `lighthouse` section is ALWAYS taken from storage: `POST /api/config`, `POST /api/config/import`, `POST /api/map/import` ignore the admin's payload `lighthouse`.
- `POST /api/deploy/deploy-single` and `POST /api/deploy/remove` for a lighthouse node → 403; `POST /api/deploy/push` and dry-run skip lighthouses with reason `lighthouse — super-admin only`.
- `GET /api/config/export-node/{lighthouse}` → 403; generation does not touch the lighthouse.
- Server endpoints (`/api/env/set`, `/api/tokens`, `/api/backup/*`, `/api/ansible-inventory*`, `/api/shutdown`, `/api/auth/rotate`, `/api/certs/rotate-*`) → 403.

**API scoping:** any network endpoint is available with the prefix `/api/net/<network-name>/...` (e.g. `/api/net/office/config`). The middleware rewrites the path and puts the network into a ContextVar — sync and async handlers see it identically. Foreign network for an admin → 403, invalid name → 400.

**Docker:** the state directory is mounted as a whole — `./data:/app/data` (`NEBULA_MANAGER_DATA_DIR=/app/data`): inside it are `nebula.db` (the single storage, + `-wal`/`-shm`) and `.env`; recreating the container without this mount loses network data (the DB). Single-file bind mounts are not used — they break atomic writes (os.replace over a mount point → EBUSY).

## Group-based access control (ACL)

The generator builds `firewall.inbound` for each node's config from its services (Node Services in the UI), the `admin_access` flag and access links (map):

| Node role | Inbound rules |
|-----------|------------------|
| Regular node | Service ports (group: `<service group>` → `<port>`) from peers in its service groups + any from group `admin` (unless `admin_access` is off) |
| Lighthouse | super-admin network (default): any port from group `admin` (unless `admin_access` is off); ADMIN NETWORK (network ≠ default): admin gets ping only (ICMP), no access to ports; from everyone else — no access |

- **Admin** = a node whose Groups contain `admin`. It has access to all nodes in the network (any port), unless the node has `admin_access` off or there is a deny link on the map; exception — the ADMIN-NETWORK lighthouse (network ≠ default): there the admin gets ping only, no access to ports. With `admin_access` off the group admin rule is not generated, but explicit allow links from admin nodes are still materialized per-node (they grant the link ports, not any) — the backend stays in sync with the UI access panel.
- **Shared groups alone no longer grant access** — the "all to all" fix: access is granted only by service groups (service → port), the admin rule and explicit access links (map, explicit mode). Nodes without matching service groups are isolated (Nebula firewall: default deny).
- **Lighthouse:** the Nebula protocol (discovery/handshake) runs over UDP listen.port on the public interface and is not covered by firewall rules; web ports 80/443 are not part of the Nebula protocol and are no longer opened. Non-admin nodes have no access to the lighthouse. **ADMIN-NETWORK lighthouse (network ≠ default)** is the super-admin's machine: the `group: admin → any` rule is NOT generated for it, only an ICMP rule (`proto: icmp`) is generated instead of inbound access — the network admin pings the lighthouse but has no access to its ports (UI mirror: «ping only», the access-grant section is hidden).
- **Outbound is not filtered** (allow-any) — access control happens on the receiving side.
- ⚠️ **Breaking change:** before ACL was enabled, inbound was allow-all on every node. After deploying the new configs, connections between nodes without shared groups will stop working.
- Default: a node without groups gets its certificate signed with group `home` (for identification), but this grants no access — set services and service groups.
