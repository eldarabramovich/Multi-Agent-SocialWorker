# בוט טלגרם – שלב 4: הרצת הסוכנים והחלטת אדם דרך interrupt ו-checkpoint.
# הפעלה מתיקיית השורש:  python -m bot.main
import asyncio
import random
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

from telegram.request import HTTPXRequest

from bot import onboarding
from bot.onboarding import ADMIN_CHAT_ID
from agents.intake import build_topic, missing_event, parse_message, question_text
from core.rules import is_credit_line, switch_language, text_language, with_language
from core.artists import (
    ARTISTS_DIR, DEFAULT_ARTIST, artist_for_chat, language_for, linked_chats, load_artist, missing_chat_env,
    questions_for, styles_for,
)
from core import health
from core.covers import cover_kind, cover_prefix
from core.invites import InviteError, redeem_invite
from core.memory import load_memory, training_progress
from core.references import TAGS, add_reference, load_references, split_bulk, update_reference
from core.logger import close_stuck_run, exclude_from_memory, list_stuck_runs, list_undecided_runs, run_artist
from core.facts import detail_question, missing_details
from core.notify import send_alert
from core.publisher import cancel_post, due_posts, get_post, list_posts, publish_post
from pipeline import MAX_HUMAN_ROUNDS, last_event, pending_question, resume_pipeline, run_song, stream_pipeline

load_dotenv()

# הטוקן הוא הסיסמה של הבוט. מי שמחזיק אותו שולט בבוט, ולכן הוא רק ב-.env
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

# רשימה לבנה: רק הצ'אטים האלה יכולים להשתמש בבוט. כל הרצה עולה כסף.
ALLOWED_CHAT_IDS = {
    int(x) for x in os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",") if x.strip()
}


class AllowedChats(filters.MessageFilter):
    """כמו filters.Chat, אבל קורא את הרשימה בכל הודעה: אמן שהצטרף עם קישור מורשה מיד"""
    def filter(self, message):
        return message.chat_id in ALLOWED_CHAT_IDS


ALLOWED = AllowedChats()

# גיבוי בלבד: אם סוכן הקליטה נכשל (רשת, API), חוזרים לספירת מילים.
# בדרך כלל /new שואל רק על משבצת חובה שבאמת חסרה (agents/intake.py)
MIN_WORDS = 4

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
ASK_TOPIC, ASK_DETAILS, ASK_REF = range(3)

# הרצות שהתחילו מ-/practice. בסוף שלהן מופיע "עוד פוסט אימון", ובסוף /new לא.
# בזיכרון בלבד: אחרי הפעלה מחדש של הבוט, הרצה ישנה תסתיים בלי הכפתור, וזה בסדר
PRACTICE_RUNS = set()

# כמה כיתובים מסומנים ✅ צריך לפני שבונים RAG
REF_GOAL = 20
# יעדי האימון מ"המיקוד עכשיו" במפת הפיתוח
PRACTICE_GOAL = 30   # פוסטים שהחלטת עליהם
STREAK_GOAL = 10     # פוסטים אחרונים ברצף בלי אף דחייה

# השאלות לפני פוסט אימון ואחרי /new קצר מגיעות מ-artist.json (questions_for).
# שאלות הבס עברו ל-data/artists/eldar/artist.json, וברירת המחדל כללית לכל אמן

# נושאים למצב אימון (/practice), אם לאמן אין קובץ practice_topics.txt משלו.
# בכוונה בלי פרטים אישיים (איפה, עם איזה בס), כדי שהסוכן לא "ידע" דברים לא נכונים.
# נושאים אמיתיים שלך (סרטונים שהעלית או מתכנן) מלמדים יותר: שים אותם בקובץ, שורה לכל נושא
DEFAULT_PRACTICE_TOPICS = [
    "קאבר בס ל-Another One Bites the Dust של Queen",
    "קאבר בס ל-Billie Jean של מייקל ג'קסון",
    "קאבר בס ל-Hysteria של Muse",
    "קאבר בס ל-Can't Stop של Red Hot Chili Peppers",
    "קאבר בס ל-Come Together של הביטלס",
    "קאבר בס ל-Seven Nation Army של The White Stripes",
    "קאבר בס ל-Longview של Green Day",
    "קאבר בס ל-Schism של Tool",
    "קאבר בס ל-Uptown Funk של Bruno Mars",
    "קאבר בס ל-Money של Pink Floyd",
    "קאבר בס ל-Le Freak של Chic",
    "קאבר בס ל-Smells Like Teen Spirit של נירוונה",
    "קאבר בס ל-Feel Good Inc של Gorillaz",
    "קאבר בס ל-רכבת לילה לקהיר של משינה",
    "ג'אם פאנק מאולתר על גרוב אחד, בלי שיר מוכר",
    "ג'אם רוק על ריף מקורי",
    "תרגול סלאפ: גרוב פשוט בלופ",
    "סרטון 'נחשו את השיר': רק קו הבס, בלי מילים",
]


# ---------- תצוגה ----------

# הכפתור לשפה השנייה, לפי השפה שהטיוטה כתובה בה בפועל
LANGUAGE_BUTTONS = {"he": "🔁 בעברית", "en": "🔁 in English"}


