# -*- coding: utf-8 -*-
"""Telegram bot: password-gated distribution of the Schedule 8A Android widget APK.

No third-party packages are required. Uses only the Python standard library.

Two modes:
  * polling  — default, for a PC or a background worker.
  * webhook  — if WEBHOOK_URL (or RENDER_EXTERNAL_URL) is set, the bot starts an
               HTTP server and Telegram pushes updates to it. Handy for free
               web-service hostings.
"""

import http.server
import json
import logging
import os
import random
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
TOKEN_FILE = BASE_DIR / "token.txt"
STATE_FILE = BASE_DIR / "state.json"
LOG_FILE = BASE_DIR / "bot.log"

LOCAL_APK = BASE_DIR / "Schedule8A-debug.apk"
FALLBACK_APK = Path(r"C:\Schedule8A-debug.apk")
APK_FILE = Path(os.environ.get("SCHEDULE_APK", str(LOCAL_APK if LOCAL_APK.exists() else FALLBACK_APK)))

PASSWORD = "ByVlados"

CAPTION = (
    "APK «Расписание 8А».\n"
    "Инструкция по установке — в сообщении выше."
)

TUTORIAL = (
    "📲 Установка виджета «Расписание 8А»\n\n"
    "1. Скачай APK из этого чата.\n"
    "2. Открой файл. Если Android спросит разрешение — разреши установку из этого источника.\n"
    "3. Нажми «Установить».\n"
    "4. Зажми пустое место на рабочем столе → «Виджеты».\n"
    "5. Найди «Расписание 8А» и добавь виджет на стол.\n"
    "6. Размер можно менять: зажми виджет и потяни за края или точки.\n\n"
    "Если виджет не появился — перезагрузи телефон или добавь его заново.\n"
    "Это версия только для Android. На iPhone APK не установится."
)

POLL_TIMEOUT = 30
COOLDOWN_SECONDS = 3
LAST_SENT = {}

GAME_MIN = 1
GAME_MAX = 10
GAME_TRIES = 4

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)
log = logging.getLogger("schedule8a-bot")


def load_token():
    token = os.environ.get("TG_BOT_TOKEN", "").strip()
    if not token and TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text(encoding="utf-8-sig").strip()

    if not token or ":" not in token:
        print("Токен бота не найден.")
        print("Вставь токен от @BotFather и нажми Enter (он сохранится в token.txt):")
        try:
            token = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            token = ""

    if not token or ":" not in token:
        raise SystemExit("Без токена бот не может работать.")

    try:
        TOKEN_FILE.write_text(token, encoding="utf-8")
    except Exception:
        pass
    return token


TOKEN = load_token()
API = "https://api.telegram.org/bot{}/".format(TOKEN)


def api_json(method, payload=None, timeout=45):
    data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        API + method,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        raise RuntimeError("Telegram API {}: HTTP {}: {}".format(method, exc.code, raw)) from None
    except urllib.error.URLError as exc:
        raise RuntimeError("Telegram API {}: {}".format(method, exc.reason)) from None

    result = json.loads(raw)
    if not result.get("ok"):
        raise RuntimeError("Telegram API {}: {}".format(method, result))
    return result


def send_message(chat_id, text, reply_to_message_id=None, reply_markup=None):
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    if reply_to_message_id:
        payload["reply_to_message_id"] = reply_to_message_id
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    return api_json("sendMessage", payload)


def edit_message_text(chat_id, message_id, text, reply_markup=None):
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    return api_json("editMessageText", payload)


def answer_callback_query(callback_query_id, text=None):
    payload = {"callback_query_id": callback_query_id}
    if text:
        payload["text"] = text
    return api_json("answerCallbackQuery", payload)


def tries_word(count):
    if count % 10 == 1 and count % 100 != 11:
        return "попытка"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "попытки"
    return "попыток"


