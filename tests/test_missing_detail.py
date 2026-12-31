"""דחייה שהסיבה שלה היא מידע חסר: הבוט שואל את האמן, ולא שולח לכותב. בלי טלגרם ובלי API.

31.12, הרצה 2e148b51e48d: "חסרים תאריך ומקום ההופעה" הלך לכותב, ובלי הפרט הוא כתב [date] ו-[venue].
"""
import asyncio
import json
import sqlite3
from types import SimpleNamespace

import pytest
from langgraph.types import Command

import bot.main as bot
import pipeline
from agents import critic
from core import logger, memory
from core.facts import WHEN, add_detail, missing_details, required_facts
from core.rules import artist_words, credit_line, post_language, ready_post, with_language
from tests.test_pipeline_graph import BARE, critique, drafts, graph, start, waiting_for_human  # noqa: F401

REASON = "חסרים תאריך ומקום ההופעה"
TOPIC = "סוג פוסט: מאחורי הקלעים\nמה האמן אמר: קטע מהחזרות להופעת הבכורה\nשפת הפוסט: English"


# ---------- הזיהוי: בקוד, לא במודל ----------

@pytest.mark.parametrize("reason, details", [
    (REASON, ["date", "venue"]),
    ("התאריך והמקום חסרים", ["date", "venue"]),
    ("חסר תאריך, מקום ושם השיר", ["date", "venue", "name"]),
    ("לא כתוב מתי ואיפה", ["date", "venue"]),
    ("אין תאריך", ["date"]),
    ("שכחת את המקום", ["venue"]),
    ("missing the date and venue", ["date", "venue"]),
    ("it doesn't say where", ["venue"]),
    ("חסר עם מי ניגנתי", ["with"]),
])
def test_missing_detail_is_recognized(reason, details):
    assert missing_details(reason) == details


@pytest.mark.parametrize("reason", [
    "מרגיש עדיין שחסר משהו",                     # מה-DB: אין פרט מוגדר, אז זה לכותב
    "עוצמתי שמשלב בין כובד למלודיה נעימה",       # מה-DB
    "הופעה ב15.1 בגארגרין",                      # הפרט עצמו, לא תלונה שהוא חסר
    "חסר תאריך: 15.1 בגאגארין",                  # הוא כבר נתן אותו, אין מה לשאול
    "חסר הומור במקום כל הרצינות",                # "במקום" = instead
    "אין מקום לבדיחות כאן",
    "התאריך מיותר",
    "too generic",
    "",
])
def test_other_reasons_go_to_the_writer(reason):
    assert missing_details(reason) == []


# ---------- בקשה: "תוסיף תאריך ומקום" ----------

@pytest.mark.parametrize("reason, details", [
    ("תוסיף תאריך ומקום", ["date", "venue"]),
    ("תכתוב מתי ואיפה", ["date", "venue"]),
    ("צריך להגיד מתי ואיפה לבוא", ["date", "venue"]),
    ("תכניס את המקום", ["venue"]),
    ("תכניס את המקום לפוסט", ["venue"]),
    ("תציין את התאריך של ההופעה", ["date"]),
    ("צריך תאריך", ["date"]),
    ("לא טוב, תוסיף בבקשה גם את התאריך", ["date"]),
    ("תוסיפי תאריך ומקום, אנשים צריכים לדעת לאן לבוא", ["date", "venue"]),
    ("תכתוב עם מי ניגנתי", ["with"]),
    ("add the date and venue", ["date", "venue"]),
    ("please mention when and where", ["date", "venue"]),
])
def test_request_for_a_detail_is_recognized(reason, details):
    assert missing_details(reason) == details


@pytest.mark.parametrize("reason", [
    "זה בבארבי ביום חמישי, תכניס את זה",        # הפרט כבר בפנים
    "זה בבארבי, תכניס את המקום לפוסט",
    "ההופעה בבארבי. תוסיף את המקום",
    "תוסיף את התאריך, יום חמישי",
    "תוסיף את המקום: בארבי",
    "תכניס את המקום, בארבי תל אביב",
    "תוסיף את המקום בארבי",
    "add the venue: Barby",
    "תוסיף הומור",
    "תפרט יותר על ההופעה",                       # QA-06: אין מילת פרט, אז זה לכותב
    "אל תוסיף תאריך",
    "לא צריך להגיד מתי ואיפה",
    "אני לא חושב שצריך לציין את המקום",
    "תוסיף בדיחה ותוריד את התאריך",
    "תכתוב בעברית במקום באנגלית",
    "תוסיף בדיחה איפה שהבס נכנס",
    "add a joke when the riff drops",
    "תוסיף את שם השיר",                          # השם כבר בנושא, והכותב מכיר אותו
])
def test_request_without_a_missing_detail_goes_to_the_writer(reason):
    assert missing_details(reason) == []


