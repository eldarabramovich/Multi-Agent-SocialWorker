"""קטלוג סוגי הפוסטים: מה חובה לדעת ומה רשות, לכל סוג.

הקטלוג משותף לכל האמנים. סוג הפוסט לא תלוי בסוג האמן: גם זמר מעלה קאבר,
וגם נגן מפרסם הופעה. התפקיד של האמן (role ב-artist.json) משנה רק את ניסוח השאלה.

שלוש מילים לשנן:
  slot      משבצת מידע אחת שהכותב צריך (song, venue, technique)
  required  בלי זה הכותב ימציא, אז שואלים
  optional  משפר את הפוסט, אבל לא שואלים עליו אם חסר
  satisfied_by  משבצת רשות שמספיקה במקום משבצת חובה: בג'אם, "פיק במקום אצבעות"
            (technique) כבר אומר מה עשית, גם אם what ריק. בלי זה הבוט שאל שאלה מיותרת
  must_appear  משבצות שהפוסט עצמו חייב להזכיר, אם הן מולאו (core/facts.py). רק שמות וזמנים, לא תיאורים

other: רשת ביטחון. כשאף סוג לא מתאים, הסוכן בוחר other במקום להכניס פוסט בכוח
לסוג הקרוב (ואז לשאול עליו שאלות לא קשורות). כל other הוא אות: סוג פוסט שאולי חסר בקטלוג.

הקטלוג הוא JSON ולא קוד: מוסיפים סוג פוסט בלי לגעת בפייתון.
הוא יושב ב-core/ ולא ב-data/, כי הוא חלק מהמוצר ולא נתונים של אמן,
ולכן הוא נכנס גם ל-image של Docker.
"""
import json
from functools import lru_cache
from pathlib import Path

CATALOG_PATH = Path(__file__).with_name("post_types.json")
ROLES = ("default", "player", "singer", "producer")


class PostTypeError(Exception):
    pass


@lru_cache
def load_catalog():
    """נטען בפעם הראשונה שמישהו צריך אותו, לא בזמן import"""
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    for name, spec in catalog.items():
        _validate(name, spec)
    return catalog


def _validate(name, spec):
    """שגיאה ברורה כשמישהו שובר את ה-JSON, במקום KeyError באמצע שיחה בבוט"""
    if not spec.get("label"):
        raise PostTypeError(f"post type '{name}' has no label")
    if not spec.get("required"):
        raise PostTypeError(f"post type '{name}' needs at least one required slot")
    for slot, question in {**spec["required"], **spec.get("optional", {})}.items():
        if isinstance(question, dict):
            if "default" not in question:
                raise PostTypeError(f"'{name}.{slot}' has role questions but no default")
            unknown = set(question) - set(ROLES)
            if unknown:
                raise PostTypeError(f"'{name}.{slot}' has unknown roles: {sorted(unknown)}")
        elif not isinstance(question, str) or not question.strip():
            raise PostTypeError(f"'{name}.{slot}' needs a question")
    unknown = set(spec.get("must_appear", [])) - set(spec["required"]) - set(spec.get("optional", {}))
    if unknown:
        raise PostTypeError(f"'{name}': must_appear has unknown slots: {sorted(unknown)}")
    for slot, alternatives in spec.get("satisfied_by", {}).items():
        if slot not in spec["required"]:
            raise PostTypeError(f"'{name}': satisfied_by '{slot}' is not a required slot")
        unknown = set(alternatives) - set(spec.get("optional", {}))
        if unknown:
            raise PostTypeError(f"'{name}.{slot}': satisfied_by unknown optional slots {sorted(unknown)}")


def post_type(name):
    catalog = load_catalog()
    if name not in catalog:
        raise PostTypeError(f"unknown post type '{name}'. Known: {', '.join(catalog)}")
    return catalog[name]


def missing_required(name, slots):
    """אילו משבצות חובה חסרות. ערך ריק או רווחים בלבד נחשב חסר"""
    filled = {k for k, v in (slots or {}).items() if v and str(v).strip()}
    spec = post_type(name)
    alternatives = spec.get("satisfied_by", {})
    return [slot for slot in spec["required"]
            if slot not in filled and not filled & set(alternatives.get(slot, []))]


def question_for(name, slot, role="default"):
    """השאלה על משבצת, בניסוח שמתאים לתפקיד של האמן. בלי ניסוח לתפקיד: ברירת המחדל"""
    spec = post_type(name)
    question = {**spec["required"], **spec.get("optional", {})}.get(slot)
    if question is None:
        raise PostTypeError(f"post type '{name}' has no slot '{slot}'")
    if isinstance(question, dict):
        return question.get(role) or question["default"]
    return question