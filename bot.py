import os
import logging
import asyncio
import requests

from google import genai
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    MessageHandler,
    CommandHandler,
    ContextTypes,
    filters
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
ADMIN_ID = os.getenv("ADMIN_ID", "").strip()

MODEL = "gemini-2.5-flash"

if not TELEGRAM_TOKEN:
    raise RuntimeError("TELEGRAM_TOKEN topilmadi")
if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY topilmadi")

client = genai.Client(api_key=GEMINI_API_KEY)


# SUPABASE
def db_headers():
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json"
    }


def has_consent(user_id):
    if not SUPABASE_URL or not SUPABASE_KEY:
        return False

    response = requests.get(
        f"{SUPABASE_URL}/rest/v1/chat_consent",
        headers=db_headers(),
        params={
            "select": "user_id",
            "user_id": f"eq.{user_id}",
            "limit": "1"
        },
        timeout=15
    )
    response.raise_for_status()
    return bool(response.json())


def get_memory(user_id):
    if not SUPABASE_URL or not SUPABASE_KEY:
        return []

    response = requests.get(
        f"{SUPABASE_URL}/rest/v1/chat_memory",
        headers=db_headers(),
        params={
            "select": "role,message",
            "user_id": f"eq.{user_id}",
            "order": "created_at.desc",
            "limit": "12"
        },
        timeout=15
    )
    response.raise_for_status()
    return list(reversed(response.json()))


def save_memory(user_id, role, message):
    if not SUPABASE_URL or not SUPABASE_KEY:
        return

    if not has_consent(user_id):
        return

    response = requests.post(
        f"{SUPABASE_URL}/rest/v1/chat_memory",
        headers={
            **db_headers(),
            "Prefer": "return=minimal"
        },
        json={
            "user_id": str(user_id),
            "role": role,
            "message": message
        },
        timeout=15
    )
    response.raise_for_status()


def delete_memory(user_id):
    if not SUPABASE_URL or not SUPABASE_KEY:
        return

    response = requests.delete(
        f"{SUPABASE_URL}/rest/v1/chat_memory",
        headers=db_headers(),
        params={"user_id": f"eq.{user_id}"},
        timeout=15
    )
    response.raise_for_status()


def give_consent(user_id):
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError("Supabase sozlamalari yo'q")

    response = requests.post(
        f"{SUPABASE_URL}/rest/v1/chat_consent",
        headers={
            **db_headers(),
            "Prefer": "resolution=merge-duplicates,return=minimal"
        },
        json={"user_id": str(user_id)},
        timeout=15
    )
    response.raise_for_status()


def remove_consent(user_id):
    delete_memory(user_id)

    response = requests.delete(
        f"{SUPABASE_URL}/rest/v1/chat_consent",
        headers=db_headers(),
        params={"user_id": f"eq.{user_id}"},
        timeout=15
    )
    response.raise_for_status()


def get_admin_users():
    response = requests.get(
        f"{SUPABASE_URL}/rest/v1/chat_consent",
        headers=db_headers(),
        params={
            "select": "user_id",
            "limit": "50"
        },
        timeout=15
    )
    response.raise_for_status()
    return response.json()


def get_admin_chat(user_id):
    response = requests.get(
        f"{SUPABASE_URL}/rest/v1/chat_memory",
        headers=db_headers(),
        params={
            "select": "role,message,created_at",
            "user_id": f"eq.{user_id}",
            "order": "created_at.desc",
            "limit": "20"
        },
        timeout=15
    )
    response.raise_for_status()
    return list(reversed(response.json()))


