"""קליטת הודעה, בלי לקרוא ל-API: client מזויף שמחזיר תשובה קבועה.

Dependency injection: parse_message מקבל client כפרמטר. בבוט הוא האמיתי,
בטסט הוא מזויף. ככה לא צריך monkeypatch על anthropic, ולא יוצא כסף.
"""
import json
from types import SimpleNamespace

import pytest

from agents import intake


class FakeClient:
    """מתנהג כמו anthropic.Anthropic: client.messages.create(...) מחזיר תשובה"""
    def __init__(self, answer):
        self.answer = answer
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer, ensure_ascii=False)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn")


@pytest.fixture(autouse=True)
def no_db(monkeypatch):
    # log_call כותב ל-SQLite. בטסט לא רוצים לגעת במסד האמיתי
    monkeypatch.setattr(intake, "log_call", lambda *a, **k: (0.0, None))
    monkeypatch.setattr(intake, "load_artist", lambda artist_id: {"role": "player"})


BASSIST = {"role": "player", "instrument": "bass"}
JAM = "אני עושה ג'אם על טראק רנדומלי ומשתמש בטכניקת סלאפ"


def test_jam_message_needs_no_question():
    # ההודעה שנחסמה ב-23.12: יש בה "מה עשית", שזו משבצת החובה היחידה של ג'אם.
    # הצורה האמיתית מהמודל: רשימה של {name, value}
    fake = FakeClient({"type": "jam", "slots": [{"name": "what", "value": "ג'אם על טראק רנדומלי"},
                                                {"name": "technique", "value": "סלאפ"}]})
    result = intake.parse_message(JAM, "eldar", client=fake)
    assert result == {"type": "jam",
                      "slots": {"what": "ג'אם על טראק רנדומלי", "technique": "סלאפ"},
                      "missing": [], "language": None, "event": None}


def test_live_without_date_reports_missing():
    fake = FakeClient({"type": "live", "slots": {"venue": "הבארבי"}})
    assert intake.parse_message("מופיע בבארבי", "eldar", client=fake)["missing"] == ["date"]


def test_code_drops_slots_of_another_type():
    # המודל החזיר venue על ג'אם. הסכמה מאפשרת את זה (כל המשבצות של כל הסוגים), אז הקוד מסנן
    fake = FakeClient({"type": "jam", "slots": {"what": "ג'אם בסלאפ", "venue": "בבית"}})
    assert intake.parse_message("ג'אם בסלאפ בבית", "eldar", client=fake)["slots"] == {"what": "ג'אם בסלאפ"}


@pytest.mark.parametrize("value", ["ג'אם", "ג'אם!", "JAM", "קאבר", "תרגול"])
def test_type_word_alone_is_not_a_detail(value):
    # רגרסיה: "ג'אם" לבד מילא את what בהרצה אחת מתוך שתיים, ואז הבוט לא שאל כלום
    fake = FakeClient({"type": "jam", "slots": [{"name": "what", "value": value}]})
    assert intake.parse_message(value, "eldar", client=fake)["missing"] == ["what"]


@pytest.mark.parametrize("value", ["פוסט", "new post"])
def test_generic_post_word_is_not_about(value):
    fake = FakeClient({"type": "other", "slots": [{"name": "about", "value": value}]})
    assert intake.parse_message(value, "eldar", client=fake)["missing"] == ["about"]


def test_description_with_type_word_is_kept():
    # רק המילה לבדה נזרקת. "ג'אם על טראק רנדומלי" הוא תיאור אמיתי
    fake = FakeClient({"type": "jam", "slots": [{"name": "what", "value": "ג'אם על טראק רנדומלי"}]})
    assert intake.parse_message("x", "eldar", client=fake)["missing"] == []


def test_duplicate_slot_keeps_first():
    fake = FakeClient({"type": "jam", "slots": [{"name": "what", "value": "ג'אם בסלאפ"},
                                                {"name": "what", "value": "משהו אחר"}]})
    assert intake.parse_message("ג'אם בסלאפ", "eldar", client=fake)["slots"] == {"what": "ג'אם בסלאפ"}


def test_empty_values_count_as_missing():
    fake = FakeClient({"type": "cover", "slots": {"song": "Pull Me Under", "original_artist": "  "}})
    assert intake.parse_message("קאבר", "eldar", client=fake)["missing"] == ["original_artist"]


