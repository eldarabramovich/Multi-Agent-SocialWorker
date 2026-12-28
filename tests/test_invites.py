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
