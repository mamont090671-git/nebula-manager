# Nebula Manager — REST API Documentation

Server: `http://127.0.0.1:3000`

## Authentication

All endpoints require API token (if enabled via `NEBULA_MANAGER_API_TOKEN`):

```bash
curl -H 'X-API-Token: <token>' http://127.0.0.1:3000/api/config
# or
curl -H 'Authorization: Bearer <token>' http://127.0.0.1:3000/api/config
```

## Contents

- [Configuration](config.md)
- [Certificates](certs.md)
- [Deploy](deploy.md)
- [Topology Map](map.md)
- [Environment](env.md)
- [Backup & Inventory](misc.md)

[Русская версия / Russian version](README-ru.md)
