"""סט הבדיקות של סוכן הקליטה תקין: כל תווית מתאימה לקטלוג.

בלי הטסט הזה, שגיאת הקלדה בתווית ("misisng", או משבצת שלא קיימת) הייתה
נראית כמו טעות של המודל, ומורידה את הציון בלי שום סיבה אמיתית.
"""
import json
from pathlib import Path

import pytest

from core.post_types import load_catalog, missing_required

CASES = json.loads((Path(__file__).parent.parent / "scripts" / "intake_cases.json")
                   .read_text(encoding="utf-8"))["cases"]


def test_enough_cases_of_every_type():
    types = [c["type"] for c in CASES]
    for name in load_catalog():
        assert types.count(name) >= 3, f"only {types.count(name)} cases of '{name}'"


def test_both_asking_and_not_asking_are_covered():
    # בלי שני המצבים, precision או recall לא מוגדרים
    assert any(c["missing"] for c in CASES)
    assert any(not c["missing"] for c in CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["text"][:20] for c in CASES])
def test_labels_match_catalog(case):
    required = load_catalog()[case["type"]]["required"]
    assert set(case["missing"]) <= set(required), "missing must list only required slots"
    # התווית עקבית עם הקוד: אם כל החובה חסרה, missing_required מסכים
    if set(case["missing"]) == set(required):
        assert missing_required(case["type"], {}) == list(required)