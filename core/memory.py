# שלב 5: "זיכרון". לפני שהקופירייטר כותב, הוא מקבל את מה שהאמן אישר, ערך ודחה לאחרונה.
# בלי אימון מודל: הלמידה היא בפרומפט. ככה זה עובד כבר מכמה דוגמאות, ואפשר לראות בדיוק מה המודל קיבל.
import json
import sqlite3

from dotenv import load_dotenv

from core.artists import load_artist
from core.logger import DB_PATH

load_dotenv()

MAX_GOOD = 5        # כמה דוגמאות של "ככה הוא כותב"
MAX_REJECTED = 5    # כמה סיבות דחייה
MAX_CHARS = 600     # פוסט ארוך מזה נחתך, כדי שהזיכרון לא ינפח את הפרומפט

def _decisions(artist_id, limit_runs=30):
    """כל ההחלטות של האדם, מהחדשה לישנה, כולל דחיות באמצע הרצה"""
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            """SELECT human_decision, result_json FROM runs
               WHERE artist_id = ? AND human_decision IS NOT NULL
               ORDER BY COALESCE(updated_at, started_at) DESC LIMIT ?""",
            (artist_id, limit_runs),
        ).fetchall()

    decisions = []
    for final, result in rows:
        if json.loads(final).get("excluded"):
            continue  # מישהו סימן את ההרצה הזאת כטעות (/forget בבוט)
        history = (json.loads(result) or {}).get("human_history") if result else None
        # הרצות מלפני ה-interrupt שמרו רק החלטה אחת, בלי היסטוריה
        items = history if history else [json.loads(final)]
        decisions.extend(reversed(items))  # החדשה קודם
    # לומדים רק מהאמן עצמו: מה-chat_ids שלו בטלגרם, ומהחלטות בדשבורד (בלי chat_id).
    # החלטות של מישהו אחר (למשל בדיקות של המפתח) לא מלמדות את הקול של האמן
    learn_from = set(load_artist(artist_id).get("chat_ids", []))
    return [d for d in decisions if d.get("chat_id") is None or d.get("chat_id") in learn_from]


def _short(text):
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "..."


def load_memory(artist_id):
    """מחזיר (טקסט לפרומפט, כמה החלטות נכנסו). טקסט ריק אם אין עדיין החלטות"""
    decisions = _decisions(artist_id)
    # עריכות קודם: הן מראות בדיוק מה האמן שינה. אישורים אחריהן
    edited = [d for d in decisions if d["decision"] == "edited"]
    approved = [d for d in decisions if d["decision"] == "approved"]
    good = (edited + approved)[:MAX_GOOD]
    rejected = [d for d in decisions if d["decision"] == "rejected" and d.get("reason")][:MAX_REJECTED]

    if not good and not rejected:
        return "", 0

    parts = []
    if good:
        parts.append(
            "## מה האמן בחר לאחרונה\n"
            "אלה פוסטים שהוא אישר או תיקן בעצמו לאחרונה. הם משקפים את הקול שלו היום, "
            "ולכן הם חשובים יותר מהדוגמאות הישנות בפרופיל. למד מהם את הסגנון, אל תעתיק משפטים.\n"
            "העובדות בפוסטים האלה (מספרים, תאריכים, פרויקטים) נכונות לזמן שבו הם נכתבו בלבד. "
            "אל תשתמש בהן כעובדות בפוסט החדש: עובדות רק מהתיאור או מהפרופיל."
        )
        for d in good:
            if d["decision"] == "edited":
                parts.append(
                    "### האמן ערך את מה שנכתב לו\n"
                    f"מה שנכתב:\n{_short(d['original'])}\n\n"
                    f"מה שהוא היה מעלה:\n{_short(d['text'])}"
                )
            else:
                parts.append(f"### האמן אישר בלי שינוי\n{_short(d['text'])}")

    if rejected:
        lines = "\n".join(f"- {d['reason']}" for d in rejected)
        parts.append(f"## מה האמן דחה ולמה\nהימנע מהדברים האלה:\n{lines}")

    return "\n\n".join(parts), len(good) + len(rejected)


if __name__ == "__main__":
    # בדיקה: python -m core.memory
    text, count = load_memory("bason")
    print(f"{count} decisions in memory")
    # הטקסט בעברית, אז שומרים לקובץ במקום להדפיס (הטרמינל הופך עברית)
    from core.utils import output_path
    with open(output_path("memory.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    print("Saved to outputs/memory.txt")