# ---------- הפרט נכנס לנושא ----------

def test_answer_becomes_a_detail_and_a_required_fact():
    song = add_detail(TOPIC, "15.1 בגאגארין", ["date", "venue"])
    assert "קטע מהחזרות להופעת הבכורה. 15.1 בגאגארין" in song
    assert required_facts(song) == [f"{WHEN}15.1 בגאגארין"]
    assert post_language(song) == "en"


def test_existing_facts_are_kept():
    song = add_detail(TOPIC + "\nחייב להופיע בפוסט: Night Shift", "Barby", ["venue"])
    assert required_facts(song) == ["Night Shift", "Barby"]


def test_artist_words_in_english_get_the_answer_too():
    """הפרט באנגלית נכנס לפוסט כמו שהוא. בלי תווית עברית באמצע"""
    song = add_detail("סוג פוסט: הופעה\nמה האמן אמר: Our first show ever\nשפת הפוסט: English", "Friday at Barby", ["date"])
    assert artist_words(song) == "Our first show ever. Friday at Barby."


def test_ready_post_gets_the_answer_at_its_end():
    song = add_detail("נושא\nפוסט מוכן מהאמן: See you at the show", "Friday", ["date"])
    assert ready_post(song) == "See you at the show Friday"


def test_bare_cover_is_no_longer_a_credit_line():
    song = add_detail(with_language(BARE, "en"), "עם דני על התופים", ["with"])
    assert credit_line(song) is None and "עם דני על התופים" in song


# ---------- הבוט שואל ----------

class Message:
    def __init__(self, text=""):
        self.text, self.sent = text, []

    async def reply_text(self, text, reply_markup=None):
        self.sent.append(text)


@pytest.fixture
def chat(monkeypatch):
    """הבוט אחרי ❌. send(טקסט) = הודעה מהאמן. מחזיר גם את ההחלטות שהגיעו לגרף"""
    decisions, context = [], SimpleNamespace(user_data={"awaiting": {"action": "reject", "run_id": "r1"}})
    question = {"text": "draft", "human_rounds": 0}
    monkeypatch.setattr(bot, "pending_question", lambda run_id: question)

    async def resume(message, run_id, decision):
        decisions.append((run_id, decision))
    monkeypatch.setattr(bot, "resume", resume)

    def send(text):
        message = Message(text)
        update = SimpleNamespace(message=message, effective_chat=SimpleNamespace(id=7))
        asyncio.run(bot.handle_followup(update, context))
        return message.sent
    return SimpleNamespace(send=send, decisions=decisions, context=context, question=question)


def test_bot_asks_for_the_detail_and_then_continues(chat):
    [asked] = chat.send(REASON)
    assert "מתי" in asked and "איפה" in asked
    assert chat.decisions == []                         # עוד לא הלך לכותב
    chat.send("15.1 בגאגארין")
    [(run_id, decision)] = chat.decisions
    assert run_id == "r1" and decision["decision"] == "detail" and decision["chat_id"] == 7
    assert decision["detail"] == "15.1 בגאגארין" and decision["missing"] == ["date", "venue"]
    assert "awaiting" not in chat.context.user_data


def test_the_answer_is_not_checked_again(chat):
    """שאלה אחת בלבד: תשובה כמו "אין תאריך" לא פותחת עוד סבב שאלות"""
    chat.send(REASON)
    chat.send("אין תאריך")
    assert len(chat.decisions) == 1


def test_regular_rejection_goes_straight_to_the_writer(chat):
    chat.send("too generic")
    [(_, decision)] = chat.decisions
    assert decision == {"decision": "rejected", "reason": "too generic", "chat_id": 7}


def test_last_rejection_is_not_followed_by_a_question(chat):
    """אין עוד גרסה אחריה, אז אין בשביל מה לשאול"""
    chat.question["human_rounds"] = bot.MAX_HUMAN_ROUNDS
    chat.send(REASON)
    assert chat.decisions[0][1]["decision"] == "rejected"


def test_note_from_the_edit_button_asks_too(chat):
    """✏️ עם הערה במקום פוסט, ואז "זו הערה": אותה דחייה, אותה שאלה"""
    chat.context.user_data = {"confirm": {"run_id": "r1", "text": REASON}}
    message = Message()

    async def nothing(*args, **kwargs):
        pass
    query = SimpleNamespace(data="confirm_note:r1", message=message, answer=nothing, edit_message_reply_markup=nothing)
    update = SimpleNamespace(callback_query=query, effective_chat=SimpleNamespace(id=next(iter(bot.ALLOWED_CHAT_IDS), 7)))
    bot.ALLOWED_CHAT_IDS.add(update.effective_chat.id)
    asyncio.run(bot.on_confirm(update, chat.context))
    assert "מתי" in message.sent[-1] and chat.decisions == []
    assert chat.context.user_data["awaiting"]["action"] == "detail"


