# בוט טלגרם – שלב 4: הרצת הסוכנים והחלטת אדם דרך interrupt ו-checkpoint.
# הפעלה מתיקיית השורש:  python -m bot.main
import asyncio
import difflib
import logging
import os

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from core.artists import DEFAULT_ARTIST, artist_for_chat
from core.logger import close_stuck_run, exclude_from_memory, list_stuck_runs, list_undecided_runs
from core.notify import send_alert
from core.publisher import cancel_post, due_posts, list_posts, publish_post
from pipeline import MAX_HUMAN_ROUNDS, last_event, pending_question, resume_pipeline, stream_pipeline

load_dotenv()

# הטוקן הוא הסיסמה של הבוט. מי שמחזיק אותו שולט בבוט, ולכן הוא רק ב-.env
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

# רשימה לבנה: רק הצ'אטים האלה יכולים להשתמש בבוט. כל הרצה עולה כסף.
ALLOWED_CHAT_IDS = {
    int(x) for x in os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",") if x.strip()
}

# תיאור קצר מזה כנראה חסר פרטים, ואז הסוכן ממציא
MIN_WORDS = 10

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bot")

# עריכה שדומה למקור פחות מזה, או קצרה ממנו בהרבה, היא כנראה הערה ולא פוסט.
# לא חוסמים (אולי באמת כתבו פוסט חדש לגמרי), רק שואלים
SUSPICIOUS_SIMILARITY = 0.4
SUSPICIOUS_LENGTH = 0.5

# כל כמה זמן הבוט בודק אם יש הרצות תקועות
WATCHDOG_EVERY_SECONDS = 300
# כל כמה זמן הבוט בודק אם יש פוסט שהגיע זמנו
SCHEDULER_EVERY_SECONDS = 60

# המצבים של השיחה. כמו צמתים בגרף: הבוט תמיד יודע באיזה שלב הוא נמצא
ASK_TOPIC, ASK_DETAILS = range(2)


# ---------- תצוגה ----------

def decision_buttons(run_id):
    # callback_data: מה שטלגרם מחזיר לבוט כשלוחצים. מכיל את run_id כדי לדעת על איזו הרצה מדובר
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ אישור", callback_data=f"approve:{run_id}"),
        InlineKeyboardButton("✏️ עריכה", callback_data=f"edit:{run_id}"),
        InlineKeyboardButton("❌ דחייה", callback_data=f"reject:{run_id}"),
    ]])


def format_question(run_id, question):
    """ההודעה שהאדם רואה כשהגרף עוצר. question הוא מה שהועבר ל-interrupt() בצומת human"""
    if question["human_rounds"] > 0:
        header = f"✏️ גרסה חדשה לפי ההערה שלך (סבב {question['human_rounds']} מתוך {MAX_HUMAN_ROUNDS})"
    elif question["flagged"]:
        header = f"⚠️ צריך את העין שלך\n{question['flag_reason']}"
    else:
        header = "✅ המבקר אישר"
    score = f"ממוצע {question['average']}" if question["average"] is not None else "בלי ציון"
    tags = " ".join(question["hashtags"])
    return f"{header}\n{question['style']} · {score}\n\n{question['text']}\n\n{tags}\n\nrun_id: {run_id}"


async def send_question(message, run_id, question):
    await message.reply_text(format_question(run_id, question), reply_markup=decision_buttons(run_id))


async def show_outcome(message, event, data):
    """מה עושים עם האירוע האחרון של הגרף: עוד שאלה לאדם, או סוף"""
    run_id = data["run_id"]
    if event == "waiting":
        await send_question(message, run_id, data["question"])
        return
    decision = data["summary"]["human_decision"]
    cost = f"${data['total_cost']:.3f}"
    if decision is None:
        await message.reply_text(f"לא נוצרו טיוטות. run_id: {run_id} · {cost}")
    elif decision["decision"] == "approved":
        await message.reply_text(f"✅ אושר ונשמר · {cost}")
    elif decision["decision"] == "edited":
        await message.reply_text(f"✏️ הגרסה שלך נשמרה · {cost}")
    else:
        await message.reply_text(f"❌ נדחה {MAX_HUMAN_ROUNDS + 1} פעמים, ההרצה נסגרה · {cost}")


# ---------- הרצה והמשך ----------

