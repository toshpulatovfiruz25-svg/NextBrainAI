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

logging.basicConfig(level=logging.INFO)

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
Savol: {question}

Internet qidiruvidan topilgan ma'lumotlar:
{sources}

Savolga o'zbek tilida aniq va tushunarli javob ber.
Faqat topilgan ma'lumotlarga tayan.
Ma'lumot yetarli bo'lmasa, buni ayt.
"""

    response = client.interactions.create(
        model="gemini-3.5-flash-lite",
        input=prompt
    )

    return response.output_text


async def reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    question = update.message.text

    try:
        results = await asyncio.to_thread(
            search_tavily, question
        )

        if not results:
            await update.message.reply_text(
                "Bu savol bo‘yicha ma'lumot topilmadi."
            )
            return

        try:
            answer = await asyncio.to_thread(
                ask_gemini, question, results
            )

        except Exception:
            logging.exception("Gemini xatosi")

            answer = "Gemini hozir javob bera olmadi. Qidiruv natijalari:\n\n"
            answer += "\n\n".join(
                f"{item.get('title', 'Manba')}\n"
                f"{item.get('content', '')[:500]}\n"
                f"{item.get('url', '')}"
                for item in results
            )

        await update.message.reply_text(answer[:4000])

    except Exception:
        logging.exception("Tavily xatosi")
        await update.message.reply_text(
            "Internetdan ma'lumot qidirishda xatolik yuz berdi."
        )


app = ApplicationBuilder().token(
    os.environ["TELEGRAM_TOKEN"]
).build()

app.add_handler(
    MessageHandler(filters.TEXT & ~filters.COMMAND, reply)
)

app.run_polling()