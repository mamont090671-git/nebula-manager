# Workspace — AGENTS.md

## Хранилище
Хранилище: `/home/mamont/workspace/nebula-manager/`

## Алгоритм работы
1. Получаешь задание → анализируешь влияние
2. Создаёшь план → показываешь на одобрение
3. Ждёшь одобрение
4. Делаешь работу
5. Проверяешь `ruff check . && ruff format --check .`
6. Комитишь и пушишь в master
7. Финальный отчёт: что изменено, что проверено

## КРИТИЧЕСКОЕ
- **ПЕРЕД коммитом** — `ruff check . && ruff format --check .`
- Все пути абсолютные

## Структура
| Папка | Назначение |
|-------|-----------|
| `output/` | Сгенерированные конфиги и сертификаты (gitignored) |
| `config/` | Генерация конфига, деплой, валидация |
| `public/` | Веб-интерфейс (HTML/JS) |
| `templates/` | Шаблоны systemd, Nebula config |
| `tests/` | Тесты |
| `for-all/` | Бинарники nebula/nebula-cert |

## Docker
- Образ: `ghcr.io/mamont090671-git/nebula-manager`
- Multi-arch: amd64 + arm64
- Порт: 3000
- Авторизация: `NEBULA_MANAGER_API_TOKEN`

## Тесты
```bash
pytest tests/ -v
```

## Деплой
- `deploy.sh` генерируется для каждого узла с правами `0755`
- `secure_output_dir()` ставит `.sh` → 0755, `.key` → 0600, остальные → 0644
