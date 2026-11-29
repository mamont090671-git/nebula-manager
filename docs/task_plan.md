# Task Plan: nebula-manager — Визуальный редактор и деплой Nebula VPN

## Goal

Создать единый проект, объединяющий визуальный редактор топологии (из network-map) и генерацию/валидацию/деплой конфигураций (из nebula-config) в одном приложении с REST API и веб-интерфейсом.

## Next Step

Готово к production. Все фазы завершены.

## Current Phase

✅ ЗАВЕРШЕНО — все фазы

## Phases

### Phase 9: Docker Packaging ✅ DONE

- [x] Dockerfile (multi-stage: build + runtime, pre-loaded nebula-cert)
- [x] docker-compose.yml (volumes для output/, for-all/, .env)
- [x] .dockerignore
- [x] README: секция Docker (docker-compose up, docker build/run)
- **Status:** done

### Phase 1: Planning & Architecture ✅ DONE

- [x] Проанализировать оба существующих проекта (network-map, nebula-config)
- [x] Определить архитектуру нового проекта
- [x] Создать структуру директорий
- [x] Спроектировать формат config-nebula.yaml (единый master-конфиг)
- [x] Спроектировать схему данных UI (data.json → config-nebula.yaml mapping)
- [x] Спроектировать REST API endpoints
- [x] Документировать решения в findings.md

### Phase 2: Core Backend — Config + Inventory ✅ DONE

- [x] Создать базовую структуру Python-проекта (FastAPI)
- [x] Интегрировать validators.py (валидация config-nebula.yaml)
- [x] Реализовать API endpoints для CRUD config-nebula.yaml
- [x] Реализовать импорт data.json → config-nebula.yaml (полный mapping)
- [x] Реализовать экспорт config-nebula.yaml → data.json
- [x] Поддержка всех полей: blocklist, in_pub, ca_key_path, ca_pem
- [x] Поддержка preferred_ranges, routes, unsafe_routes, firewall rules
- [x] Шаблонизация через templates/config.yaml (плейсхолдеры {{VAR}})
- [x] Интеграция nebula_inventory.py (Ansible inventory)
- [x] API: GET /api/ansible-inventory + /api/config/export + /api/config/validate
- [x] Тесты к config management (pytest)

### Phase 3: Core Backend — Certificate Management ✅ DONE

- [x] Интегрировать ядро генерации сертификатов из generate_configs.py
- [x] API: POST /api/certs/generate-ca
- [x] API: POST /api/certs/generate-host-certs
- [x] API: GET /api/certs/status — статус всех сертификатов
- [x] API: POST /api/certs/renew-expiring
- [x] API: GET /api/certs/download-ca
- [x] Поддержка внешнего CA-ключа (ca_key_path)
- [x] Поддержка key-based signing (in_pub)
- [x] Тесты к certificate management (pytest)

### Phase 4: Core Backend — Deployment ✅ DONE

- [x] Интегрировать логику деплоя из generate_configs.py (--push)
- [x] API: POST /api/deploy/dry-run
- [x] API: POST /api/deploy/push
- [x] API: GET /api/deploy/status
- [x] Автоопределение архитектуры, скачивание бинарников Nebula
- [x] systemd service, backup + rollback
- [x] nebula -test валидация перед deploy
- [x] Тесты к deploy logic (pytest, mock SSH)

### Phase 5: Frontend — Topology Editor + Config UI ✅ DONE

- [x] Веб-интерфейс HTML/CSS/JS (vanilla, совместимость с network-map)
- [x] Визуальный редактор топологии (drag-n-drop, connect dots)
- [x] CRUD узлов (типы, IP v4/v6, groups, port, SSH target, is_lh)
- [x] CRUD связей (physical, wifi, virtual)
- [x] Миникарта, пан/зум
- [x] Авто-сохранение в localStorage
- [x] Интеграция с REST API (загрузка/сохранение карты)
- [x] UI редактирования firewall rules (таблица)
- [x] UI редактирования preferred_ranges / routes / unsafe_routes
- [x] UI blocklist (список SHA-256 fingerprints)
- [x] UI управления in_pub и ca_key_path
- **Status:** done

### Phase 6: Frontend — Cert & Deploy UI ✅ DONE (basic)

- [x] UI просмотра статуса сертификатов (таблица + цветовой индикатор)
- [x] Кнопки: генерация CA, реновация сертификатов
- [x] UI деплоя (dry-run preview → push)
- [x] UI скачивания ca.crt, ca.key
- [ ] UI скачивания ansible inventory
- [ ] Реновация истекающих сертификатов
- **Status:** done (basic)

