# Certificates

## POST `/api/certs/generate-ca`

Generate CA certificate.

**Body:** `{"passphrase": "secret"}` (optional, for CA key encryption)

**Request (no encryption):**
```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca \
  -H 'Content-Type: application/json'
```

**Request (with encryption):**
```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "my-secret"}'
```

**Response (new CA generated):**
```json
{
  "ok": true,
  "ca_dir": "/home/mamont/workspace/nebula-manager/output/ca",
  "encrypted": true
}
```

**Response (CA already exists):**
```json
{
  "ok": true,
  "ca_dir": "...",
  "encrypted": true,
  "exists": true
}
```

**Response `500` — nebula-cert not found:**
```json
{"detail": "nebula-cert not found. Install in for-all/ or PATH."}
```

**Response `500` — generation error:**
```json
{"detail": "CA generation failed: ..."}
```

**Result:** files `output/ca/ca.crt` and `output/ca/ca.key`

---

## POST `/api/certs/generate-host-certs`

Sign certificates for all nodes (lighthouse + hosts).

**Body:** `{"passphrase": "secret"}` (if CA key is encrypted)

**Request:**
```bash
curl -X POST http://127.0.0.1:3000/api/certs/generate-host-certs \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "secret"}'
```

**Response (success):**
```json
{
  "success": ["RU", "ASUS", "GPD-WIN-4", "GPD-WIN-5"],
  "failed": []
}
```

**Response (with errors):**
```json
{
  "success": ["RU", "ASUS"],
  "failed": [
    ["GPD-WIN-4", "invalid IPv6 'fd00::1:0::1' — regenerate config"],
    ["GPD-WIN-5", "timeout"]
  ]
}
```

**Result:** for each node — `output/<NODE>/node.crt` and `output/<NODE>/node.key`

---

## GET `/api/certs/status`

Status of all certificates (CA + host).

**Request:**
```bash
curl http://127.0.0.1:3000/api/certs/status
```

**Response:**
```json
{
  "ca": {
    "notAfter": "2027-01-01T00:00:00Z"
  },
  "hosts": [
    {
      "name": "RU",
      "node": "RU",
      "notAfter": "2027-01-01T00:00:00Z",
      "daysLeft": 365,
      "expired": false,
      "expiring_soon": false
    },
    {
      "name": "ASUS",
      "node": "ASUS",
      "notAfter": "2026-12-15T00:00:00Z",
      "daysLeft": 12,
      "expired": false,
      "expiring_soon": true
    }
  ],
  "lighthouses": []
}
```

**Response `404` — CA not found:**
```json
{"detail": "CA not found"}
```

---

## GET `/api/certs/ca-key-status`

Check if CA key is encrypted.

**Request:**
```bash
curl http://127.0.0.1:3000/api/certs/ca-key-status
```

**Response (key exists and encrypted):**
```json
{"exists": true, "encrypted": true}
```

**Response (key not encrypted):**
```json
{"exists": true, "encrypted": false}
```

**Response (key not exists):**
```json
{"exists": false}
```

---

## GET `/api/certs/renew-expiring`

Certificates expiring within N days (default 30).

**Request:**
```bash
curl 'http://127.0.0.1:3000/api/certs/renew-expiring?days=30'
```

**Response:**
```json
{
  "expiring": 2,
  "certs": [
    {
      "name": "ASUS",
      "node": "ASUS",
      "notAfter": "2026-12-15T00:00:00Z",
      "daysLeft": 12,
      "expired": false,
      "expiring_soon": true
    }
  ]
}
```

---

## GET `/api/certs/download-ca`

Download CA certificate only (ca.key stays on server).

**Request:**
```bash
curl -o ca-certs.tar.gz http://127.0.0.1:3000/api/certs/download-ca
```

**Response:** archive `ca-certs.tar.gz` containing `ca.crt`

**Response `404`:**
```json
{"detail": "CA not found"}
```