async def run_new(update: Update, context: ContextTypes.DEFAULT_TYPE, song: str):
    await update.message.reply_text("מריץ את הסוכנים 🎤 זה לוקח בערך חצי דקה עד דקה...")
    log.info(f"New run for chat_id={update.effective_chat.id}, artist={artist_for_chat(update.effective_chat.id) or DEFAULT_ARTIST}")
    try:
        # הגרף הוא קוד רגיל (לא async) שרץ עד דקה. to_thread מריץ אותו ב-thread נפרד,
        # כדי שהבוט ימשיך לנשום בזמן ההמתנה. הוא רץ עד שהגרף עוצר לאדם (waiting)
        # האמן נקבע לפי מי שכותב: ה-chat_id שלו מופיע ב-artist.json של אמן אחד
        artist_id = artist_for_chat(update.effective_chat.id) or DEFAULT_ARTIST
        event, data = await asyncio.to_thread(last_event, stream_pipeline(song, artist_id))
    except Exception as e:
        # ההרצה כבר נרשמה בטבלת runs עם status='error'. כאן רק מודיעים למשתמש
        log.exception("Pipeline failed")
        await update.message.reply_text(f"❌ ההרצה נכשלה: {type(e).__name__}")
        return
    await show_outcome(update.message, event, data)


async def resume(message, run_id, decision):
    """ממשיך את הגרף מה-checkpoint עם ההחלטה של האדם"""
    try:
        event, data = await asyncio.to_thread(last_event, resume_pipeline(run_id, decision))
    except ValueError:
        # ההרצה כבר הוחלטה, או שהיא מלפני שהיה checkpoint
        await message.reply_text("ההרצה הזאת כבר לא מחכה להחלטה.")
        return
    except Exception as e:
        log.exception("Resume failed")
        await message.reply_text(f"❌ ההמשך נכשל: {type(e).__name__}")
        return
    await show_outcome(message, event, data)


# ---------- ההחלטה של האדם ----------

async def on_decision(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    # חובה לענות ללחיצה, אחרת בטלגרם הכפתור נשאר "טוען"
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return

    action, run_id = query.data.split(":", 1)
    # מורידים את הכפתורים מההודעה, כדי שלא ילחצו פעמיים
    await query.edit_message_reply_markup(reply_markup=None)

    if action == "approve":
        log.info(f"Run {run_id} approved")
        await resume(query.message, run_id, {"decision": "approved", "chat_id": update.effective_chat.id})
        return

    # עריכה ודחייה צריכות עוד הודעה מהמשתמש. זוכרים מה מחכה לתשובה
    context.user_data["awaiting"] = {"action": action, "run_id": run_id}
    if action == "edit":
        await query.message.reply_text(
            "שלח לי את הפוסט המלא, כמו שהיית מעלה אותו ✏️\n"
            "אם אתה רוצה שאני אתקן לפי הערה, עדיף ❌ ולכתוב מה לשנות"
        )
    else:
        await query.message.reply_text("מה לא עבד? משפט אחד מספיק, אני אכתוב גרסה חדשה לפי זה 🙏")


def looks_like_a_note(original, edited):
    """עריכה שנראית כמו הוראה ("תחליף את האימוג'י") ולא כמו פוסט.
    difflib משווה שני טקסטים ומחזיר דמיון בין 0 ל-1. בלי מודל, בלי עלות"""
    similarity = difflib.SequenceMatcher(None, original, edited).ratio()
    return similarity < SUSPICIOUS_SIMILARITY or len(edited) < len(original) * SUSPICIOUS_LENGTH


async def handle_followup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    awaiting = context.user_data.pop("awaiting")
    reply = update.message.text.strip()
    chat_id = update.effective_chat.id
    if awaiting["action"] == "edit":
        question = await asyncio.to_thread(pending_question, awaiting["run_id"])
        if question and looks_like_a_note(question["text"], reply):
            # לא מנחשים: שואלים. ההחלטה הזאת תלמד את המערכת, אז היא חייבת להיות נכונה
            context.user_data["confirm"] = {"run_id": awaiting["run_id"], "text": reply}
            run_id = awaiting["run_id"]
            await update.message.reply_text(
                "זה נראה כמו הערה ולא כמו פוסט מלא. למה התכוונת?",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("📝 זה הפוסט", callback_data=f"confirm_post:{run_id}"),
                    InlineKeyboardButton("🔁 זו הערה, תכתוב מחדש", callback_data=f"confirm_note:{run_id}"),
                ]]),
            )
            return
        # העריכה היא הנתון הכי שווה: ההבדל בין מה שהסוכן כתב למה שהאמן באמת היה מעלה
        decision = {"decision": "edited", "text": reply, "chat_id": chat_id}
    else:
        decision = {"decision": "rejected", "reason": reply, "chat_id": chat_id}
        await update.message.reply_text("כותב גרסה חדשה לפי ההערה שלך...")
    log.info(f"Run {awaiting['run_id']} {decision['decision']}")
    await resume(update.message, awaiting["run_id"], decision)


