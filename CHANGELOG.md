# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

### Features
- feat(settings): configurable ping interval — `GET/POST /api/settings` key `ping_interval` (5-300 seconds, default 30); "Ping interval" field in the Network Settings window; applied live without page reload (timer restart); stored in DB + localStorage for instant effect across reloads; cache-bust app.js?v=74
- feat(deploy): multi-platform deployment support — automatic init system detection (systemd/openwrt) and appropriate deploy script selection; OpenWrt procd support (`deploy-openwrt.sh`); platform-specific service management functions (`_stop_service`, `_reload_service`); unsupported systems refused with manual installation suggestion

### Fixes
- fix(deploy): root-check on the prep stage — a non-root `ssh_target` no longer "deploys" silently: the manager verifies `id -u == 0` on the node before scp/launch and returns a clear error instead of a fire-and-forget "launched" (deploy.sh requires root; under a regular user it exited silently, which the manager never saw)

### Removed
- refactor(generator): dead methods `load_template` and `build_inline_ca_block` removed (zero production callers — the template is read directly in `api/config.py`, inline PEM blocks are built by `build_inline_pem_block`); their test anchors removed, `template` fixtures switched to direct `TEMPLATE_PATH` import

## [v0.1.9] - 2026-12-24

### Features
- feat(firewall): `subnet_access_group` node field — the group whose members get full access (any port) to all advertised subnets of the gateway; the generator adds a `local_cidr` firewall rule for that group per advertised subnet (standard Nebula `group` + `local_cidr` pairing, required since v1.10.0); new "Subnet access group" input next to Advertised Routes in the node modal
- feat(map): super-admin summary map — `GET /api/map/export-all` (super-admin only); admin-network cards on the super-admin map; dashed line to the bound lighthouse; Delete button on the network card
- feat(networks): block/unblock of admin networks — `POST /api/networks/{name}/block|unblock`; blocking stops the Nebula service on the lighthouse (nodes lose connectivity); the `default` network is not blockable — 409
- feat(networks): "lighthouse for new networks" setting — `GET/POST /api/settings` (super-admin only); `bound_lighthouse` field in the new network config; existing networks are not re-bound
- feat(networks): network scaffold (CA + lighthouse config) is generated at creation into `output/<network-name>/` (`generate_scaffold`), not via a separate Generate button
- feat(output): output artifacts always go to `output/<network-name>` — by display name (net-name), not internal identifier; every network has a folder, including default
- feat(ui): card transparency — numeric percentage field in the Network Settings window
- feat(installer): `install.sh` supports `curl -fsSL <url> | bash` — bootstrap downloads the repo to `~/nebula-manager` when run outside a clone and re-runs from the copy; prompts read via `/dev/tty` (stdin is the script pipe under curl|bash); final choice of systemd service (auto-start on boot) or manual run; nebula-cert pre-downloaded (on-demand fallback in the app)

### UI
- fix(ui): lighthouse of an ADMIN network (network ≠ default) — "ping only" on the map and in popups instead of full access; the "Grant access to me" section is hidden for ping-only lighthouses; the "acc" counter on node cards does not count ping as access
- fix(ui): role fix for the "admin-network lighthouse" check — for a network admin ACTIVE_NETWORK stays 'default' (network tabs are super-admin only), so the check goes through isAdminNetworkView (SERVER_ROLE === 'network' || ACTIVE_NETWORK !== 'default'); previously under a network admin the lighthouse showed full access
- fix(ui): a new network's card appears on the map immediately — createNetwork reloads the map
- fix(ui): button styles in the Networks modal — list-row buttons had no CSS (native browser look)
- fix(ui): toolbar button labels — "Networks" → "+ Networks", "Nebula" → "Generate Configs" (the purpose of each button is now clear at a glance)
- fix(ui): confirm modal now stacks above all other modals (explicit z-index 250) — the CA rotation wizard no longer covers the confirmation dialog ("Start" → confirm was visible but unclickable); Escape closes only the topmost dialog instead of the whole stack of open modals

### Fixes
- fix(deploy): systemd unit now named after the NODE (`nebula-<node>.service`) instead of the network (`nebula-<network>.service`) — the internal network name (e.g. 'default') no longer appears in unit names; deploy.sh migrates away the old per-network unit on the next deploy; block/unblock, CA-rotation trust reload and node remove target the per-node unit
- fix(security): lighthouse — black box for the network admin: `/api/map/export` and `/api/config` do not expose the lighthouse's `ssh_target` / `public_ip` / `ip_local`; `/api/ping` pings the lighthouse only by nebula address
- fix(generator): lighthouse of an ADMIN network (network ≠ default) — the `group: admin → any` rule is NOT generated; instead of empty inbound an ICMP rule is generated (`proto: icmp`, `host: any`): lighthouse ping is preserved, the admin network has no access to its ports; the default-network lighthouse is unchanged (admin → any); multi-network RU/EN docs brought in line
- fix(firewall): advertised-subnet `local_cidr` rules now come only from the explicit `subnet_access_group` — dropped the automatic per-service-group `local_cidr` generation, so a gateway's service groups no longer get implicit full access to advertised subnets (previously the firewall could list several groups for the subnet instead of the single intended one)

