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


# ================== ПРОВЕРКА НА ЛИЧНОЕ ==================
PRIVATE_PATTERNS = [
    (r"\+?\d[\d\s\-()]{9,}\d", "телефон или номер"),
    (r"[\w.+-]+@[\w-]+\.[\w.]+", "email"),
    (r"https?://|www\.|t\.me/|@\w+", "ссылка или ник"),
    (r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "IP"),
    (r"\d{5,}", "длинное число"),
    (r"\b(живу|проживаю|адрес|прописк\w*)\b", "адрес"),
    (r"\b(ул\.|улиц\w*|проспект|подъезд|дом\s*\d|кв\.?\s*\d)", "адрес"),
    (r"\b(парол\w*|логин|пин-?код|cvv|паспорт\w*|снилс|инн|банк\w*|карт[аеуы])\b", "финансы или документы"),
    (r"\b(диагноз\w*|таблетк\w*|лечусь|болезн\w*|врач\w*)\b", "здоровье"),
    (r"\b(меня зовут|зови меня)\b", "имя"),
    (r"\b(мне|мой возраст)\s+\d{1,2}\s*(лет|год\w*)\b", "возраст"),
]

PRIVATE_RE = [(re.compile(p, re.IGNORECASE), reason) for p, reason in PRIVATE_PATTERNS]


def privacy_check(text: str) -> str | None:
    for rx, reason in PRIVATE_RE:
        if rx.search(text):
            return reason
    return None


