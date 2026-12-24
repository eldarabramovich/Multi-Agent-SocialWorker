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


def test_plain_hebrew_post_passes():
    assert check_text("יוצא לבמה הלילה בגריי תל אביב", [], RULES, detail=True) == []