### Removed
- refactor(docker): Docker/container support removed — `Dockerfile`, `docker-compose.yml`, `docker-compose.dev.yml`, `.dockerignore`, `entrypoint.sh` and the `docker-publish` CI workflow deleted; bare metal (`install.sh` + `run.sh`) is now the primary supported deployment. Reason: containerization only added a layer of access-permission problems (container UID vs host file ownership, chmod, SELinux, volume mounts) without simplifying the package — Docker should make working with it simpler and more convenient, not a source of hassle. Docs (README EN/RU, architecture EN/RU, multi-network EN/RU, SECURITY, .env.example), code comments and Docker-bound test anchors brought in line

## [v0.1.8] - 2026-12-22

### Features
- feat(db): SQLite (WAL) — single source of truth for network state. Networks, nodes, links and network-admin tokens are stored in `nebula.db` (state catalog). Backup `POST /api/backup/create` includes a consistent DB snapshot (SQLite backup API); export `GET /api/config/export` renders from the DB. Concurrent writes: busy_timeout + retry on "database is locked"
- feat(access): service-based access model — node services `services: [{group, ports, proto}]` (service-group → port → protocol) + `admin_access` flag; per-service firewall (`group: G → port`) instead of "all to all" via shared groups; auto admin link on the map (explicit admin → node arrow); panel mirror `groupReachable`/`effectiveAccess`
- feat(access): access links — access_links data model (map import/export, validator), explicit-mode firewall generation from links, map with drag-created links, focus panel, counters on cards
- feat(auth): API-token rotation modal — new token display with a Copy button, auto-save

### Performance
- perf(generate): parallel certificate signing and archive packing during config generation — per-node stages run via ThreadPoolExecutor (GENERATE_MAX_WORKERS = min(cpu_count, 8)) instead of a sequential loop; on 200+ nodes generation no longer bottlenecks on nebula-cert signatures and gzip packing; packing result is identical to sequential (anchor test); a single node's packing failure no longer crashes the whole generation (skip + log instead of 500)

### UI
- feat(ui): node modal — "Node Services" block (group + ports + protocol) and "Admin access" flag; auto admin link on node creation
- refactor(ui): removal of topology links (physical/wifi/virtual/cellular) — replaced by access links (renderLinks, type picker, link modal, popup removed)
- fix(ui): "+ Add service" button and service-row ✕ in the node modal — unified modal style instead of native browser buttons (dark surface, border, hover); cache-bust app.js?v=54
- fix(ui): node-modal checkboxes — unified dark style (appearance:none: dark square with border, checked — accent fill with dark checkmark) instead of native white browser graphics

### Fixes
- refactor(security): removed dead purge_network_tokens delegate and its repository function — zero callers, network token deletion is performed by repository.delete_network (inline in the same transaction)
- fix(deploy): deploy filter (deploy_configs and CA-rotation trust phase) checks nebula_ip directly instead of the stale derived _deployable flag — a node with a Nebula IP and _deployable=false is no longer skipped with "no nebula IP"; the ca.crt copy loop during generation uses the same filter (physical types + nebula_ip), dead _deployable mutation removed
- fix(api): read endpoints (config generation, deploy dry-run/push/remove/deploy-single, map export, ansible inventory, CA generation) are no longer gated on the YAML artifact's presence — 404 only when the network exists nowhere (DB + YAML); with a lost artifact but the network in the DB (SQLite priority) endpoints serve data from the DB
- fix(security): CA-rotation deploy is gated by ALLOW_DEPLOY (fail-closed) — rotate-deploy no longer bypasses the mass-deploy gate; /api/certs/rotate-* is super-admin only (network admin gets 403)
- fix(security): API token is no longer printed to container stdout (entrypoint.sh) — stdout = docker logs, the token would live in logs forever; token in .env (0600), one-time display — in the UI rotation modal (install.sh — local terminal, one-time — left as is)
- fix(config): dead _links: [] key in the config-nebula.yaml default template replaced with access_links: [] — the code model is access_links, _links is no longer read anywhere
- fix(generator): removed dead _auto_reachable method + its tests (called only by tests, drifted from the JS mirror groupReachable — the latter accounts for deny links, Python did not); comment in app.js brought in line
- fix(validator): port range 0-65535 for each port of services.ports and access_links.ports (like advertise_addrs) — port "70000" no longer passes validation and does not produce an invalid firewall rule
- fix(generator): explicit allow link from an admin node is materialized per-node when admin_access=false or admin deny — in sync with UI effectiveAccess (previously the panel showed "access allowed" but there was no config for the admin)
- fix(generator): router removed from PHYSICAL_TYPES — router gets config and certificate like other nodes (router can run nebula-agent); generation filters check nebula_ip directly instead of the stale derived _deployable flag
- fix(generator): removed 80/443 firewall rules from the lighthouse — web ports are not the Nebula protocol (node↔lighthouse traffic goes over UDP listen.port on the public interface); non-admin nodes have no lighthouse access; frontend groupReachable mirror and multi-network RU/EN docs brought in line
- fix(ui): saving nodes of type router/switch/firewall/ap/other — nebula IPv4+IPv6 is now computed from Base+Suffix for ALL node types like the rest (the old rule "network devices get no nebula" was cancelled 2026-12-21), suffix is always preserved; the validator no longer rejects saving "has IP but no ip_suffix"
- fix(ping): node-card IPv6 addresses are now pinged and highlighted green when reachable (reverts decision D2): collect_ping_targets collects nebula_ip.ipv6, data-ip on the v6 row; the fast_ping binary supported IPv6 from the start