@pytest.mark.parametrize("answer", ["not json", {"type": "podcast", "slots": {}}, {"slots": {}}])
def test_bad_answer_returns_none(answer):
    # None = הבוט חוזר להתנהגות הישנה, ולא קורס מול האמן
    assert intake.parse_message("משהו", "eldar", client=FakeClient(answer)) is None


def test_question_text_asks_all_missing_in_one_message():
    result = {"type": "live", "slots": {}, "missing": ["venue", "date"]}
    assert intake.question_text(result) == "איפה ההופעה? מתי?"


def test_question_text_none_when_nothing_missing_or_failed():
    assert intake.question_text({"type": "jam", "slots": {"what": "x"}, "missing": []}) is None
    assert intake.question_text(None) is None   # הסוכן נכשל: הבוט מחליט לבד


def test_question_text_plain_question_for_any_role():
    # למשבצת בלי ניסוח לפי תפקיד, כל תפקיד מקבל את אותה שאלה
    result = {"type": "jam", "slots": {}, "missing": ["what"]}
    assert intake.question_text(result, "singer") == "מה עשית?"


def test_build_topic_cover_feeds_credit_line():
    # הבאג מ-24.12: "קאבר לtesseract" ואז "Exile" יצא פוסט "Exile." בלבד
    from core.rules import credit_line
    result = {"type": "cover", "slots": {"song": "Exile", "original_artist": "TesseracT"}, "missing": []}
    topic = intake.build_topic(result, "קאבר לtesseract\nExile", BASSIST)
    assert topic == "קאבר בס ל-Exile של TesseracT"
    assert credit_line(topic) == "Exile by TesseracT bass cover."


def test_build_topic_cover_with_twist_is_a_detail():
    from core.rules import DETAIL_MARK, has_detail
    result = {"type": "cover", "slots": {"song": "Exile", "original_artist": "TesseracT",
                                         "twist": "דרופ A במקום B"}, "missing": []}
    topic = intake.build_topic(result, "x", BASSIST)
    assert topic.splitlines()[0] == "קאבר בס ל-Exile של TesseracT"
    assert has_detail(topic) and f"{DETAIL_MARK}: דרופ A במקום B" in topic


def test_build_topic_other_types_name_the_type():
    # הכותב רואה "ג'אם", ולכן לא אמור לכתוב #basscover
    from core.rules import DETAIL_MARK
    result = {"type": "jam", "slots": {"what": "ג'אם"}, "missing": []}
    topic = intake.build_topic(result, "ג'אם בסלאפ ")
    assert topic == f"סוג פוסט: ג'אם / תרגול\n{DETAIL_MARK}: ג'אם בסלאפ"


def test_build_topic_cover_without_artist_falls_back_to_message():
    from core.rules import credit_line
    result = {"type": "cover", "slots": {"song": "Exile"}, "missing": ["original_artist"]}
    topic = intake.build_topic(result, "קאבר ל-Exile")
    assert topic.startswith("סוג פוסט: קאבר") and credit_line(topic) is None


@pytest.mark.parametrize("answer_language, expected", [("he", "he"), ("en", "en"), ("none", None), (None, None)])
def test_explicit_language_request(answer_language, expected):
    answer = {"type": "live", "slots": [{"name": "venue", "value": "גריי"}, {"name": "date", "value": "הלילה"}]}
    if answer_language is not None:
        answer["language"] = answer_language
    assert intake.parse_message("הופעה הלילה בגריי, בעברית", "eldar", client=FakeClient(answer))["language"] == expected


def test_request_uses_schema_from_catalog():
    fake = FakeClient({"type": "jam", "slots": {"what": "x"}})
    intake.parse_message(JAM, "eldar", client=fake)
    schema = fake.calls[0]["output_config"]["format"]["schema"]
    assert set(schema["properties"]["type"]["enum"]) == {"cover", "release", "live", "jam", "behind", "other"}
    # רגרסיה ל-400 "Schema is too complex": משבצות כרשימה של זוגות, לא אובייקט עם שדות רשות
    item = schema["properties"]["slots"]["items"]
    assert item["required"] == ["name", "value"]
    assert {"venue", "technique", "song"} <= set(item["properties"]["name"]["enum"])
    # השאלות בפרומפט מנוסחות לפי התפקיד של האמן (player)
    assert "מה עשית אחרת בחלק שלך?" in fake.calls[0]["system"]

