"""קטלוג סוגי הפוסטים: תקין, ומחזיר את השאלות הנכונות."""
import pytest

from core import post_types as pt


def test_catalog_loads_and_is_valid():
    # _validate רץ בתוך load_catalog. אם ה-JSON שבור, הטסט הזה נופל ראשון
    catalog = pt.load_catalog()
    assert {"cover", "jam", "live", "release", "behind"} <= set(catalog)


def test_other_is_a_safe_fallback():
    # רשת הביטחון: שאלה כללית אחת, בלי חוקר שירים
    spec = pt.post_type("other")
    assert list(spec["required"]) == ["about"]
    assert spec["song_researcher"] is False
    assert pt.missing_required("other", {}) == ["about"]


def test_only_cover_uses_song_researcher():
    # חוקר השירים מחפש עובדות על שיר קיים. בג'אם או בהופעה אין לו מה לחפש
    users = [name for name, spec in pt.load_catalog().items() if spec["song_researcher"]]
    assert users == ["cover"]


@pytest.mark.parametrize("name, slots, missing", [
    ("jam", {"what": "ג'אם על טראק רנדומלי", "technique": "סלאפ"}, []),
    ("jam", {"feel": "כיף"}, ["what"]),   # technique לבד כבר מספיק (satisfied_by), תחושה לא
    ("live", {"venue": "הבארבי"}, ["date"]),
    ("live", {"venue": "הבארבי", "date": "   "}, ["date"]),   # רווחים = חסר
    ("cover", {}, ["song", "original_artist"]),
])
def test_missing_required(name, slots, missing):
    assert pt.missing_required(name, slots) == missing


def test_satisfied_by_counts_as_filled():
    # holdout 25.12: "מנגן עם פיק במקום אצבעות" -> technique בלבד, והבוט שאל "מה עשית?"
    assert pt.missing_required("jam", {"technique": "פיק במקום אצבעות"}) == []
    assert pt.missing_required("behind", {"gear": "הפדלבורד החדש"}) == []
    # holdout 28.12: "ג'אם עם חבר ברחוב" -> with בלבד, אחרי שהמשבצת with נוספה
    assert pt.missing_required("jam", {"with": "חבר"}) == []


def test_satisfied_by_is_narrow():
    # תחושה לבד לא אומרת מה עשית, ומקום לבד לא אומר מה קורה ("סרטון מהחדר")
    assert pt.missing_required("jam", {"feel": "היה כיף"}) == ["what"]
    assert pt.missing_required("behind", {"where": "החדר"}) == ["what"]


def test_optional_slot_is_never_missing():
    # בלי technique עדיין אין מה לשאול: היא רשות
    assert pt.missing_required("jam", {"what": "ג'אם"}) == []


@pytest.mark.parametrize("role, expected", [
    ("player", "מה עשית אחרת בחלק שלך?"),
    ("singer", "מה מיוחד בביצוע שלך?"),
    ("default", "מה עשית אחרת מהמקור?"),
    ("drummer", "מה עשית אחרת מהמקור?"),   # תפקיד שלא מוכר: ברירת המחדל
])
def test_question_depends_on_role(role, expected):
    assert pt.question_for("cover", "twist", role) == expected


def test_plain_question_is_same_for_every_role():
    assert pt.question_for("live", "venue", "singer") == pt.question_for("live", "venue", "player")


def test_unknown_type_and_slot_raise():
    with pytest.raises(pt.PostTypeError):
        pt.post_type("podcast")
    with pytest.raises(pt.PostTypeError):
        pt.question_for("jam", "venue")


@pytest.mark.parametrize("spec, error", [
    ({"required": {"x": "?"}}, "no label"),
    ({"label": "x", "required": {}}, "at least one required"),
    ({"label": "x", "required": {"a": ""}}, "needs a question"),
    ({"label": "x", "required": {"a": {"player": "?"}}}, "no default"),
    ({"label": "x", "required": {"a": {"default": "?", "dj": "?"}}}, "unknown roles"),
    ({"label": "x", "required": {"a": "?"}, "satisfied_by": {"b": ["c"]}}, "not a required slot"),
    ({"label": "x", "required": {"a": "?"}, "optional": {"c": "?"}, "satisfied_by": {"a": ["z"]}},
     "unknown optional slots"),
])
def test_validate_catches_broken_entries(spec, error):
    with pytest.raises(pt.PostTypeError, match=error):
        pt._validate("broken", spec)
