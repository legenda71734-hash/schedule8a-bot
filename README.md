# Schedule 8A — Telegram bot

Бот выдаёт APK виджета «Расписание 8А» после ввода пароля.

- `/start` → просит пароль
- пароль `ByVlados` → присылает инструкцию и APK
- `/game` → мини-игра «Угадай число» с кнопками
- неверный пароль → сообщает об ошибке

## Деплой на Render (бесплатно)

1. Создайте **New → Web Service** и подключите этот репозиторий (или укажите публичный URL репозитория).
2. Render прочитает `render.yaml` автоматически (Blueprint).
3. В переменных окружения задайте:
   - `TG_BOT_TOKEN` — токен от [@BotFather](https://t.me/BotFather)
4. Deploy. Бот сам установит webhook на `https://<service>.onrender.com/webhook`.

`WEBHOOK_SECRET` Render генерирует сам. Бесплатный web-сервис Render засыпает после 15 минут простоя; Telegram будит его новым сообщением и повторяет доставку.

## Локальный запуск

```bash
python bot.py
```

Токен можно положить в `token.txt` (не коммитьте его) или задать `TG_BOT_TOKEN`.

## Файлы

- `bot.py` — бот (только стандартная библиотека Python)
- `Schedule8A-debug.apk` — актуальная версия приложения
- `render.yaml` — конфигурация Render
- `Dockerfile` — для VPS/Fly.io
- `DEPLOY.md` — подробная инструкция по хостингам