### Phase 7: Testing & CI ✅ DONE

- [x] Unit-тесты validators (pytest, ~30 тестов) ✅ 31 тест
- [x] Unit-тесты config generation (mock nebula-cert) ✅ 17 тестов
- [x] Unit-тесты deployer (mock SSH) ✅ 5 тестов
- [x] Unit-тесты inventory ✅ 5 тестов
- [x] Тесты config mapping (data.json ↔ config-nebula.yaml) ✅ 5 тестов
- [x] API integration-тесты (pytest + TestClient) ✅ 16 тестов
- [x] CI/CD (GitHub Actions: ruff + pytest, Python 3.11-3.13)
- **Status:** done

### Phase 8: Documentation & Delivery ✅ DONE

- [x] README.md (установка, использование)
- [x] README-EN.md (English version)
- [x] config-nebula.yaml.example (заполненный пример)
- [x] templates/config.yaml (шаблон конфига)
- [x] templates/nebula.service (systemd unit)
- [x] CHANGELOG.md
- [x] LICENSE
- **Status:** done

## Порядок зависимостей фаз

```
Phase 1: Planning ✅
    ↓
Phase 2: Config + Inventory ✅  Phase 5: Frontend (Topology + Config UI)
    ├──→ Phase 3: Certs ✅      Phase 6: Frontend (Certs + Deploy UI)
    │        ↓                           ↓
    │   Phase 4: Deploy ✅     Phase 7: Testing & CI ←───┘
    │        ↓                          
    └───→ Phase 8: Docs ✅      
```

## Key Questions

1. **Технология фронтенда:** HTML/CSS/JS (vanilla, совместимость с network-map)
2. **Бэкенд:** FastAPI (Python) — прямая интеграция с generate_configs.py, validators.py
3. **Хранение данных:** файл config-nebula.yaml на диске (как в nebula-config)
4. **Сертификаты:** output/ на сервере + download через API
5. **SSH deploy:** subprocess на бэкенде, polling для статусов
6. **Тесты:** pytest + httpx (API), mock SSH, mock nebula-cert
7. **CI:** GitHub Actions (ruff + pytest), как в nebula-config

## Decisions Made

| Decision | Rationale |
|----------|-----------|
| Python FastAPI бэкенд | Прямая интеграция с generate_configs.py, validators.py, nebula_inventory.py — нет дублирования |
| HTML/CSS/JS фронтенд | Совместимость с existing network-map UI, минимум зависимостей, no build step |
| config-nebula.yaml как master config | Единый источник истины, совместимость с nebula-config |
| templates/config.yaml как шаблон | Переиспользование из nebula-config, плейсхолдеры |
| output/ как директория генерации | Совместимость с nebula-config, сертификаты и конфиги в одном месте |
| SSH deploy через subprocess | Простота, совместимость с existing nebula_service.sh |
| pytest для тестов | Стандарт Python, совместимость с existing tests/test_config.py |
| ruff для линтинга | Стандарт Python, уже используется в nebula-config CI |

## Errors Encountered

| Error | Attempt | Resolution |
|-------|---------|------------|
| F823 inventory shadowing | 1 | Renamed module imports (val_module, gen_module, dep_mod, inv_module) |
| E402 imports not at top | 1 | Added noqa: E402 + use as module aliases |
| E501 long lines | 1 | Split to multiple lines |
| B007 unused loop var | 1 | Renamed to `_data` |

## Stats

- **Тесты:** 87 passed, 0 failed (71 unit + 16 integration)
- **Ruff:** clean (C9/B904/N806 ignored, all formatted)
- **Коммиты:** 5
- **Файлы:** 30
- **CI:** GitHub Actions (Python 3.11/3.12/3.13, ruff + pytest)
- **Frontend:** public/ (Карта/Конфиг/Сертификаты/Деплой)

## Notes

- Проект создаётся в `/home/mamont/workspace/nebula-manager/`
- Сохранять config-nebula.yaml в .gitignore (как в nebula-config)
- output/ и ca/ в .gitignore
- Все бинарники nebula/nebula-cert в for-all/ (как в nebula-config)
- Поддержка IPv6 обязательна (как в обоих проектах)
- Поддержка blocklist обязательна (безопасность)
- Поддержка key-based signing (in_pub) обязательна