def remember(user: dict, text: str, limit: int):
    if privacy_check(text):
        return
    vocab = user["vocab"]
    for w in extract_words(text):
        vocab[w] = vocab.get(w, 0) + 1
    if len(vocab) > limit:
        top = sorted(vocab.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        user["vocab"] = dict(top)


# ================== НАСТРОЕНИЕ ==================
MOODS = ["спокоен", "нейтрален", "раздражён", "бешеный"]


def mood_level(chat: dict) -> int:
    r = chat["rude"]
    if r >= 6:
        return 3
    if r >= 4:
        return 2
    if r >= 2:
        return 1
    return 0


def mood_name(chat: dict) -> str:
    return MOODS[mood_level(chat)]


# ================== РЕПЛИКИ ==================
REPLIES = {
    "greet": {
        0: ["Ну привет. Чего надо?", "О, живой. Здарова.", "Хей. Давай, что у тебя?"],
        1: ["Опять ты. Ну здарова.", "Привет, раз пришёл."],
        2: ["Ой, блин, ты снова. Здарова.", "Привет. Только без нытья сразу."],
        3: ["Ну что ещё? Здарова, видимо.", "Привет. Не выводи меня."],
    },
    "howareyou": {
        0: ["Нормально. Пью чай, смотрю аниме, никого не трогаю.", "Живой, пушистый, спокойный. Ты как?"],
        1: ["Нормально. Ну, насколько может быть нормально рядом с тобой.", "Терпимо. Ты как?"],
        2: ["Плохо, если честно. Ты вообще зачем спрашиваешь?", "Бесит всё. Но не ты, наверное. Пока."],
        3: ["Не твоё дело, блин.", "Иди и спроси у своего чая."],
    },
    "anime": {
        0: ["Аниме — святое. Ты что смотришь?", "О, аниме! Могу болтать часами."],
        1: ["Аниме, да. Только не начинай рассказывать про свой топ-10.", "Ну, аниме. Что смотришь?"],
        2: ["Аниме — не предмет для споров, давай без этого.", "Опять про аниме. Ладно, что конкретно?"],
        3: ["Аниме тебе не светит сегодня.", "Заткнись про аниме, пока я добрый."],
    },
    "furry": {
        0: ["Фурри — не стыдно. Лисы и волки в аниме-стиле выглядят круто.", "Антропоморфные звери — это хорошо."],
        1: ["Фурри, да. Не начинай опять про свою любимую лису.", "Хвосты, уши. Ладно, понял."],
        2: ["Фурри — тема для нормального разговора, а не для этого.", "Давай без подробностей."],
        3: ["Не лезь в фурри, пожалуйста.", "Хвост — не повод ныть."],
    },
    "compliment": {
        0: ["Ну ты мил, блин. Не привык к такому.", "Спасибо. Не думай, что я растаю."],
        1: ["Ладно, принято. Не ори об этом.", "Спасибо, наверное."],
        2: ["Ого, комплимент с подвохом?", "Спасибо, но ты подлизываешься."],
        3: ["Комплименты мне не поднимут настроение, ты уж прости.", "Ну спасибо. Теперь помолчи."],
    },
    "question": {
        0: ["Хороший вопрос. Ответ — да, но проверь сам.", "Хм. Дай подумать... Ладно, вот так."],
        1: ["Смотря что ты имеешь в виду. Уточни.", "Нормального ответа у меня нет. Попробуй иначе."],
        2: ["Ты серьёзно это спрашиваешь?", "Угадай сам, мне лень."],
        3: ["Не знаю и знать не хочу.", "Сам себе ответь, блин."],
    },
    "bye": {
        0: ["Пока. Не скучай. Хотя тебе полезно иногда.", "Давай, двигай. Вернёшься — я тут."],
        1: ["Пока. Ладно.", "Ага, пока."],
        2: ["Наконец-то. Пока.", "Вали, давай."],
        3: ["Пока, и не возвращайся быстро.", "Счастливо. Очень."],
    },
    "default": {
        0: ["Ну... окей. Продолжай, слушаю.", "Интересно. Ну, почти.", "Расскажи подробнее."],
        1: ["Хм. Не очень понятно.", "Ты это серьёзно?"],
        2: ["Слушай, ты вообще нормально разговаривать умеешь?", "Ты реально думаешь, что это смешно?"],
        3: ["Ещё одно такое слово — и разговор окончен.", "Я тебя предупредил. Всё."],
    },
}

RUDE_REPLIES = [
    "Ого, какой ты дерзкий. Продолжай, мне интересно, насколько тебя хватит.",
    "Ты мне это серьёзно сказал? Ладно. Запомнил.",
    "Хамишь — получаешь то же, что раздаёшь. Учти.",
]

NAME_ASK = ["Кстати, как тебя звать? А то неудобно.", "Имя своё скажешь или так и будем безымянными?"]
NAME_CALL = ["{name}, ну что у тебя?", "Слушаю, {name}.", "{name}, опять ты. Что случилось?"]

RECALL_LINES = [
    "Ты уже говорил про «{word}». Помню.",
    "Опять «{word}»? Ладно, запомнил.",
    "{word}... ты про это недавно писал.",
]

ECHO_LINES = [
    "Ты как-то сказал «{word}». Всё ещё так думаешь?",
    "Слово «{word}» у тебя прям любимое, да? Запомнил.",
    "«{word}». Странно, но я помню.",
]

INTENT_RULES = [
    ("greet", r"\b(прив|здаров|хай|хей|hello|hi|добр|здорово|салют)\w*"),
    ("howareyou", r"как (ты|дела|сам|жизнь)|что делаешь|как жизнь"),
    ("anime", r"аним[еу]|манг[аеи]|тайтл|онгоинг|сёнен|сенен|isekai|исекай"),
    ("furry", r"фур[рс]и|furry|хвост|уши|лис[аеуы]|волк|антропоморф"),
    ("compliment", r"\b(красав|умниц|молодец|классн|крут|милаш|хорош|лучш)\w*"),
    ("bye", r"\b(пока|бай|до свидания|я ухожу|спокойной ночи)\b"),
    ("question", r"\?\s*$"),
]


def detect_intent(text: str) -> str:
    low = text.lower()
    for name, pattern in INTENT_RULES:
        if re.search(pattern, low):
            return name
    return "default"


# ================== АНИМЕ ==================
FREE_ANIME = [
    "Frieren — спокойное фэнтези про эльфийку, которая переживает людей.",
    "Spice and Wolf — торговля, волчица и много разговоров. Уютно.",
    "Mob Psycho 100 — комедия про эмоции и контроль. Студия Bones.",
    "Mushoku Tensei — персонаж вырастает из ничего. Первые сезоны цепляют.",
]
PREMIUM_ANIME = FREE_ANIME + [
    "Kaguya-sama — психологическая комедия про двух гениев, которые боятся признаться.",
    "Vinland Saga — жёсткая драма про викингов и месть, второй сезон сильнее первого.",
    "Dungeon Meshi — подземелья, монстры и рецепты. Странно, но очень вкусно.",
    "Violet Evergarden — про письма и чувства. Возьми платки.",
    "Mushoku Tensei II — продолжение, стало серьёзнее.",
    "Ookami to Koushinryou — тот же Spice and Wolf, но больше шерсти.",
    "Cowboy Bebop — джаз, космос и депрессия. Классика, спорить не буду.",
    "Haikyu!! — волейбол, который смотришь с сердцебиением.",
    "Made in Abyss — красиво и страшно. Не спеши смотреть вечером.",
    "Chainsaw Man — бешеный темп и отличные тёмные шутки.",
]


# ================== ИГРЫ ==================
QUIZ = [
    ("Как называется фэнтези про эльфийку, которая переживает людей?", ["Frieren", "Mushoku Tensei", "Vinland Saga"], 0),
    ("Как зовут волчицу из Spice and Wolf?", ["Холо", "Рин", "Мирай"], 0),
    ("Какая студия делала Mob Psycho 100?", ["Bones", "MAPPA", "Kyoto Animation"], 0),
    ("Что значит «сёнен»?", ["Для юношей", "Для девушек", "Ужасы"], 0),
    ("Какой зверь символ Spice and Wolf?", ["Волк", "Лиса", "Кот"], 0),
    ("Какая студия делала Cowboy Bebop?", ["Sunrise", "Madhouse", "Trigger"], 0),
]

DEFS_FREE = {
    "сёнен": "аниме для юношей, с упором на экшн",
    "онгоинг": "тайтл, который ещё выходит",
    "фансаб": "перевод, сделанный фанатами",
    "опенинг": "заставка в начале серии",
    "сэйю": "актёр озвучки",
    "ваифу": "любимый персонаж-девушка",
    "рекап": "краткий пересказ прошлых серий",
    "манга": "японский комикс",
}
DEFS_PREMIUM = {
    "цундере": "персонаж, который сначала грубит, а потом теплеет",
    "яндере": "персонаж, чья любовь переходит в опасную одержимость",
    "сакуга": "качественная анимация отдельных сцен",
    "катарсис": "момент эмоционального очищения в истории",
    "пасхалка": "скрытая отсылка, которую замечают не все",
    "кицуне": "мифическая лиса с несколькими хвостами",
}

SCRAMBLE_BASE = ["фрирен", "опенинг", "онгоинг", "исекай", "волчица", "сёнен", "студия", "фансаб"]

RPS_NAMES = {"rock": "камень", "paper": "бумага", "scissors": "ножницы"}
RPS_BEATS = {"rock": "scissors", "scissors": "paper", "paper": "rock"}


def start_guess(chat: dict) -> str:
    chat["game"] = {"type": "guess", "n": random.randint(1, 50), "tries": 0}
    return "Я загадал число от 1 до 50. Семь попыток. Пиши число."


def start_scramble(chat: dict) -> str:
    candidates = [w for w in word_pool(chat) if re.fullmatch(r"[а-яё]{5,10}", w)] or SCRAMBLE_BASE
    word = random.choice(candidates)
    letters = list(word)
    while True:
        random.shuffle(letters)
        if "".join(letters) != word:
            break
    chat["game"] = {"type": "scramble", "w": word}
    return f"Собери слово из букв: *{''.join(letters)}*. Пиши ответ. /stop — выйти."


def start_definition(chat: dict) -> tuple[str, InlineKeyboardMarkup]:
    defs = dict(DEFS_FREE)
    if has_full_vocab(chat):
        defs.update(DEFS_PREMIUM)
    word = random.choice(list(defs))
    others = random.sample([k for k in defs if k != word], 2)
    opts = [word] + others
    random.shuffle(opts)
    chat["game"] = {"type": "def", "opts": opts, "correct": opts.index(word)}
    text = f"*Угадай слово по описанию:* {defs[word]}"
    return text, def_menu(opts)


def game_turn(chat: dict, text: str) -> str | None:
    g = chat["game"]
    if not g:
        return None

    if g["type"] == "guess":
        m = re.fullmatch(r"\s*(\d{1,3})\s*", text)
        if not m:
            return None
        n = int(m.group(1))
        g["tries"] += 1
        if n == g["n"]:
            chat["game"] = None
            add_xp(chat, 10)
            return f"Угадал с {g['tries']}-й попытки. Держи 10 XP."
        if g["tries"] >= 7:
            answer = g["n"]
            chat["game"] = None
            return f"Не повезло. Было {answer}."
        return "Больше." if n < g["n"] else "Меньше."

    if g["type"] == "scramble":
        if text.strip().lower() == g["w"]:
            chat["game"] = None
            add_xp(chat, 8)
            return "Верно. Держи 8 XP."
        return None

    return None


def rps_play(user_choice: str) -> tuple[str, int]:
    bot_choice = random.choice(list(RPS_NAMES))
    if bot_choice == user_choice:
        return f"Я выбрал {RPS_NAMES[bot_choice]}. Ничья.", 2
    if RPS_BEATS[user_choice] == bot_choice:
        return f"Я выбрал {RPS_NAMES[bot_choice]}. Ты выиграл. Бесишь, но держи 5 XP.", 5
    return f"Я выбрал {RPS_NAMES[bot_choice]}. Я выиграл. Лол.", 1


# ================== РОЛЕВЫЕ СЦЕНЫ ==================
SCENARIOS = {
    "forest": {
        "title": "Лесная экспедиция",
        "premium": False,
        "start": "start",
        "nodes": {
            "start": {
                "text": "Тропа в тумане. Рин идёт впереди, уши торчком. Слышен шорох в кустах.",
                "choices": [
                    ("Пойти на шорох", "bush"),
                    ("Позвать Рина назад", "call"),
                    ("Обойти по тропе", "path"),
                ],
            },
            "bush": {
                "text": "Из кустов выскакивает енот с украденным пирожком. Он смотрит на вас с укором.",
                "choices": [("Отобрать пирожок", "steal"), ("Поделиться своим", "share")],
            },
            "call": {
                "text": "Рин оборачивается: «Ты чего орёшь? Там никого нет. Ну, почти никого».",
                "choices": [("Извиниться", "path"), ("Настоять на проверке", "bush")],
            },
            "path": {
                "text": "Тропа выводит к старому святилищу с лисьими статуями. Одна из них тёплая.",
                "choices": [("Коснуться статуи", "shrine"), ("Уйти, не трогая", "end_calm")],
            },
            "steal": {
                "text": "Енот бьёт хвостом и убегает. Рин фыркает: «Ну ты и хам».",
                "end": True, "xp": 5, "ending": "Ты отобрал пирожок. Рин не одобряет, но и не уходит.",
            },
            "share": {
                "text": "Енот удивлённо замирает, потом садится рядом и ест вместе с вами.",
                "end": True, "xp": 10, "ending": "Вы трое делите пирожок. Рин впервые улыбается.",
            },
            "shrine": {
                "text": "Статуя вспыхивает мягким светом. Рин шепчет: «Это было не по плану, но ладно».",
                "end": True, "xp": 15, "ending": "Тебе дали благословение лисьего храма. +15 XP.",
            },
            "end_calm": {
                "text": "Вы уходите до заката. Рин весь путь молчит, но хвост у него расслабленный.",
                "end": True, "xp": 5, "ending": "Спокойная прогулка. Иногда так лучше.",
            },
        },
    },
    "cafe": {
        "title": "Кафе в аниме-городе",
        "premium": False,
        "start": "start",
        "nodes": {
            "start": {
                "text": "Дождь за окном. Рин сидит за дальним столиком и гоняет ложку по чашке.",
                "choices": [("Сесть рядом", "sit"), ("Заказать чай и подождать", "wait")],
            },
            "sit": {
                "text": "«Ты чего так близко? Ладно, садись. Только молчи про мой хвост».",
                "choices": [("Спросить про аниме", "anime"), ("Промолчать", "quiet")],
            },
            "wait": {
                "text": "Рин вздыхает: «Ты долго. Ну ладно, я заказал тебе мандариновый чай».",
                "choices": [("Поблагодарить", "thanks"), ("Спросить, зачем он ждал", "why")],
            },
            "anime": {
                "text": "Рин оживает: «Ты смотрел Frieren? Вот там настоящая драма».",
                "end": True, "xp": 10, "ending": "Вы болтаете до закрытия. Рин почти улыбается.",
            },
            "quiet": {
                "text": "Дождь стучит по окну. Рин неожиданно говорит: «Тоже устал? Норм».",
                "end": True, "xp": 5, "ending": "Тихий вечер. Рин кивает и остаётся с тобой.",
            },
            "thanks": {
                "text": "«Не привыкай», — бурчит Рин, но двигает к тебе кружку.",
                "end": True, "xp": 5, "ending": "Мелочь, а приятно.",
            },
            "why": {
                "text": "«Потому что ты обещал прийти. И не пришёл бы я — ты бы опоздал».",
                "end": True, "xp": 10, "ending": "Рин сделал вид, что ему всё равно. Не вышло.",
            },
        },
    },
    "rooftop": {
        "title": "Ночь на крыше",
        "premium": True,
        "start": "start",
        "nodes": {
            "start": {
                "text": "Крыша, огни города внизу. Рин стоит у перил и смотрит на луну.",
                "choices": [("Спросить, о чём он думает", "think"), ("Молча встать рядом", "stand")],
            },
            "think": {
                "text": "«О том, что лисы в аниме всегда одни. Глупо, да?»",
                "choices": [("Сказать, что не глупо", "support"), ("Пошутить", "joke")],
            },
            "stand": {
                "text": "Рин косится на тебя: «Ты сегодня тихий. Это подозрительно».",
                "end": True, "xp": 10, "ending": "Вы стоите вдвоём до рассвета.",
            },
            "support": {
                "text": "«Может быть. Ладно, ты прав. Спасибо».",
                "end": True, "xp": 15, "ending": "Рин впервые говорит «спасибо» без колкостей.",
            },
            "joke": {
                "text": "«Ха. Ты невыносим. Но смешно».",
                "end": True, "xp": 10, "ending": "Ночь проходит в перепалках и смехе.",
            },
        },
    },
}


def pick_scenario(chat_premium: bool) -> str:
    available = [k for k, s in SCENARIOS.items() if chat_premium or not s["premium"]]
    return random.choice(available)


def node_text(scenario_id: str, node_id: str) -> tuple[str, list[tuple[str, str]], bool]:
    node = SCENARIOS[scenario_id]["nodes"][node_id]
    if node.get("end"):
        return node["ending"], [], True
    return node["text"], node["choices"], False


def ending_xp(scenario_id: str, node_id: str) -> int:
    return SCENARIOS[scenario_id]["nodes"][node_id].get("xp", 0)


# ================== МЕНЮ И КЛАВИАТУРЫ ==================
def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Поболтать", callback_data="menu:chat"),
         InlineKeyboardButton("🎮 Игры", callback_data="menu:games")],
        [InlineKeyboardButton("🎭 Сценарий", callback_data="menu:rp"),
         InlineKeyboardButton("📺 Аниме", callback_data="menu:anime")],
        [InlineKeyboardButton("⭐ Премиум", callback_data="menu:premium"),
         InlineKeyboardButton("📊 Профиль", callback_data="menu:profile")],
        [InlineKeyboardButton("🎁 Бонус", callback_data="menu:bonus"),
         InlineKeyboardButton("🏷 Промокод", callback_data="menu:promo")],
    ])