def other_language(text):
    """השפה ההפוכה לשפת הטיוטה. טיוטה בלי מילים (רק אימוג'י): אנגלית"""
    return "en" if text_language(text) == "he" else "he"


def decision_buttons(run_id, text=""):
    # callback_data: מה שטלגרם מחזיר לבוט כשלוחצים. מכיל את run_id כדי לדעת על איזו הרצה מדובר
    target = other_language(text)
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ אישור", callback_data=f"approve:{run_id}"),
            InlineKeyboardButton("✏️ עריכה", callback_data=f"edit:{run_id}"),
            InlineKeyboardButton("❌ דחייה", callback_data=f"reject:{run_id}"),
        ],
        # האמן מגלה שהוא רוצה שפה אחרת כשהוא רואה את הטיוטה, אז השינוי נמצא כאן ולא בהודעה שלפני
        [InlineKeyboardButton(LANGUAGE_BUTTONS[target], callback_data=f"lang:{target}:{run_id}")],
    ])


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
    await message.reply_text(format_question(run_id, question),
                             reply_markup=decision_buttons(run_id, question.get("text", "")))


async def show_outcome(message, event, data):
    """מה עושים עם האירוע האחרון של הגרף: עוד שאלה לאדם, או סוף"""
    run_id = data["run_id"]
    if event == "waiting":
        await send_question(message, run_id, data["question"])
        return
    decision = data["summary"]["human_decision"]
    cost = f"${data['total_cost']:.3f}"
    if decision is None:
        text = f"לא נוצרו טיוטות. run_id: {run_id} · {cost}"
    elif decision["decision"] == "approved":
        text = f"✅ אושר ונשמר · {cost}"
    elif decision["decision"] == "edited":
        text = f"✏️ הגרסה שלך נשמרה · {cost}"
    else:
        text = f"❌ נדחה {MAX_HUMAN_ROUNDS + 1} פעמים, ההרצה נסגרה · {cost}"
    if run_id in PRACTICE_RUNS:
        # ההרצה נגמרה, אבל האימון לא: כפתור אחד לפוסט הבא
        await message.reply_text(text, reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔁 עוד פוסט אימון", callback_data="practice:next")
        ]]))
    else:
        # פוסט אמיתי (/new): בלי כפתור אימון. הבאג: אחרי /new הופיע "עוד פוסט אימון"
        await message.reply_text(f"{text}\n\nלפוסט נוסף: /new")


# ---------- הרצה והמשך ----------

async def run_new(update: Update, context: ContextTypes.DEFAULT_TYPE, song: str):
    await start_pipeline(update.message, update.effective_chat.id, song)


async def start_pipeline(message, chat_id, song, practice=False):
    """מריץ הרצה חדשה. מקבל message ו-chat_id ולא update, כדי שגם כפתור יוכל להפעיל אותה.
    practice=True: הרצה של /practice, ואז בסוף מופיע הכפתור של עוד פוסט אימון"""
    await message.reply_text("מריץ את הסוכנים 🎤 זה לוקח בערך חצי דקה עד דקה...")
    log.info(f"New run for chat_id={chat_id}, artist={artist_for_chat(chat_id) or DEFAULT_ARTIST}")
    try:
        # הגרף הוא קוד רגיל (לא async) שרץ עד דקה. to_thread מריץ אותו ב-thread נפרד,
        # כדי שהבוט ימשיך לנשום בזמן ההמתנה. הוא רץ עד שהגרף עוצר לאדם (waiting)
        # האמן נקבע לפי מי שכותב: ה-chat_id שלו מופיע ב-artist.json של אמן אחד
        artist_id = artist_for_chat(chat_id) or DEFAULT_ARTIST
        # שפת הפוסט: אם /new כבר קבע (בקשה מפורשת או סוג פוסט), with_language לא נוגע.
        # אחרת (/practice, גיבוי): שפת ברירת המחדל של האמן
        song = with_language(song, language_for(artist_id))
        event, data = await asyncio.to_thread(last_event, stream_pipeline(song, artist_id))
    except Exception as e:
        # ההרצה כבר נרשמה בטבלת runs עם status='error'. כאן רק מודיעים למשתמש
        log.exception("Pipeline failed")
        await message.reply_text(f"❌ ההרצה נכשלה: {type(e).__name__}")
        return
    if practice:
        PRACTICE_RUNS.add(data["run_id"])
    await show_outcome(message, event, data)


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


# ---------- החלפת שפה ----------

