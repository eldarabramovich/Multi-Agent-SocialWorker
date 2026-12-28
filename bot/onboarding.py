"""אונבורדינג בטלגרם: adapter דק מעל core/onboarding.py. כל הלוגיקה שם, וכאן רק תצוגה.

/onboard שואל שאלה אחת בכל פעם. בחירה = כפתורים, כל השאר = הקלדה.
בסוף: צ'אט פנוי מתחבר לאמן החדש אוטומטית. המפעיל, שכבר מחובר לאמן שלו, מקבל קישור להעביר.
"""
import logging
import warnings

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    CallbackQueryHandler, CommandHandler, ContextTypes, ConversationHandler, MessageHandler, filters,
)
from telegram.warnings import PTBUserWarning

from core import notify
from core import onboarding as ob
from core.artists import ArtistError, artist_for_chat, link_chat
from core.invites import VALID_DAYS, create_invite, invite_link

log = logging.getLogger("bot")

ADMIN_CHAT_ID = int(notify.ADMIN_CHAT_ID) if (notify.ADMIN_CHAT_ID or "").strip() else None
ANSWERING = 0
MAX_SUMMARY = 3500  # הודעה בטלגרם מוגבלת ל-4096 תווים


# ---------- תצוגה ----------

def question_buttons(question):
    """שורות כפתורים. ה-id של השאלה בתוך הכפתור, כדי שכפתור ישן לא יענה על השאלה הנוכחית"""
    rows = [[InlineKeyboardButton(o["label"], callback_data=f"onb:answer:{question['id']}:{o['value']}")]
            for o in question.get("options", [])]
    if not question.get("required"):
        rows.append([InlineKeyboardButton("דלג", callback_data=f"onb:skip:{question['id']}")])
    return rows


async def show_next(message, state):
    """השאלה הבאה, או סיכום אם סיימנו"""
    question = ob.next_question(state)
    if question is not None:
        done, total = ob.progress(state)
        rows = question_buttons(question)
        await message.reply_text(f"({done + 1}/{total}) {question['prompt']}",
                                 reply_markup=InlineKeyboardMarkup(rows) if rows else None)
        return
    _, _, profile = ob.build_artist(state)
    await message.reply_text(
        f"סיכום. ככה המערכת תכיר אותך:\n\n{profile[:MAX_SUMMARY]}",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ צור אמן", callback_data="onb:save"),
            InlineKeyboardButton("🔄 התחל מחדש", callback_data="onb:restart"),
        ]]))


# ---------- השיחה ----------

async def onboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    # רק המפעיל מקים אמנים לאחרים. אמן שהוזמן לא יכול להזמין עוד אנשים על חשבון המערכת
    if artist_for_chat(chat_id) and chat_id != ADMIN_CHAT_ID:
        await update.message.reply_text("אתה כבר מחובר 👌 לפוסט חדש: /new")
        return ConversationHandler.END
    return await _restart(update.message, context)


async def _restart(message, context):
    context.user_data["onboarding"] = ob.new_state()
    await message.reply_text("כמה שאלות קצרות, ואז אפשר להתחיל. /cancel לביטול")
    await show_next(message, context.user_data["onboarding"])
    return ANSWERING


async def _answer(message, context, answer):
    state, error = ob.apply_answer(context.user_data["onboarding"], answer)
    context.user_data["onboarding"] = state
    if error:
        await message.reply_text(error)
    await show_next(message, state)
    return ANSWERING


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state = context.user_data.get("onboarding")
    if state is None:
        return await expired(update.message)
    if ob.is_done(state):   # מחכים לכפתור, לא לטקסט
        await show_next(update.message, state)
        return ANSWERING
    return await _answer(update.message, context, update.message.text)


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    state = context.user_data.get("onboarding")
    if state is None:
        return await expired(query.message)
    _, action, *rest = query.data.split(":", 3)
    if action == "restart":
        return await _restart(query.message, context)
    if action == "save":
        if not ob.is_done(state):   # כפתור של סיכום ישן, אחרי "התחל מחדש"
            return ANSWERING
        return await save(query.message, context, update.effective_chat.id)
    question = ob.next_question(state)
    if question is None or question["id"] != rest[0]:
        return ANSWERING            # כפתור של שאלה שכבר נענתה
    await query.edit_message_reply_markup(None)
    return await _answer(query.message, context, rest[1] if action == "answer" else "")


async def expired(message):
    """הבוט הופעל מחדש באמצע: התשובות היו בזיכרון בלבד"""
    await message.reply_text("השיחה הזאת כבר לא פעילה. להתחלה: /onboard")
    return ConversationHandler.END


async def save(message, context, chat_id):
    state = context.user_data["onboarding"]
    try:
        artist_id = ob.save_artist(state)
    except ob.OnboardingError as e:
        await message.reply_text(f"{e}\n\nלהתחלה מחדש: /onboard")
        context.user_data.pop("onboarding")
        return ConversationHandler.END
    context.user_data.pop("onboarding")
    log.info(f"Onboarding: created artist {artist_id}")
    name = state["answers"]["name"]
    if artist_for_chat(chat_id) is None:
        link_chat(artist_id, chat_id)
        await message.reply_text(f"מוכן, {name}! ✅\nכתוב לי על מה הפוסט הראשון, או /new")
    else:
        await message.reply_text(f"האמן {name} נוצר ✅\n\n{invite_text(artist_id, context.bot.username)}")
    return ConversationHandler.END


def invite_text(artist_id, bot_username):
    link = invite_link(bot_username, create_invite(artist_id))
    return f"הקישור האישי לטלגרם (פעם אחת, {VALID_DAYS} ימים). העבר אותו לאמן:\n{link}"


async def invite(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/invite <artist_id>: קישור חדש, אם הקודם פג או אבד. רק למפעיל"""
    if update.effective_chat.id != ADMIN_CHAT_ID:
        await update.message.reply_text("רק המפעיל יכול להזמין")
        return
    if len(context.args) != 1:
        await update.message.reply_text("ככה: /invite <artist_id>")
        return
    try:
        await update.message.reply_text(invite_text(context.args[0], context.bot.username))
    except ArtistError:
        await update.message.reply_text(f"אין אמן בשם {context.args[0]}")


async def finish_first(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("אנחנו באמצע ההיכרות. ענה על השאלה, או /cancel")
    return ANSWERING


def handlers(allowed, cancel):
    """ה-handlers לרישום ב-bot/main.py, לפני השיחה של /new (שתופסת כל טקסט)"""
    text = filters.TEXT & ~filters.COMMAND
    buttons = CallbackQueryHandler(on_button, pattern=r"^onb:")
    with warnings.catch_warnings():
        # האזהרה מזכירה שמצב השיחה הוא לכל משתמש ולא לכל הודעה. זה מה שאנחנו רוצים
        warnings.filterwarnings("ignore", message=r".*per_message=False.*", category=PTBUserWarning)
        conversation = ConversationHandler(
            entry_points=[CommandHandler("onboard", onboard, filters=allowed)],
            states={ANSWERING: [MessageHandler(allowed & text, on_text), buttons]},
            fallbacks=[
                CommandHandler("cancel", cancel, filters=allowed),
                CommandHandler("onboard", onboard, filters=allowed),
                MessageHandler(allowed & filters.COMMAND, finish_first),
            ],
        )
    # buttons גם מחוץ לשיחה: לחיצה אחרי הפעלה מחדש של הבוט מקבלת הסבר ולא שתיקה
    return [conversation, buttons, CommandHandler("invite", invite, filters=allowed)]