def games_menu(chat: dict) -> InlineKeyboardMarkup:
    left = games_left(chat)
    limit = "∞" if left is None else str(left)
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🔢 Угадай число ({limit})", callback_data="game:guess")],
        [InlineKeyboardButton(f"🔤 Слово из букв ({limit})", callback_data="game:scramble")],
        [InlineKeyboardButton(f"📖 Угадай термин ({limit})", callback_data="game:def")],
        [InlineKeyboardButton("✊ Камень-ножницы-бумага", callback_data="game:rps")],
        [InlineKeyboardButton("❓ Викторина", callback_data="game:quiz")],
        [InlineKeyboardButton("« Назад", callback_data="menu:main")],
    ])


def rps_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✊ Камень", callback_data="rps:rock"),
         InlineKeyboardButton("✋ Бумага", callback_data="rps:paper"),
         InlineKeyboardButton("✌ Ножницы", callback_data="rps:scissors")],
        [InlineKeyboardButton("« Назад", callback_data="menu:games")],
    ])


def def_menu(opts: list[str]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(o, callback_data=f"def:{i}")] for i, o in enumerate(opts)
    ])


def quiz_menu(opts: list[str]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(o, callback_data=f"quiz:{i}")] for i, o in enumerate(opts)
    ])


def rp_menu(choices: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text, callback_data=f"rp:{nid}")] for text, nid in choices]
    rows.append([InlineKeyboardButton("⏹ Выйти", callback_data="rp:exit")])
    return InlineKeyboardMarkup(rows)


