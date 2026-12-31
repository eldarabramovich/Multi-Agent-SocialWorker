"""סט הבדיקות של סוכן הקליטה תקין: כל תווית מתאימה לקטלוג.

בלי הטסט הזה, שגיאת הקלדה בתווית ("misisng", או משבצת שלא קיימת) הייתה
נראית כמו טעות של המודל, ומורידה את הציון בלי שום סיבה אמיתית.
"""
import json
from pathlib import Path

import pytest

from core.post_types import load_catalog, missing_required

SCRIPTS = Path(__file__).parent.parent / "scripts"
CASES = json.loads((SCRIPTS / "intake_cases.json").read_text(encoding="utf-8"))["cases"]
HOLDOUT = json.loads((SCRIPTS / "intake_holdout.json").read_text(encoding="utf-8"))["cases"]


def test_enough_cases_of_every_type():
    types = [c["type"] for c in CASES]
    for name in load_catalog():
        assert types.count(name) >= 3, f"only {types.count(name)} cases of '{name}'"


def test_both_asking_and_not_asking_are_covered():
    # בלי שני המצבים, precision או recall לא מוגדרים
    assert any(c["missing"] for c in CASES)
    assert any(not c["missing"] for c in CASES)


def test_holdout_covers_every_type():
    types = [c["type"] for c in HOLDOUT]
    for name in load_catalog():
        assert types.count(name) >= 2, f"holdout has only {types.count(name)} cases of '{name}'"


def test_holdout_does_not_overlap_tuning_set():
    # הודעה שנמצאת בשני הסטים היא לא holdout: כבר כווננו מולה
    assert not {c["text"] for c in HOLDOUT} & {c["text"] for c in CASES}


@pytest.mark.parametrize("case", CASES + HOLDOUT, ids=[c["text"][:20] for c in CASES + HOLDOUT])
def test_labels_match_catalog(case):
    assert case.get("language") in (None, "en", "he")
    required = load_catalog()[case["type"]]["required"]
    # אירוע עתידי: בהופעה עצמה (live) מקום ותאריך הם כבר משבצות חובה, אז אין שם שאלה נפרדת
    assert set(case.get("event_missing", [])) <= {"venue", "date"}
    assert not (case["type"] == "live" and case.get("event_missing"))
    assert set(case["missing"]) <= set(required), "missing must list only required slots"
    # התווית עקבית עם הקוד: אם כל החובה חסרה, missing_required מסכים
    if set(case["missing"]) == set(required):
        assert missing_required(case["type"], {}) == list(required)