# AI
async def ask_ai(user_id, question):
    history = []

    try:
        consent = await asyncio.to_thread(
            has_consent, user_id
        )
        if consent:
            history = await asyncio.to_thread(
                get_memory, user_id
            )
    except Exception:
        logger.exception("Xotirani olishda xato")

    conversation = ""

    for item in history:
        role = (
            "Foydalanuvchi"
            if item["role"] == "user"
            else "NextBrainAI"
        )
        conversation += f"{role}: {item['message']}\n"

    prompt = f"""
Sen NextBrainAI nomli aqlli yordamchisan.

Uslubing:
- Friendly va tabiiy.
- Hazilkash, kerak bo'lsa kinoyali.
- Odam bilan oddiy suhbatlash.
- Savollarga aniq javob ber.
- Bilmagan narsangni to'qib chiqarma.
- O'zbek tilida ravon gaplash.
- Oldingi suhbatlarni hisobga ol.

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
        raise RuntimeError("AI bo'sh javob berdi")

    if history or consent:
        try:
            await asyncio.to_thread(
                save_memory, user_id, "user", question
            )
            await asyncio.to_thread(
                save_memory, user_id, "assistant", answer
            )
        except Exception:
            logger.exception("Xotirani saqlashda xato")

    return answer.strip()


# JAVOB YUBORISH
async def send_answer(message, context, answer, business=False):
    if business:
        await context.bot.send_message(
            chat_id=message.chat_id,
            text=answer[:4000],
            business_connection_id=message.business_connection_id
        )
    else:
        await message.reply_text(answer[:4000])


# ADMIN TEKSHIRISH
def is_admin(user_id):
    return (
        ADMIN_ID.isdigit()
        and user_id == int(ADMIN_ID)
    )


# START
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "Salom! 👋 Men Firuzning yordamchisi NextBrainAI.\n"
        "Men bilan bemalol suhbatlashishing mumkin.\n\n"
        "Xotira haqida: /privacy"
    )


# PRIVACY
async def privacy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "Maxfiylik ℹ️\n\n"
        "Suhbatlaringiz AI javob berishi uchun qayta ishlanadi. "
        "Suhbat tarixi faqat /agree orqali rozilik berganingizdan "
        "keyin Supabase xotirasida saqlanadi. "
        "Administrator ushbu saqlangan tarixni ko'rishi mumkin.\n\n"
        "Rozilik: /agree\n"
        "Xotirani o'chirish: /forget"
    )


# AGREE
async def agree(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    try:
        await asyncio.to_thread(give_consent, user_id)
        await update.effective_message.reply_text(
            "Roziligingiz saqlandi! ✅"
        )
    except Exception:
        logger.exception("Rozilik xatosi")
        await update.effective_message.reply_text(
            "Rozilikni saqlashda xato yuz berdi."
        )


# FORGET
async def forget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    try:
        await asyncio.to_thread(remove_consent, user_id)
        await update.effective_message.reply_text(
            "Xotirangiz o'chirildi va rozilik bekor qilindi."
        )
    except Exception:
        logger.exception("O'chirish xatosi")
        await update.effective_message.reply_text(
            "Xotirani o'chirishda xato."
        )


# ADMIN
async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if not is_admin(user_id):
        return

    try:
        users = await asyncio.to_thread(get_admin_users)

        result = "ADMIN PANEL 👑\n\n"

        if not users:
            result += "Hozircha foydalanuvchilar yo'q."
        else:
            for item in users:
                result += f"ID: {item['user_id']}\n"

            result += "\nTarix: /chat ID"

        await update.effective_message.reply_text(result[:4000])

    except Exception:
        logger.exception("Admin panel xatosi")
        await update.effective_message.reply_text(
            "Admin panelda xato yuz berdi."
        )


async def chat_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if not is_admin(user_id):
        return

    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text(
            "Foydalanish: /chat 123456789"
        )
        return

    target = context.args[0]

    try:
        allowed = await asyncio.to_thread(has_consent, target)

        if not allowed:
            await update.effective_message.reply_text(
                "Bu foydalanuvchi tarix saqlashga rozilik bermagan."
            )
            return

        history = await asyncio.to_thread(get_admin_chat, target)

        result = f"Foydalanuvchi: {target}\n\n"

        for item in history:
            role = (
                "Foydalanuvchi"
                if item["role"] == "user"
                else "NextBrainAI"
            )
            result += f"{role}: {item['message'][:400]}\n\n"

        await update.effective_message.reply_text(
            result[:4000] or "Tarix bo'sh."
        )

    except Exception:
        logger.exception("Tarix xatosi")
        await update.effective_message.reply_text(
            "Tarixni olishda xato."
        )


# ASOSIY XABAR HANDLER
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.business_message or update.message

    if not message or not message.text:
        return

    if not message.from_user or message.from_user.is_bot:
        return

    # Business akkauntning o'z xabarlariga javob bermaslik
    if message.business_connection_id:
        try:
            connection = await context.bot.get_business_connection(
                message.business_connection_id
            )
            if message.from_user.id == connection.user.id:
                return
        except Exception:
            logger.exception("Business connection tekshiruvida xato")

    user_id = message.from_user.id
    question = message.text.strip()

    if not question:
        return

    try:
        answer = await ask_ai(user_id, question)
        await send_answer(
            message,
            context,
            answer,
            business=bool(message.business_connection_id)
        )

    except Exception:
        logger.exception("AI JAVOB XATOSI")
        try:
            await send_answer(
                message,
                context,
                "Hozir javob berishda texnik muammo yuz berdi. "
                "Birozdan keyin yana yozing.",
                business=bool(message.business_connection_id)
            )
        except Exception:
            logger.exception("Javob yuborishda ham xato")


# ISHGA TUSHIRISH
def main():
    app = (
        ApplicationBuilder()
        .token(TELEGRAM_TOKEN)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("privacy", privacy))
    app.add_handler(CommandHandler("agree", agree))
    app.add_handler(CommandHandler("forget", forget))
    app.add_handler(CommandHandler("admin", admin))
    app.add_handler(CommandHandler("chat", chat_history))

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_message
        )
    )

    app.add_handler(
        MessageHandler(
            filters.UpdateType.BUSINESS_MESSAGE
            & filters.TEXT
            & ~filters.COMMAND,
            handle_message
        )
    )

    logger.info("NextBrainAI ishga tushdi!")

    app.run_polling(
        allowed_updates=Update.ALL_TYPES
    )


if __name__ == "__main__":
    main()