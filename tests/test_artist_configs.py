"""כל אמן אמיתי ב-data/artists מוכן לבוט: סגנונות, שפה, תפקיד ונושאי אימון שמתאימים לו. בלי API."""
import json

import pytest

import bot.main as bot
from core.artists import ARTISTS_DIR, SUPPORTED_LANGUAGES, list_artists, load_artist, questions_for, styles_for
from core.covers import cover_kind


@pytest.mark.parametrize("artist_id", list_artists())
def test_artist_is_ready_for_the_bot(artist_id):
    artist = load_artist(artist_id)
    assert artist.get("role") in ("singer", "player", "producer")
    assert artist["language"]["default"] in SUPPORTED_LANGUAGES
    assert len(styles_for(artist_id)) == 3
    questions = questions_for(artist_id)
    texts = bot.practice_topics(artist_id) + questions["practice"] + [questions["detail"]]
    if cover_kind(artist) != "בס":
        assert not [t for t in texts if {"בס", "הבס", "בבס"} & set(t.split())]


def test_bason_trains_on_his_own_songs_in_hebrew():
    """ראפר ששר חומר מקורי: בלי נושאי הקאברים של ברירת המחדל, ובלי השאלות הכלליות"""
    bason = load_artist("bason")
    assert (bason["role"], bason["language"]["default"]) == ("singer", "he")
    topics = bot.practice_topics("bason")
    assert not [t for t in topics if "קאבר" in t]
    assert any("אין דרך חזרה" in t for t in topics)
    assert bason["practice_questions"] and bason["styles"]


@pytest.mark.parametrize("topic", bot.practice_topics("bason"))
def test_song_names_in_topics_come_from_the_profile(topic):
    for name in topic.split('"')[1::2]:
        assert name in load_artist("bason")["profile"]


@pytest.mark.parametrize("artist_id", list_artists())
def test_no_chat_id_in_the_public_repo(artist_id):
    """chat_id הוא מזהה אישי, והריפו ציבורי. הוא נשמר ב-bandmate.db (ADR 0007) או ב-.env"""
    config = json.loads((ARTISTS_DIR / artist_id / "artist.json").read_text(encoding="utf-8"))
    assert config.get("chat_ids", []) == []
