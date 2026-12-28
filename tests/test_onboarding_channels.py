"""contract test: אותן תשובות באתר ובטלגרם = אותו אמן. ההבדל היחיד המותר הוא chat_ids.

האתר נבדק דרך העמוד האמיתי (AppTest של Streamlit), אז הטסט תופס גם עמוד שנדרס בטעות (28.12).
טלגרם נבדק דרך ה-handlers האמיתיים, עם הודעות מזויפות. אין רשת.
"""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

import bot.main as bot
import bot.onboarding as tg
import core.artists as artists
from core import invites
from core import notify
from core import onboarding as ob

PAGE = Path(__file__).resolve().parent.parent / "dashboard" / "pages" / "3_Onboarding.py"
EXAMPLES = "Exile by TesseracT bass cover.\n\nThe riff in the bridge.\nSo good.\n\nDrop A, five strings."
PLAYER = {"name": "Eldar", "instagram": "@page.check", "role": "player", "instrument": "בס",
          "genre": "מטאלקור", "language": "en", "examples": EXAMPLES, "never": "epic, wow",
          "bands": "TesseracT, Spiritbox", "dislikes": "מטאפורות\nבקשות לעקוב"}
SINGER = {"name": "אורי", "instagram": "singer.check", "role": "singer",
          "genre": "היפ הופ", "language": "he", "examples": EXAMPLES, "never": "",
          "bands": "", "dislikes": ""}
ADMIN, ARTIST = 1, 500


