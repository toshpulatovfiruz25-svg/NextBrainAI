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
ADMIN_ID = os.getenv("ADMIN_ID", "").strip()

MODEL = "gemini-3.5-flash-lite"

if not TELEGRAM_TOKEN:
    raise RuntimeError("TELEGRAM_TOKEN topilmadi")
if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY topilmadi")
if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("Supabase sozlamalari topilmadi")

client = genai.Client(api_key=GEMINI_API_KEY)


# SUPABASE
def db_headers():
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json"
    }


def save_memory(user_id, role, message):
    url = f"{SUPABASE_URL}/rest/v1/chat_memory"
    response = requests.post(
        url,
        headers={**db_headers(), "Prefer": "return=minimal"},
        json={
            "user_id": str(user_id),
            "role": role,
            "message": message
        },
        timeout=20
    )
    response.raise_for_status()


def get_memory(user_id):
    url = f"{SUPABASE_URL}/rest/v1/chat_memory"
    response = requests.get(
        url,
        headers=db_headers(),
        params={
            "select": "role,message",
            "user_id": f"eq.{user_id}",
            "order": "created_at.desc",
            "limit": "12"
        },
        timeout=20
    )
    response.raise_for_status()
    return list(reversed(response.json()))


def delete_memory(user_id):
    response = requests.delete(
        f"{SUPABASE_URL}/rest/v1/chat_memory",
        headers=db_headers(),
        params={"user_id": f"eq.{user_id}"},
        timeout=20
    )
    response.raise_for_status()


# ROZILIK
def has_consent(user_id):
    response = requests.get(
        f"{SUPABASE_URL}/rest/v1/chat_consent",
        headers=db_headers(),
        params={
            "select": "user_id",
            "user_id": f"eq.{user_id}",
            "limit": "1"
        },
        timeout=20
    )
    response.raise_for_status()
    return bool(response.json())


def give_consent(user_id):
    # Oldingi yozuvlarni rozilikdan oldin saqlangan bo'lsa tozalash
    delete_memory(user_id)

    response = requests.post(
        f"{SUPABASE_URL}/rest/v1/chat_consent",
        headers={
            **db_headers(),
            "Prefer": "resolution=merge-duplicates,return=minimal"
        },
        json={
            "user_id": str(user_id)
        },
        timeout=20
    )
    response.raise_for_status()


def remove_consent(user_id):
    delete_memory(user_id)

    response = requests.delete(
        f"{SUPABASE_URL}/rest/v1/chat_consent",
        headers=db_headers(),
        params={"user_id": f"eq.{user_id}"},
        timeout=20
    )
    response.raise_for_status()


# ADMIN: ROZILIK BERGAN FOYDALANUVCHILAR
def get_admin_users():
    response = requests.get(
        f"{SUPABASE_URL}/rest/v1/chat_consent",
        headers=db_headers(),
        params={
            "select": "user_id,agreed_at",
            "order": "agreed_at.desc",
            "limit": "20"
        },
        timeout=20
    )
    response.raise_for_status()
    return response.json()


# ADMIN: BITTA FOYDALANUVCHI TARIXI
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
        timeout=20
    )
    response.raise_for_status()
    return list(reversed(response.json()))


# GEMINI
async def ask_ai(user_id, question):
    history = await asyncio.to_thread(get_memory, user_id)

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
Friendly, tabiiy va hazilkash gaplash.
Savollarga aniq javob ber.
Bilmagan narsangni to'qib chiqarma.
Oldingi suhbatlardan kerak bo'lganda foydalan.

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


