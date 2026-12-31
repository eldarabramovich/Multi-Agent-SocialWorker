"""מיזוג ממחשב שני מעביר גם את החיבורים לטלגרם: מאז 31.12 הם ב-DB, ולא עוברים דרך git."""
import sqlite3
from contextlib import closing

from core import logger
from core.artists import save_link
from scripts import merge_db


def linked(path, *links):
    with closing(sqlite3.connect(path)) as conn, conn:
        for artist, chat in links:
            save_link(conn, artist, chat)


def test_links_are_merged_and_mine_win(tmp_path, monkeypatch):
    mine, other = tmp_path / "mine.db", tmp_path / "other.db"
    for path in (other, mine):
        monkeypatch.setattr(logger, "DB_PATH", str(path))
        monkeypatch.setattr(merge_db, "DB_PATH", str(path))
        logger.init_db()
    linked(mine, ("noa", 1))
    linked(other, ("dan", 1), ("dan", 2))
    assert merge_db.merge_main(other)["chats"] == 1
    with closing(sqlite3.connect(mine)) as conn:
        assert dict(conn.execute("SELECT chat_id, artist_id FROM chats")) == {1: "noa", 2: "dan"}


def test_other_computer_without_links_is_fine(tmp_path, monkeypatch):
    mine, other = tmp_path / "mine.db", tmp_path / "other.db"
    for path in (other, mine):
        monkeypatch.setattr(logger, "DB_PATH", str(path))
        monkeypatch.setattr(merge_db, "DB_PATH", str(path))
        logger.init_db()
    assert merge_db.merge_main(other)["chats"] == 0