# ---------- הגרף ----------

DETAIL = {"decision": "detail", "detail": "15.1 בגאגארין", "missing": ["date", "venue"], "chat_id": 7}


@pytest.fixture
def calls(graph, monkeypatch):  # noqa: F811
    """מה הכותב ומה המבקר קיבלו בכל סבב"""
    seen = SimpleNamespace(writer=[], critic=[])

    def writer(song, **kwargs):
        seen.writer.append({"song": song, **kwargs})
        return drafts(f"draft {len(seen.writer)}"), 0.0

    def review(song, shown, **kwargs):
        seen.critic.append({"song": song, **kwargs})
        return critique(average=5.0 - len(seen.critic)), 0.0
    monkeypatch.setattr(pipeline, "write_post_checked", writer)
    monkeypatch.setattr(pipeline, "review", review)
    return seen


def test_detail_reaches_the_writer_and_the_critic(graph, calls):  # noqa: F811
    config = start(graph, song=TOPIC)
    graph.invoke(Command(resume=DETAIL), config)
    assert waiting_for_human(graph, config)
    writer, reviewed = calls.writer[-1], calls.critic[-1]
    assert "15.1 בגאגארין" in writer["song"] and "15.1 בגאגארין" in reviewed["song"]
    assert not writer.get("rejected_by_human")           # הטקסט לא נדחה, רק חסר בו פרט
    assert writer["previous"]["versions"]
    question = graph.get_state(config).tasks[0].interrupts[0].value
    assert question["text"].startswith("draft 2")        # הגרסה החדשה, גם אם הציון שלה נמוך יותר


def test_detail_survives_another_rejection(graph, calls):  # noqa: F811
    config = start(graph, song=TOPIC)
    graph.invoke(Command(resume=DETAIL), config)
    graph.invoke(Command(resume={"decision": "rejected", "reason": "too generic"}), config)
    assert "15.1 בגאגארין" in calls.writer[-1]["song"]
    assert calls.writer[-1]["rejected_by_human"]


def test_critic_gets_what_the_artist_wrote_in_a_rejection(graph, calls):  # noqa: F811
    """31.12: האמן כתב את התאריך והמקום בדחייה, והמבקר סימן אותם כהמצאה"""
    config = start(graph, song=TOPIC)
    assert not calls.critic[0].get("notes")
    for reason in ("הופעה ב15.1 בגאגארין", "קצר יותר"):
        graph.invoke(Command(resume={"decision": "rejected", "reason": reason}), config)
    assert calls.critic[-1]["notes"] == ["הופעה ב15.1 בגאגארין", "קצר יותר"]


def test_critic_prompt_says_the_notes_are_not_invented(monkeypatch):
    sent = []

    def create(**kwargs):
        sent.append(kwargs["messages"][0]["content"])
        raise KeyError("stop here")
    monkeypatch.setattr(critic, "client", SimpleNamespace(messages=SimpleNamespace(create=create)))
    for notes in (None, ["הופעה ב15.1 בגאגארין"]):
        with pytest.raises(KeyError):
            critic.review(TOPIC, drafts(), run_id="r", artist_id="eldar", notes=notes)
    without, with_notes = sent
    assert "הופעה ב15.1 בגאגארין" in with_notes and "לא פרט מומצא" in with_notes
    assert "לא פרט מומצא" not in without                 # בלי דחייה הפרומפט לא השתנה


# ---------- הזיכרון ----------

def test_memory_does_not_learn_from_a_missing_detail(tmp_path, monkeypatch):
    """"חסר תאריך" ו-"15.1 בגאגארין" הם על הפוסט ההוא. בזיכרון הם היו הופכים ל"הימנע מהדברים האלה" """
    db = str(tmp_path / "m.db")
    monkeypatch.setattr(logger, "DB_PATH", db)
    monkeypatch.setattr(memory, "DB_PATH", db)
    monkeypatch.setattr(memory, "load_artist", lambda artist_id: {"chat_ids": [7]})
    logger.init_db()
    history = [
        {"decision": "rejected", "reason": REASON, "chat_id": 7, "original": "a"},
        {**DETAIL, "original": "b"},
        {"decision": "rejected", "reason": "too generic", "chat_id": 7, "original": "c"},
        {"decision": "approved", "text": "fine text", "chat_id": 7, "original": "fine text"},
    ]
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO runs (run_id, started_at, artist_id, song, status, result_json, human_decision) "
                     "VALUES ('r', '2026-12-31', 'eldar', 's', 'approved', ?, ?)",
                     (json.dumps({"human_history": history}), json.dumps(history[-1])))
    text, size = memory.load_memory("eldar")
    assert "too generic" in text and size == 2
    assert "חסרים" not in text and "15.1" not in text