# ASOSIY HANDLER
async def handle_update(update: Update, context: ContextTypes.DEFAULT_TYPE):

    message = update.business_message or update.message

    if not message or not message.text or not message.from_user:
        return

    if message.from_user.is_bot:
        return

    user_id = str(message.from_user.id)
    question = message.text.strip()
    command = question.split(maxsplit=1)[0].split("@")[0]
    is_business = update.business_message is not None

    # MAXFIYLIK MA'LUMOTI
    privacy_text = (
        "Maxfiylik haqida ℹ️\n\n"
        "NextBrainAI suhbat xotirasini Supabase'da saqlaydi. "
        "Rozilik berganingizdan keyin xabarlaringiz bot xotirasiga "
        "yoziladi va bot administratori ularni ko'rishi mumkin.\n\n"
        "Rozilik berish: /agree\n"
        "Saqlangan ma'lumotlarni o'chirish va rozilikni bekor qilish: /forget"
    )

    if command == "/start" or command == "/privacy":
        await send_answer(
            message,
            context,
            "Salom! 👋 Men Firuzning NextBrainAI yordamchisiman.\n\n"
            + privacy_text,
            is_business
        )
        return

    # ROZILIK
    if command == "/agree":
        try:
            await asyncio.to_thread(give_consent, user_id)
            await send_answer(
                message,
                context,
                "Roziligingiz saqlandi! ✅ Endi suhbatni boshlashimiz mumkin.",
                is_business
            )
        except Exception:
            logger.exception("Rozilikni saqlashda xato")
            await send_answer(
                message,
                context,
                "Rozilikni saqlashda xato yuz berdi.",
                is_business
            )
        return

    # XOTIRANI O'CHIRISH
    if command == "/forget":
        try:
            await asyncio.to_thread(remove_consent, user_id)
            await send_answer(
                message,
                context,
                "Xotirangiz o'chirildi va rozilik bekor qilindi. "
                "Qayta foydalanish uchun /agree yuboring.",
                is_business
            )
        except Exception:
            logger.exception("Xotirani o'chirishda xato")
            await send_answer(
                message,
                context,
                "O'chirishda xato yuz berdi.",
                is_business
            )
        return

    # ADMIN PANEL
    if command in ("/admin", "/chat"):
        if (
            not ADMIN_ID
            or not ADMIN_ID.isdigit()
            or message.from_user.id != int(ADMIN_ID)
        ):
            return

        if is_business or message.chat.type != "private":
            await send_answer(
                message,
                context,
                "Admin panel faqat shaxsiy chatda ishlaydi."
            )
            return

        if command == "/admin":
            try:
                users = await asyncio.to_thread(get_admin_users)

                if not users:
                    result = "Hozircha rozilik bergan foydalanuvchilar yo'q."
                else:
                    result = "ADMIN PANEL 👑\n\n"
                    for item in users:
                        result += f"ID: {item['user_id']}\n"
                    result += "\nTarixni ko'rish: /chat ID"

                await send_answer(message, context, result)

            except Exception:
                logger.exception("Admin ro'yxat xatosi")
                await send_answer(message, context, "Ro'yxatni olishda xato.")
            return
        if command == "/chat":
            parts = question.split()

            if len(parts) != 2 or not parts[1].isdigit():
                await send_answer(message, context, "Foydalanish: /chat 123456789")
                return

            target_id = parts[1]

            try:
                allowed = await asyncio.to_thread(has_consent, target_id)

                if not allowed:
                    await send_answer(message, context, "Foydalanuvchi rozilik bermagan.")
                    return

                history = await asyncio.to_thread(get_admin_chat, target_id)

                result = f"Foydalanuvchi: {target_id}\n\n"

                for item in history:
                    role = "Foydalanuvchi" if item["role"] == "user" else "NextBrainAI"
                    result += f"{role}: {item['message'][:500]}\n\n"

                await send_answer(message, context, result)

            except Exception:
                logger.exception("Chat tarixida xato")
                await send_answer(message, context, "Chat tarixini olishda xato.")
            return
        if command == "/admin":
            try:
                users = await asyncio.to_thread(get_admin_users)

                if not users:
                    result = "Hozircha rozilik bergan foydalanuvchilar yo'q."
                else:
                    result = "ADMIN PANEL 👑\n\n"
                    for item in users:
                        result += f"ID: {item['user_id']}\n"

                    result += "\nTarixni ko'rish: /chat ID"

                await send_answer(message, context, result)

            except Exception:
                logger.exception("Admin ro'yxat xatosi")
                await send_answer(
                    message, context,
                    "Foydalanuvchilar ro'yxatini olishda xato."
                )
            return

        if command == "/chat":
            parts = question.split()

            if len(parts) != 2 or not parts[1].isdigit():
                await send_answer(
                    message, context,
                    "Foydalanish: /chat 123456789"
                )
                return

            target_id = parts[1]

            try:
                # Faqat rozilik bergan foydalanuvchi tarixi ochiladi
                allowed = await asyncio.to_thread(has_consent, target_id)

                if not allowed:
                    await send_answer(
                        message, context,
                        "Bu foydalanuvchi rozilik bermagan yoki mavjud emas."
                    )
                    return

                history = await asyncio.to_thread(
                    get_admin_chat, target_id
                )

                if not history:
                    result = "Bu foydalanuvchida hali xabar yo'q."
                else:
                    result = f"Foydalanuvchi: {target_id}\n\n"
                    for item in history:
                        role = (
                            "Foydalanuvchi"
                            if item["role"] == "user"
                            else "NextBrainAI"
                        )
                        result += f"{role}: {item['message'][:500]}\n\n"

                await send_answer(message, context, result)

            except Exception:
                logger.exception("Chat tarixini olishda xato")
                await send_answer(
                    message, context,
                    "Chat tarixini olishda xato yuz berdi."
                )
            return

    # ROZILIKSIZ SUHBAT SAQLANMAYDI
    try:
        consent = await asyncio.to_thread(has_consent, user_id)
    except Exception:
        logger.exception("Rozilikni tekshirishda xato")
        await send_answer(
            message, context,
            "Hozir texnik muammo bor. Keyinroq urinib ko'ring.",
            is_business
        )
        return

    if not consent:
        await send_answer(
            message,
            context,
            "Suhbatni boshlashdan oldin maxfiylik ma'lumotini "
            "o'qing: /privacy\n\nRozilik bildirish uchun /agree yuboring.",
            is_business
        )
        return

    # AI SUHBATI
    try:
        answer = await ask_ai(user_id, question)

        await asyncio.to_thread(
            save_memory, user_id, "user", question
        )
        await asyncio.to_thread(
            save_memory, user_id, "assistant", answer
        )

        await send_answer(message, context, answer, is_business)

    except Exception:
        logger.exception("XABARGA JAVOB BERISHDA XATO")
        await send_answer(
            message, context,
            "Hozir javob berishda texnik muammo yuz berdi.",
            is_business
        )


# ISHGA TUSHIRISH
def main():
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()

    app.add_handler(TypeHandler(Update, handle_update))

    logger.info("NextBrainAI ishga tushdi!")

    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()