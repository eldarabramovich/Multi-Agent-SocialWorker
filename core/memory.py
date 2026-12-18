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


def training_progress(artist_id):
    """כמה פוסטים האמן כבר החליט עליהם, ואיך. לא מוגבל ל-30 כמו הזיכרון: סופרים הכול"""
    learn_from = set(load_artist(artist_id).get("chat_ids", []))
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            """SELECT human_decision, result_json FROM runs
               WHERE artist_id = ? AND human_decision IS NOT NULL
               ORDER BY COALESCE(updated_at, started_at) DESC""",
            (artist_id,),
        ).fetchall()

    counts = {"approved": 0, "edited": 0, "rejected": 0}
    streak, streak_open = 0, True   # כמה פוסטים אחרונים ברצף עברו בלי אף דחייה
    reasons = []                    # סיבות הדחייה האחרונות, מהחדשה לישנה
    for final, result in rows:
        final = json.loads(final)
        if final.get("excluded") or final.get("decision") not in counts:
            continue  # /forget, או הרצה שבוטלה (dismissed) בלי החלטה אמיתית
        if final.get("chat_id") is not None and final.get("chat_id") not in learn_from:
            continue  # מישהו אחר, לא האמן
        counts[final["decision"]] += 1
        history = (json.loads(result) or {}).get("human_history") if result else None
        rejections = [d for d in (history or [final]) if d.get("decision") == "rejected"]
        reasons.extend(d["reason"] for d in reversed(rejections) if d.get("reason"))
        if streak_open:
            if rejections:
                streak_open = False
            else:
                streak += 1
    return {"posts": sum(counts.values()), **counts, "clean_streak": streak, "recent_reasons": reasons[:5]}


def _short(text):
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "..."


def load_memory(artist_id):
    """מחזיר (טקסט לפרומפט, כמה החלטות נכנסו). טקסט ריק אם אין עדיין החלטות"""
    decisions = _decisions(artist_id)
    # עריכות קודם: הן מראות בדיוק מה האמן שינה. אישורים אחריהן
    # דוגמה "טובה" שמפרה כלל קשיח לא נכנסת: אחרת הפרופיל אומר "בלי קריאות לפעולה"
    # והזיכרון מראה פוסט מאושר עם "Drop a comment below" (הסט הקבוע: 9 מתוך 12 טיוטות ראשונות)
    from core.rules import check_text, load_rules
    rules = load_rules(artist_id)
    breaks_rules = lambda d: bool(check_text(d.get("text") or "", [], rules, detail=True))
    edited = [d for d in decisions if d["decision"] == "edited" and not breaks_rules(d)]
    approved = [d for d in decisions if d["decision"] == "approved" and not breaks_rules(d)]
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
        # גם הטקסט שנדחה, לא רק הסיבה: "שימוש חוזר" לא מובן בלי לראות על מה נאמר
        lines = "\n".join(
            f"- {d['reason']}" + (f"\n  (על הגרסה: {d['original'][:150]})" if d.get("original") else "")
            for d in rejected
        )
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