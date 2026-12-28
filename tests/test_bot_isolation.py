"""אמן רואה ומשנה רק את מה ששלו. המפעיל רואה הכול. בלי טלגרם ובלי API."""
import asyncio
import json
import sqlite3
from types import SimpleNamespace

import pytest

import bot.main as bot
import core.logger as logger
import core.publisher as publisher

ADMIN, URI = 1, 2


@pytest.fixture
def system(tmp_path, monkeypatch):
    db = str(tmp_path / "test.db")
    monkeypatch.setattr(logger, "DB_PATH", db)
    monkeypatch.setattr(publisher, "DB_PATH", db)
    logger.init_db()
    monkeypatch.setattr(bot, "ADMIN_CHAT_ID", ADMIN)
    monkeypatch.setattr(bot, "artist_for_chat", {ADMIN: "eldar", URI: "bason"}.get)
    monkeypatch.setattr(bot, "pending_question", lambda run_id: {"run": run_id})
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"x")
    with sqlite3.connect(db) as conn:
        for artist in ("eldar", "bason"):
            for status, decision in (("approved", None), ("running", None), ("approved", {"decision": "approved"})):
                run_id = f"{artist}-{status}{'-decided' if decision else ''}"
                conn.execute("INSERT INTO runs (run_id, started_at, artist_id, song, status, human_decision) VALUES (?,?,?,?,?,?)",
                             (run_id, "2026-12-28T10:00:00", artist, "song", status, json.dumps(decision) if decision else None))
        for post_id, artist in ((1, "eldar"), (2, "bason")):
            conn.execute("INSERT INTO posts (id, created_at, media_type, media_path, caption, account, scheduled_at, "
                         "status, artist_id) VALUES (?,?,?,?,?,?,?,?,?)",
                         (post_id, "2026-12-28T10:00:00", "REELS", str(media), f"caption of {artist}", artist,
                          "2026-12-30T10:00:00", "scheduled", artist))
    return db


def send(handler, chat_id, *args):
    """מריץ פקודה כמו שהצ'אט הזה שלח אותה, ומחזיר את כל התשובות כטקסט אחד"""
    replies = []

    async def reply_text(text, **_):
        replies.append(text)

    async def send_question(_message, run_id, _question):
        replies.append(run_id)

    original, bot.send_question = bot.send_question, send_question
    try:
        update = SimpleNamespace(effective_chat=SimpleNamespace(id=chat_id), message=SimpleNamespace(reply_text=reply_text))
        asyncio.run(handler(update, SimpleNamespace(args=list(args), user_data={})))
    finally:
        bot.send_question = original
    return "\n".join(replies)


def value(db, query):
    with sqlite3.connect(db) as conn:
        return conn.execute(query).fetchone()[0]


def test_pending_shows_only_my_posts(system):
    assert send(bot.pending, URI) == "bason-approved"
    assert set(send(bot.pending, ADMIN).split()) == {"bason-approved", "eldar-approved"}


def test_scheduled_shows_only_my_posts(system):
    mine = send(bot.scheduled, URI)
    assert "caption of bason" in mine and "caption of eldar" not in mine
    assert "caption of eldar" in send(bot.scheduled, ADMIN)


@pytest.mark.parametrize("handler, mine, other, query", [
    (bot.unschedule, "2", "1", "SELECT status = 'cancelled' FROM posts WHERE id = 1"),
    (bot.close, "bason-running", "eldar-running", "SELECT status = 'stopped' FROM runs WHERE run_id = 'eldar-running'"),
    (bot.forget, "bason-approved-decided", "eldar-approved-decided",
     "SELECT human_decision LIKE '%excluded%' FROM runs WHERE run_id = 'eldar-approved-decided'"),
])
def test_cannot_change_what_belongs_to_another_artist(system, handler, mine, other, query):
    assert "לא מצאתי" in send(handler, URI, other)   # אותה תשובה כמו למזהה שלא קיים: לא מגלים שהוא קיים
    assert not value(system, query)
    assert "לא מצאתי" not in send(handler, URI, mine)
    assert "לא מצאתי" not in send(handler, ADMIN, other)
    assert value(system, query)
