import os
import requests
from google import genai
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    TypeHandler,
    ContextTypes
)

# API sozlamalari
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

client = genai.Client(api_key=GEMINI_API_KEY)

# Supabase xotira bazasi
def save_memory(user_id, role, message):
    url = f"{SUPABASE_URL}/rest/v1/chat_memory"

    headers = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json",
        "Prefer": "return=minimal"
    }

    data = {
        "user_id": str(user_id),
        "role": role,
        "message": message
    }

    requests.post(url, headers=headers, json=data, timeout=20)


def get_memory(user_id):
    url = f"{SUPABASE_URL}/rest/v1/chat_memory"

    headers = {
        "apikey": SUPABASE_KEY
    }

    params = {
        "select": "role,message",
        "user_id": f"eq.{user_id}",
        "order": "created_at.desc",
        "limit": "12"
    }

    response = requests.get(
        url,
        headers=headers,
        params=params,
        timeout=20
    )

    response.raise_for_status()
    return list(reversed(response.json()))


# Gemini bilan suhbat
def ask_ai(user_id, question):
    history = get_memory(user_id)

    conversation = ""

    for item in history:
        role = "User" if item["role"] == "user" else "NextBrainAI"
        conversation += f"{role}: {item['message']}\n"

    prompt = f"""
Sen NextBrainAI nomli aqlli va do'stona yordamchisan.

Suhbat uslubing:
- Friendly, tabiiy va samimiy bo'l.
- Odam bilan oddiy do'stona suhbatlash.
- Keraksiz rasmiy iboralarni ishlatma.
- Savolga to'g'ridan-to'g'ri javob ber.
- Internetdan qidirganingni da'vo qilma, agar qidirmagan bo'lsang.
- Foydalanuvchining oldingi suhbatlarini kontekst sifatida ishlat.

Oldingi suhbat:
{conversation}

Yangi xabar:
{question}

NextBrainAI:
"""

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt
    )

    return response.text or "Javob tayyorlay olmadim."


# Barcha xabarlarni qabul qilish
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

    try:
        save_memory(user_id, "user", question)

        answer = ask_ai(user_id, question)

        save_memory(user_id, "assistant", answer)

        if update.business_message:
            await context.bot.send_message(
                chat_id=message.chat_id,
                text=answer[:4000],
                business_connection_id=message.business_connection_id
            )
        else:
            await message.reply_text(answer[:4000])

    except Exception as error:
        print("XATOLIK:", error)

        if update.business_message:
            await context.bot.send_message(
                chat_id=message.chat_id,
                text="Hozir javob berishda muammo yuz berdi.",
                business_connection_id=message.business_connection_id
            )
        else:
            await message.reply_text(
                "Hozir biroz texnik muammo bor. Keyinroq urinib ko'r."
            )


def main():
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()

    app.add_handler(TypeHandler(Update, handle_update))

    print("NextBrainAI ishga tushdi!")

    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
