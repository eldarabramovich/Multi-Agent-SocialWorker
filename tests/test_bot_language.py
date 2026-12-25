"""הכפתור 🔁 בטיוטה מציע את השפה השנייה, לפי השפה שהטיוטה כתובה בה בפועל."""
import pytest

import bot.main as bot


@pytest.mark.parametrize("draft, target, label", [
    ("Exile by TesseracT bass cover.", "he", "🔁 בעברית"),
    ("הסלאפ נותן לכל תו התחלה חדה", "en", "🔁 in English"),
    ("🎸🔥", "he", "🔁 בעברית"),   # בלי מילים: נחשב כלא-עברית, אז מציעים עברית
])
def test_language_button_offers_the_other_language(draft, target, label):
    buttons = bot.decision_buttons("run-1", draft).inline_keyboard
    lang_button = buttons[1][0]
    assert lang_button.text == label
    assert lang_button.callback_data == f"lang:{target}:run-1"


def test_decision_buttons_unchanged():
    # שורת ההחלטה הרגילה לא השתנתה
    first_row = [b.callback_data for b in bot.decision_buttons("run-1", "x").inline_keyboard[0]]
    assert first_row == ["approve:run-1", "edit:run-1", "reject:run-1"]