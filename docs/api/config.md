# Configuration

## GET `/api/config`

Get master config `config-nebula.yaml`.

**Request:**
```bash
curl http://127.0.0.1:3000/api/config
```

**Response `200 OK`:**
```json
{
  "net-name": "nebula-net",
  "lighthouse": {
    "RU": {
      "groups": "home",
      "nebula_ip": {"ipv4": "10.0.0.1/24", "ipv6": "fd00::1/64"},
      "port": "4242",
      "ssh_target": "user@1.2.3.4:22",
      "am_lighthouse": true,
      "am_relay": false,
      "_deployable": true
    }
  },
  "hosts": {
    "ASUS": {
      "groups": "home",
      "nebula_ip": {"ipv4": "10.0.0.2/24"},
      "port": "4242",
      "ssh_target": "user@5.6.7.8:22",
      "am_relay": false,
      "_deployable": true
    }
  },
  "relay_servers": ["10.0.0.1"],
  "blocklist": []
}
```

**Response `404`:**
```json
{"detail": "config-nebula.yaml not found"}
```

---

## POST `/api/config`

Save master config. Auto-validates and creates backup.

**Request:**
```bash
curl -X POST http://127.0.0.1:3000/api/config \
  -H 'Content-Type: application/json' \
  -d '{
    "net-name": "nebula-net",
    "lighthouse": {
      "RU": {
        "groups": "home",
        "nebula_ip": {"ipv4": "10.0.0.1/24", "ipv6": "fd00::1/64"},
        "port": "4242",
        "ssh_target": "user@1.2.3.4:22",
        "am_lighthouse": true
      }
    },
    "hosts": {},
    "relay_servers": ["10.0.0.1"],
    "blocklist": []
  }'
```

**Response `200 OK`:**
```json
{"ok": true, "message": "Config saved"}
```

**Response `400` — validation failed:**
```json
{"detail": "Validation error: hosts.RU: nebula_ip.ipv4 format invalid"}
```

---

## POST `/api/config/validate`

Validate config. If body omitted, reads `config-nebula.yaml`.

**Request (with body):**
```bash
curl -X POST http://127.0.0.1:3000/api/config/validate \
  -H 'Content-Type: application/json' \
  -d '{"net-name": "nebula-net"}'
```

**Request (without body — reads file):**
```bash
curl -X POST http://127.0.0.1:3000/api/config/validate
```

**Response:**
```json
{"valid": true, "error": null}
```
or
```json
{"valid": false, "error": "hosts.RU: nebula_ip.ipv4 format invalid"}
```

---

## GET `/api/config/template`

Get config template (`templates/config.yaml`).

**Request:**
```bash
curl http://127.0.0.1:3000/api/config/template
```

**Response `200 OK`:**
```json
{
  "template": "listen:\n  addr: {{LISTEN_HOST}}:{{LISTEN_PORT}}\n  ... (full Nebula config template)"
}
```

**Response `404`:**
```json
{"detail": "Template not found"}
```

---

## POST `/api/config/generate`

Generate configs + certificates for all nodes.

**Steps:**
1. Load `config-nebula.yaml`
2. Assign IPs via `IPAllocator` (if `ip_suffix` present)
3. Download `nebula-cert` v1.12.0 from GitHub if not in `for-all/`
4. Generate CA if `output/ca/ca.crt` missing
5. Sign host certificates
6. Render `config.yaml` for each node via template
7. Create `deploy.sh` for nodes with `ssh_target`
8. Copy `ca.crt` to nodes

**Request:**
```bash
curl -X POST http://127.0.0.1:3000/api/config/generate \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "secret"}'
```

**Response:**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS", "GPD-WIN-4", "GPD-WIN-5"],
  "errors": []
}
```

**With warnings:**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS"],
  "errors": [],
  "warnings": ["Node 'GPD-WIN-4' has IP but no ip_suffix"]
}
```

---

## GET `/api/config/export`

Download `config-nebula.yaml` as file.

**Request:**
```bash
curl -o config-nebula.yaml http://127.0.0.1:3000/api/config/export
```

**Response headers:**
```
Content-Disposition: attachment; filename="config-nebula.yaml"
Content-Type: text/yaml
```

---

## POST `/api/config/import`

Upload `config-nebula.yaml` (multipart/form-data).

**Request:**
```bash
curl -X POST http://127.0.0.1:3000/api/config/import \
  -F 'file=@config-nebula.yaml'
```

**Response `200 OK`:**
```json
{"ok": true, "message": "Config imported"}
```

**Response `400` — invalid YAML:**
```json
{"detail": "Invalid YAML: mapping values are not allowed here"}
```

**Response `400` — validation failed:**
```json
{"detail": "Validation error: hosts.RU: nebula_ip.ipv4 format invalid"}
```
