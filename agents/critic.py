from dotenv import load_dotenv
import anthropic
import json
import sqlite3
import time
from functools import lru_cache
from core.artists import DEFAULT_ARTIST, load_artist, styles_for
from core.logger import init_db, log_call, log_error, new_run_id, DB_PATH
from core.rules import INVENTED
from core.utils import output_path

load_dotenv()
client = anthropic.Anthropic(max_retries=3, timeout=120)  # שניות. ברירת המחדל היא 10 דקות
init_db()

ARTIST_ID = DEFAULT_ARTIST
MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 4000

# ההחלטה אם גרסה עוברת היא של הקוד, לא של המודל
CRITERIA = ["voice", "format", "facts"]
MIN_SCORE = 3      # אף קריטריון לא מתחת ל-3
MIN_AVERAGE = 4    # ממוצע לפחות 4

RUBRIC = """
## הרובריקה
תן לכל גרסה ציון 1 עד 5 בכל קריטריון:
- voice: האם זה נשמע בדיוק כמו האמן, לפי הדוגמאות? 1 = נשמע כמו פרסומת גנרית. 5 = אי אפשר להבדיל מפוסט שהוא כתב.
- format: אורך ומבנה כמו בדוגמאות של האמן (בלי ההאשטאגים שבסופן), 1–2 אימוג'ים לכל היותר, ושורת פתיחה שמתאימה לקול של האמן (לא חייב גימיק).
- facts: האם כל עובדה בפוסט נכונה? מותר להשתמש בעובדות מהתיאור ומהפרופיל של האמן (שירים, תאריכי יציאה, צוות, מספר השירים באלבום). מותר גם רגשות ודעות של האמן, כמו "השיר הזה קרוב ללב שלי". אסור להמציא פרטים שאפשר לבדוק: תאריכים, מקומות, פלטפורמות, מספרים, או מה שקרה באירוע. 5 = הכול מבוסס. 3 = קישוט קטן של פרט קיים. 1 = עובדה מומצאת.

בנוסף, תן ציון אחד לכל ההאשטאגים (hashtags_score): רלוונטיים, באותיות קטנות כמו אצל האמן, ולא יותר מ-5.

בדוק גם חזרות: אם אותו משפט או אותה בדיחה מופיעים ביותר מגרסה אחת, או שמשפט שלם מועתק מהדוגמאות של האמן, הורד את ציון ה-voice וכתוב את זה.
ביטויי חתימה קצרים של האמן מותרים פעם אחת בכל שלוש הגרסאות יחד, וזו לא העתקה. אל תוריד ציון לגרסה רק כי היא לא משתמשת בביטוי חתימה.
אם יש האשטאגים בתוך הטקסט של גרסה, הורד את ציון ה-format.
אם בתיאור יש "מה האמן אמר" וגרסה לא משתמשת בפרט הזה, או מחליפה אותו בתחושה כללית, ציון ה-voice שלה לכל היותר 3.
אם בתיאור יש "עובדה על השיר" וגרסה לא בנויה סביבה, ציון ה-voice שלה לכל היותר 3. אם גרסה מוסיפה עובדה שלא נמצאת בתיאור, ציון ה-facts שלה לכל היותר 2.
אם גרסה מדברת על כמה השיר או החלק קשה, קל או מאתגר, ציון ה-voice שלה לכל היותר 2. התלהבות מהריף ("crazy riff") היא לא דיבור על קושי.

{invented}
אם בגרסה יש פרט מומצא, ציון ה-facts שלה לכל היותר 2, וכתוב ב-feedback איזה פרט. רגש או דעה הם לא פרט מומצא.

## פורמט התשובה
לכל גרסה כתוב ב-feedback משפט אחד: מה בדיוק לתקן.
תאר מה חסר או מה לא עובד, למשל "הבדיחה לא על עצמו" או "הפתיחה גנרית".
אל תצטט משפטים או בדיחות מהפוסטים בפרופיל כדוגמה למה לכתוב: הכותב יעתיק אותם מילה במילה.
"""

# המבנה של התשובה מוגדר כאן, לא בפרומפט.
# ה-API מכריח את המודל להחזיר JSON שתואם בדיוק לסכמה הזאת.
SCORE = {"type": "integer", "enum": [1, 2, 3, 4, 5]}

CRITIQUE_SCHEMA = {
    "type": "object",
    "properties": {
        "versions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "style": {"type": "string", "enum": ["hype", "personal", "funny"]},
                    "voice": SCORE,
                    "format": SCORE,
                    "facts": SCORE,
                    "feedback": {"type": "string"},
                },
                "required": ["style", "voice", "format", "facts", "feedback"],
                "additionalProperties": False,
            },
        },
        "hashtags_score": SCORE,
        "hashtags_feedback": {"type": "string"},
    },
    "required": ["versions", "hashtags_score", "hashtags_feedback"],
    "additionalProperties": False,
}

@lru_cache
def system_prompt(artist_id):
    return f"""
אתה עורך קשוח שבודק פוסטים לאינסטגרם לפני שהם נשלחים לאמן לאישור.
התפקיד שלך הוא למצוא בעיות, לא לפרגן. ציון 5 שמור לפוסט שהאמן היה מעלה בלי לשנות מילה.

## האמן
{load_artist(artist_id)["profile"]}
""" + RUBRIC.replace("{invented}", INVENTED)


