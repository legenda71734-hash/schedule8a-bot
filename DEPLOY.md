# Удалённый запуск бота (без вашего компьютера)

Бот умеет работать в двух режимах:

- **polling** — по умолчанию (ПК, VPS, background worker).
- **webhook** — если задана переменная `WEBHOOK_URL` (или `RENDER_EXTERNAL_URL`), бот поднимает HTTP-сервер и Telegram присылает ему сообщения. Удобно для бесплатных web-сервисов.

Пароль: `ByVlados`. Логика не хранит состояние, поэтому перезапуск/засыпание хостинга не ломает получение файла.

---

## Вариант 1 — Render (бесплатно, проще всего)

1. Зарегистрируйтесь на https://render.com (через GitHub или почту).
2. Загрузите папку `Schedule8A-TelegramBot` в свой GitHub-репозиторий **без `token.txt`** (он в `.gitignore`).
   - Обязательно, чтобы `Schedule8A-debug.apk` лежал рядом с `bot.py`.
3. В Render нажмите **New → Blueprint** и выберите репозиторий.
   Render сам прочитает `render.yaml`.
4. Впишите переменную `TG_BOT_TOKEN` = токен от @BotFather.
   `WEBHOOK_SECRET` Render сгенерирует сам.
5. Deploy. Бот сам поставит webhook на адрес `https://<имя>.onrender.com/webhook`.

Бесплатный web-сервис Render «засыпает» после 15 минут без запросов. Когда пользователь пишет боту, Telegram будит сервис и повторяет доставку — бот отвечает. Это бесплатно.

## Вариант 2 — Railway / Fly.io / VPS (без засыпания)

Railway:
1. https://railway.app → New Project → Deploy from GitHub repo.
2. Переменные: `TG_BOT_TOKEN` (обязательно), `WEBHOOK_URL=https://<ваш-домен>`.
3. Start command: `python bot.py`.

Docker / VPS:
```bash
docker build -t schedule8a-bot .
docker run -d --restart=always \
  -e TG_BOT_TOKEN=ВАШ_ТОКЕН \
  -e WEBHOOK_URL=https://ваш-домен \
  -p 8080:8080 schedule8a-bot
```

## Вариант 3 — background worker (polling, без webhook)

Если у хостинга нет публичного HTTPS-домена, не задавайте `WEBHOOK_URL` — бот будет работать через long polling. Пример для Render: тип сервиса `worker` (может быть платным) или любой VPS.

---

## Важно

- Никогда не публикуйте `token.txt` — используйте `TG_BOT_TOKEN`.
- После запуска удалённого бота остановите локального, иначе Telegram выдаст конфликт `getUpdates` (в polling-режиме).
- Если APK обновился — замените `Schedule8A-debug.apk` в репозитории и сделайте redeploy.
- Лог: `bot.log` (на хостинге — в панели логов).