async def on_language(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """🔁 בטיוטה: אותו נושא בשפה השנייה.
    ההרצה הנוכחית נסגרת כ-dismissed (הזיכרון מתעלם ממנה: זו לא דחייה של התוכן),
    והסיבה נשמרת ("language:he"), כדי שבהמשך המערכת תזהה דפוס ותציע לשנות ברירת מחדל"""
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    _, target, run_id = query.data.split(":", 2)
    await query.edit_message_reply_markup(reply_markup=None)
    song = await asyncio.to_thread(run_song, run_id)
    if pending_question(run_id) is None or not song:
        await query.message.reply_text("ההרצה הזאת כבר לא מחכה להחלטה.")
        return
    decision = {"decision": "dismissed", "reason": f"language:{target}"}
    await asyncio.to_thread(last_event, resume_pipeline(run_id, decision))
    log.info(f"Run {run_id} -> new run in {target}")
    await start_pipeline(query.message, update.effective_chat.id, switch_language(song, target),
                         practice=run_id in PRACTICE_RUNS)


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
        question = await asyncio.to_thread(pending_question, run_id)
        last = bool(question) and question.get("human_rounds", 0) >= MAX_HUMAN_ROUNDS
        if last:
            # הדחייה הזאת סוגרת את ההרצה: אומרים את זה לפני שהאמן משקיע בתשובה
            await query.message.reply_text(
                f"זו הדחייה האחרונה ({MAX_HUMAN_ROUNDS} סבבים נגמרו), אז ההרצה תיסגר בלי גרסה חדשה.\n"
                "כתוב משפט אחד למה, כדי שהזיכרון ילמד. לפוסט חדש על השיר: /practice"
            )
        elif question and is_credit_line(question.get("text", "")):
            # שורת קרדיט: אין מה "לתקן", חסר פרט. מבקשים אותו, והתשובה הופכת ללב הפוסט
            await query.message.reply_text(
                "על השיר הזה לא היה פרט ממך, אז יצאה רק שורת קרדיט.\n"
                "מה היית אומר עליו? משפט אחד במילים שלך, ואני אכתוב את הפוסט סביבו 🎸"
            )
        else:
            await query.message.reply_text("מה לא עבד? משפט אחד מספיק, אני אכתוב גרסה חדשה לפי זה 🙏")


def looks_like_a_note(original, edited):
    """עריכה שנראית כמו הוראה ("תחליף את האימוג'י") ולא כמו פוסט.
    difflib משווה שני טקסטים ומחזיר דמיון בין 0 ל-1. בלי מודל, בלי עלות"""
    similarity = difflib.SequenceMatcher(None, original, edited).ratio()
    return similarity < SUSPICIOUS_SIMILARITY or len(edited) < len(original) * SUSPICIOUS_LENGTH


async def reject(message, context, run_id, reason, chat_id):
    """דחייה עם סיבה. אם הסיבה היא פרט שחסר, שואלים את האמן: רק הוא יודע מתי ואיפה, והכותב היה ממציא"""
    question = await asyncio.to_thread(pending_question, run_id)
    last = bool(question) and question.get("human_rounds", 0) >= MAX_HUMAN_ROUNDS
    missing = [] if last else missing_details(reason)   # אחרי הדחייה האחרונה אין גרסה חדשה, אז אין בשביל מה לשאול
    if missing:
        context.user_data["awaiting"] = {"action": "detail", "run_id": run_id, "missing": missing}
        await message.reply_text(
            f"{detail_question(missing)}\nכתוב לי בהודעה אחת, ואני אוסיף לפוסט 📌\n"
            "עוד לא יודע? /pending יחזיר את הטיוטה"
        )
        return
    if not last:
        await message.reply_text("כותב גרסה חדשה לפי ההערה שלך...")
    log.info(f"Run {run_id} rejected")
    await resume(message, run_id, {"decision": "rejected", "reason": reason, "chat_id": chat_id})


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
    elif awaiting["action"] == "detail":
        await update.message.reply_text("מוסיף לפוסט...")
        decision = {"decision": "detail", "detail": reply, "missing": awaiting["missing"], "chat_id": chat_id}
    else:
        await reject(update.message, context, awaiting["run_id"], reply, chat_id)
        return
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
    if query.data.startswith("confirm_note:"):
        # ההערה הופכת לדחייה עם סיבה: הקופירייטר כותב מחדש לפיה
        await reject(query.message, context, confirm["run_id"], confirm["text"], chat_id)
        return
    decision = {"decision": "edited", "text": confirm["text"], "chat_id": chat_id}
    log.info(f"Run {confirm['run_id']} {decision['decision']} (after confirmation)")
    await resume(query.message, confirm["run_id"], decision)


# ---------- הפקודות ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if context.args and update.effective_chat.type == "private":
        await join(update, context.args[0])
        return
    if chat_id not in ALLOWED_CHAT_IDS:
        log.warning(f"Unauthorized /start from chat_id={chat_id}")
        await update.message.reply_text(f"Not authorized. Your chat_id is {chat_id}")
        return
    await update.message.reply_text(
        "היי! אני BandMate 🎤\n"
        "כתוב לי על מה הפוסט, ואני אכין גרסה.\n"
        "/new – פוסט חדש\n"
        "/onboard – היכרות עם אמן חדש\n"
        "\n🎙 אימון הקול:\n"
        "/practice – פוסטי אימון ברצף (לא מתפרסמים)\n"
        "/ref – להוסיף כיתוב שאהבת\n"
        "/train – לשפוט כיתובים: זה אני או לא\n"
        "/voice – מה המערכת יודעת על הקול שלך\n\n"
        "/pending – פוסטים שמחכים להחלטה\n"
        "/forget <run_id> – לא ללמוד מהחלטה שהייתה טעות\n"
        "/close <run_id> – לסגור הרצה תקועה\n"
        "/scheduled – פוסטים מתוזמנים לאינסטגרם\n"
        "/unschedule <id> – לבטל פוסט מתוזמן\n"
        "/cancel – ביטול"
    )


async def join(update: Update, code: str):
    """/start <code>, מקישור הזמנה: מחבר את הצ'אט לאמן ומוסיף אותו לרשימה הלבנה"""
    chat_id = update.effective_chat.id
    try:
        artist_id = redeem_invite(code, chat_id)
    except InviteError as e:
        log.warning(f"Invite refused for chat_id={chat_id}")
        await update.message.reply_text(str(e))
        return
    ALLOWED_CHAT_IDS.add(chat_id)
    log.info(f"Chat {chat_id} joined as artist {artist_id}")
    await update.message.reply_text(
        f"היי {load_artist(artist_id)['name']}, אתה מחובר! ✅\nכתוב לי על מה הפוסט הראשון שלך 🎤")


def visible_artist(chat_id):
    """של איזה אמן הצ'אט הזה רואה הרצות ופוסטים. None = של כולם, רק למפעיל"""
    return None if chat_id == ADMIN_CHAT_ID else current_artist(chat_id)


def may_change(chat_id, owner):
    """מותר לשנות רק מה ששייך לאמן של הצ'אט. מי שלא מורשה מקבל "לא מצאתי", כמו מזהה שלא קיים"""
    return visible_artist(chat_id) in (None, owner)


async def pending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # הרצות שהתחילו בכל מקום (דשבורד, טרמינל, הבוט) ועצרו לאדם.
    # בזכות ה-checkpoint, אפשר להמשיך כל אחת מהן מכאן
    found = 0
    for run_id in list_undecided_runs(artist_id=visible_artist(update.effective_chat.id)):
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
    allowed = may_change(update.effective_chat.id, run_artist(run_id))
    if allowed and await asyncio.to_thread(exclude_from_memory, run_id):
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
    allowed = may_change(update.effective_chat.id, run_artist(run_id))
    if allowed and await asyncio.to_thread(close_stuck_run, run_id):
        log.info(f"Stuck run {run_id} closed manually")
        await update.message.reply_text(f"✅ ההרצה {run_id} נסגרה ידנית")
    else:
        await update.message.reply_text("לא מצאתי הרצה תקועה עם ה-run_id הזה.")


async def scheduled(update: Update, context: ContextTypes.DEFAULT_TYPE):
    posts = await asyncio.to_thread(list_posts, ["scheduled"], artist_id=visible_artist(update.effective_chat.id))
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
    allowed = may_change(update.effective_chat.id, (get_post(post_id) or {}).get("artist_id"))
    if allowed and await asyncio.to_thread(cancel_post, post_id):
        await update.message.reply_text(f"🗑 פוסט #{post_id} בוטל")
    else:
        await update.message.reply_text("לא מצאתי פוסט מתוזמן עם ה-id הזה.")


async def new_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("על מה הפוסט?")
    return ASK_TOPIC


async def got_topic(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # אם הבוט מחכה לפרטים על פוסט אימון, ההודעה הזאת היא הפרטים
    if "practice_topic" in context.user_data:
        await practice_with_details(update, context)
        return ConversationHandler.END

    # אם הבוט מחכה ל"למה?" על כיתוב, ההודעה הזאת היא ההערה ולא פוסט חדש
    if "awaiting_why" in context.user_data:
        await save_why(update, context)
        return ConversationHandler.END

    # אם הבוט מחכה לעריכה או לסיבת דחייה, ההודעה הזאת היא התשובה ולא פוסט חדש
    if "awaiting" in context.user_data:
        await handle_followup(update, context)
        return ConversationHandler.END

    topic = update.message.text.strip()
    # context.user_data: זיכרון קטן לכל משתמש, שנשמר בין ההודעות של אותה שיחה
    context.user_data["topic"] = topic

    artist_id = current_artist(update.effective_chat.id)
    # סוכן הקליטה: מה סוג הפוסט ומה חסר. רץ ב-thread, כמו הגרף, כדי שהבוט לא ייתקע
    intake = await asyncio.to_thread(parse_message, topic, artist_id)
    if intake is None:
        # הסוכן נכשל: ההתנהגות הישנה, כדי שהאמן לא ייתקע בגלל תקלה
        question = questions_for(artist_id)["detail"] if len(topic.split()) < MIN_WORDS else None
    else:
        log.info(f"Intake: type={intake['type']} missing={intake['missing']} event_missing={missing_event(intake)}")
        question = question_text(intake, load_artist(artist_id).get("role", "default"))
        context.user_data["intake"] = intake

    if question:
        await update.message.reply_text(
            f"{question} 🙏\n\n"
            "/skip – להמשיך בלי פרטים"
        )
        return ASK_DETAILS

    intake = context.user_data.pop("intake", None)
    await run_new(update, context, topic_for(intake, topic, artist_id) if intake else topic)
    return ConversationHandler.END


def topic_for(intake, original, artist_id):
    """הנושא לכותב, כולל השפה: בקשה מפורשת > לפי סוג הפוסט > ברירת המחדל של האמן"""
    language = language_for(artist_id, intake["type"], intake.get("language"))
    return with_language(build_topic(intake, original, load_artist(artist_id)), language)


async def got_details(update: Update, context: ContextTypes.DEFAULT_TYPE):
    topic = context.user_data["topic"]
    answer = update.message.text.strip()
    if context.user_data.pop("intake", None) is not None:
        # התשובה ממלאת משבצת ("Exile" = שם השיר), ולא "מה האמן אמר".
        # מריצים שוב את הקליטה על ההודעה והתשובה יחד. לא שואלים שוב: שאלה אחת בלבד
        combined = f"{topic}\n{answer}"
        artist_id = current_artist(update.effective_chat.id)
        result = await asyncio.to_thread(parse_message, combined, artist_id)
        if result is not None:
            log.info(f"Intake after answer: type={result['type']} missing={result['missing']}")
            await run_new(update, context, topic_for(result, combined, artist_id))
            return ConversationHandler.END
    # גיבוי: ההתנהגות הישנה
    await run_new(update, context, topic + "\nמה האמן אמר: " + answer)
    return ConversationHandler.END


async def skip_details(update: Update, context: ContextTypes.DEFAULT_TYPE):
    intake = context.user_data.pop("intake", None)
    topic = context.user_data["topic"]
    artist_id = current_artist(update.effective_chat.id)
    await run_new(update, context, topic_for(intake, topic, artist_id) if intake else topic)
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # מבטל רק את השיחה בבוט. הרצה שעצרה לאדם נשארת שמורה, ואפשר לחזור אליה עם /pending
    context.user_data.clear()
    await update.message.reply_text("בוטל.")
    return ConversationHandler.END


async def unauthorized(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # זר שכותב לבוט לא מקבל תשובה בכלל. רק רושמים שזה קרה
    log.warning(f"Unauthorized message from chat_id={update.effective_chat.id}")


# ---------- אימון הקול ----------
# ספריית ההשראה (core/references.py) היא אותה ספרייה של דף Train בדשבורד.
# זה לא fine-tuning: אוספים דוגמאות ושיפוטים, ובשלב ה-RAG הם ייכנסו לפרומפט.

def current_artist(chat_id):
    return artist_for_chat(chat_id) or DEFAULT_ARTIST


async def ask_ref(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "שלח לי כיתוב שאהבת איך שהוא כתוב ✍️\n"
        "כמה בבת אחת? שורה עם --- בין כיתוב לכיתוב\n"
        "/cancel – ביטול"
    )
    return ASK_REF


async def got_ref(update: Update, context: ContextTypes.DEFAULT_TYPE):
    texts = split_bulk(update.message.text)
    if not texts:
        await update.message.reply_text("לא מצאתי כיתוב. נסה שוב עם /ref")
        return ConversationHandler.END
    # שומרים עד שיבחרו סוג. עוד לא כותבים לקובץ
    context.user_data["ref_texts"] = texts
    await update.message.reply_text(
        f"קיבלתי {len(texts)} כיתובים. מה הסוג?",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(tag, callback_data=f"reftag:{tag}") for tag in TAGS
        ]]),
    )
    return ConversationHandler.END


