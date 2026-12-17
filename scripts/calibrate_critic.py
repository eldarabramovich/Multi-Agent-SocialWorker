# שלב 5, צעד 2: כמה אפשר לסמוך על המבקר?
# משווים את מה שהמבקר אמר (סטטוס וציון) למה שהאמן החליט בפועל, על אותה גרסה.
# אין כאן קריאות למודל: רק קריאה של ההחלטות ששמורות בטבלת runs. חינם.
# הפעלה מתיקיית השורש:  python -m scripts.calibrate_critic eldar [since]
# since (לא חובה) = רק הרצות מהתאריך הזה, למשל 2026-12-17, כדי לא לערבב תקופות של פרומפטים שונים
import csv
import json
import sqlite3
import sys
from collections import Counter
from statistics import mean

from core.artists import DEFAULT_ARTIST, load_artist
from core.logger import DB_PATH
from core.utils import output_path

DECISIONS = ("approved", "edited", "rejected")


def score_bucket(score):
    if score is None:
        return "unknown"
    if score >= 4.5:
        return "4.5-5"
    if score >= 4:
        return "4-4.5"
    return "<4"


def first_decisions(artist_id, since=None):
    """לכל הרצה: מה המבקר אמר, ומה האמן החליט על הגרסה הראשונה שהוא ראה.
    הגרסה הראשונה היא ההשוואה הנקייה: אחריה המבקר כבר לא מחליט לבד"""
    learn_from = set(load_artist(artist_id).get("chat_ids", []))
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            """SELECT run_id, status, best_average, human_decision, result_json FROM runs
               WHERE artist_id = ? AND human_decision IS NOT NULL AND started_at >= ?
               ORDER BY started_at""",
            (artist_id, since or ""),
        ).fetchall()

    out = []
    for run_id, status, best_average, final, result in rows:
        final = json.loads(final)
        if final.get("excluded") or final.get("decision") not in DECISIONS:
            continue  # /forget, או הרצה שבוטלה בלי החלטה
        if final.get("chat_id") is not None and final.get("chat_id") not in learn_from:
            continue  # לא האמן
        history = (json.loads(result) or {}).get("human_history") if result else None
        first = (history or [final])[0]
        # הרצות ישנות לא שמרו critic_average. אם היה סבב אנושי אחד בלבד,
        # best_average של ההרצה הוא הציון של הגרסה שהוא ראה
        score = first.get("critic_average")
        if score is None and len(history or [final]) == 1:
            score = best_average
        out.append({
            "run_id": run_id,
            # מה המבקר חשב על הגרסה. בהרצות חדשות זה נשמר בהחלטה עצמה,
            # כי כשאין סבבי שכתוב, סטטוס ההרצה כבר לא משקף את דעת המבקר
            "critic_status": ({True: "approved", False: "flagged"}[first["critic_approved"]]
                              if first.get("critic_approved") is not None else status),
            "critic_score": score,
            "human_first": first["decision"],
            "human_final": final["decision"],
            "style": first.get("style"),
        })
    return out


def main():
    artist_id = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ARTIST
    since = sys.argv[2] if len(sys.argv) > 2 else None
    rows = first_decisions(artist_id, since)
    if not rows:
        print(f"No decisions for {artist_id}")
        return

    base = sum(r["human_first"] == "approved" for r in rows) / len(rows)
    print(f"Critic calibration for {artist_id}: {len(rows)} runs" + (f" since {since}" if since else ""))
    # קו הבסיס: אם המבקר מועיל, אחוז האישור אחרי "approved" שלו צריך להיות גבוה מזה
    print(f"Baseline: the artist approves {100 * base:.0f}% of first versions\n")

    # 1. המבקר העביר / סימן, מול ההחלטה הראשונה של האמן
    print("Critic verdict vs. artist's first decision")
    print(f"{'critic':<10}" + "".join(f"{d:>10}" for d in DECISIONS) + f"{'agree %':>10}")
    for verdict in ("approved", "flagged"):
        group = [r for r in rows if r["critic_status"] == verdict]
        if not group:
            continue
        counts = Counter(r["human_first"] for r in group)
        # "הסכמה": המבקר העביר והאמן אישר בלי שינוי, או המבקר סימן והאמן לא אישר כמו שזה
        agree = counts["approved"] if verdict == "approved" else counts["edited"] + counts["rejected"]
        print(f"{verdict:<10}" + "".join(f"{counts[d]:>10}" for d in DECISIONS)
              + f"{100 * agree / len(group):>9.0f}%")

    # 2. האם ציון גבוה אומר שהאמן מאשר?
    print("\nCritic score vs. artist's first decision")
    print(f"{'score':<10}" + "".join(f"{d:>10}" for d in DECISIONS) + f"{'approve %':>11}")
    for bucket in ("4.5-5", "4-4.5", "<4", "unknown"):
        group = [r for r in rows if score_bucket(r["critic_score"]) == bucket]
        if not group:
            continue
        counts = Counter(r["human_first"] for r in group)
        print(f"{bucket:<10}" + "".join(f"{counts[d]:>10}" for d in DECISIONS)
              + f"{100 * counts['approved'] / len(group):>10.0f}%")

    # 3. ממוצע הציון לפי ההחלטה: אם הממוצעים קרובים, הציון לא מבחין בין טוב לרע
    print("\nAverage critic score by artist's first decision")
    for d in DECISIONS:
        scores = [r["critic_score"] for r in rows if r["human_first"] == d and r["critic_score"] is not None]
        if scores:
            print(f"  {d:<10} {mean(scores):.2f}  (n={len(scores)})")

    # 4. הכי חשוב לבדוק ידנית: המבקר היה בטוח, והאמן לא קיבל כמו שזה
    misses = [r for r in rows if (r["critic_score"] or 0) >= 4.5 and r["human_first"] != "approved"]
    print(f"\nHigh score (>=4.5) but not approved as-is: {len(misses)}")
    for r in misses:
        print(f"  {r['run_id']}  {r['critic_score']}  {r['style']}  -> {r['human_first']}")

    path = output_path(f"critic_calibration_{artist_id}.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nSaved {path}")


if __name__ == "__main__":
    main()