def game_keyboard(secret, tries_left, guessed_mask, round_id):
    rows = []
    row = []
    for number in range(GAME_MIN, GAME_MAX + 1):
        if guessed_mask & (1 << (number - GAME_MIN)):
            continue
        row.append(
            {
                "text": str(number),
                "callback_data": "g|{}|{}|{}|{}|{}".format(
                    secret, tries_left, guessed_mask, number, round_id
                ),
            }
        )
        if len(row) == 5:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    rows.append([{"text": "🎲 Новая игра", "callback_data": "g|new"}])
    return {"inline_keyboard": rows}


def game_again_keyboard():
    return {"inline_keyboard": [[{"text": "🎲 Играть снова", "callback_data": "g|new"}]]}


def start_game(chat_id, reply_to_message_id=None, edit_message_id=None):
    secret = random.randint(GAME_MIN, GAME_MAX)
    round_id = random.randint(100000, 999999)
    text = (
        "🎮 Мини-игра «Угадай число»\n\n"
        "Я загадал число от {} до {}. У тебя {} {}.\n"
        "Выбирай число на кнопках ниже."
    ).format(GAME_MIN, GAME_MAX, GAME_TRIES, tries_word(GAME_TRIES))
    keyboard = game_keyboard(secret, GAME_TRIES, 0, round_id)
    if edit_message_id is not None:
        edit_message_text(chat_id, edit_message_id, text, keyboard)
    else:
        send_message(chat_id, text, reply_to_message_id, keyboard)
    return round_id