async def on_ref_tag(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    await query.edit_message_reply_markup(reply_markup=None)
    texts = context.user_data.pop("ref_texts", None)
    if not texts:
        await query.message.reply_text("לא מצאתי כיתובים לשמור. שלח שוב עם /ref")
        return
    tag = query.data.split(":", 1)[1]
    artist_id = current_artist(update.effective_chat.id)
    added = sum(1 for t in texts if add_reference(artist_id, t, tag))
    duplicates = len(texts) - added
    await query.message.reply_text(
        f"נוספו {added} ✅" + (f" ({duplicates} כבר היו בספרייה)" if duplicates else ""),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⚖️ לשפוט עכשיו", callback_data="train:next")]]),
    )


async def send_next_ref(message, context, artist_id):
    refs = load_references(artist_id)
    queue = [r for r in refs if r["verdict"] is None]
    if not queue:
        await message.reply_text("אין כיתובים שמחכים לשיפוט 👌\nהוסף עוד עם /ref")
        return
    skipped = context.user_data.setdefault("skipped_refs", set())
    waiting = [r for r in queue if r["id"] not in skipped]
    if not waiting:
        # דילגת על כולם: מתחילים סבב חדש
        skipped.clear()
        waiting = queue
    ref = waiting[0]
    me = sum(r["verdict"] == "me" for r in refs)
    await message.reply_text(
        f"{ref['text']}\n\n— {ref['tag']} · נשארו {len(queue)} · ✅ {me}/{REF_GOAL}",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ זה אני", callback_data=f"judge:me:{ref['id']}"),
            InlineKeyboardButton("❌ לא אני", callback_data=f"judge:not_me:{ref['id']}"),
            InlineKeyboardButton("⏭ דלג", callback_data=f"judge:skip:{ref['id']}"),
        ]]),
    )


