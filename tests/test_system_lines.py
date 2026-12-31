"""שורות מערכת בנושא ("שפת הפוסט: English") לא נכנסות לטקסט של הפוסט. בלי טלגרם ובלי API.

31.12: ב-/practice, אחרי "📝 זה הפוסט", הפוסט שהאמן כתב יצא עם "שפת הפוסט: English" בסופו.
"""
import asyncio
from types import SimpleNamespace

import pytest

import bot.main as bot
from agents import copywriter
from core import rules
from core.facts import FACTS_MARK
from core.rules import DETAIL_MARK, LANG_MARK, READY_MARK, TYPE_MARK

COVER = "קאבר בס ל-Exile של TesseracT"
POST = "A balance of rhythm and melody.\nThis one stayed with me."
META = f"{FACTS_MARK} Gagarin | מתי: Friday\n{LANG_MARK} English"


def written(song, monkeypatch):
    """מה שיוצא מהכותב, כשהמודל מחזיר טקסט אחר"""
    def fake(song, **kwargs):
        return {"versions": [{"style": s, "text": "model text"} for s in ("a", "b", "c")], "hashtags": []}, 0.0
    monkeypatch.setattr(copywriter, "write_post", fake)
    drafts, _ = copywriter.write_post_checked(song, artist_id="eldar")
    return {v["text"] for v in drafts["versions"]}


def test_practice_ready_post_is_exactly_what_the_artist_wrote(monkeypatch):
    """המקרה עצמו, דרך הבוט: לחיצה על "זה הפוסט", הנושא שהוא בונה, והטקסט שיוצא"""
    songs = []

    def stream(song, artist_id):
        songs.append(song)
        yield "waiting", {"run_id": "r1", "question": {}}

    async def nothing(*args, **kwargs):
        pass
    monkeypatch.setattr(bot, "stream_pipeline", stream)
    monkeypatch.setattr(bot, "show_outcome", nothing)
    monkeypatch.setattr(bot, "artist_for_chat", lambda chat_id: "eldar")
    monkeypatch.setattr(bot, "ALLOWED_CHAT_IDS", {7})
    monkeypatch.setattr(bot, "PRACTICE_RUNS", set())
    query = SimpleNamespace(data="practice:as_post", answer=nothing, edit_message_reply_markup=nothing,
                            message=SimpleNamespace(reply_text=nothing))
    update = SimpleNamespace(callback_query=query, effective_chat=SimpleNamespace(id=7))
    context = SimpleNamespace(user_data={"practice_topic": COVER, "practice_answer": POST})
    asyncio.run(bot.on_practice_answer_kind(update, context))

    [song] = songs
    assert f"{LANG_MARK} English" in song            # השורה עצמה נחוצה: הכותב צריך לדעת את השפה
    assert written(song, monkeypatch) == {POST}


@pytest.mark.parametrize("song, expected", [
    (f"{COVER}\n{READY_MARK} {POST}\n{META}", POST),
    (f"{TYPE_MARK} הופעה\n{DETAIL_MARK}: Our first show ever\n{META}", "Our first show ever."),
    (f"{COVER}\n{META}", "Exile by TesseracT bass cover."),
], ids=["ready_post", "artist_words", "credit_line"])
def test_no_system_line_in_text_that_skips_the_model(song, expected, monkeypatch):
    """שלושת המסלולים שבהם הטקסט לא מהמודל, ולכן גם לא נבדק מול הכללים"""
    [text] = written(song, monkeypatch)
    assert text == expected
    marks = [value for name, value in vars(rules).items() if name.endswith("_MARK")]
    assert len(marks) >= 7 and not [m for m in marks if m in text]
