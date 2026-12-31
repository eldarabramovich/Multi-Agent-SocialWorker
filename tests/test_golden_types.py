"""הבודק של סט סוגי הפוסטים. בודק טועה = מספר שגוי, אז גם לו יש טסטים. בלי API."""
import pytest

from core.post_types import load_catalog
from scripts import golden_types as gt

CASES = gt.load_cases()
LIVE = {"type": "live", "message": "מופיע ביום חמישי ב-Barby", "must_mention": [["barby"], ["thursday"]]}


def problems(text, hashtags=(), case=LIVE, language="en"):
    return gt.check(case, text, list(hashtags), rules={}, language=language)


def test_every_type_except_cover_is_covered():
    # סוג חדש בקטלוג בלי מקרה בסט מפיל את הטסט: ככה הסט לא נשאר מאחור
    assert {c["type"] for c in CASES} == set(load_catalog()) - {"cover"}


def test_an_artist_can_have_a_set_of_their_own():
    """הסט הכללי הוא על בס ובאנגלית, ולא אומר כלום על זמרת בעברית (31.12)"""
    lia = gt.load_cases("synthetic_singer_tg")
    assert lia != CASES and {c["type"] for c in lia} == set(load_catalog()) - {"cover"}
    assert not [c for c in lia if "בס" in c["message"].split()]
    assert gt.load_cases("eldar") == CASES


def test_good_post_passes():
    assert problems("Thursday night at Barby with the band.", ["#livemusic"]) == []


@pytest.mark.parametrize("text, tags, expected", [
    ("Playing with the band soon.", [], ["missing:barby", "missing:thursday"]),
    ("Thursday at Barby, bass cover.", [], ["called_cover"]),
    ("Thursday at Barby.", ["#basscover"], ["hashtag_not_cover:#basscover"]),
    ("יום חמישי בבארבי Barby Thursday עם כל הלהקה", [], ["language:English"]),
])
def test_each_failure_is_caught(text, tags, expected):
    assert problems(text, tags) == expected


def test_instruction_to_the_bot_is_not_a_post():
    case = {"type": "other", "message": "", "must_mention": []}
    assert problems("Post about my new bass, just got it today.", case=case) == ["echoed_request"]
    assert problems("New bass day. First post about it soon.", case=case) == []


def test_topic_is_built_like_in_the_bot():
    topic, language = gt.topic_for_case({**LIVE, "language": "he"}, "eldar")
    assert topic.startswith("סוג פוסט: הופעה\n") and LIVE["message"] in topic
    assert language == "he" and topic.endswith("Hebrew")