def send_document(chat_id, reply_to_message_id=None):
    if not APK_FILE.exists():
        raise FileNotFoundError("APK not found: {}".format(APK_FILE))

    boundary = "----Schedule8ABot" + uuid.uuid4().hex
    body = bytearray()

    def add_field(name, value):
        body.extend(
            (
                "--{}\r\n"
                'Content-Disposition: form-data; name="{}"\r\n\r\n'
                "{}\r\n"
            ).format(boundary, name, value).encode("utf-8")
        )

    add_field("chat_id", str(chat_id))
    add_field("caption", CAPTION)
    if reply_to_message_id:
        add_field("reply_to_message_id", str(reply_to_message_id))

    body.extend(
        (
            "--{}\r\n"
            'Content-Disposition: form-data; name="document"; filename="{}"\r\n'
            "Content-Type: application/vnd.android.package-archive\r\n\r\n"
        ).format(boundary, APK_FILE.name).encode("utf-8")
    )
    body.extend(APK_FILE.read_bytes())
    body.extend("\r\n--{}--\r\n".format(boundary).encode("utf-8"))

    request = urllib.request.Request(
        API + "sendDocument",
        data=bytes(body),
        headers={"Content-Type": "multipart/form-data; boundary={}".format(boundary)},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        raise RuntimeError("sendDocument: HTTP {}: {}".format(exc.code, raw)) from None
    except urllib.error.URLError as exc:
        raise RuntimeError("sendDocument: {}".format(exc.reason)) from None

    result = json.loads(raw)
    if not result.get("ok"):
        raise RuntimeError("sendDocument: {}".format(result))
    return result


def get_updates(offset):
    payload = {
        "timeout": POLL_TIMEOUT,
        "limit": 100,
        "allowed_updates": ["message", "callback_query"],
    }
    if offset is not None:
        payload["offset"] = offset
    return api_json("getUpdates", payload, timeout=POLL_TIMEOUT + 20)


def load_offset():
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        value = data.get("next_update_id")
        return int(value) if value is not None else None
    except Exception:
        return None


def save_offset(offset):
    try:
        STATE_FILE.write_text(
            json.dumps({"next_update_id": int(offset)}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception as exc:
        log.warning("Could not save state: %s", exc)


def initial_offset():
    offset = load_offset()
    if offset is not None:
        return offset

    if os.environ.get("PROCESS_PENDING") == "1":
        save_offset(0)
        log.info("Starting from offset 0 to process pending updates")
        return 0

    # First launch: do not resend the file to old messages.
    result = api_json("getUpdates", {"offset": -1, "limit": 1, "timeout": 0})
    updates = result.get("result", [])
    offset = updates[-1]["update_id"] + 1 if updates else 0
    save_offset(offset)
    log.info("First launch: old updates skipped, starting from %s", offset)
    return offset


def is_start_command(text):
    if not text:
        return False
    first = text.strip().split(maxsplit=1)[0]
    command = first.split("@", 1)[0].lower()
    return command == "/start"


def is_game_command(text):
    if not text:
        return False
    first = text.strip().split(maxsplit=1)[0]
    command = first.split("@", 1)[0].lower()
    return command == "/game"


def send_files(chat_id, reply_to_message_id, who):
    now = time.time()
    if now - LAST_SENT.get(chat_id, 0) < COOLDOWN_SECONDS:
        log.info("Cooldown for chat %s", chat_id)
        return

    log.info("Sending tutorial and APK to %s, chat_id=%s", who, chat_id)
    try:
        send_message(chat_id, TUTORIAL, reply_to_message_id)
    except Exception as exc:
        log.warning("Tutorial message failed for chat_id=%s: %s", chat_id, exc)

    last_error = None
    for attempt in range(1, 4):
        try:
            send_document(chat_id)
            last_error = None
            break
        except Exception as exc:
            last_error = exc
            log.warning("Attempt %s failed for chat_id=%s: %s", attempt, chat_id, exc)
            if attempt < 3:
                time.sleep(2)
    if last_error is not None:
        raise last_error

    LAST_SENT[chat_id] = time.time()
    log.info("APK sent to chat_id=%s", chat_id)


def handle_game_callback(callback):
    callback_id = callback.get("id")
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    message_id = message.get("message_id")
    parts = (callback.get("data") or "").split("|")

    user = callback.get("from", {})
    name = " ".join(
        part for part in (user.get("first_name"), user.get("last_name")) if part
    ).strip()
    username = user.get("username")
    who = name or "без имени"
    if username:
        who += " (@{})".format(username)

    def reply(text):
        if callback_id:
            try:
                answer_callback_query(callback_id, text)
            except Exception as exc:
                log.warning("answerCallbackQuery failed: %s", exc)

    def show(text, keyboard):
        if chat_id is None or message_id is None:
            return
        try:
            edit_message_text(chat_id, message_id, text, keyboard)
        except Exception as exc:
            log.warning("Game message edit failed for chat_id=%s: %s", chat_id, exc)

    if len(parts) < 2 or parts[0] != "g":
        reply("Неизвестная кнопка")
        return

    if parts[1] == "new":
        log.info("New game for %s, chat_id=%s", who, chat_id)
        try:
            if chat_id is not None and message_id is not None:
                start_game(chat_id, edit_message_id=message_id)
        except Exception as exc:
            log.warning("New game failed for chat_id=%s: %s", chat_id, exc)
        reply("Новая игра!")
        return

    if len(parts) not in (5, 6):
        reply("Неизвестная кнопка")
        return

    try:
        secret, tries_left, guessed_mask, guess = (int(value) for value in parts[1:5])
        round_id = int(parts[5]) if len(parts) == 6 else 0
    except ValueError:
        reply("Неизвестная кнопка")
        return

    if not (
        GAME_MIN <= secret <= GAME_MAX
        and GAME_MIN <= guess <= GAME_MAX
        and 0 < tries_left <= GAME_TRIES
    ):
        reply("Неизвестная кнопка")
        return

    log.info(
        "Game guess from %s, chat_id=%s: %s (secret=%s, left=%s)",
        who,
        chat_id,
        guess,
        secret,
        tries_left,
    )

    if guess == secret:
        show(
            "🎉 Верно! Я загадал число {}.\n\nМожно сыграть ещё раз.".format(secret),
            game_again_keyboard(),
        )
        reply("🎉 Угадал!")
        return

    tries_left -= 1
    guessed_mask |= 1 << (guess - GAME_MIN)

    if tries_left <= 0:
        show(
            "❌ Попытки закончились. Я загадал число {}.\n\nМожно попробовать снова.".format(
                secret
            ),
            game_again_keyboard(),
        )
        reply("Попытки закончились")
        return

    hint = "больше" if secret > guess else "меньше"
    show(
        "❌ {} — не то. Загаданное число {}.\n\nОсталось {} {}.".format(
            guess, hint, tries_left, tries_word(tries_left)
        ),
        game_keyboard(secret, tries_left, guessed_mask, round_id),
    )
    reply("Не угадал")


def handle_update(update):
    """Stateless: /start asks for the password, the password itself sends files.

    No per-chat state is kept, so a restart or a cold start on free hosting
    does not break the flow.
    """
    callback = update.get("callback_query")
    if callback:
        handle_game_callback(callback)
        return

    message = update.get("message")
    if not message:
        return

    chat = message.get("chat", {})
    chat_id = chat.get("id")
    if chat_id is None:
        return

    text = (message.get("text") or "").strip()
    user = message.get("from", {})
    name = " ".join(
        part for part in (user.get("first_name"), user.get("last_name")) if part
    ).strip()
    username = user.get("username")
    who = name or "без имени"
    if username:
        who += " (@{})".format(username)

    if is_start_command(text):
        log.info("/start from %s, chat_id=%s", who, chat_id)
        try:
            send_message(
                chat_id,
                "🔐 Введите пароль для получения файла.\n\n"
                "🎮 Мини-игра «Угадай число»: /game",
                message.get("message_id"),
            )
        except Exception as exc:
            log.warning("Prompt failed for chat_id=%s: %s", chat_id, exc)
        return

    if is_game_command(text):
        log.info("/game from %s, chat_id=%s", who, chat_id)
        try:
            start_game(chat_id, message.get("message_id"))
        except Exception as exc:
            log.warning("Game start failed for chat_id=%s: %s", chat_id, exc)
        return

    if text == PASSWORD:
        send_files(chat_id, message.get("message_id"), who)
        return

    if text:
        log.info("Wrong password from %s, chat_id=%s", who, chat_id)
        try:
            send_message(chat_id, "❌ Неверный пароль. Напишите /start и попробуйте ещё раз.")
        except Exception as exc:
            log.warning("Wrong-password reply failed for chat_id=%s: %s", chat_id, exc)


def run_webhook(webhook_url, port):
    secret = os.environ.get("WEBHOOK_SECRET", "").strip()
    path = "/webhook"

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"ok")

        def do_POST(self):
            if self.path.rstrip("/") != path:
                self.send_response(404)
                self.end_headers()
                return
            if secret:
                got = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
                if got != secret:
                    self.send_response(403)
                    self.end_headers()
                    return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                update = json.loads(raw.decode("utf-8"))
                handle_update(update)
            except Exception as exc:
                log.error("Webhook update failed: %s", exc)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    payload = {
        "url": webhook_url.rstrip("/") + path,
        "allowed_updates": ["message", "callback_query"],
        "drop_pending_updates": False,
    }
    if secret:
        payload["secret_token"] = secret
    api_json("setWebhook", payload)
    log.info("Webhook set to %s", payload["url"])

    httpd = http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)
    log.info("Webhook server listening on port %s", port)
    httpd.serve_forever()


def main():
    if not APK_FILE.exists():
        raise SystemExit("APK не найден: {}".format(APK_FILE))

    me = api_json("getMe")
    log.info("Bot @%s is running", me["result"].get("username", "?"))
    log.info("APK: %s (%s bytes)", APK_FILE, APK_FILE.stat().st_size)

    webhook_url = (os.environ.get("WEBHOOK_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").strip()
    if webhook_url:
        port = int(os.environ.get("PORT", "8080"))
        run_webhook(webhook_url, port)
        return

    try:
        api_json("deleteWebhook", {"drop_pending_updates": False})
    except Exception as exc:
        log.warning("deleteWebhook failed: %s", exc)

    offset = initial_offset()

    while True:
        try:
            result = get_updates(offset)
            for update in result.get("result", []):
                offset = update["update_id"] + 1
                try:
                    handle_update(update)
                except Exception as exc:
                    log.error("Update %s failed: %s", update.get("update_id"), exc)
                save_offset(offset)

        except KeyboardInterrupt:
            log.info("Stopped by user")
            break
        except socket.timeout:
            continue
        except Exception as exc:
            log.error("Polling error: %s", exc)
            time.sleep(5)


if __name__ == "__main__":
    main()
