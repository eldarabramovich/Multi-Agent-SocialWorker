"""הפרומפט לא מבקש מהכותב מה שהכללים של האמן אוסרים.

הבאג מ-28.12: הפרומפט ביקש שגרסה אחת תסתיים בבקשה לתגובות, והכללים של אלדר אוסרים את זה.
המודל הפר כלל כי ביקשנו ממנו, ואז שילמנו על סבב תיקון.
"""
import json

import pytest

import core.artists as artists
from agents import critic
from agents.copywriter import system_prompt
from core.rules import INVENTED

ASKS = "מסתיימת בבקשה מהקהל לכתוב בתגובות"
BASON_PHRASES = ("תכתבו לי אתם", "שימו אוזן")


@pytest.fixture
def prompt_for(tmp_path, monkeypatch):
    monkeypatch.setattr(artists, "ARTISTS_DIR", tmp_path)

    def build(config):
        folder = tmp_path / "a"
        folder.mkdir()
        (folder / "artist.json").write_text(json.dumps({"name": "A", **config}), encoding="utf-8")
        (folder / "profile.md").write_text("# A", encoding="utf-8")
        return system_prompt("a")

    artists.load_artist.cache_clear()
    system_prompt.cache_clear()
    yield build
    artists.load_artist.cache_clear()
    system_prompt.cache_clear()


def test_default_still_asks_in_one_version(prompt_for):
    prompt = prompt_for({})
    assert ASKS in prompt


def test_artist_can_turn_it_off(prompt_for):
    prompt = prompt_for({"ask_for_comments": False})
    assert ASKS not in prompt
    assert "אף גרסה לא מבקשת מהקהל" in prompt


@pytest.mark.parametrize("config", [{}, {"ask_for_comments": False}])
def test_no_placeholder_is_left_in_the_prompt(prompt_for, config):
    prompt = prompt_for(config)
    assert "{" not in prompt and "}" not in prompt


@pytest.mark.parametrize("config", [{}, {"ask_for_comments": False}])
def test_no_artist_gets_the_phrases_of_another(prompt_for, config):
    """הביטויים של בסון היו דוגמה בפרומפט המשותף, והופיעו בפוסטים של ליה (31.12)"""
    prompt = prompt_for(config)
    critic.system_prompt.cache_clear()
    for phrase in BASON_PHRASES:
        assert phrase not in prompt and phrase not in critic.system_prompt("a")
    critic.system_prompt.cache_clear()


def test_bason_still_has_his_phrases():
    """מהדוגמאות שלו, ולא כרשימה. שורה "ביטויי חתימה שלו: ..." גרמה לכותב לחזור עליהם:
    ביותר מגרסה אחת ב-14 מתוך 45 פוסטים, במקום ב-1 (31.12)"""
    profile = artists.load_artist("bason")["profile"]
    assert all(phrase in profile for phrase in BASON_PHRASES)
    assert "ביטויי חתימה" not in profile


def test_eldar_turned_it_off():
    config = json.loads(open("data/artists/eldar/artist.json", encoding="utf-8").read())
    assert config["ask_for_comments"] is False


@pytest.mark.parametrize("config", [{}, {"ask_for_comments": False}])
def test_writer_and_critic_agree_on_invented_details(prompt_for, config):
    """31.12: "בלי פרטים מומצאים" לא הספיק. חלק מההמצאות הועתקו מהדוגמאות של ליה עצמה (תה שהתקרר,
    כיסאות לא תואמים), והמבקר לא ידע שזו המצאה. שניהם חייבים לקבל אותה הגדרה"""
    writer = prompt_for(config)
    critic.system_prompt.cache_clear()
    reviewer = critic.system_prompt("a")
    critic.system_prompt.cache_clear()
    for prompt in (writer, reviewer):
        assert INVENTED in prompt
        assert "הדוגמאות בפרופיל מספרות על ימים אחרים" in prompt
    assert "הפוסט קצר יותר" in writer            # מה כן לעשות כשאין מספיק פרטים, ולא רק איסור


@pytest.mark.parametrize("config", [{}, {"ask_for_comments": False}])
def test_length_and_layout_come_from_the_examples(prompt_for, config):
    """31.12: הפרומפט המשותף ביקש "שורות קצרות" מכולם, וליה כותבת פסקה אחת במשפטים ארוכים.
    הכותב והמבקר חייבים להסכים, אחרת המבקר מוריד ציון format על מה שהכותב עשה נכון"""
    writer = prompt_for(config)
    critic.system_prompt.cache_clear()
    reviewer = critic.system_prompt("a")
    critic.system_prompt.cache_clear()
    for prompt in (writer, reviewer):
        assert "שורות קצרות" not in prompt
        assert "אורך ומבנה כמו בדוגמאות" in prompt
        # בלי זה הכותב העתיק גם את ההאשטאגים מסוף הדוגמאות של בסון אל תוך הטקסט (2 מ-18 פוסטים)
        assert "בלי ההאשטאגים שבסופן" in prompt


def test_bason_still_asks_for_short_lines():
    """אצלו זה חלק מהקול, ולכן זה כתוב בפרופיל שלו"""
    assert "שורות קצרות" in artists.load_artist("bason")["profile"]
