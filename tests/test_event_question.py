"""אירוע עתידי דרך הבוט: שאלה אחת בלבד, והתשובה מגיעה לפוסט. בלי טלגרם ובלי API."""
import asyncio
from types import SimpleNamespace

import pytest

import bot.main as bot
from core.facts import required_facts

FIRST = "קטע מהחזרות להופעת הבכורה של האלבום"


def intake(**event):
    return {"type": "behind", "slots": {"what": "חזרה"}, "missing": [], "language": None,
            "event": {"venue": "", "date": "", **event}}


@pytest.fixture
def chat(monkeypatch):
    """מה שהבוט אמר, ומה שנשלח לסוכנים. understood: מה שסוכן הקליטה יבין מכל הודעה, לפי הסדר"""
    chat = SimpleNamespace(said=[], songs=[], understood=[], context=SimpleNamespace(user_data={}, args=[]))

    async def reply(text, **kwargs):
        chat.said.append(text)

    async def run_new(update, context, song):
        chat.songs.append(song)

    def say(handler, text):
        update = SimpleNamespace(effective_chat=SimpleNamespace(id=1), message=SimpleNamespace(text=text, reply_text=reply))
        return asyncio.run(handler(update, chat.context))

    chat.say = say
    monkeypatch.setattr(bot, "run_new", run_new)
    monkeypatch.setattr(bot, "current_artist", lambda chat_id: "eldar")
    monkeypatch.setattr(bot, "parse_message", lambda text, artist_id: chat.understood.pop(0))
    return chat


def test_the_answer_reaches_the_post(chat):
    chat.understood = [intake(), intake(venue="בארבי", date="ב-15 בינואר")]
    assert chat.say(bot.got_topic, FIRST) == bot.ASK_DETAILS
    assert "איפה האירוע? מתי?" in chat.said[0] and "/skip" in chat.said[0] and chat.songs == []
    chat.say(bot.got_details, "בבארבי ב-15 בינואר")
    assert required_facts(chat.songs[0]) == ["בארבי", "מתי: ב-15 בינואר"]


def test_only_one_question_even_if_the_date_is_still_missing(chat):
    chat.understood = [intake(), intake(venue="בארבי")]
    chat.say(bot.got_topic, FIRST)
    chat.say(bot.got_details, "בבארבי, עוד לא יודע מתי")
    assert len(chat.said) == 1 and required_facts(chat.songs[0]) == ["בארבי"]


def test_skip_continues_without_the_details(chat):
    chat.understood = [intake()]
    chat.say(bot.got_topic, FIRST)
    chat.say(bot.skip_details, "/skip")
    assert FIRST in chat.songs[0] and required_facts(chat.songs[0]) == []


def test_nothing_missing_means_no_question(chat):
    chat.understood = [intake(venue="בארבי", date="ביום חמישי")]
    chat.say(bot.got_topic, FIRST)
    assert chat.said == [] and len(chat.songs) == 1


# ---------- הלוג: מה סוכן הקליטה מילא ----------
# 31.12, הרצה 2e148b51e48d: בלוג היה רק "type=behind missing=[]", ולא היה אפשר לדעת מה מילא את what

def intake_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("Intake")]


def test_the_log_says_which_slots_were_filled(chat, caplog):
    caplog.set_level("INFO", logger="bot")
    chat.understood = [intake(venue="בארבי"), intake(venue="בארבי", date="ב-15 בינואר")]
    chat.say(bot.got_topic, FIRST)
    chat.say(bot.got_details, "ב-15 בינואר")
    assert intake_lines(caplog) == [
        "Intake: type=behind slots=['what'] missing=[] event=['venue'] event_missing=['date']",
        "Intake after answer: type=behind slots=['what'] missing=[] event=['venue', 'date'] event_missing=[]",
    ]


def test_no_event_is_not_the_same_as_an_empty_event(chat, caplog):
    """None = המודל לא ראה אירוע. [] = ראה אירוע, ולא מצא עליו כלום"""
    caplog.set_level("INFO", logger="bot")
    chat.understood = [{**intake(), "event": None}, intake()]
    chat.say(bot.got_topic, FIRST)
    chat.say(bot.got_topic, FIRST)
    without, empty = intake_lines(caplog)
    assert "event=None event_missing=[]" in without
    assert "event=[] event_missing=['venue', 'date']" in empty


def test_the_log_has_names_and_not_what_the_artist_wrote(chat, caplog):
    """הלוג נקרא גם על ידי מי שמתפעל את השרת. התוכן עצמו כבר שמור ב-DB, בנושא של ההרצה"""
    caplog.set_level("INFO", logger="bot")
    chat.understood = [intake(venue="בארבי", date="ביום חמישי")]
    chat.say(bot.got_topic, FIRST)
    line, = intake_lines(caplog)
    assert not any(value in line for value in ("חזרה", "בארבי", "ביום חמישי", FIRST))