# ---------- אירוע עתידי, בכל סוג פוסט ----------
# 31.12, PROD: "קטע מהחזרות להופעת הבכורה" הוא behind, ושם אין מקום ותאריך, אז הבוט לא שאל

REHEARSAL = "קטע מהחזרות להופעת הבכורה של האלבום"


def parse_event(post="behind", slots=None, **event):
    answer = {"type": post, "slots": slots or {"what": "חזרה"},
              "event": {"status": "upcoming", "venue": "", "date": "", **event}}
    return intake.parse_message(REHEARSAL, "eldar", client=FakeClient(answer))


@pytest.mark.parametrize("event, question", [
    ({}, "איפה האירוע? מתי?"),
    ({"date": "ביום חמישי"}, "איפה האירוע?"),
    ({"venue": "בארבי"}, "מתי האירוע?"),
    ({"venue": "בארבי", "date": "ביום חמישי"}, None),
    ({"status": "past"}, None),
    ({"status": "none"}, None),
])
def test_upcoming_event_is_asked_about_in_any_type(event, question):
    assert intake.question_text(parse_event(**event)) == question


def test_live_post_is_not_asked_twice():
    result = parse_event("live", {"venue": "בארבי"})
    assert result["event"] is None and intake.question_text(result) == "מתי?"


def test_missing_slot_and_event_are_one_question():
    result = parse_event("release", {"about": "אלבום"}, date="ביום חמישי")
    assert intake.question_text(result) == "איך קוראים לשיר? איפה האירוע?"


@pytest.mark.parametrize("event", [None, "upcoming", {"status": "soon"}, {"status": "upcoming", "venue": None}])
def test_odd_event_answer_does_not_break_the_intake(event):
    answer = {"type": "behind", "slots": {"what": "חזרה"}, "event": event}
    result = intake.parse_message(REHEARSAL, "eldar", client=FakeClient(answer))
    assert result["type"] == "behind" and result["missing"] == []


def test_the_answer_must_appear_in_the_post():
    from core.facts import required_facts
    topic = intake.build_topic(parse_event(venue="בארבי", date="ביום חמישי"), REHEARSAL)
    assert required_facts(topic) == ["בארבי", "מתי: ביום חמישי"]


def test_skipped_question_adds_no_fact():
    from core.facts import required_facts
    assert required_facts(intake.build_topic(parse_event(), REHEARSAL)) == []


def test_release_date_and_event_date_both_stay():
    from core.facts import required_facts
    result = parse_event("release", {"title": "Night Shift", "date": "ביום שישי"}, venue="בארבי", date="ב-12.2")
    assert required_facts(intake.build_topic(result, "x")) == ["Night Shift", "מתי: ביום שישי", "בארבי", "מתי: ב-12.2"]


@pytest.mark.parametrize("venue, date, detail", [
    ("זאפה", "ביום חמישי", "לקראת האירוע: זאפה, ביום חמישי"),
    ("Zappa", "January 12", "Next show: Zappa, January 12"),      # באנגלית זה נכנס לפוסט כמו שהוא
])
def test_cover_keeps_the_event(venue, date, detail):
    # נושא של קאבר לא כולל את ההודעה המקורית, אז בלי זה האירוע נעלם
    from core.facts import required_facts
    from core.rules import credit_line
    result = parse_event("cover", {"song": "Schism", "original_artist": "Tool"}, venue=venue, date=date)
    topic = intake.build_topic(result, "x", BASSIST)
    assert topic.splitlines()[0] == "קאבר בס ל-Schism של Tool"
    assert detail in topic and required_facts(topic) == [venue, f"מתי: {date}"]
    assert credit_line(topic) is None


def test_schema_asks_for_the_event():
    fake = FakeClient({"type": "jam", "slots": {"what": "x"}})
    intake.parse_message(JAM, "eldar", client=fake)
    schema = fake.calls[0]["output_config"]["format"]["schema"]
    assert "event" in schema["required"]
    assert schema["properties"]["event"]["required"] == ["status", "venue", "date"]
