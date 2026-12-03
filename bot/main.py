# בוט טלגרם – שלב 4, צעד 2: מריצים את הסוכנים מהבוט.
# הפעלה מתיקיית השורש:  python -m bot.main
import asyncio
import logging
import os

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from pipeline import run_pipeline

load_dotenv()

# הטוקן הוא הסיסמה של הבוט. מי שמחזיק אותו שולט בבוט, ולכן הוא רק ב-.env
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

# רשימה לבנה: רק הצ'אטים האלה יכולים להשתמש בבוט. כל הרצה עולה כסף.
ALLOWED_CHAT_IDS = {
    int(x) for x in os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",") if x.strip()
}

# תיאור קצר מזה כנראה חסר פרטים, ואז הסוכן ממציא. ראינו את זה בהרצה עם "הרכב לייב"
MIN_WORDS = 10

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bot")

# המצבים של השיחה. כמו צמתים בגרף: הבוט תמיד יודע באיזה שלב הוא נמצא
ASK_TOPIC, ASK_DETAILS = range(2)


# ---------- עזרים ----------

def format_result(run_id, summary, cost):
    critique = summary["critique"]
    drafts = summary["drafts"]
    if summary["flagged"]:
        header = f"⚠️ צריך את העין שלך\n{summary['flag_reason']}"
    else:
        header = "✅ המבקר אישר"

    if not drafts:
        return f"{header}\n\nלא נוצרו טיוטות. run_id: {run_id}"

    if critique:
        best = next(v for v in critique["versions"] if v["style"] == critique["best_style"])
        text = next(v["text"] for v in drafts["versions"] if v["style"] == critique["best_style"])
        score = f"הגרסה הטובה ביותר: {critique['best_style']} (ממוצע {best['average']})"
    else:
        # המבקר נכשל: אין ציונים, שולחים את הגרסה הראשונה
        text = drafts["versions"][0]["text"]
        score = "המבקר נכשל, אין ציון"

    tags = " ".join(drafts.get("hashtags", []))
    return f"{header}\n{score}\n\n{text}\n\n{tags}\n\nrun_id: {run_id} · ${cost:.3f}"


async def run_and_reply(update: Update, context: ContextTypes.DEFAULT_TYPE, song: str):
    await update.message.reply_text("מריץ את הסוכנים 🎤 זה לוקח בערך חצי דקה עד דקה...")
    log.info(f"Running pipeline for chat_id={update.effective_chat.id}")
    try:
        # run_pipeline הוא קוד רגיל (לא async) שרץ עד דקה.
        # אם נקרא לו ישירות, כל הבוט קופא: הוא לא שומר על החיבור לטלגרם ולא עושה כלום אחר.
        # asyncio.to_thread מריץ אותו ב-thread נפרד, והבוט ממשיך לנשום בזמן ההמתנה.
        run_id, summary, cost = await asyncio.to_thread(run_pipeline, song)
    except Exception as e:
        # ההרצה כבר נרשמה בטבלת runs עם status='error'. כאן רק מודיעים למשתמש
        log.exception("Pipeline failed")
        await update.message.reply_text(f"❌ ההרצה נכשלה: {type(e).__name__}")
        return
    await update.message.reply_text(format_result(run_id, summary, cost))


# ---------- הפקודות ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if chat_id not in ALLOWED_CHAT_IDS:
        log.warning(f"Unauthorized /start from chat_id={chat_id}")
        await update.message.reply_text(f"Not authorized. Your chat_id is {chat_id}")
        return
    await update.message.reply_text(
        "היי! אני BandMate 🎤\n"
        "כתוב לי על מה הפוסט, ואני אכין גרסה.\n"
        "/new – פוסט חדש\n/cancel – ביטול"
    )


async def new_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("על מה הפוסט?")
    return ASK_TOPIC


async def got_topic(update: Update, context: ContextTypes.DEFAULT_TYPE):
    topic = update.message.text.strip()
    # context.user_data: זיכרון קטן לכל משתמש, שנשמר בין ההודעות של אותה שיחה
    context.user_data["topic"] = topic

    if len(topic.split()) < MIN_WORDS:
        await update.message.reply_text(
            "תן לי עוד קצת פרטים, אחרת אני עלול להמציא 🙏\n"
            "מתי? מי משתתף? למה זה חשוב לך?\n\n"
            "/skip – להמשיך בלי פרטים"
        )
        return ASK_DETAILS

    await run_and_reply(update, context, topic)
    return ConversationHandler.END


async def got_details(update: Update, context: ContextTypes.DEFAULT_TYPE):
    song = context.user_data["topic"] + "\n" + update.message.text.strip()
    await run_and_reply(update, context, song)
    return ConversationHandler.END


async def skip_details(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await run_and_reply(update, context, context.user_data["topic"])
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("בוטל.")
    return ConversationHandler.END


async def unauthorized(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # זר שכותב לבוט לא מקבל תשובה בכלל. רק רושמים שזה קרה
    log.warning(f"Unauthorized message from chat_id={update.effective_chat.id}")


def main():
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing in .env")
    if not ALLOWED_CHAT_IDS:
        log.warning("TELEGRAM_ALLOWED_CHAT_IDS is empty: nobody is allowed yet. Send /start to get your chat_id")

    # הסינון נעשה פעם אחת כאן, ולא בתוך כל פונקציה
    allowed = filters.Chat(chat_id=ALLOWED_CHAT_IDS)
    text = filters.TEXT & ~filters.COMMAND

    conversation = ConversationHandler(
        # שיחה מתחילה ב-/new, או סתם בהודעת טקסט
        entry_points=[
            CommandHandler("new", new_post, filters=allowed),
            MessageHandler(allowed & text, got_topic),
        ],
        states={
            ASK_TOPIC: [MessageHandler(allowed & text, got_topic)],
            ASK_DETAILS: [
                MessageHandler(allowed & text, got_details),
                CommandHandler("skip", skip_details, filters=allowed),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel, filters=allowed)],
    )

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(conversation)
    app.add_handler(MessageHandler(~allowed, unauthorized))

    log.info("Bot is running. Press Ctrl+C to stop")
    # polling: הבוט שואל את טלגרם כל כמה שניות אם יש הודעות חדשות. לא צריך שרת
    app.run_polling()


if __name__ == "__main__":
    main()