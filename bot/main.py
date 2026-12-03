# בוט טלגרם – שלב 4, צעד 1: חיבור ראשון, בלי הסוכנים עדיין.
# הפעלה מתיקיית השורש:  python -m bot.main
import logging
import os

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

load_dotenv()

# הטוקן הוא הסיסמה של הבוט. מי שמחזיק אותו שולט בבוט, ולכן הוא רק ב-.env
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

# רשימה לבנה: רק הצ'אטים האלה יכולים להשתמש בבוט. כל אחד בטלגרם יכול למצוא בוט ולשלוח לו הודעה,
# וכל הרצה עולה כסף. בלי הרשימה הזאת, זר יכול להריץ את הסוכנים על החשבון שלך.
ALLOWED_CHAT_IDS = {
    int(x) for x in os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",") if x.strip()
}

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
# httpx כותב שורה על כל בקשה לטלגרם (כל כמה שניות). משתיקים כדי לראות רק מה שחשוב
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bot")


def is_allowed(update: Update) -> bool:
    return update.effective_chat.id in ALLOWED_CHAT_IDS


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if not is_allowed(update):
        # מראים את ה-chat_id כדי שתוכל להוסיף אותו לרשימה. לא נותנים שום דבר אחר
        log.warning(f"Unauthorized /start from chat_id={chat_id}")
        await update.message.reply_text(f"Not authorized. Your chat_id is {chat_id}")
        return
    log.info(f"/start from allowed chat_id={chat_id}")
    await update.message.reply_text("היי! אני BandMate 🎤\nבינתיים אני רק מחזיר את מה שכותבים לי.")


async def echo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        log.warning(f"Unauthorized message from chat_id={update.effective_chat.id}")
        return  # זר שכותב לבוט לא מקבל תשובה בכלל
    await update.message.reply_text(f"קיבלתי: {update.message.text}")


def main():
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing in .env")
    if not ALLOWED_CHAT_IDS:
        log.warning("TELEGRAM_ALLOWED_CHAT_IDS is empty: nobody is allowed yet. Send /start to get your chat_id")

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, echo))

    log.info("Bot is running. Press Ctrl+C to stop")
    # polling: הבוט שואל את טלגרם כל כמה שניות "יש הודעות חדשות?". לא צריך שרת או כתובת ציבורית
    app.run_polling()


if __name__ == "__main__":
    main()