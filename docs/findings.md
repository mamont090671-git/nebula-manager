# Findings & Decisions — nebula-manager

## Requirements (from user request)

1. Создать новый проект для создания и деплоя конфигураций Nebula
2. Объединить возможности network-map (визуальный редактор) и nebula-config (генерация, валидация, деплой)
3. Включить тесты и проверки
4. Не изменять существующие проекты
5. Представить детальный план на одобрение

## Research Findings

### network-map (текущее состояние)
- **Стек:** Node.js + Fastify, HTML/CSS/JS (vanilla)
- **Хранение:** data.json (узлы + связи), network-settings.json (net-name, dev)
- **Визуализация:** Canvas/SVG drag-n-drop топология
- **Экспорт:** Простой YAML-конкатенация (server.js:71-267), покрывает только базовые поля
- **Недостатки:** Нет валидации, нет CA/certs, нет deploy, нет шаблонов, нет blocklist

### nebula-config (текущее состояние)
- **Стек:** Python 3 + Fastify-подобная логика через subprocess
- **Master config:** config-nebula.yaml (YAML)
- **Генерация:** templates/config.yaml → плейсхолдеры {{VAR}}
- **Валидация:** validators.py (8 классов: CIDR, порт, groups, blocklist, ssh_target)
- **Сертификаты:** generate_configs.py (CA, host certs, check, renew)
- **Деплой:** --push (SSH, auto arch detect, binary install, systemd, backup+rollback)
- **Inventory:** nebula_inventory.py (Ansible dynamic inventory)
- **Тесты:** pytest (31 тест, 8 классов)
- **CI:** GitHub Actions (ruff + pytest)

### Mapping: data.json ↔ config-nebula.yaml

| data.json поле | config-nebula.yaml поле | Статус |
|---------------|------------------------|--------|
| label | name (host/lighthouse name) | ✓ |
| type | (не используется в YAML) | ⚠ визуальное |
| ip_nebula | nebula_ip.ipv4 | ✓ |
| ipv6_nebula | nebula_ip.ipv6 | ✓ |
| port_nebula | port | ✓ |
| ip_public | public_ip | ✓ |
| ip_local | (не используется) | ⚠ визуальное |
| groups (array) | groups (comma string) | ✓ |
| is_lh | am_lighthouse / am_relay | ✓ |
| ssh_target | ssh_target | ✓ |
| desc | (не используется) | ⚠ визуальное |
| — | ca_pem | ✗ добавить |
| — | in_pub | ✗ добавить |
| — | ca_key_path | ✗ добавить |
| — | blocklist | ✗ добавить |
| — | preferred_ranges | ✗ добавить |
| — | routes / unsafe_routes | ✗ добавить |
| — | firewall rules | ✗ добавить |

## Technical Decisions

| Decision | Rationale |
|----------|-----------|
| FastAPI бэкенд | Прямая интеграция с Python-модулями nebula-config, нет дублирования |
| HTML/CSS/JS фронтенд | Совместимость с network-map UI, минимум зависимостей |
| config-nebula.yaml master | Единый источник истины, совместимость с nebula-config |
| templates/config.yaml | Переиспользование из nebula-config |
| output/ как генерация | Совместимость с nebula-config |
| pytest + ruff | Стандарт Python, уже используется в nebula-config CI |

## Issues Encountered

| Issue | Resolution |
|-------|------------|
| — | — |

## Resources

- `/home/mamont/workspace/network-map/` — network-map проект
- `/home/mamont/workspace/nebula-config/` — nebula-config проект
- `/home/mamont/workspace/network-map/server.js` — бэкенд network-map (экспорт YAML)
- `/home/mamont/workspace/network-map/public/app.js` — фронтенд network-map (редактор)
- `/home/mamont/workspace/nebula-config/generate_configs.py` — генератор конфигов
- `/home/mamont/workspace/nebula-config/validators.py` — валидатор конфига
- `/home/mamont/workspace/nebula-config/nebula_inventory.py` — Ansible inventory
- `/home/mamont/workspace/nebula-config/nebula_service.sh` — deploy скрипт
- `/home/mamont/workspace/nebula-config/templates/config.yaml` — шаблон конфига
- `/home/mamont/workspace/nebula-config/config-nebula.example.yaml` — пример master config
- `/home/mamont/workspace/nebula-config/tests/test_config.py` — тесты (31 тест)
