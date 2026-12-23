"""הכפתור "עוד פוסט אימון" מופיע רק בסוף הרצה של /practice, ולא בסוף /new.

הבאג: show_outcome הוסיף את הכפתור לכל הרצה שהסתיימה, גם לפוסט אמיתי מ-/new.
"""
import asyncio

import bot.main as bot


class FakeMessage:
    """מחליף את ההודעה של טלגרם: רק שומר מה הבוט ניסה לשלוח"""
    def __init__(self):
        self.sent = []

    async def reply_text(self, text, reply_markup=None):
        self.sent.append((text, reply_markup))


def finished(run_id):
    return {"run_id": run_id, "total_cost": 0.02,
            "summary": {"human_decision": {"decision": "approved"}}}


def outcome(run_id):
    msg = FakeMessage()
    asyncio.run(bot.show_outcome(msg, "done", finished(run_id)))
    return msg.sent[-1]


def test_practice_run_gets_practice_button(monkeypatch):
    monkeypatch.setattr(bot, "PRACTICE_RUNS", {"run-practice"})
    text, markup = outcome("run-practice")
    assert markup is not None
    assert markup.inline_keyboard[0][0].callback_data == "practice:next"


def test_new_run_has_no_practice_button(monkeypatch):
    monkeypatch.setattr(bot, "PRACTICE_RUNS", set())
    text, markup = outcome("run-new")
    assert markup is None
    assert "/new" in text