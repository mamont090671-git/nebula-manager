# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

### Features
- feat(map): сводная карта супер-админа — `GET /api/map/export-all` (только супер-админ); карточки сетей админов на карте супер-админа; пунктир к привязанному маяку; кнопка Delete на карточке сети
- feat(networks): блокировка/разблокировка сетей админов — `POST /api/networks/{name}/block|unblock`; блокировка останавливает сервис Nebula на маяке (узлы теряют связность); сеть `default` не блокируется — 409
- feat(networks): настройка «маяк для новых сетей» — `GET/POST /api/settings` (только супер-админ); поле `bound_lighthouse` в конфиге новой сети; существующие сети не перепривязываются
- feat(networks): каркас сети (CA + конфиг маяка) генерится при создании в `output/<имя-сети>/` (`generate_scaffold`), а не отдельной кнопкой Generate
- feat(output): выходные артефакты всегда в `output/<имя-сети>` — по отображаемому имени (net-name), а не по внутреннему идентификатору; папка есть у каждой сети, включая default
- feat(ui): прозрачность карточек — числовое поле в процентах в окне Network Settings

### UI
- fix(ui): маяк СЕТИ АДМИНА (сеть ≠ default) — «ping only» на карте и в попапах вместо полного доступа; секция «Grant access to me» скрыта для ping-only маяка; счётчик «acc» на карточках узлов не считает пинг доступом
- fix(ui): ролевой фикс проверки «маяк сети админа» — у админа сети ACTIVE_NETWORK остаётся 'default' (вкладки сетей только у супер-админа), поэтому проверка идёт через isAdminNetworkView (SERVER_ROLE === 'network' || ACTIVE_NETWORK !== 'default'); раньше под админом сети маяк показывал полный доступ
- fix(ui): карточка новой сети появляется на карте сразу — createNetwork перезагружает карту
- fix(ui): стили кнопок в модалке Networks — кнопки строк списка были без CSS (нативный вид браузера)

### Fixes
- fix(security): маяк — чёрный ящик для админа сети: `/api/map/export` и `/api/config` не отдают `ssh_target` / `public_ip` / `ip_local` маяка; `/api/ping` пингует маяк только по nebula-адресу
- fix(generator): маяк СЕТИ АДМИНА (сеть ≠ default) — правило `group: admin → any` НЕ генерится; вместо пустого inbound генерится ICMP-правило (`proto: icmp`, `host: any`): пинг маяка сохранён, у сети админа доступа к его портам нет; маяк сети default не изменён (админ → any); доки multi-network RU/EN приведены в соответствие

## [v0.1.8] - 2026-12-22

### Features
- feat(db): SQLite (WAL) — единый источник истины о состоянии сетей. Сети, узлы, связи и токены админов сетей хранятся в `nebula.db` (каталог состояния). Бэкап `POST /api/backup/create` включает консистентный снимок БД (SQLite backup API); экспорт `GET /api/config/export` рендерит из БД. Конкурентные записи: busy_timeout + retry на «database is locked»
- feat(access): сервисная модель доступа — сервисы узла `services: [{group, ports, proto}]` (сервис-группа → порт → протокол) + флаг `admin_access`; firewall по сервисам (`group: G → порт`) вместо «все ко всем» через общие группы; авто-связь админа на карте (явная стрелка админ → узел); зеркало панели `groupReachable`/`effectiveAccess`
- feat(access): связи-доступа — модель данных access_links (map import/export, валидатор), генерация firewall в явном режиме по связям, карта с драг-созданием связей, панель фокуса, счётчики на карточках
- feat(auth): модалка ротации API-токена — показ нового токена с кнопкой Copy, автосохранение

### Performance
- perf(generate): параллельная подпись сертификатов и упаковка архивов при генерации конфигов — поузловые этапы выполняются через ThreadPoolExecutor (GENERATE_MAX_WORKERS = min(cpu_count, 8)) вместо последовательного цикла; на 200+ узлов генерация больше не упирается в сигнатуры nebula-cert и gzip-упаковку; результат упаковки идентичен последовательному (якорь-тест); сбой упаковки одного узла больше не роняет всю генерацию (пропуск + лог вместо 500)