@pytest.fixture
def system(tmp_path, monkeypatch):
    def use(name):
        folder = tmp_path / name
        folder.mkdir(exist_ok=True)
        monkeypatch.setattr(artists, "ARTISTS_DIR", folder)
        monkeypatch.setattr(ob, "ARTISTS_DIR", folder)
        artists.load_artist.cache_clear()
        return folder
    monkeypatch.setattr(invites, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(notify, "bot_username", lambda: "TestBot")
    monkeypatch.setattr(bot, "ALLOWED_CHAT_IDS", {ADMIN, ARTIST})
    monkeypatch.setattr(tg, "ADMIN_CHAT_ID", ADMIN)
    use("default")
    yield use
    artists.load_artist.cache_clear()


# ---------- האתר ----------

def web_onboard(answers):
    at = AppTest.from_file(str(PAGE), default_timeout=60).run()
    while (q := ob.next_question(at.session_state["onboarding"])) is not None:
        answer = answers[q["id"]]
        if q["kind"] == "choice":
            at.radio[0].set_value(next(o["label"] for o in q["options"] if o["value"] == answer))
        elif q["kind"] in ("examples", "lines"):
            at.text_area[0].set_value(answer)
        else:
            at.text_input[0].set_value(answer)
        next(b for b in at.button if b.label.startswith("הבא")).click().run()
        assert not at.exception and not at.error
    next(b for b in at.button if b.label == "צור אמן").click().run()
    assert not at.exception and at.success
    return at


# ---------- טלגרם ----------

class Chat:
    """שיחה מזויפת: שומרת מה הבוט שלח, ומעבירה לו הודעות ולחיצות"""
    def __init__(self, chat_id):
        self.chat_id, self.sent = chat_id, []
        self.context = SimpleNamespace(user_data={}, args=[], bot=SimpleNamespace(username="TestBot"))

    async def reply_text(self, text, reply_markup=None, **_):
        self.sent.append((text, reply_markup))

    async def _nothing(self, *args, **kwargs):
        pass

    def _update(self, text=None, data=None):
        message = SimpleNamespace(text=text, reply_text=self.reply_text)
        query = SimpleNamespace(data=data, message=message, answer=self._nothing,
                                edit_message_reply_markup=self._nothing) if data else None
        return SimpleNamespace(message=None if data else message, callback_query=query, effective_message=message,
                               effective_chat=SimpleNamespace(id=self.chat_id, type="private"))

    def send(self, handler, text=""):
        return asyncio.run(handler(self._update(text=text), self.context))

    def press(self, data):
        return asyncio.run(tg.on_button(self._update(data=data), self.context))

    @property
    def buttons(self):
        markup = self.sent[-1][1]
        return [b.callback_data for row in markup.inline_keyboard for b in row] if markup else []


def telegram_answers(chat, answers):
    chat.send(tg.onboard)
    while (q := ob.next_question(chat.context.user_data["onboarding"])) is not None:
        answer = answers[q["id"]]
        if q["kind"] == "choice":
            chat.press(f"onb:answer:{q['id']}:{answer}")
        elif not answer:
            chat.press(f"onb:skip:{q['id']}")
        else:
            chat.send(tg.on_text, answer)


def files(folder):
    (path,) = folder.glob("*/artist.json")
    config = json.loads(path.read_text(encoding="utf-8"))
    return path.parent.name, config.pop("chat_ids"), config, (path.parent / "profile.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("answers", [PLAYER, SINGER], ids=["player", "singer"])
def test_same_answers_give_the_same_artist(system, answers):
    web = system("web")
    web_onboard(answers)
    telegram = system("telegram")
    chat = Chat(ARTIST)
    telegram_answers(chat, answers)
    chat.press("onb:save")

    web_id, web_chats, *web_rest = files(web)
    tg_id, tg_chats, *tg_rest = files(telegram)
    assert (web_id, web_rest) == (tg_id, tg_rest)
    assert web_chats == [] and tg_chats == [ARTIST]


# ---------- טלגרם: מה שמיוחד לערוץ ----------

def test_every_choice_is_a_button_and_only_optional_can_be_skipped():
    for q in ob.questions():
        data = [b.callback_data for row in tg.question_buttons(q) for b in row]
        assert len([d for d in data if d.startswith("onb:answer:")]) == len(q.get("options", []))
        assert (f"onb:skip:{q['id']}" in data) == (not q["required"])
        assert all(len(d.encode()) <= 64 for d in data)      # המגבלה של טלגרם


def test_error_is_shown_and_the_question_is_asked_again(system):
    chat = Chat(ARTIST)
    chat.send(tg.onboard)
    chat.send(tg.on_text, "Noa")
    chat.send(tg.on_text, "שם בעברית")
    assert "אנגלית" in chat.sent[-2][0]        # השגיאה, ואחריה אותה שאלה שוב
    assert "אינסטגרם" in chat.sent[-1][0]
    assert ob.next_question(chat.context.user_data["onboarding"])["id"] == "instagram"


def test_old_button_does_not_answer_the_current_question(system):
    chat = Chat(ARTIST)
    chat.send(tg.onboard)
    before = chat.context.user_data["onboarding"]
    chat.press("onb:answer:role:singer")       # כפתור משאלה אחרת
    assert chat.context.user_data["onboarding"] == before


def test_button_after_bot_restart_explains_what_to_do(system):
    chat = Chat(ARTIST)
    chat.press("onb:save")                     # אין state בזיכרון
    assert "/onboard" in chat.sent[-1][0]


def test_linked_artist_cannot_onboard_someone_else(system):
    folder = system("one")
    chat = Chat(ARTIST)
    telegram_answers(chat, SINGER)
    chat.press("onb:save")
    chat.send(tg.onboard)
    assert "onboarding" not in chat.context.user_data
    assert len(list(folder.glob("*"))) == 1


def test_linked_admin_gets_a_link_for_the_new_artist(system):
    # אלדר כבר מחובר לאמן שלו. הוא מקים אמן אחר, ומעביר לו קישור
    system("one")
    admin = Chat(ADMIN)
    telegram_answers(admin, PLAYER)
    admin.press("onb:save")
    telegram_answers(admin, SINGER)
    admin.press("onb:save")
    assert artists.artist_for_chat(ADMIN) == "page_check"
    assert "https://t.me/TestBot?start=" in admin.sent[-1][0]


# ---------- מהאתר לטלגרם, סוף לסוף ----------

def test_web_link_connects_a_stranger_and_allows_them(system):
    system("web")
    at = web_onboard(SINGER)
    link = next(c.value for c in at.code if "t.me" in c.value)
    stranger = Chat(900)
    stranger.context.args = [link.split("start=")[1]]
    stranger.send(bot.start)
    assert artists.artist_for_chat(900) == "singer_check"
    assert 900 in bot.ALLOWED_CHAT_IDS
    assert "אורי" in stranger.sent[-1][0]


def test_bad_link_does_not_allow_a_stranger(system):
    stranger = Chat(900)
    stranger.context.args = ["guess"]
    stranger.send(bot.start)
    assert 900 not in bot.ALLOWED_CHAT_IDS


def test_filter_follows_the_allowed_list(system):
    message = SimpleNamespace(chat_id=900)
    assert not bot.ALLOWED.filter(message)
    bot.ALLOWED_CHAT_IDS.add(900)
    assert bot.ALLOWED.filter(message)
