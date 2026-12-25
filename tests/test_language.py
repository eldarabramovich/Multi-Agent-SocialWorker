"""שפת הפוסט: היררכיה של ברירות מחדל, ואכיפה בקוד.

בקשה מפורשת לפוסט הזה > שפה לפי סוג פוסט > שפת האמן > בלי אכיפה.
השפה שבה נכתבה ההודעה לא משנה כלום (הבאג מ-23.12: ג'אם שנכתב בעברית יצא פוסט בעברית).
"""
import json

import pytest

import core.artists as artists
from core.rules import (
    DETAIL_MARK, LANG_MARK, artist_words, check_text, credit_line, post_language, strip_meta,
    switch_language, text_language, with_language,
)


@pytest.fixture
def artist(tmp_path, monkeypatch):
    monkeypatch.setattr(artists, "ARTISTS_DIR", tmp_path)
    artists.load_artist.cache_clear()

    def make(**config):
        d = tmp_path / "a"
        d.mkdir(exist_ok=True)
        (d / "artist.json").write_text(json.dumps(config), encoding="utf-8")
        (d / "profile.md").write_text("#", encoding="utf-8")
        artists.load_artist.cache_clear()
        return "a"
    yield make
    artists.load_artist.cache_clear()


# ---------- ההיררכיה ----------

def test_explicit_request_beats_everything(artist):
    a = artist(language={"default": "en", "by_type": {"live": "en"}})
    assert artists.language_for(a, "live", requested="he") == "he"


def test_by_type_beats_default(artist):
    a = artist(language={"default": "en", "by_type": {"live": "he"}})
    assert artists.language_for(a, "live") == "he"
    assert artists.language_for(a, "cover") == "en"


def test_no_language_config_means_no_enforcement(artist):
    # אמן בלי הגדרה (כמו לפני השינוי): None, והכותב עובד כמו קודם
    assert artists.language_for(artist(genre="pop"), "jam") is None


def test_unknown_values_are_ignored(artist):
    a = artist(language={"default": "fr"})
    assert artists.language_for(a, requested="xx") is None


# ---------- שורת השפה בנושא ----------

def test_with_language_adds_once():
    topic = with_language("קאבר בס ל-Exile של TesseracT", "en")
    assert topic.endswith(f"{LANG_MARK} English")
    assert with_language(topic, "he") == topic   # כבר נקבע: לא דורסים
    assert with_language("x", None) == "x"


def test_switch_language_replaces_the_line():
    # הכפתור 🔁: אותו נושא, רק השפה מתחלפת. with_language לבד לא היה דורס
    topic = with_language("קאבר בס ל-Exile של TesseracT", "en")
    switched = switch_language(topic, "he")
    assert post_language(switched) == "he"
    assert strip_meta(switched) == strip_meta(topic)
    assert switched.count(LANG_MARK) == 1


def test_post_language_reads_the_line():
    assert post_language(with_language("x", "he")) == "he"
    assert post_language("x") is None


def test_credit_line_still_works_with_language_line():
    # שורת השפה לא שוברת את שורת הקרדיט (BARE_COVER בודק את כל הנושא)
    topic = with_language("קאבר בס ל-Exile של TesseracT", "en")
    assert credit_line(topic) == "Exile by TesseracT bass cover."
    assert strip_meta(topic) == "קאבר בס ל-Exile של TesseracT"


def test_english_detail_is_not_copied_into_a_hebrew_post():
    topic = with_language(f"סוג פוסט: הופעה\n{DETAIL_MARK}: tonight at the Barby", "he")
    assert artist_words(topic) is None   # הכותב צריך לכתוב בעברית, לא להעתיק


def test_english_detail_still_copied_into_an_english_post():
    topic = with_language(f"סוג פוסט: ג'אם / תרגול\n{DETAIL_MARK}: slap jam on a random track", "en")
    assert artist_words(topic) == "Slap jam on a random track."


# ---------- אכיפה ----------

@pytest.mark.parametrize("text, expected", [
    ("הסלאפ נותן לכל תו התחלה חדה", "he"),
    ("Exile by TesseracT bass cover.", "en"),
    ("ג'אם על Exile של TesseracT", "he"),   # שמות באנגלית בתוך פוסט בעברית: עדיין עברית
    ("🎸🔥", None),
    ("ג'אם TesseracT", None),   # תיקו במילים (1 מול 1): לא אוכפים
])
def test_text_language(text, expected):
    assert text_language(text) == expected


def test_wrong_language_is_a_violation():
    assert check_text("הסלאפ נותן לכל תו התחלה חדה", [], {}, detail=True, language="en") == ["language:English"]
    assert check_text("The slap gives every note a sharp attack", [], {}, detail=True, language="en") == []
    assert check_text("הסלאפ נותן לכל תו התחלה חדה", [], {}, detail=True) == []   # בלי שפה: לא נבדק