### UI
- feat(ui): модалка узла — блок «Node Services» (группа + порты + протокол) и флаг «Admin access»; авто-связь админа при создании узла
- refactor(ui): удаление топологических связей (physical/wifi/virtual/cellular) — заменены связями-доступа (убраны renderLinks, пикер типов, модалка связи, popup)
- fix(ui): кнопка «+ Add service» и ✕ строк сервисов в модалке узла — вместо нативных браузерных кнопок единый стиль модалки (тёмная поверхность, рамка, hover); cache-bust app.js?v=54
- fix(ui): чекбоксы модалки узла — единый тёмный стиль (appearance:none: тёмный квадрат с рамкой, отмеченный — акцентная заливка с тёмной галочкой) вместо нативной белой графики браузера

### Fixes
- refactor(security): удалены мёртвый делегат purge_network_tokens и его функция в repository — ноль вызывающих, удаление токенов сети выполняет repository.delete_network (инлайн в той же транзакции)
- fix(deploy): фильтр деплоя (deploy_configs и trust-фаза ротации CA) проверяет nebula_ip напрямую вместо устаревшего производного флага _deployable — узел с Nebula IP и _deployable=false больше не пропускается с причиной «no nebula IP»; цикл копирования ca.crt при генерации использует тот же фильтр (физические типы + nebula_ip), убрана мёртвая мутация _deployable
- fix(api): читающие эндпоинты (генерация конфигов, деплой dry-run/push/remove/deploy-single, экспорт карты, ansible inventory, генерация CA) больше не гейтятся наличием YAML-артефакта — 404 только когда сети нет нигде (БД + YAML); при потерянном артефакте и сети в БД (SQLite-приоритет) эндпоинты отдают данные из БД
- fix(security): деплой ротации CA гейтится ALLOW_DEPLOY (fail-closed) — rotate-deploy больше не обходит гейт массового деплоя; /api/certs/rotate-* только супер-админ (админ сети получает 403)
- fix(security): API-токен больше не печатается в stdout контейнера (entrypoint.sh) — stdout = docker logs, токен жил бы в логах бессрочно; токен в .env (0600), разовый показ — в UI-модалке ротации (install.sh — локальный терминал, разово — оставлен как есть)
- fix(config): мёртвый ключ _links: [] в дефолт-шаблоне config-nebula.yaml заменён на access_links: [] — модель кода access_links, _links больше нигде не читается
- fix(generator): удалён мёртвый метод _auto_reachable + его тесты (вызывался только тестами, разъехался с JS-зеркалом groupReachable — тот учитывает deny-связи, Python нет); комментарий в app.js приведён в соответствие
- fix(validator): диапазон портов 0-65535 по каждому порту для services.ports и access_links.ports (как у advertise_addrs) — ports «70000» больше не проходит валидацию и не даёт невалидное firewall-правило
- fix(generator): явная allow-связь от админ-узла материализуется per-node при admin_access=false или deny от админа — синхрон с UI effectiveAccess (раньше панель показывала «доступ разрешён», а конфига для админа нет)
- fix(generator): router исключён из PHYSICAL_TYPES — для роутера генерируются конфиг и сертификат наравне с остальными узлами (роутер может запускать nebula-agent); фильтры генерации проверяют nebula_ip напрямую вместо устаревшего производного флага _deployable
- fix(generator): убраны firewall-правила 80/443 у маяка — веб-порты не являются протоколом Nebula (связь узел↔маяк идёт по UDP listen.port на публичном интерфейсе); не-админ узлам доступа к маяку нет; зеркало groupReachable на фронте и доки multi-network RU/EN приведены в соответствие
- fix(ui): сохранение узлов типа router/switch/firewall/ap/other — nebula IPv4+IPv6 теперь вычисляется из Base+Suffix для ВСЕХ типов узлов наравне с остальными (старое правило «сетевым устройствам nebula не присваивается» отменено 2026-12-21), suffix сохраняется всегда; валидатор больше не отклоняет сохранение «имеет IP, но без ip_suffix»
- fix(ping): IPv6-адреса карточек узлов теперь пингуются и подсвечиваются зелёным при доступности (отмена решения D2): collect_ping_targets собирает nebula_ip.ipv6, data-ip на строке v6; бинарник fast_ping IPv6 поддерживал изначально