### Removed
- refactor(db): YAML configuration storage removed — `config-nebula.yaml` and `networks/*.yaml` are no longer created or read; `nebula.db` is the single storage and input. YAML export (`GET /api/config/export`) is rendered on the fly from the DB (no file on disk), manual YAML edits do not affect state. Removed: importer `api/db_import.py` (startup YAML → DB and tokens.yaml → tokens table migration), YAML-artifact startup migrations (`migrate_network_dev_names`, `migrate_duplicate_network_ports`, `migrate_lighthouse_am_relay`, `migrate_ssh_target_strip_path`) and config backup/protection (`_backup_config`/`_protect_config`), `CONFIG_PATH`/`NETWORKS_DIR`/`NEBULA_CONFIG_PATH`/`NETWORKS_DIR_OVERRIDE` paths, `get_config_path`/`active_config_path`/`ensure_networks_dir` helpers. `entrypoint.sh` creates only `.env` on first run (DB — on first network save). Backup `POST /api/backup/create` — consistent DB snapshot + `output/` (no YAML config). 404 for a missing network — "Network config not found" (previously "config-nebula.yaml not found"). Network-admin tokens are issued and verified in the DB; the importer that migrated tokens.yaml at startup is removed

## [v0.1.7] - 2026-12-19

### Fixes
- fix(ui): crypto.randomUUID() polyfill for HTTP without localhost

### Docs
- docs: NET_RAW warning for ping in README and Cockpit instructions
- docs: CHANGELOG.md — changelog from v0.1.0 to v0.1.6

### CI
- ci(docker): automatic changelog generation and GitHub Release creation on tag push

## [v0.1.6] - 2026-12-19

### Docker
- feat: LABEL with instructions and documentation links in the image
- fix: defaults ALLOW_DEPLOY=false, ALLOW_NETWORKS=false in entrypoint.sh (fail-closed)
- fix: entrypoint works out of the box without manual chown
- feat: entrypoint — auto-creation of .env and config-nebula.yaml on first run
- docs: full container startup instructions (Docker, Podman, SELinux, Cockpit, troubleshooting, security)
- docs: .env.example updated — LOG_LEVEL, TOKEN_EXPIRES_AT, path overrides

### UI
- fix: network name ON THE MAP (large overlay)
- feat: current-network indicator in the toolbar
- fix: active network-button color
- ui: all strings in English (Russian placeholders/labels removed)

### Features
- feat(advertise_addrs): P1-P7 — announcing additional addresses (port forwarding, multiple paths)
- feat(handshakes): P1-P8 — handshake tuning (try_interval, retries, buffers)
- feat(routines): P1-P6 — placeholder, generator, validator, storage, API, UI
- feat(flags): ALLOW_DEPLOY/ALLOW_NETWORKS default False (fail-closed)
- feat(logging): RotatingFileHandler to cap log size
- feat(logging): log level via NEBULA_MANAGER_LOG_LEVEL in .env
- feat(logging): P1-P5 — API endpoint logging
- feat(run.sh): background launch with file logging

### Fixes
- fix(routines): fixed broken HTML in net-settings-modal
- fix(generator): static_host_map — all lighthouses with empty port (fallback 4242)

### Docs
- docs: added routines/handshakes/advertise_addrs sections to usage-EN.md and usage.md
- docs(routines): P8 — README (EN/RU) multithreading

### Tests
- test(routines): P7 — generator and validator tests
- test(rbac): update test for ENTRYPOINT instead of CMD

## [v0.1.1] - 2026-12-17

### Features
- Multi-network + RBAC: network isolation, per-network admin tokens
- CA rotation without downtime: Dual-CA scenario (5 steps)
- Gateway OS automation: ip_forward + firewall (ufw/firewalld/nft/iptables)
- Archive-based deploy: "Unpack → run → forget" for SSH-less nodes
- Visual topology editor: 100000×100000px canvas, draggable nodes
- 41 REST API endpoints
- fast_ping: live ping status via C binary (pthreads, setcap CAP_NET_RAW)

### Infrastructure
- Multi-arch Docker image (amd64/arm64) on GHCR
- CI: pytest matrix 3.11–3.14, ruff, docker publish
- Atomic writes: tmp + fsync + rename
- Two-level locking: threading.RLock + fcntl.flock

## [v0.1.0] - 2026-12-14

### Initial release
- Visual topology editor for Nebula VPN
- Node management (add/edit/delete)
- Config generation and deployment
- CA and certificate management
- Web UI + REST API
