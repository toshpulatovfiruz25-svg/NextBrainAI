import os
import logging
import asyncio
import requests

from google import genai
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    TypeHandler,
    ContextTypes
)

# LOG
logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

logger = logging.getLogger(__name__)

# SOZLAMALAR
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

MODEL = "gemini-3.5-flash-lite"

# API TEKSHIRUVI
if not TELEGRAM_TOKEN:
    raise RuntimeError("TELEGRAM_TOKEN topilmadi")

if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY topilmadi")

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("Supabase sozlamalari topilmadi")

client = genai.Client(api_key=GEMINI_API_KEY)


# SUPABASE HEADER
def db_headers():
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json"
    }


# XOTIRAGA SAQLASH
def save_memory(user_id, role, message):
    url = f"{SUPABASE_URL}/rest/v1/chat_memory"

    data = {
        "user_id": str(user_id),
        "role": role,
        "message": message
    }

    response = requests.post(
        url,
        headers={
            **db_headers(),
            "Prefer": "return=minimal"
        },
        json=data,
        timeout=20
    )

    response.raise_for_status()


# XOTIRANI OLISH
def get_memory(user_id):
    url = f"{SUPABASE_URL}/rest/v1/chat_memory"

    params = {
        "select": "role,message",
        "user_id": f"eq.{user_id}",
        "order": "created_at.desc",
        "limit": "12"
    }

    response = requests.get(
        url,
        headers=db_headers(),
        params=params,
        timeout=20
    )

    response.raise_for_status()

    return list(reversed(response.json()))


# XOTIRANI O'CHIRISH
def delete_memory(user_id):
    url = f"{SUPABASE_URL}/rest/v1/chat_memory"

    response = requests.delete(
        url,
        headers=db_headers(),
        params={"user_id": f"eq.{user_id}"},
        timeout=20
    )

    response.raise_for_status()


# GEMINI JAVOBI
async def ask_ai(user_id, question):

    try:
        history = await asyncio.to_thread(
            get_memory, user_id
        )
    except Exception:
        logger.exception("Xotirani olishda xato")
        history = []

    conversation = ""

    for item in history:
        role = (
            "Foydalanuvchi"
            if item["role"] == "user"
            else "NextBrainAI"
        )

        conversation += (
            f"{role}: {item['message']}\n"
        )

    prompt = f"""
Sen NextBrainAI nomli aqlli yordamchisan.

Suhbat uslubing:
- Friendly va tabiiy gaplash.
- Do'stona, hazilkash bo'l.
- Keraksiz rasmiy iboralar ishlatma.
- Savollarga aniq javob ber.
- Bilmagan narsangni to'qib chiqarma.
- Internetdan qidirmagan bo'lsang, qidirdim deb aytma.
- Foydalanuvchining oldingi suhbatlarini eslab,
  kerak bo'lganda ulardan foydalan.

Oldingi suhbat:
{conversation}

Yangi xabar:
{question}

NextBrainAI:
"""

    response = await client.aio.models.generate_content(
        model=MODEL,
        contents=prompt
    )

    answer = response.text

    if not answer:
        raise RuntimeError("Gemini bo'sh javob qaytardi")

    return answer.strip()


# XABAR YUBORISH
async def send_answer(message, context, answer, business=False):

    if business:
        await context.bot.send_message(
            chat_id=message.chat_id,
            text=answer[:4000],
            business_connection_id=message.business_connection_id
        )
    else:
        await message.reply_text(answer[:4000])


# ASOSIY HANDLER
async def handle_update(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    message = update.business_message or update.message

    if not message or not message.text:
        return

    if message.from_user and message.from_user.is_bot:
        return

    user_id = message.chat.id
    question = message.text.strip()

    is_business = update.business_message is not None

    # START SALOMLASHUVI
    command = question.split(maxsplit=1)[0].split("@")[0]

    if command == "/start":
        await send_answer(
            message,
            context,
            "Salom! 👋 Men Firuzning shaxsiy AI yordamchisiman. 😊\n\n"
            "Sizga qanday yordam bera olaman?",
            is_business
        )
        return

    # XOTIRANI TOZALASH
    if question == "/forget":
        try:
            await asyncio.to_thread(
                delete_memory, user_id
            )

            await send_answer(
                message,
                context,
                "Suhbat xotirasi tozalandi.",
                is_business
            )

        except Exception:
            logger.exception("Xotirani o'chirishda xato")

            await send_answer(
                message,
                context,
                "Xotirani o'chirishda xato yuz berdi.",
                is_business
            )

        return

    try:
        # GEMINI
        answer = await ask_ai(user_id, question)

        # XOTIRAGA YOZISH
        try:
            await asyncio.to_thread(
                save_memory,
                user_id,
                "user",
                question
            )

            await asyncio.to_thread(
                save_memory,
                user_id,
                "assistant",
                answer
            )

        except Exception:
            logger.exception("Xotiraga saqlashda xato")

        # JAVOB
        await send_answer(
            message,
            context,
            answer,
            is_business
        )

    except Exception:
        logger.exception("XABARGA JAVOB BERISHDA XATO")

        try:
            await send_answer(
                message,
                context,
                "Hozir javob berishda texnik muammo yuz berdi.",
                is_business
            )
        except Exception:
            logger.exception("Telegram javob yubora olmadi")


# ISHGA TUSHIRISH
def main():

    app = (
        ApplicationBuilder()
        .token(TELEGRAM_TOKEN)
        .build()
    )

    app.add_handler(
        TypeHandler(Update, handle_update)
    )

    logger.info("NextBrainAI ishga tushdi!")

    app.run_polling(
        allowed_updates=Update.ALL_TYPES
    )


if __name__ == "__main__":
    main()