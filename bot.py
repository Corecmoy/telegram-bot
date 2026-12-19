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


def has_full_vocab(chat: dict) -> bool:
    return is_premium(chat) or chat.get("vocab_unlock", False)


def word_pool(chat: dict) -> list[str]:
    pool = []
    for group in WORDS_FREE.values():
        pool.extend(group)
    if has_full_vocab(chat):
        for group in WORDS_PREMIUM.values():
            pool.extend(group)
    return pool


def vocab_size() -> tuple[int, int]:
    free = sum(len(v) for v in WORDS_FREE.values())
    prem = sum(len(v) for v in WORDS_PREMIUM.values())
    return free, prem


def generate_line(chat: dict) -> str:
    pool = word_pool(chat)
    full = has_full_vocab(chat)
    word = random.choice(pool)
    bodies = GEN_BODIES + (GEN_BODIES_PREMIUM if full else [])
    starts = GEN_STARTS + (GEN_STARTS_PREMIUM if full else [])
    body = random.choice(bodies).format(a=word)
    if full and random.random() < 0.4:
        body += f", а ещё {random.choice(pool)}"
    return f"{random.choice(starts)} {body}{random.choice(GEN_ENDS)}"


def web_line() -> str | None:
    if not WEB_WORDS or random.random() > WEB_CHANCE:
        return None
    return random.choice(WEB_LINES).format(word=random.choice(WEB_WORDS))


def load_web_words():
    global WEB_WORDS
    if WEB_FILE.exists():
        try:
            data = json.loads(WEB_FILE.read_text(encoding="utf-8"))
            WEB_WORDS = [w for w in data.get("words", []) if isinstance(w, str)]
            logging.info("Словарь из сети загружен: %d слов", len(WEB_WORDS))
        except (json.JSONDecodeError, OSError) as e:
            logging.warning("Не удалось прочитать %s: %s", WEB_FILE, e)
            WEB_WORDS = []


def save_web_words(words: list[str]):
    WEB_FILE.write_text(
        json.dumps({"updated": time.time(), "words": words}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


WORD_RE = re.compile(r"[а-яё]{4,16}", re.IGNORECASE)

STOPWORDS = {
    "этот", "этого", "этому", "когда", "который", "которые", "тогда", "просто", "очень",
    "потом", "сейчас", "тоже", "нельзя", "можно", "нужно", "будет", "была", "были",
    "есть", "если", "чтобы", "вообще", "наверное", "какой", "какая", "какие", "свой",
    "своё", "свои", "этом", "этой", "также", "ничего", "всего", "только", "здесь",
    "там", "тут", "нету", "блин", "короче", "ладно", "ответ", "спасибо",
}

INSULTS = re.compile(
    r"\b(даун|дебил|идиот|тупой|тупая|нахуй|пошёл|пошла|заткнись|хуйня|сука|лох|гандон)\w*",
    re.IGNORECASE,
)


def extract_words(text: str) -> list[str]:
    return [w for w in WORD_RE.findall(text.lower()) if w not in STOPWORDS and not INSULTS.search(w)]


async def fetch_web_words(client: httpx.AsyncClient) -> list[str]:
    counts: Counter = Counter()
    for _ in range(WEB_SAMPLES):
        r = await client.get(WEB_URL, follow_redirects=True, timeout=10)
        r.raise_for_status()
        if r.url.host not in WEB_ALLOWED_HOSTS:
            continue
        extract = r.json().get("extract", "")
        for w in extract_words(extract):
            if 5 <= len(w) <= 14 and not WEB_BLOCK.search(w):
                counts[w] += 1
        await asyncio.sleep(1)
    fresh = [w for w, _ in counts.most_common(WEB_KEEP)]
    return list(dict.fromkeys(fresh + WEB_WORDS))[:WEB_MAX]


async def web_vocab_loop():
    headers = {"User-Agent": "RinBot/5.0 (Telegram bot; vocabulary sampling)"}
    async with httpx.AsyncClient(headers=headers) as client:
        while True:
            try:
                words = await fetch_web_words(client)
                if words:
                    WEB_WORDS.clear()
                    WEB_WORDS.extend(words)
                    save_web_words(words)
                    logging.info("Словарь из сети обновлён: %d слов", len(words))
            except Exception as e:
                logging.warning("Не удалось обновить словарь из сети: %s", e)
            await asyncio.sleep(WEB_REFRESH)


async def on_startup(app: Application):
    app.create_task(web_vocab_loop())


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


state: dict = load_state()


def save_state():
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def new_chat() -> dict:
    return {
        "name": None,
        "rude": 0,
        "msgs": 0,
        "likes": 0,
        "xp": 0,
        "premium_until": 0,
        "last_bonus": 0,
        "vocab_unlock": False,
        "games_day": "",
        "games_today": 0,
        "game": None,
        "rp": None,
        "await": None,
        "promos": [],
        "users": {},
    }


def get_chat(chat_id: int) -> dict:
    key = str(chat_id)
    if key not in state:
        state[key] = new_chat()
    chat = state[key]
    for k, v in new_chat().items():
        chat.setdefault(k, v)
    return chat


def get_user(chat: dict, user_id: int) -> dict:
    key = str(user_id)
    if key not in chat["users"]:
        chat["users"][key] = {"vocab": {}}
    return chat["users"][key]


def is_premium(chat: dict) -> bool:
    return chat.get("premium_until", 0) > time.time()


def fmt_date(ts: float) -> str:
    return time.strftime("%d.%m.%Y", time.localtime(ts))


def level_of(chat: dict) -> int:
    return chat["xp"] // XP_PER_LEVEL + 1


def add_xp(chat: dict, n: int):
    chat["xp"] += n


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def games_left(chat: dict) -> int | None:
    if is_premium(chat):
        return None
    if chat["games_day"] != _today():
        chat["games_day"] = _today()
        chat["games_today"] = 0
    return max(0, FREE_GAMES_DAILY - chat["games_today"])


def can_play(chat: dict) -> bool:
    left = games_left(chat)
    if left is None:
        return True
    if left > 0:
        chat["games_today"] += 1
        return True
    return False
