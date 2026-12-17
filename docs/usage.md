# Сценарий использования

🌐 **Язык:** Русский | [English](usage-EN.md) · [README](../README.md)

> Аутентификация и пошаговый сценарий: первый узел → остальные → генерация → деплой.

## Аутентификация

**По умолчанию включена.** При первом запуске, если `NEBULA_MANAGER_API_TOKEN` не установлен — генерируется случайный токен со сроком 30 дней, пишется в `.env` (права 0600).

Настроить вручную — на сервере:
```bash
# Через скрипт (автоматически перезапустит сервер):
./enable-auth.sh --enable "moya-sekretnaya-fraza"

# Или вручную (токен пишется в .env):
export NEBULA_MANAGER_API_TOKEN="moya-sekretnaya-fraza"
```

Проверить статус: `./enable-auth.sh --status`

После этого в браузере появится токен-модал при входе — ввести тот же токен.

Перевыпуск: `./enable-auth.sh --rotate`

## Использование

> **Порядок:** первый узел → экспорт → остальные узлы → авто.

### Шаг 1: Первый узел (Lighthouse)

Нажать `+ Node` → заполнить:

1. **Name** → `mh`
2. **Type** → `Server`
3. **Nebula Port** → `1194` (если оставить пустым — используется стандартный порт Nebula 4242: и в listen, и в static_host_map)
4. **IP Suffix** → `101` (обязательно! валидатор требует 1-254)
5. **Public IP** → `85.140.x.x` (если есть — нужен для static_hosts маяка/ретрансляции; валидатор его не требует)
6. **Groups** → `home,ssh,ssh_lan`
7. **Lighthouse** → ✓
8. **Relay** → ✓
9. **SSH target** → `root@85.140.x.x`
10. **Description** → (необязательно)

**НЕ заполнять:** Nebula IP, IPv6 Nebula, Base IPv4, Base IPv6, Local IP, IP Suffix (авто), IPv4, IPv6, Сеть.
**НЕ ставить:** Use relays (узлу-релю не нужно использовать ретрансляцию).

Нажать `Save`.

> **Примечание:** config-nebula.yaml создаётся автоматически при сохранении первого узла.

### Шаг 2: Остальные узлы (автозаполнение)

Нажать `+ Node` → заполнить:

1. **Name** → `fl-hysteria`
2. **Public IP** → `85.140.y.y` (если есть — не у всех узлов публичный IP)
3. **SSH target** → `root@85.140.y.y` (не обязательно, но желательно)
4. **Lighthouse** → ✓ (если тоже lighthouse)
5. **Relay** → ✓ (если relay)

**Авто из config-nebula.yaml:**

| Авто | Откуда |
|------|--------|
| Base IPv4 | из lighthouse |
| Base IPv6 | из lighthouse |
| IP Suffix | suffix_lh + 1 |
| Nebula IP | Base IPv4 + Suffix |
| IPv6 Nebula | Base IPv6 + Suffix |
| Nebula Port | порт lighthouse |

### 2. Экспорт в config-nebula.yaml
```bash
curl -X POST http://127.0.0.1:3000/api/map/import \
  -H 'Content-Type: application/json' \
  -d '{"nodes": [...], "links": [...]}'
```

### 3. Генерация конфигов
```bash
curl -X POST http://127.0.0.1:3000/api/config/generate
```

### 4. Генерация CA с шифрованием
```bash
# Passphrase ТОЛЬКО через ENV (не в YAML!)
export NEBULA_CA_PASSPHRASE="my-secret"
curl -X POST http://127.0.0.1:3000/api/certs/generate-ca
```

Результат: `{"ok": true, "ca_dir": "...", "encrypted": true}`

### 5. Деплой

#### Деплой на все узлы
```bash
# Dry-run
curl -X POST http://127.0.0.1:3000/api/deploy/dry-run

# Push (то же)
curl -X POST http://127.0.0.1:3000/api/deploy/push
```

#### Удаление Nebula с узла
```bash
curl -X POST http://127.0.0.1:3000/api/deploy/remove \
  -H 'Content-Type: application/json' \
  -d '{"node": "FL-hysteria"}'
```

### 6. Инвентарь Ansible
```bash
curl http://127.0.0.1:3000/api/ansible-inventory
```
