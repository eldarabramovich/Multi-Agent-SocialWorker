"""פרטי חובה (שם השיר, המקום, היום) חייבים להופיע בפוסט. נבדק בקוד, גם כשהפוסט בשפה אחרת מההודעה."""
import pytest

from agents.copywriter import build_user_message
from agents.intake import build_topic
from core.facts import missing_facts, required_facts
from core.rules import (
    DETAIL_MARK, artist_words, credit_line, strip_meta, switch_language, violations, violations_feedback, with_language,
)

LIVE = {"type": "live", "slots": {"venue": "Barby", "date": "ביום חמישי", "with": "הלהקה"}}


def live_topic(language="en"):
    return with_language(build_topic(LIVE, "מופיע ביום חמישי ב-Barby עם הלהקה"), language)


# ---------- מה עובר בנושא ----------

def test_topic_carries_only_the_must_appear_slots():
    assert required_facts(live_topic()) == ["Barby", "מתי: ביום חמישי"]      # with הוא רשות


@pytest.mark.parametrize("result, message", [
    ({"type": "jam", "slots": {"what": "ג'אם על טראק"}}, "ג'אם על טראק"),     # תיאור: אי אפשר לבדוק מילה במילה
    ({"type": "live", "slots": {}}, "הופעה"),
    ({"type": "cover", "slots": {"song": "Exile", "original_artist": "TesseracT"}}, "x"),
])
def test_no_facts_means_no_extra_line(result, message):
    topic = build_topic(result, message)
    assert required_facts(topic) == []
    assert strip_meta(topic) == topic


def test_a_slot_cannot_break_the_topic_format():
    topic = build_topic({"type": "release", "slots": {"title": "Low\nTide | x"}}, "שיר")
    assert required_facts(topic) == ["Low Tide x"]


def test_language_switch_keeps_the_facts():
    # הכפתור 🔁: אותם פרטים חייבים להופיע גם בשפה השנייה
    assert required_facts(switch_language(live_topic(), "he")) == ["Barby", "מתי: ביום חמישי"]


def test_the_facts_line_is_not_the_artists_words():
    topic = build_topic({"type": "release", "slots": {"title": "Low Tide"}}, "Low Tide is out today")
    assert artist_words(topic) == "Low Tide is out today."
    assert credit_line(topic) is None


# ---------- הבדיקה ----------

@pytest.mark.parametrize("fact, text", [
    ("מתי: ביום חמישי", "Thursday night with the band"),
    ("מתי: next Friday", "מופיעים ביום שישי הקרוב"),
    ("מתי: הלילה", "Live tonight"),
    ("מתי: מחר בערב", "See you tomorrow"),
    ("מתי: היום", "The single is out now"),
    ("Low Tide", "LOW TIDE is out"),
    ("Levontin 7", "Saturday at Levontin, with the band"),
    ("בארבי", "מופיעים בבארבי הערב"),
])
def test_present(fact, text):
    assert missing_facts([fact], text) == []


@pytest.mark.parametrize("fact, text", [
    ("מתי: ביום חמישי", "Playing with the band soon"),
    ("מתי: ביום חמישי", "Playing on Friday"),
    ("Low Tide", "My new song is out"),
    ("בארבי", "מופיעים הערב עם הלהקה"),
])
def test_missing(fact, text):
    assert missing_facts([fact], text) == [fact]


@pytest.mark.parametrize("fact, text", [
    ("Barby", "מופיעים בבארבי עם הלהקה"),          # תעתיק: הקוד לא יודע שזה אותו שם
    ("בארבי", "Playing at Barby with the band"),
    ("מתי: 12.1", "Playing on January 12th"),           # אותו תאריך בצורה אחרת
    ("מתי: עוד שבועיים", "Playing in two weeks"),
    ("שני עולמות", "My new song is out on Friday"),  # שם של שיר, לא יום שני
])
def test_what_the_code_cannot_check_is_not_a_violation(fact, text):
    assert missing_facts([fact], text) == []


# ---------- החיבור לכותב ----------

def test_missing_fact_goes_to_the_fix_round_with_the_right_instruction():
    drafts = {"versions": [{"style": "a", "text": "Playing with the band."},
                           {"style": "b", "text": "Thursday at Barby."}], "hashtags": []}
    found = violations(drafts, {}, True, "en", False, required_facts(live_topic()))
    assert found == {"a": ["missing_fact:Barby", "missing_fact:מתי: ביום חמישי"]}
    assert "תוסיף" in violations_feedback(drafts, found)
    assert "תוסיף" not in violations_feedback(drafts, {"a": ["question"]})


def test_the_writer_is_told_what_must_appear():
    message = build_user_message(live_topic())
    assert "חייבים להופיע" in message and "Barby, מתי: ביום חמישי" in message
    assert "חייבים להופיע" not in build_user_message(f"סוג פוסט: ג'אם\n{DETAIL_MARK}: סלאפ")