async def on_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    await query.edit_message_reply_markup(reply_markup=None)
    confirm = context.user_data.pop("confirm", None)
    if confirm is None:
        await query.message.reply_text("לא מצאתי מה לאשר. נסה שוב עם /pending")
        return
    chat_id = update.effective_chat.id
    if query.data.startswith("confirm_post:"):
        decision = {"decision": "edited", "text": confirm["text"], "chat_id": chat_id}
    else:
        # ההערה הופכת לדחייה עם סיבה: הקופירייטר כותב מחדש לפיה
        decision = {"decision": "rejected", "reason": confirm["text"], "chat_id": chat_id}
        await query.message.reply_text("כותב גרסה חדשה לפי ההערה שלך...")
    log.info(f"Run {confirm['run_id']} {decision['decision']} (after confirmation)")
    await resume(query.message, confirm["run_id"], decision)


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
        "/new – פוסט חדש\n"
        "/pending – פוסטים שמחכים להחלטה\n"
        "/forget <run_id> – לא ללמוד מהחלטה שהייתה טעות\n"
        "/close <run_id> – לסגור הרצה תקועה\n"
        "/scheduled – פוסטים מתוזמנים לאינסטגרם\n"
        "/unschedule <id> – לבטל פוסט מתוזמן\n"
        "/cancel – ביטול"
    )


async def pending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # הרצות שהתחילו בכל מקום (דשבורד, טרמינל, הבוט) ועצרו לאדם.
    # בזכות ה-checkpoint, אפשר להמשיך כל אחת מהן מכאן
    found = 0
    for run_id in list_undecided_runs():
        question = await asyncio.to_thread(pending_question, run_id)
        if question:
            await send_question(update.message, run_id, question)
            found += 1
    if not found:
        await update.message.reply_text("אין פוסטים שמחכים להחלטה 👌")


async def forget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # תיקון טעות: ההחלטה נשארת ב-DB, אבל הזיכרון לא ילמד ממנה
    if not context.args:
        await update.message.reply_text("שימוש: /forget <run_id>\nה-run_id מופיע בסוף כל הודעה של פוסט")
        return
    run_id = context.args[0]
    if await asyncio.to_thread(exclude_from_memory, run_id):
        log.info(f"Run {run_id} excluded from memory")
        await update.message.reply_text(f"🧹 לא אלמד מההחלטה על {run_id}")
    else:
        await update.message.reply_text("לא מצאתי החלטה על ההרצה הזאת.")


