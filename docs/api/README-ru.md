# Nebula Manager — REST API Documentation

Сервер: `http://127.0.0.1:3000`

## Авторизация

Все эндпоинты требуют API-токен (если включён через `NEBULA_MANAGER_API_TOKEN`):

```bash
curl -H 'X-API-Token: <token>' http://127.0.0.1:3000/api/config
# или
curl -H 'Authorization: Bearer <token>' http://127.0.0.1:3000/api/config
```

## Содержание

- [Конфигурация](config.md)
- [Сертификаты](certs.md)
- [Деплой](deploy.md)
- [Карта](map.md)
- [Окружение](env.md)
- [Бэкап и инвентарь](misc.md)