def premium_menu(chat: dict) -> InlineKeyboardMarkup:
    rows = []
    if not is_premium(chat):
        rows.append([InlineKeyboardButton(f"⭐ Премиум на 30 дней — {PREMIUM_STARS} Stars", callback_data="buy:premium")])
    if not has_full_vocab(chat):
        rows.append([InlineKeyboardButton(f"📚 Полный словарь — {VOCAB_STARS} Stars", callback_data="buy:vocab")])
    rows.append([InlineKeyboardButton("« Назад", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)


def profile_text(chat: dict) -> str:
    prem = is_premium(chat)
    free, prem_words = vocab_size()
    total_words = free + (prem_words if has_full_vocab(chat) else 0)
    left = games_left(chat)
    games = "∞" if left is None else str(left)
    name = chat.get("name") or "безымянный"
    return (
        f"🦊 *Профиль Рина*\n\n"
        f"Имя: *{name}*\n"
        f"Уровень: *{level_of(chat)}* ({chat['xp']} XP)\n"
        f"Лайки: *{chat['likes']}*\n"
        f"Сообщений: *{chat['msgs']}*\n"
        f"Настроение: *{mood_name(chat)}*\n"
        f"Премиум: *{'до ' + fmt_date(chat['premium_until']) if prem else 'нет'}*\n"
        f"Словарь: *{total_words}* слов\n"
        f"Игр сегодня: *{games}*\n"
        f"Web-словарь: *{len(WEB_WORDS)}* слов"
    )


# ================== ПЛАТЕЖИ (Telegram Stars) ==================
async def send_premium_invoice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_invoice(
        chat_id=update.effective_chat.id,
        title="Премиум Рин — 30 дней",
        description="Безлимит игр, расширенный словарь, премиум-сценарии и аниме-рекомендации.",
        payload="premium",
        currency="XTR",
        prices=[LabeledPrice("Премиум 30 дней", PREMIUM_STARS)],
        provider_token="",  # Stars не требуют provider_token
    )


async def send_vocab_invoice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_invoice(
        chat_id=update.effective_chat.id,
        title="Полный словарь Рина",
        description="Разблокировка премиум-слов навсегда. Больше фраз, богаче речь.",
        payload="vocab",
        currency="XTR",
        prices=[LabeledPrice("Полный словарь", VOCAB_STARS)],
        provider_token="",
    )


async def precheckout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.pre_checkout_query
    if query.invoice_payload in ("premium", "vocab"):
        await query.answer(ok=True)
    else:
        await query.answer(ok=False, error_message="Неизвестный товар.")


async def successful_payment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payment = update.message.successful_payment
    chat = get_chat(update.effective_chat.id)
    payload = payment.invoice_payload

    if payload == "premium":
        now = time.time()
        base = max(now, chat.get("premium_until", 0))
        chat["premium_until"] = base + PREMIUM_DAYS * DAY
        save_state()
        await update.message.reply_text(
            f"⭐ Премиум активирован до {fmt_date(chat['premium_until'])}.\n"
            "Безлимит игр, расширенный словарь и премиум-сценарии — всё твоё.",
            reply_markup=main_menu(),
        )
    elif payload == "vocab":
        chat["vocab_unlock"] = True
        save_state()
        await update.message.reply_text(
            "📚 Полный словарь разблокирован навсегда. Рин стал красноречивее.",
            reply_markup=main_menu(),
        )


# ================== ПРОМОКОДЫ ==================
def apply_promo(chat: dict, code: str) -> str:
    code = code.strip().upper()
    if code not in PROMOS:
        return "Такого промокода нет."
    if code in chat.get("promos", []):
        return "Этот промокод ты уже использовал."

    info = PROMOS[code]
    # глобальный счётчик использований
    used_key = f"_promo_{code}"
    used = state.get(used_key, 0)
    if used >= info.get("max_uses", 9999):
        return "Промокод закончился."

    chat.setdefault("promos", []).append(code)
    state[used_key] = used + 1

    parts = []
    if "premium_days" in info:
        now = time.time()
        base = max(now, chat.get("premium_until", 0))
        chat["premium_until"] = base + info["premium_days"] * DAY
        parts.append(f"премиум на {info['premium_days']} дн.")
    if info.get("vocab"):
        chat["vocab_unlock"] = True
        parts.append("полный словарь")
    if "likes" in info:
        chat["likes"] += info["likes"]
        parts.append(f"+{info['likes']} лайков")
    if "xp" in info:
        add_xp(chat, info["xp"])
        parts.append(f"+{info['xp']} XP")

    save_state()
    return "Промокод принят: " + ", ".join(parts) + "."


# ================== ОТВЕТ РИНА ==================
def build_reply(chat: dict, user: dict, text: str) -> str:
    intent = detect_intent(text)
    level = mood_level(chat)
    pool = REPLIES.get(intent, REPLIES["default"]).get(level, REPLIES["default"][0])
    reply = random.choice(pool)

    # имя
    if chat.get("name") and random.random() < 0.25 and intent in ("greet", "default", "howareyou"):
        reply = random.choice(NAME_CALL).format(name=chat["name"])

    # память / echo
    vocab = user.get("vocab", {})
    if vocab and random.random() < ECHO_CHANCE:
        word = random.choice(list(vocab.keys()))
        reply += "\n\n" + random.choice(ECHO_LINES).format(word=word)
    elif vocab and random.random() < RECALL_CHANCE:
        word = random.choice(list(vocab.keys()))
        reply += "\n\n" + random.choice(RECALL_LINES).format(word=word)

    # генерация
    if random.random() < GEN_CHANCE:
        reply += "\n\n" + generate_line(chat)

    # web-слово
    wl = web_line()
    if wl:
        reply += "\n\n" + wl

    return reply


# ================== ХЕНДЛЕРЫ КОМАНД ==================
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    chat["msgs"] += 1
    save_state()
    text = (
        "Я Рин. Лисий, немного колючий, но свой.\n"
        "Могу болтать, играть, запускать сценарии и рекомендовать аниме.\n\n"
        "Выбирай, что делаем:"
    )
    await update.message.reply_text(text, reply_markup=main_menu())


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Команды:\n"
        "/start — меню\n"
        "/profile — профиль\n"
        "/premium — премиум\n"
        "/bonus — ежедневный бонус\n"
        "/promo КОД — промокод\n"
        "/stop — выйти из игры/сценария\n"
        "/anime — рекомендация\n\n"
        "Или просто пиши — я отвечу.",
        reply_markup=main_menu(),
    )


async def cmd_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    await update.message.reply_text(profile_text(chat), parse_mode="Markdown", reply_markup=main_menu())


async def cmd_premium(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    text = (
        "⭐ *Премиум Рин*\n\n"
        "• Безлимит игр\n"
        "• Расширенный словарь и речь\n"
        "• Премиум-сценарии\n"
        "• Больше аниме-рекомендаций\n"
        "• Память до 500 слов\n\n"
        f"Цена: *{PREMIUM_STARS} Stars* / 30 дней\n"
        f"Словарь отдельно: *{VOCAB_STARS} Stars* (навсегда)"
    )
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=premium_menu(chat))


async def cmd_bonus(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    now = time.time()
    if now - chat.get("last_bonus", 0) < BONUS_COOLDOWN:
        left = int(BONUS_COOLDOWN - (now - chat["last_bonus"]))
        h, m = left // 3600, (left % 3600) // 60
        await update.message.reply_text(f"Бонус ещё не готов. Через {h}ч {m}м.")
        return
    chat["last_bonus"] = now
    xp = random.randint(8, 18)
    likes = random.randint(1, 3)
    add_xp(chat, xp)
    chat["likes"] += likes
    save_state()
    await update.message.reply_text(
        f"🎁 Ежедневный бонус: +{xp} XP, +{likes} лайк(ов).\nУровень: {level_of(chat)}",
        reply_markup=main_menu(),
    )


async def cmd_promo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    if not context.args:
        chat["await"] = "promo"
        save_state()
        await update.message.reply_text("Напиши промокод следующим сообщением.")
        return
    msg = apply_promo(chat, " ".join(context.args))
    await update.message.reply_text(msg, reply_markup=main_menu())


async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    chat["game"] = None
    chat["rp"] = None
    chat["await"] = None
    save_state()
    await update.message.reply_text("Ок, вышел. Что дальше?", reply_markup=main_menu())


async def cmd_anime(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = get_chat(update.effective_chat.id)
    pool = PREMIUM_ANIME if is_premium(chat) else FREE_ANIME
    await update.message.reply_text("📺 " + random.choice(pool), reply_markup=main_menu())


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    total = len(state)
    prem = sum(1 for c in state.values() if isinstance(c, dict) and c.get("premium_until", 0) > time.time())
    await update.message.reply_text(f"Чатов: {total}\nПремиум: {prem}\nWeb-слов: {len(WEB_WORDS)}")


# ================== CALLBACK ==================
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data or ""
    chat = get_chat(q.message.chat_id)

    # --- меню ---
    if data == "menu:main":
        await q.edit_message_text("Что делаем?", reply_markup=main_menu())
        return

    if data == "menu:chat":
        await q.edit_message_text("Просто пиши — я отвечу. Или /start для меню.")
        return

    if data == "menu:games":
        await q.edit_message_text("Выбери игру:", reply_markup=games_menu(chat))
        return

    if data == "menu:profile":
        await q.edit_message_text(profile_text(chat), parse_mode="Markdown", reply_markup=main_menu())
        return

    if data == "menu:premium":
        text = (
            "⭐ *Премиум Рин*\n\n"
            "• Безлимит игр\n• Расширенный словарь\n• Премиум-сценарии\n• Больше аниме\n\n"
            f"{PREMIUM_STARS} Stars / 30 дней · словарь {VOCAB_STARS} Stars"
        )
        await q.edit_message_text(text, parse_mode="Markdown", reply_markup=premium_menu(chat))
        return

    if data == "menu:bonus":
        now = time.time()
        if now - chat.get("last_bonus", 0) < BONUS_COOLDOWN:
            left = int(BONUS_COOLDOWN - (now - chat["last_bonus"]))
            h, m = left // 3600, (left % 3600) // 60
            await q.edit_message_text(f"Бонус через {h}ч {m}м.", reply_markup=main_menu())
            return
        chat["last_bonus"] = now
        xp = random.randint(8, 18)
        likes = random.randint(1, 3)
        add_xp(chat, xp)
        chat["likes"] += likes
        save_state()
        await q.edit_message_text(f"🎁 +{xp} XP, +{likes} лайк(ов). Уровень {level_of(chat)}", reply_markup=main_menu())
        return

    if data == "menu:promo":
        chat["await"] = "promo"
        save_state()
        await q.edit_message_text("Напиши промокод следующим сообщением.")
        return

    if data == "menu:anime":
        pool = PREMIUM_ANIME if is_premium(chat) else FREE_ANIME
        await q.edit_message_text("📺 " + random.choice(pool), reply_markup=main_menu())
        return

    if data == "menu:rp":
        if not can_play(chat) and not is_premium(chat):
            await q.edit_message_text("Лимит игр на сегодня. Премиум — безлимит.", reply_markup=premium_menu(chat))
            return
        sid = pick_scenario(is_premium(chat))
        sc = SCENARIOS[sid]
        node_id = sc["start"]
        chat["rp"] = {"id": sid, "node": node_id}
        save_state()
        text, choices, ended = node_text(sid, node_id)
        title = sc["title"]
        await q.edit_message_text(f"🎭 *{title}*\n\n{text}", parse_mode="Markdown", reply_markup=rp_menu(choices))
        return

    # --- покупки ---
    if data == "buy:premium":
        await send_premium_invoice(update, context)
        return
    if data == "buy:vocab":
        await send_vocab_invoice(update, context)
        return

    # --- игры ---
    if data.startswith("game:"):
        gtype = data.split(":")[1]
        if gtype != "rps" and not can_play(chat):
            await q.edit_message_text("Лимит игр на сегодня. Премиум снимает лимит.", reply_markup=premium_menu(chat))
            return

        if gtype == "guess":
            msg = start_guess(chat)
            save_state()
            await q.edit_message_text(msg)
            return
        if gtype == "scramble":
            msg = start_scramble(chat)
            save_state()
            await q.edit_message_text(msg, parse_mode="Markdown")
            return
        if gtype == "def":
            text, kb = start_definition(chat)
            save_state()
            await q.edit_message_text(text, parse_mode="Markdown", reply_markup=kb)
            return
        if gtype == "rps":
            await q.edit_message_text("Выбери:", reply_markup=rps_menu())
            return
        if gtype == "quiz":
            qitem = random.choice(QUIZ)
            question, opts, correct = qitem
            chat["game"] = {"type": "quiz", "correct": correct, "opts": opts}
            save_state()
            await q.edit_message_text(f"❓ {question}", reply_markup=quiz_menu(opts))
            return

    if data.startswith("rps:"):
        choice = data.split(":")[1]
        msg, xp = rps_play(choice)
        add_xp(chat, xp)
        save_state()
        await q.edit_message_text(msg + f" (+{xp} XP)", reply_markup=games_menu(chat))
        return

    if data.startswith("def:"):
        idx = int(data.split(":")[1])
        g = chat.get("game") or {}
        if g.get("type") != "def":
            await q.edit_message_text("Игра уже закончилась.", reply_markup=main_menu())
            return
        if idx == g["correct"]:
            add_xp(chat, 8)
            chat["game"] = None
            save_state()
            await q.edit_message_text("Верно! +8 XP", reply_markup=games_menu(chat))
        else:
            right = g["opts"][g["correct"]]
            chat["game"] = None
            save_state()
            await q.edit_message_text(f"Неа. Правильно: *{right}*", parse_mode="Markdown", reply_markup=games_menu(chat))
        return

    if data.startswith("quiz:"):
        idx = int(data.split(":")[1])
        g = chat.get("game") or {}
        if g.get("type") != "quiz":
            await q.edit_message_text("Игра уже закончилась.", reply_markup=main_menu())
            return
        if idx == g["correct"]:
            add_xp(chat, 10)
            chat["game"] = None
            save_state()
            await q.edit_message_text("Правильно! +10 XP", reply_markup=games_menu(chat))
        else:
            right = g["opts"][g["correct"]]
            chat["game"] = None
            save_state()
            await q.edit_message_text(f"Мимо. Ответ: *{right}*", parse_mode="Markdown", reply_markup=games_menu(chat))
        return

    # --- RP ---
    if data.startswith("rp:"):
        action = data.split(":", 1)[1]
        if action == "exit":
            chat["rp"] = None
            save_state()
            await q.edit_message_text("Сценарий прерван.", reply_markup=main_menu())
            return
        rp = chat.get("rp")
        if not rp:
            await q.edit_message_text("Сценарий не активен.", reply_markup=main_menu())
            return
        sid, node_id = rp["id"], action
        text, choices, ended = node_text(sid, node_id)
        if ended:
            xp = ending_xp(sid, node_id)
            add_xp(chat, xp)
            chat["rp"] = None
            save_state()
            await q.edit_message_text(f"{text}\n\n+{xp} XP", reply_markup=main_menu())
        else:
            chat["rp"]["node"] = node_id
            save_state()
            title = SCENARIOS[sid]["title"]
            await q.edit_message_text(f"🎭 *{title}*\n\n{text}", parse_mode="Markdown", reply_markup=rp_menu(choices))
        return


# ================== СООБЩЕНИЯ ==================
async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    text = update.message.text.strip()
    chat = get_chat(update.effective_chat.id)
    user = get_user(chat, update.effective_user.id)
    chat["msgs"] += 1

    # await-режимы
    if chat.get("await") == "promo":
        chat["await"] = None
        msg = apply_promo(chat, text)
        save_state()
        await update.message.reply_text(msg, reply_markup=main_menu())
        return

    if chat.get("await") == "name":
        name = text[:24].strip()
        if len(name) < 2:
            await update.message.reply_text("Слишком коротко. Как тебя звать?")
            return
        chat["name"] = name
        chat["await"] = None
        save_state()
        await update.message.reply_text(f"Ок, {name}. Запомнил.", reply_markup=main_menu())
        return

    # активная игра
    if chat.get("game"):
        result = game_turn(chat, text)
        if result is not None:
            save_state()
            await update.message.reply_text(result, reply_markup=main_menu() if chat["game"] is None else None)
            return

    # грубость
    if INSULTS.search(text):
        chat["rude"] = min(10, chat.get("rude", 0) + 2)
        save_state()
        await update.message.reply_text(random.choice(RUDE_REPLIES))
        return

    # имя
    if not chat.get("name") and chat["msgs"] >= 4 and random.random() < 0.35:
        chat["await"] = "name"
        save_state()
        await update.message.reply_text(random.choice(NAME_ASK))
        return

    # память
    limit = MEMORY_PREMIUM if is_premium(chat) else MEMORY_FREE
    remember(user, text, limit)

    # иногда сбрасываем rude
    if chat.get("rude", 0) > 0 and random.random() < 0.15:
        chat["rude"] = max(0, chat["rude"] - 1)

    await context.bot.send_chat_action(update.effective_chat.id, ChatAction.TYPING)
    await asyncio.sleep(random.uniform(0.4, 1.1))

    reply = build_reply(chat, user, text)
    save_state()
    await update.message.reply_text(reply)


# ================== MAIN ==================
def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN не задан")

    load_web_words()
    start_keep_alive()

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(on_startup)
        .build()
    )

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("profile", cmd_profile))
    app.add_handler(CommandHandler("premium", cmd_premium))
    app.add_handler(CommandHandler("bonus", cmd_bonus))
    app.add_handler(CommandHandler("promo", cmd_promo))
    app.add_handler(CommandHandler("stop", cmd_stop))
    app.add_handler(CommandHandler("anime", cmd_anime))
    app.add_handler(CommandHandler("admin", cmd_admin))

    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(PreCheckoutQueryHandler(precheckout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))

    logging.info("Рин запускается...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
