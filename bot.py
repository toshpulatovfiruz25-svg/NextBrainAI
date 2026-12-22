import os
import logging
import asyncio
import requests

from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    MessageHandler,
    ContextTypes,
    filters
)
from google import genai

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"]
)

TAVILY_API_KEY = os.environ["TAVILY_API_KEY"]


def search_tavily(query):
    response = requests.post(
        "https://api.tavily.com/search",
        headers={
            "Authorization": f"Bearer {TAVILY_API_KEY}"
        },
        json={
            "query": query,
            "search_depth": "basic",
            "max_results": 4
        },
        timeout=20
    )
    response.raise_for_status()
    return response.json().get("results", [])


def ask_gemini(question, results):
    sources = "\n\n".join(
        f"Title: {item.get('title', '')}\n"
        f"Content: {item.get('content', '')}\n"
        f"URL: {item.get('url', '')}"
        for item in results
    )

    prompt = f"""
Sen Firuzning AI yordamchisisan.
O'zbek tilida tabiiy, muloyim va aniq javob ber.

Foydalanuvchi xabari:
{question}

Internet ma'lumotlari:
{sources}

Kerakli joyda ma'lumotlarni tushuntir.
Ma'lumot yetarli bo'lmasa, buni ochiq ayt.
"""

    response = client.interactions.create(
        model="gemini-3.5-flash-lite",
        input=prompt
    )

    return response.output_text


async def get_answer(question):
    results = await asyncio.to_thread(
        search_tavily, question
    )

    if not results:
        return "Bu savol bo'yicha ma'lumot topilmadi."

    return await asyncio.to_thread(
        ask_gemini, question, results
    )


# Oddiy bot xabarlari
async def reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message

    if not message or not message.text:
        return

    try:
        answer = await get_answer(message.text)
        await message.reply_text(answer[:4000])

    except Exception:
        logging.exception("Oddiy xabar xatosi")


# Telegram Business xabarlari
async def reply_business(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    message = update.business_message

    if not message or not message.text:
        return

    # O'zimiz yuborgan xabarlarga qayta javob bermaslik
    if message.from_user and message.from_user.is_bot:
        return

    connection_id = message.business_connection_id

    if not connection_id:
        logging.warning("Business connection ID topilmadi")
        return

    try:
        answer = await get_answer(message.text)

        await context.bot.send_message(
            chat_id=message.chat_id,
            text=answer[:4000],
            business_connection_id=connection_id
        )

        logging.info("Business javobi yuborildi")

    except Exception:
        logging.exception("Business xabar xatosi")


app = ApplicationBuilder().token(
    os.environ["TELEGRAM_TOKEN"]
).build()


app.add_handler(
    MessageHandler(
        filters.UpdateType.BUSINESS_MESSAGE,
        reply_business
    )
)

app.add_handler(
    MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        reply
    )
)

app.run_polling(
    allowed_updates=Update.ALL_TYPES
)
