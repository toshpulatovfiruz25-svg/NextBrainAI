import os
import logging
from telegram import Update
from telegram.ext import ApplicationBuilder, MessageHandler, ContextTypes, filters
from google import genai

logging.basicConfig(level=logging.INFO)

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

async def reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        message = update.message.text
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=message
        )
        await update.message.reply_text(response.text)
    except Exception:
        await update.message.reply_text("Kechirasiz, hozir javob bera olmadim.")

app = ApplicationBuilder().token(os.environ["TELEGRAM_TOKEN"]).build()
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, reply))

app.run_polling()