async def train(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("תקרא ותחליט מהר. ככה מגלים קול: מהתגובה, לא מהגדרה 🎯")
    await send_next_ref(update.message, context, current_artist(update.effective_chat.id))


async def on_train_next(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    await query.edit_message_reply_markup(reply_markup=None)
    await send_next_ref(query.message, context, current_artist(update.effective_chat.id))


async def on_judge(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    _, verdict, ref_id = query.data.split(":", 2)
    artist_id = current_artist(update.effective_chat.id)
    if verdict == "skip":
        context.user_data.setdefault("skipped_refs", set()).add(ref_id)
        await query.edit_message_reply_markup(reply_markup=None)
    else:
        try:
            update_reference(artist_id, ref_id, verdict=verdict)
        except KeyError:
            await query.message.reply_text("הכיתוב הזה כבר לא בספרייה")
            return
        # במקום שלושת הכפתורים: אפשרות להוסיף "למה". ההערה מלמדת יותר מהכיתוב עצמו
        await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(("✅" if verdict == "me" else "❌") + " · 📝 להוסיף למה", callback_data=f"why:{ref_id}")
        ]]))
    await send_next_ref(query.message, context, artist_id)


async def on_why(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    await query.edit_message_reply_markup(reply_markup=None)
    context.user_data["awaiting_why"] = query.data.split(":", 1)[1]
    await query.message.reply_text("במשפט אחד: מה בכיתוב הזה כן (או לא) אתה?")


async def save_why(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ref_id = context.user_data.pop("awaiting_why")
    try:
        update_reference(current_artist(update.effective_chat.id), ref_id, note=update.message.text.strip())
        await update.message.reply_text("נשמר 👌")
    except KeyError:
        await update.message.reply_text("הכיתוב הזה כבר לא בספרייה")


async def voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """מה המערכת יודעת על הקול שלך כרגע: ספריית ההשראה והזיכרון מההחלטות"""
    chat_id = update.effective_chat.id
    artist_id = artist_for_chat(chat_id)
    warning = ""
    if artist_id is None:
        # בלי זה, ההחלטות מהצ'אט הזה לא נכנסות לזיכרון של אף אמן (הסינון ב-core/memory.py)
        artist_id = DEFAULT_ARTIST
        warning = (
            f"⚠️ ה-chat_id שלך ({chat_id}) לא רשום אצל אף אמן.\n"
            f"ההחלטות שלך מכאן לא נכנסות לזיכרון של {artist_id}.\n"
            f"לחיבור: המפעיל שולח /invite <artist_id>, ואתה פותח את הקישור. בלי הפעלה מחדש.\n\n"
        )
    refs = load_references(artist_id)
    me = sum(r["verdict"] == "me" for r in refs)
    not_me = sum(r["verdict"] == "not_me" for r in refs)
    memory, count = await asyncio.to_thread(load_memory, artist_id)
    p = await asyncio.to_thread(training_progress, artist_id)
    done = lambda ok: "✅" if ok else "⬜"
    reasons = "\n".join(f"  · {r[:80]}" for r in p["recent_reasons"]) or "  (אין)"
    text = (
        f"{warning}🎯 התקדמות לפני RAG ({artist_id})\n"
        f"{done(p['posts'] >= PRACTICE_GOAL)} פוסטים: {p['posts']}/{PRACTICE_GOAL}"
        f"  (👍 {p['approved']} · ✏️ {p['edited']} · ❌ {p['rejected']})\n"
        f"📚 כיתובי השראה (לא חובה): ✅ {me} · ❌ {not_me} · עוד לא נשפטו {len(refs) - me - not_me}\n"
        f"{done(p['clean_streak'] >= STREAK_GOAL)} רצף אחרון בלי דחייה: {p['clean_streak']}/{STREAK_GOAL}\n"
        f"סיבות דחייה אחרונות:\n{reasons}\n\n"
        f"🎨 סגנונות: {', '.join(styles_for(artist_id))}\n"
        f"🧠 נכנסות לזיכרון עכשיו: {count} החלטות\n"
        + (f"{memory}" if memory else "עוד אין החלטות בזיכרון. /practice ואשר, ערוך או דחה")
    )
    await update.message.reply_text(text[:4000])  # מגבלה של טלגרם: 4096 תווים להודעה



# ---------- מצב אימון: פוסט אחרי פוסט ----------
# כל הרצה עולה בערך $0.03–0.10. הפוסטים לא מתפרסמים: רק ההחלטות נשמרות ונכנסות לזיכרון

def practice_topics(artist_id):
    path = ARTISTS_DIR / artist_id / "practice_topics.txt"
    if path.exists():
        topics = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if topics:
            return topics
    # ברירת המחדל נכתבה לבסיסט. לאמן אחר: אותם שירים בקאבר שלו, ובלי הנושאים שהם רק על בס
    artist = load_artist(artist_id)
    if cover_kind(artist) == "בס":
        return DEFAULT_PRACTICE_TOPICS
    topics = [t.replace("קאבר בס ל", cover_prefix(artist).removesuffix("-")) for t in DEFAULT_PRACTICE_TOPICS]
    return [t for t in topics if "הבס" not in t and "סלאפ" not in t]


def next_practice_topic(context, artist_id):
    """נושא שעוד לא היה בסבב הזה. כשנגמרים, מתחילים סבב חדש"""
    topics = practice_topics(artist_id)
    used = context.user_data.setdefault("practice_used", set())
    fresh = [t for t in topics if t not in used] or topics
    if len(fresh) == len(topics):
        used.clear()
    topic = random.choice(fresh)
    used.add(topic)
    return topic


async def run_practice(message, context, chat_id, topic=None):
    """בוחר נושא ושואל משפט אחד עליו. פרט אמיתי ממך = פוסט עם בסיס, בלי המצאות"""
    artist_id = current_artist(chat_id)
    topic = topic or next_practice_topic(context, artist_id)
    context.user_data["practice_topic"] = topic
    # לא אותה שאלה פעמיים ברצף
    last = context.user_data.get("practice_question")
    questions = questions_for(artist_id)["practice"]
    question = random.choice([q for q in questions if q != last] or questions)
    context.user_data["practice_question"] = question
    await message.reply_text(
        f"🎯 פוסט אימון: {topic}\n\n"
        f"משפט אחד ממך: {question}",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔎 תביא עובדות על השיר", callback_data="practice:research"),
            InlineKeyboardButton("🔀 שיר אחר", callback_data="practice:next"),
        ]]),
    )


