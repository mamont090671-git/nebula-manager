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

> **Примечание:** состояние сети сохраняется в SQLite (`nebula.db`) — единственное хранилище; YAML-файлы не создаются.

### Шаг 2: Остальные узлы (автозаполнение)

Нажать `+ Node` → заполнить:

1. **Name** → `fl-hysteria`
2. **Public IP** → `85.140.y.y` (если есть — не у всех узлов публичный IP)
3. **SSH target** → `root@85.140.y.y` (не обязательно, но желательно)
4. **Lighthouse** → ✓ (если тоже lighthouse)
5. **Relay** → ✓ (если relay)

**Автозаполнение из состояния сети (БД):**

| Авто | Откуда |
|------|--------|
| Base IPv4 | из lighthouse |
| Base IPv6 | из lighthouse |
| IP Suffix | suffix_lh + 1 |
| Nebula IP | Base IPv4 + Suffix |
| IPv6 Nebula | Base IPv6 + Suffix |
| Nebula Port | порт lighthouse |

### 2. Импорт карты (топология → конфиг сети в БД)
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

> **Обязательные условия деплоя из интерфейса** (`/api/deploy/push`, кнопка «D» / `/api/deploy/deploy-single`):
> 1. **`ssh_target` — только ROOT**: формат `root@<ip>` (например, `root@85.140.x.x`). `deploy.sh` на узле проверяет `id -u` == 0; **обычный пользователь НЕ годится — скрипт сразу выходит с «ERROR: запустите от root», и ничего не устанавливается**.
> 2. **Программа пароль НЕ запрашивает**: `ssh`/`scp` вызываются неинтерактивно, поэтому доступ по SSH без пароля (ключ/агент/сертификат) должен быть уже настроен на хосте менеджера.
> 3. **«launched» ≠ «задеплоено»**: деплой fire-and-forget — менеджер показывает успех, не проверяя результат на узле. Если `ssh_target` указан обычным пользователем, деплой молча провалится (предупреждения от программы не будет). Проверяйте на узле: сервис nebula или `/run/nebula-deploy-status`.
>
> Без `ssh_target` узел пропускается (`no ssh_target`); без SSH-доступа деплой падает с ошибкой соединения (`prep <host>: Connection refused`, `scp ...`).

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

### 7. Настройки сети (routines, handshakes)

Открой кнопку `Settings` → настрой:

- **Routines** (1-8, только Linux): потоки обработки пакетов для сети. По умолчанию: 4. Максимум рекомендуется: CPU cores / 2.
- **Tuning рукопожатий (handshakes)**:
  - `try_interval` — интервал рукопожатия с линейным backoff (например `100ms`, `1s`). По умолчанию: `100ms`.
  - `retries` (1-100) — количество попыток до timeout. По умолчанию: 10 (≈5.5s суммарно).
  - `trigger_buffer` (1-65536) — размер буфера для быстрых рукопожатий. По умолчанию: 64.
  - `query_buffer` (1-65536) — размер буфера для запросов к lighthouse. По умолчанию: 1024.

### 8. Продвинутые настройки узла (advertise_addrs)

Редактируй узел → включи `Advanced Settings` → заполни:

- **Advertise Addrs** — дополнительные IP:port адреса анонсируемые lighthouse (по одному на строку).
  - Полезно для: port forwarding (например `203.0.113.42:5555`), несколько интернет-путей, статический IP за NAT.
  - Формат: `ip:port` (порт 0 = использовать реальный listening port).
  - Только для НЕ-lighthouse узлов (lighthouse не анонсирует).
