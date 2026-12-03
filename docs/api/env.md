# Environment

## GET `/api/env`

Get server environment (paths, config file location, etc.).

**Request:**
```bash
curl http://127.0.0.1:3000/api/env
```

**Response:**
```json
{
  "config_file": "/home/mamont/workspace/nebula-manager/config-nebula.yaml",
  "config_dir": "/home/mamont/workspace/nebula-manager",
  "output_dir": "/home/mamont/workspace/nebula-manager/output",
  "certs_dir": "/home/mamont/workspace/nebula-manager/output/ca",
  "nebula_cert_path": "/home/mamont/workspace/nebula-manager/for-all/nebula-cert",
  "config_exists": true,
  "ca_exists": true,
  "config_nebula_exists": true
}
```

**Response (when config not found):**
```json
{
  "config_file": "...",
  "config_dir": "...",
  "config_exists": false
}
```

---

## POST `/api/env`

Same as GET.

**Request:**
```bash
curl -X POST http://127.0.0.1:3000/api/env \
  -H 'Content-Type: application/json'
```

**Response:** same as GET `/api/env`.