async def practice_with_details(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from core.rules import looks_like_caption
    answer = update.message.text.strip()
    if looks_like_caption(answer):
        # נראה כמו פוסט שלם ולא כמו פרט. שואלים במקום לנחש
        context.user_data["practice_answer"] = answer
        await update.message.reply_text(
            "זה נראה כמו פוסט מוכן. להשתמש בו כמו שהוא?",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("📝 זה הפוסט", callback_data="practice:as_post"),
                InlineKeyboardButton("💡 זה פרט, תכתוב סביבו", callback_data="practice:as_detail"),
            ]]),
        )
        return
    topic = context.user_data.pop("practice_topic")
    question = context.user_data.get("practice_question")
    # השאלה נכנסת יחד עם התשובה: "Drop C" לבד לא אומר כלום, "על השאלה: באיזה כיוון ניגנת?" כן
    asked = f" (על השאלה: {question})" if question else ""
    await start_pipeline(update.message, update.effective_chat.id,
                         f"{topic}\nמה האמן אמר{asked}: {update.message.text.strip()}", practice=True)


async def on_practice_answer_kind(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    await query.edit_message_reply_markup(reply_markup=None)
    from core.rules import READY_MARK
    topic = context.user_data.pop("practice_topic", None)
    answer = context.user_data.pop("practice_answer", None)
    if topic is None or answer is None:
        await query.message.reply_text("לא מצאתי את הנושא. שלח /practice")
        return
    if query.data == "practice:as_post":
        song = f"{topic}\n{READY_MARK} {answer}"
    else:
        question = context.user_data.get("practice_question")
        asked = f" (על השאלה: {question})" if question else ""
        song = f"{topic}\nמה האמן אמר{asked}: {answer}"
    await start_pipeline(query.message, update.effective_chat.id, song, practice=True)


async def on_practice_go(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    await query.edit_message_reply_markup(reply_markup=None)
    topic = context.user_data.pop("practice_topic", None)
    if topic is None:
        await query.message.reply_text("לא מצאתי נושא. שלח /practice")
        return
    await start_pipeline(query.message, update.effective_chat.id, topic, practice=True)


async def on_practice_research(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """במקום לכתוב פרט: חוקר השירים מביא עובדות על השיר, והאמן בוחר אחת בלחיצה"""
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    await query.edit_message_reply_markup(reply_markup=None)
    from agents.song_researcher import get_song_card, parse_topic
    topic = context.user_data.get("practice_topic")
    parsed = parse_topic(topic) if topic else None
    if parsed is None:
        await query.message.reply_text("אין לי איך לחקור את הנושא הזה. כתוב משפט אחד, או /practice לשיר אחר")
        return
    await query.message.reply_text("🔎 חוקר את השיר, זה לוקח בערך חצי דקה...")
    try:
        card = await asyncio.to_thread(get_song_card, parsed[0], parsed[1],
                                       artist_id=current_artist(update.effective_chat.id))
    except Exception as e:  # חיפוש שנכשל לא מפיל את הבוט
        log.warning(f"song researcher failed: {e}")
        card = None
    facts = (card or {}).get("facts") or []
    no_fact = InlineKeyboardButton("⏭ בלי עובדה (רק קרדיט)", callback_data="practice:go")
    if not facts:
        await query.message.reply_text(
            "לא מצאתי עובדות מוזיקליות על השיר הזה. כתוב משפט אחד משלך, או:",
            reply_markup=InlineKeyboardMarkup([[no_fact]]),
        )
        return
    context.user_data["practice_facts"] = facts
    icons = {"music": "🎼", "vocals": "🎤", "drums": "🥁", "piano": "🎹", "keyboard": "🎹", "bass": "🎸", "guitar": "🎸"}
    lines = [f"{i}. {icons.get(f['kind'], '•')} {f['fact']}" for i, f in enumerate(facts, 1)]
    await query.message.reply_text(
        "בחר עובדה, והפוסט ייכתב סביבה. תוודא שהיא נכונה, אתה מכיר את השיר:\n\n" + "\n".join(lines)
        + "\n\nאו כתוב משפט משלך במקום",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(str(i), callback_data=f"practice:fact:{i - 1}") for i in range(1, len(facts) + 1)],
            [no_fact],
        ]),
        disable_web_page_preview=True,
    )