async def close(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # acknowledge: בדקת את ההתראה, הבנת מה קרה, וסוגר אותה
    if not context.args:
        await update.message.reply_text("שימוש: /close <run_id>")
        return
    run_id = context.args[0]
    if await asyncio.to_thread(close_stuck_run, run_id):
        log.info(f"Stuck run {run_id} closed manually")
        await update.message.reply_text(f"✅ ההרצה {run_id} נסגרה ידנית")
    else:
        await update.message.reply_text("לא מצאתי הרצה תקועה עם ה-run_id הזה.")


async def scheduled(update: Update, context: ContextTypes.DEFAULT_TYPE):
    posts = await asyncio.to_thread(list_posts, ["scheduled"])
    if not posts:
        await update.message.reply_text("אין פוסטים מתוזמנים 👌")
        return
    lines = [f"#{p['id']} · {p['scheduled_at'].replace('T', ' ')[:16]} · {p['media_type']} · @{p['account']}\n"
             f"{p['caption'][:60]}" for p in reversed(posts)]
    await update.message.reply_text("📅 פוסטים מתוזמנים:\n\n" + "\n\n".join(lines) + "\n\nביטול: /unschedule <id>")


async def unschedule(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("שימוש: /unschedule <id>\nה-id מופיע ב-/scheduled")
        return
    post_id = int(context.args[0])
    if await asyncio.to_thread(cancel_post, post_id):
        await update.message.reply_text(f"🗑 פוסט #{post_id} בוטל")
    else:
        await update.message.reply_text("לא מצאתי פוסט מתוזמן עם ה-id הזה.")


async def new_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("על מה הפוסט?")
    return ASK_TOPIC


async def got_topic(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # אם הבוט מחכה לעריכה או לסיבת דחייה, ההודעה הזאת היא התשובה ולא פוסט חדש
    if "awaiting" in context.user_data:
        await handle_followup(update, context)
        return ConversationHandler.END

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

    await run_new(update, context, topic)
    return ConversationHandler.END


async def got_details(update: Update, context: ContextTypes.DEFAULT_TYPE):
    song = context.user_data["topic"] + "\n" + update.message.text.strip()
    await run_new(update, context, song)
    return ConversationHandler.END


async def skip_details(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await run_new(update, context, context.user_data["topic"])
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # מבטל רק את השיחה בבוט. הרצה שעצרה לאדם נשארת שמורה, ואפשר לחזור אליה עם /pending
    context.user_data.clear()
    await update.message.reply_text("בוטל.")
    return ConversationHandler.END


async def unauthorized(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # זר שכותב לבוט לא מקבל תשובה בכלל. רק רושמים שזה קרה
    log.warning(f"Unauthorized message from chat_id={update.effective_chat.id}")


# ---------- שומר (watchdog) ----------

async def watchdog(app: Application):
    """רץ ברקע כל עוד הבוט פועל, ומתריע על הרצות תקועות. כמו ניטור ב-NOC"""
    alerted = set()  # כדי לא לשלוח את אותה התראה כל 5 דקות
    while True:
        await asyncio.sleep(WATCHDOG_EVERY_SECONDS)
        try:
            stuck = await asyncio.to_thread(list_stuck_runs)
            for run_id in set(stuck) - alerted:
                await asyncio.to_thread(
                    send_alert,
                    f"Run {run_id} is stuck in 'running' for over 10 minutes.\nAfter checking, close it with: /close {run_id}",
                )
                alerted.add(run_id)
        except Exception:
            log.exception("Watchdog check failed")  # השומר עצמו לא אמור להפיל את הבוט


async def scheduler(app: Application):
    """מפרסם פוסטים מתוזמנים כשהזמן שלהם מגיע. רץ ברקע כל עוד הבוט פועל"""
    while True:
        try:
            for post_id in await asyncio.to_thread(due_posts):
                log.info(f"Publishing scheduled post {post_id}")
                post = await asyncio.to_thread(publish_post, post_id)
                if post["status"] == "published":
                    await asyncio.to_thread(send_alert, f"Post {post_id} published: {post['permalink']}", "✅")
                else:
                    await asyncio.to_thread(send_alert, f"Post {post_id} failed: {post['error']}")
        except Exception:
            log.exception("Scheduler check failed")  # לא מפילים את הבוט בגלל פוסט אחד
        await asyncio.sleep(SCHEDULER_EVERY_SECONDS)


async def post_init(app: Application):
    # רץ פעם אחת אחרי שהבוט עלה. create_task מפעיל משימות ברקע, במקביל לטיפול בהודעות
    asyncio.create_task(watchdog(app))
    asyncio.create_task(scheduler(app))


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

    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("pending", pending, filters=allowed))
    app.add_handler(CommandHandler("forget", forget, filters=allowed))
    app.add_handler(CommandHandler("close", close, filters=allowed))
    app.add_handler(CommandHandler("scheduled", scheduled, filters=allowed))
    app.add_handler(CommandHandler("unschedule", unschedule, filters=allowed))
    app.add_handler(conversation)
    app.add_handler(CallbackQueryHandler(on_decision, pattern=r"^(approve|edit|reject):"))
    app.add_handler(CallbackQueryHandler(on_confirm, pattern=r"^confirm_(post|note):"))
    # /cancel גם מחוץ לשיחה, למשל כשהבוט מחכה לעריכה או לסיבת דחייה
    app.add_handler(CommandHandler("cancel", cancel, filters=allowed))
    app.add_handler(MessageHandler(~allowed, unauthorized))

    log.info("Bot is running. Press Ctrl+C to stop")
    # polling: הבוט שואל את טלגרם כל כמה שניות אם יש הודעות חדשות. לא צריך שרת
    app.run_polling()


if __name__ == "__main__":
    main()