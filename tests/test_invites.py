"""קישור הזמנה לטלגרם: חד-פעמי, עם תוקף, ומחבר את ה-chat_id לאמן בלי לגעת בקבצים ביד."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import core.artists as artists
from core import invites


@pytest.fixture
def system(tmp_path, monkeypatch):
    """שני אמנים בתיקייה זמנית, ו-DB זמני"""
    monkeypatch.setattr(artists, "ARTISTS_DIR", tmp_path / "artists")
    monkeypatch.setattr(invites, "DB_PATH", tmp_path / "test.db")
    for name in ("noa", "dan"):
        folder = tmp_path / "artists" / name
        folder.mkdir(parents=True)
        (folder / "artist.json").write_text(json.dumps({"name": name, "chat_ids": []}), encoding="utf-8")
        (folder / "profile.md").write_text("# קול", encoding="utf-8")
    artists.load_artist.cache_clear()
    yield tmp_path
    artists.load_artist.cache_clear()


def test_invite_links_the_chat_without_a_restart(system):
    assert artists.artist_for_chat(111) is None      # ממלא את ה-cache לפני החיבור
    code = invites.create_invite("noa")
    assert invites.redeem_invite(code, 111) == "noa"
    assert artists.artist_for_chat(111) == "noa"


def test_invite_works_only_once(system):
    code = invites.create_invite("noa")
    invites.redeem_invite(code, 111)
    with pytest.raises(invites.InviteError):
        invites.redeem_invite(code, 222)
    assert artists.artist_for_chat(222) is None


def test_expired_and_unknown_codes_are_rejected(system):
    old = datetime.now(timezone.utc) - timedelta(days=invites.VALID_DAYS, minutes=1)
    for code in (invites.create_invite("noa", now=old), "not-a-code", ""):
        with pytest.raises(invites.InviteError):
            invites.redeem_invite(code, 111)


def test_chat_of_another_artist_is_refused_and_the_code_survives(system):
    # אלדר לוחץ בטעות על הקישור של נועה: הוא לא עובר אליה, והקישור עדיין טוב בשבילה
    artists.link_chat("dan", 111)
    code = invites.create_invite("noa")
    with pytest.raises(invites.InviteError):
        invites.redeem_invite(code, 111)
    assert artists.artist_for_chat(111) == "dan"
    assert invites.redeem_invite(code, 222) == "noa"


def test_invite_for_a_missing_artist_fails(system):
    with pytest.raises(artists.ArtistError):
        invites.create_invite("nobody")


def test_the_code_itself_is_not_stored(system):
    code = invites.create_invite("noa")
    conn = sqlite3.connect(system / "test.db")
    rows = conn.execute("SELECT * FROM invites").fetchall()
    conn.close()
    assert rows and code not in str(rows)


def test_link_fits_telegram_limits(system):
    code = invites.create_invite("noa")
    assert len(code) <= 64 and all(c.isalnum() or c in "-_" for c in code)
    assert invites.invite_link("MyBot", code) == f"https://t.me/MyBot?start={code}"


def test_link_chat_keeps_the_rest_of_the_config(system):
    artists.link_chat("noa", 111)
    artists.link_chat("noa", 111)      # פעמיים = פעם אחת
    config = json.loads((system / "artists" / "noa" / "artist.json").read_text(encoding="utf-8"))
    assert config == {"name": "noa", "chat_ids": [111]}


# ---------- chat_id ב-.env: הריפו ציבורי, אז ב-artist.json נשמר רק שם המשתנה ----------

@pytest.fixture
def private_artist(system, monkeypatch):
    path = artists.ARTISTS_DIR / "private" / "artist.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"name": "P", "chat_ids": [], "chat_env": "TEST_CHAT_ID"}), encoding="utf-8")
    (path.parent / "profile.md").write_text("p", encoding="utf-8")
    monkeypatch.setenv("TEST_CHAT_ID", "777, 778")
    artists.load_artist.cache_clear()
    yield path
    artists.load_artist.cache_clear()


def test_chat_id_comes_from_env(private_artist):
    assert artists.artist_for_chat(777) == "private"
    assert {777, 778} <= artists.linked_chats()
    assert "777" not in private_artist.read_text(encoding="utf-8")


def test_linking_a_chat_that_is_in_env_does_not_write_it_to_the_file(private_artist):
    artists.link_chat("private", 777)
    assert json.loads(private_artist.read_text(encoding="utf-8"))["chat_ids"] == []


def test_missing_env_leaves_the_artist_unlinked_and_reports_it(private_artist, monkeypatch):
    """מחשב שני שעוד לא העתיקו אליו את הערך: הבוט עולה, ואומר מה חסר"""
    monkeypatch.delenv("TEST_CHAT_ID")
    artists.load_artist.cache_clear()
    assert artists.artist_for_chat(777) is None
    assert artists.missing_chat_env() == {"private": "TEST_CHAT_ID"}


def test_bad_value_in_env_is_a_clear_error_without_the_value(private_artist, monkeypatch):
    monkeypatch.setenv("TEST_CHAT_ID", "my-secret")
    artists.load_artist.cache_clear()
    with pytest.raises(artists.ArtistError, match="TEST_CHAT_ID") as error:
        artists.load_artist("private")
    assert "my-secret" not in str(error.value)