async def on_practice_fact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    await query.edit_message_reply_markup(reply_markup=None)
    from core.rules import FACT_MARK
    topic = context.user_data.pop("practice_topic", None)
    facts = context.user_data.pop("practice_facts", None)
    index = int(query.data.rsplit(":", 1)[1])
    if topic is None or not facts or index >= len(facts):
        await query.message.reply_text("לא מצאתי את העובדה. שלח /practice")
        return
    await start_pipeline(query.message, update.effective_chat.id, f"{topic}\n{FACT_MARK} {facts[index]['fact']}",
                         practice=True)


async def practice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # /practice – נושא מהרשימה. /practice <נושא> – נושא משלך
    topic = " ".join(context.args).strip() or None
    await run_practice(update.message, context, update.effective_chat.id, topic)


async def on_practice_next(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if update.effective_chat.id not in ALLOWED_CHAT_IDS:
        return
    await query.edit_message_reply_markup(reply_markup=None)
    await run_practice(query.message, context, update.effective_chat.id)


# ---------- שומר (watchdog) ----------

class PollingRequest(HTTPXRequest):
    """הבקשה הקבועה לטלגרם ("יש הודעות חדשות?"). תשובה תקינה = הבוט באמת מקבל הודעות.
    409 (עותק שני עם אותו טוקן) או תקלת רשת לא נחשבים, גם אם התהליך עצמו חי"""
    async def do_request(self, *args, **kwargs):
        status, payload = await super().do_request(*args, **kwargs)
        if status == 200:
            health.beat()
        return status, payload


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
    # מי שהצטרף עם קישור שמור ב-DB, ולא ב-.env
    ALLOWED_CHAT_IDS.update(linked_chats())
    for artist_id, name in missing_chat_env().items():
        log.warning(f"{name} is missing in .env: artist {artist_id} is not connected to Telegram")
    if not ALLOWED_CHAT_IDS:
        log.warning("TELEGRAM_ALLOWED_CHAT_IDS is empty: nobody is allowed yet. Send /start to get your chat_id")

    # הסינון נעשה פעם אחת כאן, ולא בתוך כל פונקציה
    allowed = ALLOWED
    text = filters.TEXT & ~filters.COMMAND

    conversation = ConversationHandler(
        # שיחה מתחילה ב-/new, או סתם בהודעת טקסט
        entry_points=[
            CommandHandler("new", new_post, filters=allowed),
            CommandHandler("ref", ask_ref, filters=allowed),
            MessageHandler(allowed & text, got_topic),
        ],
        states={
            ASK_TOPIC: [MessageHandler(allowed & text, got_topic)],
            ASK_DETAILS: [
                MessageHandler(allowed & text, got_details),
                CommandHandler("skip", skip_details, filters=allowed),
            ],
            ASK_REF: [MessageHandler(allowed & text, got_ref)],
        },
        fallbacks=[CommandHandler("cancel", cancel, filters=allowed)],
    )

    app = (Application.builder().token(TOKEN).post_init(post_init)
           .get_updates_request(PollingRequest(connection_pool_size=1)).build())
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("pending", pending, filters=allowed))
    app.add_handler(CommandHandler("forget", forget, filters=allowed))
    app.add_handler(CommandHandler("close", close, filters=allowed))
    app.add_handler(CommandHandler("scheduled", scheduled, filters=allowed))
    app.add_handler(CommandHandler("unschedule", unschedule, filters=allowed))
    app.add_handler(CommandHandler("train", train, filters=allowed))
    app.add_handler(CommandHandler("voice", voice, filters=allowed))
    app.add_handler(CommandHandler("practice", practice, filters=allowed))
    app.add_handlers(onboarding.handlers(allowed, cancel))
    app.add_handler(conversation)
    app.add_handler(CallbackQueryHandler(on_decision, pattern=r"^(approve|edit|reject):"))
    app.add_handler(CallbackQueryHandler(on_language, pattern=r"^lang:(en|he):"))
    app.add_handler(CallbackQueryHandler(on_confirm, pattern=r"^confirm_(post|note):"))
    app.add_handler(CallbackQueryHandler(on_ref_tag, pattern=r"^reftag:"))
    app.add_handler(CallbackQueryHandler(on_judge, pattern=r"^judge:"))
    app.add_handler(CallbackQueryHandler(on_why, pattern=r"^why:"))
    app.add_handler(CallbackQueryHandler(on_train_next, pattern=r"^train:next$"))
    app.add_handler(CallbackQueryHandler(on_practice_next, pattern=r"^practice:next$"))
    app.add_handler(CallbackQueryHandler(on_practice_go, pattern=r"^practice:go$"))
    app.add_handler(CallbackQueryHandler(on_practice_research, pattern=r"^practice:research$"))
    app.add_handler(CallbackQueryHandler(on_practice_fact, pattern=r"^practice:fact:\d+$"))
    app.add_handler(CallbackQueryHandler(on_practice_answer_kind, pattern=r"^practice:as_(post|detail)$"))
    # /cancel גם מחוץ לשיחה, למשל כשהבוט מחכה לעריכה או לסיבת דחייה
    app.add_handler(CommandHandler("cancel", cancel, filters=allowed))
    app.add_handler(MessageHandler(~allowed, unauthorized))

    log.info("Bot is running. Press Ctrl+C to stop")
    # polling: הבוט שואל את טלגרם כל כמה שניות אם יש הודעות חדשות. לא צריך שרת
    health.start()
    app.run_polling()
    health.stop()   # עצירה מסודרת: השחזור יודע מיד שהבוט לא רץ


if __name__ == "__main__":
    main()