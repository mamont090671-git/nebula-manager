# Карта (Topology Map)

## POST `/api/map/import`

Импорт карты (nodes/links) → config-nebula.yaml.

**Тело:**
```json
{
  "nodes": [
    {
      "label": "RU",
      "name": "RU",
      "type": "lighthouse",
      "ip_nebula": "10.0.0.1/24",
      "ipv6_nebula": "fd00::1/64",
      "port_nebula": "4242",
      "ip_public": "1.2.3.4",
      "ip_local": "192.168.1.100",
      "groups": "home",
      "is_lh": true,
      "is_relay": false,
      "ssh_target": "user@1.2.3.4:22",
      "desc": "Main lighthouse",
      "use_relays": true
    },
    {
      "label": "ASUS",
      "name": "ASUS",
      "type": "host",
      "ip_nebula": "10.0.0.2/24",
      "port_nebula": "4242",
      "ip_public": "5.6.7.8",
      "groups": "home",
      "is_lh": false,
      "ssh_target": "user@5.6.7.8:22"
    }
  ],
  "links": [
    {
      "source": "RU",
      "target": "ASUS",
      "source_label": "",
      "target_label": ""
    }
  ],
  "cloud": {
    "visible": true,
    "x": 500,
    "y": 100,
    "name": "Internet"
  }
}
```

**Ответ:**
```json
{"ok": true, "lighthouses": 1, "hosts": 1}
```

**Ответ `400` — кириллица в имени:**
```json
{"detail": "Имя узла содержит кириллицу: 'Россия'. Только a-z, A-Z, 0-9, -, _"}
```

**Ответ `400` — валидация не прошла:**
```json
{"detail": "Validation error: hosts.ASUS: nebula_ip.ipv4 format invalid"}
```

**Структура тела:**
- `nodes[]`: массив узлов с полями:
  - `label` — имя на карте (обязательно)
  - `name` — имя для сертификата (ASCII)
  - `type` — `lighthouse`, `host`, `router`, `switch`, `printer`, `phone`, `storage`, `internet`
  - `ip_nebula` — IPv4 адрес с CIDR
  - `ipv6_nebula` — IPv6 адрес с CIDR
  - `port_nebula` — порт Nebula (по умолчанию `4242`)
  - `ip_public` — публичный IP для lighthouse
  - `ip_local` — локальный IP
  - `groups` — группы nebula (через запятую или массив)
  - `is_lh` — флаг lighthouse
  - `is_relay` — флаг relay
  - `ssh_target` — `user@host:port` для деплоя
  - `desc` — описание
  - `use_relays` — использовать relays
  - `base_ipv4` / `base_ipv6` — базовый IP для авто-назначения
  - `ip_suffix` — суффикс для авто-назначения
- `links[]`: массив связей:
  - `source` — имя узла-источника
  - `target` — имя узла-приёмника
  - `source_label` — метка у источника
  - `target_label` — метка у приёмника
- `cloud`: позиция и имя облака Internet

---

## GET `/api/map/export`

Экспорт config-nebula.yaml → карта (nodes/links).

**Запрос:**
```bash
curl http://127.0.0.1:3000/api/map/export
```

**Ответ:**
```json
{
  "nodes": [
    {
      "id": "RU",
      "label": "RU",
      "type": "lighthouse",
      "ip_nebula": "10.0.0.1/24",
      "ipv6_nebula": "fd00::1/64",
      "port_nebula": "4242",
      "ip_public": "1.2.3.4",
      "groups": ["home"],
      "is_lh": true,
      "is_relay": false,
      "use_relays": true,
      "ssh_target": "user@1.2.3.4:22",
      "ip_local": "192.168.1.100",
      "desc": "Main lighthouse",
      "has_nebula": true,
      "x": 500,
      "y": 100,
      "ip_suffix": 2,
      "base_ipv4": "10.0.0",
      "base_ipv6": "fd00::"
    }
  ],
  "links": [
    {"source": "RU", "target": "ASUS", "source_label": "", "target_label": ""}
  ],
  "cloud": {
    "visible": true,
    "x": 500,
    "y": 100,
    "name": "Internet"
  }
}
```

**Ответ `404`:**
```json
{"detail": "config-nebula.yaml not found"}
```

**Ответ `400`:**
```json
{"detail": "Invalid config"}
```
