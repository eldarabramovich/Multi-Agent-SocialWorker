"""כללים שתלויים בסוג הפוסט: #basscover רק בקאבר.

הבאג מ-25.12: "1000 עוקבים! תודה לכל מי שעוקב" יצא עם #basscover,
כי הכותב למד מכל הפוסטים הקודמים, שכולם היו קאברים.
"""
import pytest

from agents.intake import build_topic
from core.rules import check_text, is_cover_topic, violations


def topic(post_type, slots, text="x"):
    return build_topic({"type": post_type, "slots": slots, "missing": []}, text)


def test_cover_topic_is_cover():
    assert is_cover_topic(topic("cover", {"song": "Exile", "original_artist": "TesseracT"}))


@pytest.mark.parametrize("post_type", ["jam", "live", "release", "behind", "other"])
def test_other_types_are_not_cover(post_type):
    assert not is_cover_topic(topic(post_type, {}))


def test_topic_without_type_counts_as_cover():
    # נושאי אימון ופורמט ישן: לא אוכפים, כמו לפני השינוי
    assert is_cover_topic("קאבר בס ל-Nightmare של Avenged Sevenfold")


def test_cover_hashtag_on_non_cover_is_a_violation():
    problems = check_text("1000 followers! Thank you", ["#basscover", "#bassist"], {}, detail=True, cover=False)
    assert problems == ["hashtag_not_cover:#basscover"]


def test_cover_hashtag_on_cover_is_fine():
    assert check_text("Exile by TesseracT bass cover.", ["#basscover"], {}, detail=True) == []


def test_violations_pass_cover_through():
    drafts = {"versions": [{"style": "identity", "text": "1000 followers! Thank you"}],
              "hashtags": ["#BassCover"]}
    assert violations(drafts, {}, True, cover=False) == {"identity": ["hashtag_not_cover:#BassCover"]}