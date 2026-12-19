import os
import re
import json
import time
import random
import asyncio
import logging
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice
from telegram.constants import ChatAction
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    PreCheckoutQueryHandler, ContextTypes, filters,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# ================== НАСТРОЙКИ ==================
TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
STATE_FILE = Path("rin_state.json")
WEB_FILE = Path("web_words.json")

DAY = 86400
BONUS_COOLDOWN = 22 * 3600
PREMIUM_DAYS = 30
PREMIUM_STARS = 50
VOCAB_STARS = 40
FREE_GAMES_DAILY = 5
MEMORY_FREE = 200
MEMORY_PREMIUM = 500
ECHO_CHANCE = 0.3
RECALL_CHANCE = 0.5
GEN_CHANCE = 0.35
WEB_CHANCE = 0.15
XP_PER_LEVEL = 50

PROMOS = {
    "RINSTART": {"premium_days": 3, "max_uses": 500},
    "WORDSRIN": {"vocab": True, "max_uses": 50},
    "LIKESRIN": {"likes": 10, "max_uses": 100},
    "XPBOOST": {"xp": 50, "max_uses": 30},
}

# ================== KEEP-ALIVE ДЛЯ RENDER ==================
class _Ping(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write("Рин на связи".encode("utf-8"))

    def log_message(self, *args):
        pass


def start_keep_alive():
    port = int(os.getenv("PORT", "10000"))
    server = HTTPServer(("0.0.0.0", port), _Ping)
    threading.Thread(target=server.serve_forever, daemon=True).start()


# ================== ИНТЕРНЕТ-СЛОВАРЬ ==================
# Запросы идут только на фиксированный адрес. Данные пользователей никуда не отправляются.

WEB_URL = "https://ru.wikipedia.org/api/rest_v1/page/random/summary"
WEB_ALLOWED_HOSTS = {"ru.wikipedia.org"}
WEB_SAMPLES = 5
WEB_KEEP = 40
WEB_MAX = 800
WEB_REFRESH = 6 * 3600

WEB_BLOCK = re.compile(
    r"(секс|порн|эрот|убий|убийц|смерт|наркот|оруж|бомб|насил|расист|нацист|суицид|теракт|войн)\w*",
    re.IGNORECASE,
)

WEB_LINES = [
    "Я тут почитал и наткнулся на слово «{word}». Звучит солидно.",
    "Слово «{word}» сегодня в голове крутится. Не спрашивай почему.",
    "Ты знаешь, что такое «{word}»? Я вот только что узнал. Ну, примерно.",
    "«{word}». Попалось в интернете, и теперь везде вижу.",
]

WEB_WORDS: list[str] = []

# ================== СЛОВАРЬ ==================
WORDS_FREE = {
    "anime": [
        "сёнен", "исекай", "онгоинг", "опенинг", "эндинг", "сэйю", "манга", "арк",
        "фансаб", "тайтл", "студия", "сезон", "серия", "кадр", "аниматор", "рекап",
        "ваифу", "сюжет", "финал", "постер", "персонаж", "злодей", "герой", "дуэль",
    ],
    "furry": [
        "лисица", "волк", "пушистый", "хвост", "лапы", "антропоморф", "мордочка",
        "шерсть", "ушки", "когти", "зверь", "норка", "клыки", "мех", "тигрица",
        "енот", "оборотень", "грива", "полосатый", "ушастый",
    ],
    "mood": [
        "сонный", "злой", "довольный", "уставший", "бодрый", "тихий", "рассеянный",
        "хмурый", "весёлый", "задумчивый", "спокойный", "голодный", "мокрый",
    ],
    "chat": [
        "кстати", "вообще", "допустим", "серьёзно", "реально", "наверное", "похоже",
        "в целом", "честно говоря", "в общем", "по сути", "в итоге",
    ],
    "daily": [
        "чай", "кофе", "бутерброд", "дождь", "подушка", "наушники", "зарядка",
        "холодильник", "автобус", "трамвай", "будильник", "рюкзак", "лапша", "пельмени",
        "мандарин", "сухарик", "фонарь", "ливень", "дождевик", "тетрадка",
    ],
}

WORDS_PREMIUM = {
    "anime": [
        "цундере", "яндере", "сакуга", "косплей", "фанарт", "дорама", "сэнсэй", "киношка",
        "озвучка", "сиквел", "приквел", "спин-офф", "кроссовер", "ова", "аниме-клуб",
        "рейтинг", "пасхалка", "катарсис", "эпилог", "мехи",
    ],
    "furry": [
        "кицуне", "гибрид", "пушистик", "клыкастый", "оскал", "фурсьют", "косолапый",
        "хвостатый", "полярный", "барсук", "выдра", "ворон", "когтистый", "загривок",
    ],
    "mood": [
        "апатичный", "восторженный", "обиженный", "мечтательный", "ворчливый",
        "насмешливый", "безразличный", "взбешённый", "раздосадованный", "тревожный",
    ],
    "chat": [
        "если подумать", "на самом деле", "поверь", "в принципе", "как ни странно",
        "по правде", "чисто теоретически", "между нами",
    ],
    "daily": [
        "дождевик", "термос", "пледик", "кроссовки", "блокнот", "фломастер", "самокат",
        "чайник", "кипяток", "сугроб", "тумана", "сумерки", "перрон", "дирижабль",
    ],
}

GEN_STARTS = ["Кстати,", "Слушай,", "Если честно,", "Ну,", "Вот,", "Короче,", "Вообще-то,"]
GEN_STARTS_PREMIUM = ["Если подумать,", "Знаешь,", "Между нами,", "Как ни странно,"]
GEN_BODIES = [
    "я думал про {a}",
    "вспомнил {a}",
    "опять залип на {a}",
    "вижу {a} повсюду",
    "{a} сейчас в тренде",
    "{a} меня немного бесит",
    "мне почему-то нравится {a}",
]
GEN_BODIES_PREMIUM = [
    "у меня в голове крутится {a}",
    "{a} — тема, которую я обсуждать не устану",
    "ловлю себя на мысли про {a}",
    "{a} — это вообще отдельная история",
]
GEN_ENDS = [".", "...", ". Не спрашивай."]
