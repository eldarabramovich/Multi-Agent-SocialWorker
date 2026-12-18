"""זיקוק: הופך את סיבות הדחייה של האמן לרשימה קצרה של כללים, לבדיקה ידנית.

הבעיה: בזיכרון נכנסות רק 5 הדחיות האחרונות. דחייה מלפני חודש נשכחת, גם אם היא חזרה 6 פעמים.
הפתרון: פעם בכמה זמן, מודל קורא את כל הדחיות ומקבץ אותן לכללים קצרים.

הכללים לא נכנסים לפרופיל לבד. הם נשמרים לקובץ, והאמן (או אתה) בוחר מה להעתיק ל-profile.md
או ל-artist.json. עיקרון 4: שואלים, לא מנחשים. כלל שגוי בפרופיל משפיע על כל פוסט.

הרצה:  python -m scripts.distill_rejections eldar
עלות: קריאה אחת ל-Haiku, פחות מסנט.
"""
import json
import sys
import time
from datetime import datetime

import anthropic
from dotenv import load_dotenv

from core.logger import log_call, new_run_id
from core.memory import _decisions
from core.utils import output_path

load_dotenv()
MODEL = "claude-haiku-5-5"
MAX_RULES = 7

SYSTEM = f"""אתה עוזר לאמן לנסח כללי כתיבה מתוך הדחיות שלו.
תקבל רשימה של פוסטים שהאמן דחה, ולכל אחד הסיבה שכתב ותחילת הטקסט שנדחה.

המשימה:
1. קבץ דחיות שאומרות את אותו דבר, גם אם הן מנוסחות אחרת.
2. לכל קבוצה כתוב כלל אחד קצר, בעברית, בצורה "בלי ..." או "רק ...". עד 12 מילים.
3. לכל כלל: כמה דחיות תומכות בו, ודוגמה אחת קצרה מהטקסט שנדחה.
4. עד {MAX_RULES} כללים, מהנפוץ לנדיר. דחייה בודדת שלא חוזרת: אל תהפוך אותה לכלל.
5. אל תמציא כללים שלא מופיעים בדחיות.

חשוב קצר. התשובה היא הרשימה, לא הניתוח.
"""

# כמו אצל הכותב והמבקר: ה-API אוכף את המבנה. ככה המודל עונה ישר ברשימה,
# ולא מבזבז את כל הטוקנים על חשיבה חופשית (ההרצות הראשונות נגמרו בלי תשובה)
SCHEMA = {
    "type": "object",
    "properties": {
        "rules": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "rule": {"type": "string"},
                    "count": {"type": "integer"},
                    "example": {"type": "string"},
                },
                "required": ["rule", "count", "example"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["rules"],
    "additionalProperties": False,
}


def collect(artist_id):
    rejected = [d for d in _decisions(artist_id, limit_runs=500)
                if d.get("decision") == "rejected" and d.get("reason")]
    lines = [f"- סיבה: {d['reason']}" + (f"\n  נדחה: {d['original'][:150]}" if d.get("original") else "")
             for d in rejected]
    return rejected, "\n".join(lines)


def main():
    if len(sys.argv) != 2:
        print("usage: python -m scripts.distill_rejections <artist_id>")
        sys.exit(1)
    artist_id = sys.argv[1]
    rejected, text = collect(artist_id)
    if len(rejected) < 3:
        print(f"Only {len(rejected)} rejections with a reason. Not enough to find patterns.")
        return

    client = anthropic.Anthropic(max_retries=3, timeout=60)
    start = time.time()
    response = client.messages.create(
        model=MODEL, max_tokens=8000, system=SYSTEM,
        messages=[{"role": "user", "content": f"הדחיות של האמן ({len(rejected)}):\n{text}"}],
        output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
    )
    cost, _ = log_call(artist_id, "distill", MODEL, response, int((time.time() - start) * 1000), True, new_run_id())
    raw = "".join(b.text for b in response.content if b.type == "text").strip()
    try:
        items = json.loads(raw)["rules"][:MAX_RULES]
    except (json.JSONDecodeError, KeyError):
        items = []
    # הסדר והפורמט נקבעים בקוד: מהנפוץ לנדיר
    items.sort(key=lambda r: -r["count"])
    rules = "\n".join(f'- **{r["rule"]}** ({r["count"]} דחיות). למשל: "{r["example"]}"' for r in items)
    if not rules:
        # ההרצה הראשונה החזירה קובץ ריק: כל הטוקנים הלכו על חשיבה (thinking) ולא נשאר לתשובה.
        # לא שומרים קובץ ריק בשקט: מסבירים מה קרה
        kinds = [b.type for b in response.content]
        print(f"No rules in the answer (stop_reason={response.stop_reason}, blocks={kinds}, cost ${cost:.4f})")
        return

    out = output_path(f"distilled_rules_{artist_id}_{datetime.now():%Y%m%d-%H%M}.md")
    out.write_text(
        f"# כללים מזוקקים מ-{len(rejected)} דחיות ({artist_id})\n\n"
        "לבדיקה ידנית. מה שנכון, להעתיק ל-profile.md (\"מה לא\") או ל-artist.json (\"rules\").\n\n"
        f"{rules}\n",
        encoding="utf-8",
    )
    # הטרמינל של Windows הופך עברית, אז הכללים בקובץ ולא במסך
    print(f"{len(rejected)} rejections -> {out}  (cost ${cost:.4f})")


if __name__ == "__main__":
    main()