def evaluate(result, styles):
    """styles: הסגנונות שנשלחו לביקורת. בלי ציון לכל אחד מהם, "הגרסה הטובה ביותר" נבחרת ממה שבמקרה חזר"""
    returned = sorted(v["style"] for v in result["versions"])
    if returned != sorted(styles):
        raise ValueError(f"critic scored {returned} instead of {sorted(styles)}")
    for version in result["versions"]:
        values = [version[c] for c in CRITERIA]
        version["average"] = round(sum(values) / len(values), 2)
        version["passed"] = min(values) >= MIN_SCORE and version["average"] >= MIN_AVERAGE
    best = max(result["versions"], key=lambda v: v["average"])
    result["best_style"] = best["style"]
    result["approved"] = best["passed"]
    return result


@lru_cache
def critique_schema(artist_id):
    schema = json.loads(json.dumps(CRITIQUE_SCHEMA))
    schema["properties"]["versions"]["items"]["properties"]["style"]["enum"] = list(styles_for(artist_id))
    return schema


def review(song, drafts, run_id=None, artist_id=DEFAULT_ARTIST, memory=None, notes=None):
    """notes: מה שהאמן כתב כשדחה גרסאות קודמות של הפוסט הזה"""
    if run_id is None:
        run_id = new_run_id()

    user_message = "## התיאור שהקופירייטר קיבל\n" + song
    if memory:
        # בלי זה המבקר שופט לפי הטעם שלו: נותן 4 לפוסט שעושה בדיוק מה שהאמן דחה
        user_message += (
            "\n\n## ההחלטות האחרונות של האמן\n" + memory
            + "\n\nאם גרסה חוזרת על משהו שהאמן דחה, ציון ה-voice שלה לכל היותר 2, וכתוב את זה ב-feedback."
        )
    if notes:
        user_message += (
            "\n\n## מה האמן כתב על גרסאות קודמות של הפוסט הזה\n" + "\n".join(f"- {note}" for note in notes)
            + "\n\nעובדה שכתובה כאן הגיעה מהאמן, כמו עובדה מהתיאור: היא לא פרט מומצא."
        )
    user_message += "\n\n## הטיוטות לבדיקה\n" + json.dumps(drafts, ensure_ascii=False, indent=2)

    start = time.time()
    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=system_prompt(artist_id),
            messages=[{"role": "user", "content": user_message}],
            output_config={"format": {"type": "json_schema", "schema": critique_schema(artist_id)}},
        )
    except anthropic.APIError as e:
        duration_ms = int((time.time() - start) * 1000)
        log_error(artist_id, "critic", MODEL, duration_ms, e, run_id)
        print(f"ERROR: {type(e).__name__}: {e}")
        raise
    duration_ms = int((time.time() - start) * 1000)

    # הסכמה מבטיחה JSON תקין, אבל לא מגינה מחיתוך: אם נגמרו הטוקנים, ה-JSON נקטע באמצע
    if response.stop_reason == "max_tokens":
        print(f"WARNING: response cut off at {MAX_TOKENS} tokens")
    elif response.stop_reason == "refusal":
        print("WARNING: model refused to answer")

    raw = "".join(block.text for block in response.content if block.type == "text")

    result = None
    success = False
    try:
        result = evaluate(json.loads(raw), [v["style"] for v in drafts["versions"]])
        success = True
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
        with open(output_path("output.txt"), "w", encoding="utf-8") as f:
            f.write(raw)
        print(f"Critic failed: {type(e).__name__}: {e} (stop_reason={response.stop_reason}). Raw answer saved to outputs/output.txt")

    cost, _ = log_call(artist_id, "critic", MODEL, response, duration_ms, success, run_id)
    return result, cost


# פוסט גרוע בכוונה: עובדות מומצאות, 3 אימוג'ים, שפה גנרית. המבקר חייב לדחות אותו.
BAD_SAMPLE = {
    "song": "פוסט על 'הולכת על זה', השיר הראשון שהפיק בעצמו, ועל מה שלמד מאז.",
    "drafts": {
        "versions": [
            {
                "style": "hype",
                "text": "שיר חדש בדרך 🙏🔥🎤\n\"הולכת על זה\" יוצא ביום שישי בספוטיפיי!!!\nאל תפספסו את הלהיט של השנה\nהלינק בביו",
            }
        ],
        "hashtags": ["#music", "#newmusic", "#viral", "#fyp", "#love", "#instagood", "#hit"],
    },
}


def load_recent_drafts(limit=3):
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            "SELECT song, output_json FROM drafts ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [(song, json.loads(output)) for song, output in rows]


def print_review(label, result):
    print(f"\n=== {label} ===")
    if result is None:
        print("  Critic failed")
        return
    for v in result["versions"]:
        status = "PASS" if v["passed"] else "FAIL"
        print(f"  {v['style']:<9} voice={v['voice']} format={v['format']} facts={v['facts']}  avg={v['average']}  {status}")
    print(f"  hashtags={result['hashtags_score']}")
    print(f"  best={result['best_style']}  approved={result['approved']}")


if __name__ == "__main__":
    run_id = new_run_id()
    results = []

    result, _ = review(BAD_SAMPLE["song"], BAD_SAMPLE["drafts"], run_id)
    print_review("known bad sample (must FAIL)", result)
    results.append({"song": BAD_SAMPLE["song"], "drafts": BAD_SAMPLE["drafts"], "critique": result})

    for i, (song, drafts) in enumerate(load_recent_drafts(3), 1):
        result, _ = review(song, drafts, run_id)
        print_review(f"recent draft {i}", result)
        results.append({"song": song, "drafts": drafts, "critique": result})

    with open(output_path("critique.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print("\nFull feedback saved to outputs/critique.json")
    print(f"Trace: python -m scripts.trace {run_id}")