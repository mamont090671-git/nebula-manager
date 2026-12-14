# Gateway Node and Nodes without SSH

🌐 **Language:** [Русский](gateway.md) | English · [README](../README-EN.md)

> Gateway OS setup on deploy, the "unpack → run → forget" scenario.

## Gateway node: what happens automatically on deploy

When deploying a node with Advertised Routes filled in, **full OS configuration happens with zero manual steps** (`gateway-setup.sh`, packed into the node archive, run from `deploy.sh` step 6.5 as root):
1. **IP forwarding:** `net.ipv4.ip_forward=1` immediately + persistence via `/etc/sysctl.d/99-nebula-gateway.conf`
2. **Firewall manager auto-detection ON THE TARGET NODE** (order: ufw → firewalld → nftables → iptables → warning): the script detects what is installed on the node and applies rules for that variant:
   - **ufw:** `ufw route allow in on <dev> out on <wan> from <overlay> to <CIDR>` + `ufw reload`
   - **firewalld (RHEL family):** detected via `systemctl is-active firewalld`; rules use the native `firewall-cmd --direct --passthrough` (MASQUERADE + FORWARD ACCEPT + conntrack established) — stored in firewalld config and survive `firewall-cmd --reload`, no conflict with raw `nft -f`
   - **nftables:** declarative `/etc/nftables-nebula.conf` (table `nebula_routing`: nat postrouting masquerade + filter forward accept) → `nft -f`
   - **iptables:** `-t nat POSTROUTING MASQUERADE` + `FORWARD` conntrack/accept rules
3. **WAN interface auto-detected** (node's default route)
4. **Idempotency:** re-deploy does not duplicate rules (`ufw status` / `iptables -C` checks / nft table flush+rewrite)
5. **Persistence:** systemd oneshot unit `nebula-gateway-os.service` (self-install to `/usr/local/sbin/nebula-gateway-os.sh`) — rules survive reboot

Limitations: OS automation is IPv4-only (v6 unsafe_routes work at the nebula level, v6 OS forwarding is configured separately); subnet→overlay direction (subnet device initiates connection into overlay) requires additional rules on subnet devices — out of scope.

## Nodes without SSH target: archive = full automation

Nodes without `ssh_target` (cannot be deployed over SSH) get `deploy.sh` in their archive — the **"unpack → `sudo bash deploy.sh` → forget"** scenario. The script:
- detects the launch mode automatically: **manual** (files next to the script — user unpacked the archive) or **push** (archive in the private staging dir `/tmp/nebula-stage-<node>/` — scp'ed by the manager); running as an unprivileged user gives a clear "run as root" error;
- detects the node architecture (`uname -m`) and downloads nebula v1.12.0 binaries (skips download if the required version is already installed);
- installs config into `/etc/nebula-<network-name>/` (path derived from the network name; identical for all nodes of a network), creates and enables `nebula-<network-name>.service`;
- if the node is a gateway (advertised_routes filled in), runs `gateway-setup.sh`: ip_forward + firewall (ufw/firewalld/nftables/iptables — auto-detected on the node) + persistence via `nebula-gateway-os.service`.
