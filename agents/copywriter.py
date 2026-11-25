from dotenv import load_dotenv
from pathlib import Path
import anthropic
import json
import time
from core.logger import init_db, log_call, log_error, save_draft, new_run_id
from core.utils import extract_json, output_path

load_dotenv()
client = anthropic.Anthropic(max_retries=3)
init_db()

ARTIST_ID = "bason"
MODEL = "claude-haiku-5-5"
MAX_TOKENS = 4000

profile = Path("data/artist_profile.md").read_text(encoding="utf-8")

FORMAT = """
## המשימה שלך
כתוב 3 גרסאות שונות של פוסט, בשורות קצרות כמו בדוגמאות:
1. hype: אנרגטית, עם קריאה לפעולה
2. personal: אישית ורגשית
3. funny: עם הומור
- השתמש בדוגמאות של האמן כדי ללמוד את הקול שלו, לא כדי להעתיק. אסור להעתיק משפטים שלמים מהדוגמאות.
- ביטויי חתימה קצרים של האמן (כמו "תכתבו לי אתם" או "שימו אוזן") מותרים, אבל לכל היותר פעם אחת בכל שלוש הגרסאות יחד.
- האשטאגים רק בשדה hashtags, לא בתוך הטקסט של הגרסאות.
- רק גרסה אחת מתוך השלוש מסתיימת בבקשה מהקהל לכתוב בתגובות. השתיים האחרות מסתיימות אחרת.
- עובדות רק מהתיאור או מהפרופיל. רגשות ודעות של האמן מותרים, פרטים מומצאים לא.

החזר JSON בלבד, בלי שום טקסט לפני או אחרי, במבנה הזה:
{
  "versions": [
    {"style": "hype", "text": "..."},
    {"style": "personal", "text": "..."},
    {"style": "funny", "text": "..."}
  ],
  "hashtags": ["#rap", "..."]
}
"""

SYSTEM_PROMPT = f"""
אתה כותב את הפוסטים לאינסטגרם של האמן שמתואר למטה.
כתוב בדיוק בקול שלו, לפי הדוגמאות.

{profile}
""" + FORMAT


def build_user_message(song, research=None, previous=None, feedback=None):
    message = f"כתוב פוסט על:\n{song}"
    if research:
        message += (
            "\n\n## טרנדים עדכניים מהחוקר\n"
            "השתמש בהם רק אם הם מתאימים לקול של האמן. הקול חשוב יותר מהטרנד.\n"
            + json.dumps(research, ensure_ascii=False, indent=2)
        )
    if previous and feedback:
        message += (
            "\n\n## הטיוטה הקודמת שלך\n"
            + json.dumps(previous, ensure_ascii=False, indent=2)
            + "\n\n## ההערות של העורך\n"
            + feedback
            + "\n\nכתוב מחדש את שלוש הגרסאות לפי ההערות. "
            "גרסה שעברה אפשר לשפר בעדינות. גרסה שלא עברה צריך לשנות באמת, לא רק להחליף מילה."
        )
    return message


def write_post(song, run_id=None, research=None, previous=None, feedback=None):
    if run_id is None:
        run_id = new_run_id()

    start = time.time()
    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_user_message(song, research, previous, feedback)}],
        )
    except anthropic.APIError as e:
        duration_ms = int((time.time() - start) * 1000)
        log_error(ARTIST_ID, "copywriter", MODEL, duration_ms, e, run_id)
        print(f"ERROR: {type(e).__name__}: {e}")
        raise
    duration_ms = int((time.time() - start) * 1000)

    if response.stop_reason == "max_tokens":
        print(f"WARNING: response cut off at {MAX_TOKENS} tokens")

    raw = "".join(block.text for block in response.content if block.type == "text")

    data = None
    success = False
    try:
        data = extract_json(raw)
        success = True
    except json.JSONDecodeError:
        with open(output_path("output.txt"), "w", encoding="utf-8") as f:
            f.write(raw)
        print("Model did not return valid JSON. Raw answer saved to outputs/output.txt")

    cost, call_id = log_call(ARTIST_ID, "copywriter", MODEL, response, duration_ms, success, run_id)

    if success:
        save_draft(ARTIST_ID, call_id, song, data)

    return data, cost


if __name__ == "__main__":
    song = "השיר 'פרגולות' מתוך האלבום החדש. יוצא בשבוע הבא."
    data, cost = write_post(song)

    if data:
        with open(output_path("output.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print("Valid JSON. Versions:", [v["style"] for v in data["versions"]])

    print(f"Cost: ${cost:.6f}")