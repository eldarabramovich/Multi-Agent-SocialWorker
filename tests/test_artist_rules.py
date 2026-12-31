"""הכללים של האמן תופסים גם עברית, לא רק אנגלית.

הבאג מ-24.12: פוסט בעברית כתב "הבס 5 מיתרים שלי", למרות הכלל שלא מזכירים כמה מיתרים
(רואים את זה בסרטון). הדפוס היה רק באנגלית (5-string), ולכן עברית עברה.
"""
import json
from pathlib import Path

import pytest

from core.rules import check_text

RULES = json.loads((Path(__file__).parent.parent / "data" / "artists" / "eldar" / "artist.json")
                   .read_text(encoding="utf-8"))["rules"]


@pytest.mark.parametrize("text", [
    "הבס 5 מיתרים שלי יוצא לבמה הלילה",
    "על בס חמישה מיתרים",
    "my 5-string tonight",
])
def test_string_count_is_caught_in_both_languages(text):
    assert any(p.startswith("pattern:") for p in check_text(text, [], RULES, detail=True))


@pytest.mark.parametrize("text", [
    "The low end is the part I'm most locked into.",
    "A big low-end groove tonight",
    "הבס שלי יושב בקו הנמוך של כל הסט",      # אותו ביטוי, בתרגום מילולי
    "והקו התחתון מחזיק את הערב",
])
def test_low_end_is_banned(text):
    # אלדר, 28.12: המודל משתמש בביטוי לא בהקשר הנכון
    assert any(p.startswith("pattern:") for p in check_text(text, [], RULES, detail=True))


def test_the_profile_does_not_teach_what_the_rules_ban():
    # הדוגמה בפרופיל כללה "The low end gives...", אז הכותב למד אותה ממנה
    profile = (Path(__file__).parent.parent / "data" / "artists" / "eldar" / "profile.md").read_text(encoding="utf-8")
    example = profile.split("## דוגמה לפוסט שהוא אישר")[1].split("\n", 1)[1].strip()
    assert example and check_text(example, [], RULES, detail=True) == []


def test_plain_hebrew_post_passes():
    assert check_text("יוצא לבמה הלילה בגריי תל אביב", [], RULES, detail=True) == []


@pytest.mark.parametrize("text", [
    "Follow me for more bass", "New riff tonight. Follow for more", "Don't forget to follow",
    "Like and follow", "🎸 follow!", "Drop a follow", "Follow along for the next one", "Subscribe",
    "Please follow my page",
])
def test_asking_for_a_follow_is_caught(text):
    assert any(p.startswith("pattern:") for p in check_text(text, [], RULES, detail=True))


@pytest.mark.parametrize("text", [
    "שבת, לבונטין 7. תכתבו בתגובות אם תהיו שם.",   # עבר בלי שנתפס, 28.12
    "ספרו לי על הבס הראשון שלכם",
    "מחכה לתגובות שלכם",
    "תעקבו בשביל עוד ריפים",
])
def test_asking_the_audience_in_hebrew_is_caught(text):
    assert any(p.startswith("pattern:") for p in check_text(text, [], RULES, detail=True))


@pytest.mark.parametrize("text", [
    "כתבו את הריף הזה ב-2008",
    "התגובה של הקהל בהופעה הייתה מטורפת",
    "גם לכם משקלים מוזרים תקועים בראש?",            # שאלה אמיתית לבסיסטים: מותרת בפרופיל
])
def test_plain_hebrew_that_only_looks_like_a_request_passes(text):
    assert check_text(text, [], RULES, detail=True) == []


@pytest.mark.parametrize("text", [
    "Seeing this many people follow along is a big deal to me.",   # אזעקת השווא מ-28.12
    "The bass and the kick follow each other all the way.",
    "My left hand has to follow the drums here.",
])
def test_follow_as_a_plain_verb_passes(text):
    assert check_text(text, [], RULES, detail=True) == []


@pytest.mark.parametrize("text", ["how to negotiate a contract", "Negotiating is a skill"])
def test_the_deliberate_prefix_still_works(text):
    assert "phrase:negotiat" in check_text(text, [], RULES, detail=True)


# ---------- ליה אורן, האמנית הסינתטית ----------

LIA = Path(__file__).parent.parent / "data" / "artists" / "synthetic_singer_tg"
LIA_RULES = json.loads((LIA / "artist.json").read_text(encoding="utf-8"))["rules"]
LIA_CAPTIONS = [line[2:] for line in (LIA / "profile.md").read_text(encoding="utf-8").splitlines() if line.startswith("> ")]


def test_her_own_captions_follow_her_rules():
    """ההתאמה בתוך מילה פסלה 2 מ-5 הכיתובים שלה: "אש" בתוך "הראשונה" ו"אשאיר" (31.12)"""
    assert len(LIA_CAPTIONS) == 5
    assert [check_text(c, [], LIA_RULES, detail=True, language="he") for c in LIA_CAPTIONS] == [[]] * 5


@pytest.mark.parametrize("text, phrase", [
    ("תעקבו לעוד שירים", "תעקבו"), ("הלינק בביו", "לינק בביו"), ("ההופעה הייתה אש", "אש"),
    ("שיר חדש 🔥", "🔥"), ("וואו, איזה ערב", "וואו"), ("תודה אחי", "אחי"),
])
def test_her_six_phrases_are_enforced(text, phrase):
    assert f"phrase:{phrase}" in check_text(text, [], LIA_RULES, detail=True)