### Removed
- refactor(db): YAML-хранилище конфигурации удалено — `config-nebula.yaml` и `networks/*.yaml` больше не создаются и не читаются; `nebula.db` — единственное хранилище и вход. YAML-экспорт (`GET /api/config/export`) рендерится на лету из БД (файл на диске не появляется), ручная правка YAML на состояние не влияет. Удалены: импортёр `api/db_import.py` (стартовый перенос YAML → БД и tokens.yaml → таблица tokens), startup-миграции YAML-артефактов (`migrate_network_dev_names`, `migrate_duplicate_network_ports`, `migrate_lighthouse_am_relay`, `migrate_ssh_target_strip_path`) и бэкап/защита конфига (`_backup_config`/`_protect_config`), пути `CONFIG_PATH`/`NETWORKS_DIR`/`NEBULA_CONFIG_PATH`/`NETWORKS_DIR_OVERRIDE`, хелперы `get_config_path`/`active_config_path`/`ensure_networks_dir`. `entrypoint.sh` при первом запуске создаёт только `.env` (БД — при первом сохранении сети). Бэкап `POST /api/backup/create` — консистентный снимок БД + `output/` (без YAML-конфига). 404 при отсутствующей сети — «Network config not found» (ранее «config-nebula.yaml not found»). Токены админов сетей выдаются и проверяются в БД; импортёр, мигрировавший tokens.yaml при старте, удалён

## [v0.1.7] - 2026-12-19

### Fixes
- fix(ui): polyfill crypto.randomUUID() для HTTP без localhost

### Docs
- docs: предупреждение про NET_RAW для пинга в README и Cockpit инструкции
- docs: CHANGELOG.md — список изменений с v0.1.0 по v0.1.6

### CI
- ci(docker): автоматическая генерация changelog и создание GitHub Release при push тега

## [v0.1.6] - 2026-12-19

### Docker
- feat: LABEL с инструкциями и ссылками на документацию в образе
- fix: дефолты ALLOW_DEPLOY=false, ALLOW_NETWORKS=false в entrypoint.sh (fail-closed)
- fix: entrypoint работает из коробки без ручного chown
- feat: entrypoint — авто-создание .env и config-nebula.yaml при первом запуске
- docs: полная инструкция по запуску контейнера (Docker, Podman, SELinux, Cockpit, troubleshooting, безопасность)
- docs: .env.example актуализирован — LOG_LEVEL, TOKEN_EXPIRES_AT, override путей

### UI
- fix: название сети НА КАРТЕ (крупный оверлей)
- feat: индикатор текущей сети в тулбаре
- fix: цвет активной кнопки сетей
- ui: все строки на английском (убраны русские placeholder/label)

### Features
- feat(advertise_addrs): P1-P7 — анонс дополнительных адресов (port forwarding, multiple paths)
- feat(handshakes): P1-P8 — tuning рукопожатий (try_interval, retries, buffers)
- feat(routines): P1-P6 — плейсхолдер, генератор, валидатор, хранение, API, UI
- feat(flags): ALLOW_DEPLOY/ALLOW_NETWORKS дефолт False (fail-closed)
- feat(logging): RotatingFileHandler для ограничения размера логов
- feat(logging): уровень логирования через NEBULA_MANAGER_LOG_LEVEL в .env
- feat(logging): P1-P5 — логирование API эндпоинтов
- feat(run.sh): фоновый запуск с логированием в файл

### Fixes
- fix(routines): исправлен сломанный HTML в net-settings-modal
- fix(generator): static_host_map — все маяки при пустом порте (fallback 4242)

### Docs
- docs: добавлены sections routines/handshakes/advertise_addrs в usage-EN.md и usage.md
- docs(routines): P8 — README (EN/RU) многопоточность

### Tests
- test(routines): P7 — тесты генератора и валидатора
- test(rbac): обновить тест под ENTRYPOINT вместо CMD

## [v0.1.1] - 2026-12-17

### Features
- Multi-network + RBAC: изоляция сетей, per-network admin tokens
- CA rotation without downtime: Dual-CA scenario (5 steps)
- Gateway OS automation: ip_forward + firewall (ufw/firewalld/nft/iptables)
- Archive-based deploy: "Unpack → run → forget" for SSH-less nodes
- Visual topology editor: 100000×100000px canvas, draggable nodes
- 41 REST API endpoints
- fast_ping: live ping status via C binary (pthreads, setcap CAP_NET_RAW)

### Infrastructure
- Multi-arch Docker image (amd64/arm64) on GHCR
- CI: pytest matrix 3.11–3.14, ruff, docker publish
- Atomic writes: tmp + fsync + rename
- Two-level locking: threading.RLock + fcntl.flock

## [v0.1.0] - 2026-12-14

### Initial release
- Visual topology editor for Nebula VPN
- Node management (add/edit/delete)
- Config generation and deployment
- CA and certificate management
- Web UI + REST API
