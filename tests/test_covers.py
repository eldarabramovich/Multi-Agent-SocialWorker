"""שורת הקרדיט לפי האמן. הבאג ממחקר הכיסוי (28.12): זמרת הייתה מקבלת "bass cover"."""
import json

import pytest

import bot.main as bot
import core.artists as artists
from agents.intake import build_topic
from agents.song_researcher import parse_topic
from core.covers import cover_prefix
from core.rules import credit_line, is_cover_topic, is_credit_line

SLOTS = {"song": "Someone Like You", "original_artist": "Adele"}


def player(instrument):
    return {"role": "player", "instrument": instrument}


@pytest.mark.parametrize("artist, ending", [
    ({"role": "singer"}, "vocal cover."),
    ({"role": "producer"}, "Adele cover."),
    ({}, "Adele cover."),                         # אמן ישן בלי role: לא מנחשים
    (player("bass"), "bass cover."),
    (player("בס"), "bass cover."),
    (player("בס 5 מיתרים"), "bass cover."),
    (player("גיטרה בס"), "bass cover."),
    (player("Bass Guitar"), "bass cover."),
    (player("גיטרה חשמלית"), "guitar cover."),
    (player("פסנתר"), "piano cover."),
    (player("drums"), "drum cover."),
    (player("תופים"), "drum cover."),
    (player("קונטרבס"), "double bass cover."),
    (player("בסון"), "Adele cover."),             # בסון הוא לא בס
    (player("גיטרה ופסנתר"), "Adele cover."),      # שני כלים: לא יודעים על מה ניגן הפעם
    (player("קלימבה"), "Adele cover."),
])
def test_credit_line_matches_the_artist(artist, ending):
    topic = build_topic({"type": "cover", "slots": SLOTS}, "x", artist)
    line = credit_line(topic)
    assert line.startswith("Someone Like You by Adele") and line.endswith(ending)
    assert ("bass" in line) == ("bass" in ending)
    # כל מי שקורא את הנושא ממשיך להבין אותו
    assert is_credit_line(line) and is_cover_topic(topic)
    assert parse_topic(topic) == ("Someone Like You", "Adele")


def test_eldar_did_not_change():
    topic = build_topic({"type": "cover", "slots": SLOTS}, "x", artists.load_artist("eldar"))
    assert topic == "קאבר בס ל-Someone Like You של Adele"
    assert credit_line(topic) == "Someone Like You by Adele bass cover."


def test_no_artist_means_no_guess():
    assert credit_line(build_topic({"type": "cover", "slots": SLOTS}, "x")) == "Someone Like You by Adele cover."


@pytest.mark.parametrize("text", [
    "קאבר לשיר של Tesseract",      # הודעה גולמית, אם סוכן הקליטה נכשל: "שיר" הוא לא שם
    "קאבר חדש של Tool",
])
def test_a_raw_message_is_not_a_credit_line(text):
    assert credit_line(text) is None


@pytest.mark.parametrize("text, expected", [
    ("Halo by Beyonce vocal cover.", True),
    ("Halo by Beyonce cover.", True),
    ("My first piano cover.", False),
    ("Halo by Beyonce vocal cover.\nOne take.", False),
])
def test_is_credit_line_for_every_kind(text, expected):
    assert is_credit_line(text) is expected


@pytest.fixture
def singer(tmp_path, monkeypatch):
    monkeypatch.setattr(artists, "ARTISTS_DIR", tmp_path)
    monkeypatch.setattr(bot, "ARTISTS_DIR", tmp_path)
    (tmp_path / "noa").mkdir()
    (tmp_path / "noa" / "artist.json").write_text(json.dumps({"name": "Noa", "role": "singer"}), encoding="utf-8")
    (tmp_path / "noa" / "profile.md").write_text("#", encoding="utf-8")
    artists.load_artist.cache_clear()
    yield "noa"
    artists.load_artist.cache_clear()


def test_default_practice_topics_fit_the_artist(singer):
    topics = bot.practice_topics(singer)
    assert len(topics) >= 10
    assert not [t for t in topics if "בס" in t.split() or "סלאפ" in t]
    assert any(t.startswith("קאבר שירה ל-") for t in topics)
    assert all(credit_line(t).endswith("vocal cover.") for t in topics if t.startswith("קאבר"))


def test_the_bot_builds_the_topic_with_the_artist(singer):
    topic = bot.topic_for({"type": "cover", "slots": SLOTS, "language": None}, "x", singer)
    assert topic.startswith(cover_prefix({"role": "singer"}))
