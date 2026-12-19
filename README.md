# Telegram Bot

Репозиторий для Telegram-бота.

## Быстрый старт

1. Скопируй `.env.example` в `.env` и вставь токен бота:
   ```bash
   cp .env.example .env
   ```

2. Установи зависимости:
   ```bash
   pip install -r requirements.txt
   ```

3. Запусти бота:
   ```bash
   python bot.py
   ```

## Получение токена

1. Найди [@BotFather](https://t.me/BotFather) в Telegram
2. Отправь `/newbot` и следуй инструкциям
3. Скопируй токен в файл `.env`

## Структура

- `bot.py` — основной файл бота
- `requirements.txt` — зависимости
- `.env` — токен и настройки (не коммить!)
- `.env.example` — пример настроек
