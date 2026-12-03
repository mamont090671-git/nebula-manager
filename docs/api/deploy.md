# Deploy

## GET `/api/deploy`

Get deploy results (from last generate).

**Request:**
```bash
curl http://127.0.0.1:3000/api/deploy
```

**Response:**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS"],
  "errors": [],
  "generated": true,
  "deploy_sh": "/home/mamont/workspace/nebula-manager/deploy.sh"
}
```

---

## POST `/api/deploy`

Generate deploy.sh and deploy to all reachable nodes.

**Body:** `{"passphrase": "secret"}` (optional)

**Request (generate + deploy):**
```bash
curl -X POST http://127.0.0.1:3000/api/deploy \
  -H 'Content-Type: application/json' \
  -d '{"passphrase": "secret"}'
```

**Response:**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS"],
  "deploy_results": {
    "RU": {
      "status": "success",
      "output": "deploy.sh copied, permissions set, deploy.sh executed"
    },
    "ASUS": {
      "status": "success",
      "output": "..."
    }
  },
  "errors": []
}
```

**Response (with errors):**
```json
{
  "lighthouses": ["RU"],
  "hosts": ["ASUS"],
  "deploy_results": {
    "RU": {"status": "success", "output": "..."},
    "ASUS": {"status": "error", "output": "ssh: host unreachable"}
  },
  "errors": ["ASUS: ssh: host unreachable"]
}
```

**Result:** deploy.sh created with configs, certs, and CA cert. Deployed to SSH-able nodes.

---

## GET `/api/deploy/ssh`

Test SSH connectivity to all nodes.

**Request:**
```bash
curl http://127.0.0.1:3000/api/deploy/ssh
```

**Response:**
```json
{
  "results": {
    "RU": {
      "reachable": true,
      "output": "ssh connection ok",
      "elapsed": "0.05s"
    },
    "ASUS": {
      "reachable": false,
      "output": "ssh: host unreachable",
      "elapsed": "30.00s"
    }
  }
}
```

---

## POST `/api/deploy/ssh`

Test SSH connectivity.

**Body (optional):** `{"timeout": 60}` — SSH timeout in seconds (default 30).

**Request (default timeout):**
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/ssh \
  -H 'Content-Type: application/json'
```

**Request (custom timeout):**
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/ssh \
  -H 'Content-Type: application/json' \
  -d '{"timeout": 60}'
```

**Response:** same as GET `/api/deploy/ssh`.
