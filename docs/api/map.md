# Topology Map

## GET `/api/map`

Get topology map as JSON.

**Request:**
```bash
curl http://127.0.0.1:3000/api/map
```

**Response:**
```json
{
  "lighthouses": [
    {
      "name": "RU",
      "nebula_ip": "10.0.0.1/24",
      "groups": "home"
    }
  ],
  "hosts": [
    {
      "name": "ASUS",
      "nebula_ip": "10.0.0.2/24",
      "groups": "home"
    },
    {
      "name": "GPD-WIN-4",
      "nebula_ip": "10.0.0.3/24",
      "groups": "home"
    }
  ]
}
```

**Response `404`:**
```json
{"detail": "config-nebula.yaml not found"}
```

---

## POST `/api/map`

Generate topology map from config.

**Request (same as GET):**
```bash
curl -X POST http://127.0.0.1:3000/api/map \
  -H 'Content-Type: application/json'
```

**Response:** same as GET `/api/map`.
