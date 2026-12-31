"""אונבורדינג: שאלות שבונות artist.json ו-profile.md לאמן חדש.

זה ה-core, בלי טלגרם ובלי אתר (Ports and Adapters). כל ערוץ הוא adapter דק:
  1. next_question(state)          מה לשאול עכשיו (None = סיימנו)
  2. apply_answer(state, answer)   מעדכן את המצב, או מחזיר שגיאה להציג לאמן
  3. build_artist(state)           artist.json ו-profile.md מתוך התשובות
  4. save_artist(...)              כותב לדיסק. לא דורס אמן קיים

המצב (state) הוא dict פשוט, והפונקציות לא משנות אותו אלא מחזירות חדש (immutable).
ככה אפשר לשמור אותו בין הודעות בטלגרם, או ב-session של אתר, ולבדוק בלי שום ממשק.

השאלות עצמן ב-core/onboarding_questions.json: משנים שאלה בלי לגעת בקוד.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

from core.artists import ARTISTS_DIR
from core.rules import asks_audience

QUESTIONS_PATH = Path(__file__).with_name("onboarding_questions.json")
HANDLE = re.compile(r"^@?([A-Za-z0-9._]{1,30})$")
MAX_EXAMPLES = 10


class OnboardingError(Exception):
    pass


@lru_cache
def questions():
    return json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))["questions"]


def new_state():
    return {"answers": {}}


def _applies(question, answers):
    """שאלה עם when נשאלת רק אם התשובות הקודמות מתאימות (instrument רק לנגן)"""
    return all(answers.get(key) == value for key, value in question.get("when", {}).items())


def next_question(state):
    """השאלה הבאה שלא נענתה ושרלוונטית, או None אם סיימנו"""
    answers = state["answers"]
    for q in questions():
        if q["id"] not in answers and _applies(q, answers):
            return q
    return None


def is_done(state):
    return next_question(state) is None


def progress(state):
    """(כמה נענו, כמה שאלות רלוונטיות בסך הכול). בשביל פס התקדמות בכל ערוץ"""
    answers = state["answers"]
    relevant = [q for q in questions() if _applies(q, answers)]
    return sum(q["id"] in answers for q in relevant), len(relevant)


# ---------- תשובות ----------

def _parse_choice(question, answer):
    """בחירה: הערך ("player"), התווית ("נגן/ית"), או מספר ("2"). ככה זה עובד גם בכפתור וגם בהקלדה"""
    text = answer.strip()
    options = question["options"]
    if text.isdigit() and 1 <= int(text) <= len(options):
        return options[int(text) - 1]["value"]
    for option in options:
        if text.lower() in (option["value"], option["label"].lower()) or text == option["label"].split("/")[0]:
            return option["value"]
    labels = ", ".join(o["label"] for o in options)
    raise OnboardingError(f"לא הבנתי. אפשר לבחור: {labels}")


def _parse(question, answer):
    kind = question["kind"]
    if kind == "choice":
        return _parse_choice(question, answer)
    if kind == "handle":
        match = HANDLE.match(answer.strip())
        if not match:
            raise OnboardingError("שם משתמש באינסטגרם: אותיות באנגלית, מספרים, נקודה וקו תחתון בלבד")
        return match.group(1).lower()
    if kind == "examples":
        # כיתוב יכול להיות כמה שורות, אז מפרידים בשורה ריקה
        examples = [e.strip() for e in re.split(r"\n\s*\n", answer.strip()) if e.strip()]
        if len(examples) < question.get("min", 1):
            raise OnboardingError(
                f"צריך לפחות {question['min']} כיתובים, עם שורה ריקה ביניהם. קיבלתי {len(examples)}")
        return examples[:MAX_EXAMPLES]
    if kind == "list":
        return [item.strip() for item in re.split(r"[,\n]", answer) if item.strip()]
    return answer.strip()


def apply_answer(state, answer):
    """(state חדש, None) אם התשובה תקינה, או (אותו state, הודעת שגיאה לאמן)"""
    question = next_question(state)
    if question is None:
        return state, "האונבורדינג כבר הסתיים"
    if answer is None or not str(answer).strip():
        if question.get("required"):
            return state, "זו שאלת חובה 🙏"
        value = [] if question["kind"] == "list" else ""
    else:
        try:
            value = _parse(question, str(answer))
        except OnboardingError as e:
            return state, str(e)
    return {**state, "answers": {**state["answers"], question["id"]: value}}, None


# ---------- הקונפיג ----------

def artist_id_for(state):
    """המזהה של האמן = שם המשתמש באינסטגרם, בלי נקודות (נקודה בשם תיקייה ובמשתנה סביבה מבלבלת)"""
    return state["answers"]["instagram"].replace(".", "_")


def build_artist(state):
    """(artist_id, artist.json כ-dict, profile.md כטקסט). שגיאה אם האונבורדינג לא הסתיים"""
    if not is_done(state):
        raise OnboardingError(f"עוד לא סיימנו: חסרה תשובה ל-{next_question(state)['id']}")
    a = state["answers"]
    artist_id = artist_id_for(state)
    env = artist_id.upper()
    config = {
        "name": a["name"],
        "genre": a["genre"],
        "role": a["role"],
        **({"instrument": a["instrument"]} if a.get("instrument") else {}),
        "language": {"default": a["language"]},
        # רק השמות של משתני הסביבה. הטוקן עצמו נכנס ל-.env בנפרד, אף פעם לא לכאן
        "instagram": {"token_env": f"INSTAGRAM_ACCESS_TOKEN_{env}", "user_env": f"INSTAGRAM_USER_ID_{env}"},
        # ה-adapter של טלגרם מוסיף את ה-chat_id. באתר אין
        "chat_ids": [],
        "max_revisions": 0,
        # לפי מה שהאמן עושה בפועל בכיתובים שהדביק, ולא שאלה נוספת. בלי זה ברירת המחדל מבקשת תגובות מכל אמן
        "ask_for_comments": any(asks_audience(e) for e in a["examples"]),
        "rules": {"banned_phrases": a.get("never", []), "banned_patterns": []},
    }
    examples = "\n\n".join(f"> {e}".replace("\n", "\n> ") for e in a["examples"])
    # dislikes הם רעיונות ("מטאפורות"), אז הם הנחיה לכותב ולמבקר. never הם מילים, ונאכפים גם בקוד
    dislikes = [line.strip() for line in a.get("dislikes", "").splitlines() if line.strip()]
    never = "\n".join(f"- {p}" for p in dislikes + a.get("never", [])) or "- (עוד לא הוגדר)"
    who = {"singer": "זמר/ת", "player": f"נגן/ית {a.get('instrument', '')}".strip(), "producer": "מפיק/ה"}[a["role"]]
    # הסייג חשוב: בלעדיו הכותב עלול להזכיר בפוסט להקות שלא קשורות אליו
    bands = f"להקות ואמנים אהובים (הקשר בשבילך, לא תוכן לפוסט): {', '.join(a['bands'])}\n\n" if a.get("bands") else ""
    profile = (
        f"# {a['name']}\n\n"
        f"{who}, {a['genre']}. אינסטגרם: @{a['instagram']}\n\n"
        f"{bands}"
        "## הקול\n"
        "הדוגמאות האלה נכתבו על ידי האמן. כתוב בדיוק בסגנון שלהן: אורך, טון, אימוג'י, שפה.\n\n"
        f"{examples}\n\n"
        "## מה לא\n"
        f"{never}\n"
    )
    return artist_id, config, profile


def save_artist(state, base_dir=None):
    """כותב data/artists/<id>/artist.json ו-profile.md. לא דורס אמן קיים: זה הקול שלו"""
    artist_id, config, profile = build_artist(state)
    folder = Path(base_dir or ARTISTS_DIR) / artist_id
    if folder.exists():
        raise OnboardingError(f"כבר יש אמן בשם {artist_id}")
    folder.mkdir(parents=True)
    (folder / "artist.json").write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "profile.md").write_text(profile, encoding="utf-8")
    return artist_id