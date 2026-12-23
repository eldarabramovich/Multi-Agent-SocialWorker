"""מדידה של סוכן הקליטה על סט קבוע של הודעות (scripts/intake_cases.json).

שלושה מספרים:
  type accuracy   בכמה הודעות הסוג זוהה נכון
  ask precision   מכל הפעמים שהבוט ישאל שאלה, בכמה באמת היה חסר משהו
                  (נמוך = הבוט מציק, כמו ספירת המילים)
  ask recall      מכל הפעמים שבאמת היה חסר משהו, בכמה הבוט שאל
                  (נמוך = הכותב ממציא, כי לא שאלו)
  exact missing   בכמה הודעות רשימת החסרים זהה בדיוק לתווית
                  (מחמיר יותר: "הופעה הלילה" שחסר בה רק מקום, ולא גם תאריך)

קריאה שנכשלה (רשת, API) לא נספרת בשום מדד: היא מדווחת בנפרד.
אחרת תקלת אינטרנט נראית כמו טעות של המודל (קרה ב-24.12: 9 מתוך 20 נכשלו, ו-55% במקום 100%).

מה חשוב יותר? recall: שאלה מיותרת עולה לאמן שנייה, פרט חסר עולה פוסט עם המצאה.

הפעלה:  python -m scripts.eval_intake eldar      (20 קריאות, בערך 2 סנט)
"""
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from agents.intake import parse_message
from core.logger import new_run_id
from core.utils import output_path

CASES_PATH = Path(__file__).with_name("intake_cases.json")


def ratio(good, total):
    return f"{good}/{total} ({good / total:.0%})" if total else "–"


def main():
    artist_id = sys.argv[1] if len(sys.argv) > 1 else "eldar"
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    run_id = new_run_id()
    rows = []
    for i, case in enumerate(cases, 1):
        result = parse_message(case["text"], artist_id, run_id=run_id)
        got_type = result["type"] if result else None
        got_missing = result["missing"] if result else None
        rows.append({
            "case": i,
            "text": case["text"],
            "type_expected": case["type"],
            "type_got": got_type,
            "type_ok": got_type == case["type"],
            "missing_expected": case["missing"],
            "missing_got": got_missing,
            # השאלה שהבוט ישאל או לא: זה מה שהאמן מרגיש
            "should_ask": bool(case["missing"]),
            "would_ask": bool(got_missing) if result else None,
            "slots": json.dumps(result["slots"], ensure_ascii=False) if result else "",
        })
        print(f"{i:2}/{len(cases)} type={got_type} missing={got_missing}")

    ok = [r for r in rows if r["type_got"] is not None]
    failed = len(rows) - len(ok)
    asked = [r for r in ok if r["would_ask"]]
    needed = [r for r in ok if r["should_ask"]]
    asked_and_needed = [r for r in asked if r["should_ask"]]

    print()
    print(f"type accuracy:  {ratio(sum(r['type_ok'] for r in ok), len(ok))}")
    print(f"ask precision:  {ratio(len(asked_and_needed), len(asked))}")
    print(f"ask recall:     {ratio(len(asked_and_needed), len(needed))}")
    exact = sum(sorted(r["missing_got"]) == sorted(r["missing_expected"]) for r in ok)
    print(f"exact missing:  {ratio(exact, len(ok))}")
    if failed:
        print(f"failed calls:   {failed} of {len(rows)} - not counted. Rerun for real numbers")
    for r in ok:
        if not r["type_ok"] or sorted(r["missing_got"]) != sorted(r["missing_expected"]):
            print(f"  wrong: case {r['case']} type={r['type_got']} missing={r['missing_got']} "
                  f"expected {r['type_expected']} {r['missing_expected']}")
            # המשבצות שהמודל מילא: בלי זה צריך לפתוח את ה-CSV כדי להבין למה
            print(f"         slots={r['slots']}")

    out = output_path(f"intake_eval_{artist_id}_{datetime.now():%Y%m%d-%H%M}.csv")
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    # הטרמינל של Windows הופך עברית: הפירוט המלא בקובץ, ונפתח יפה באקסל
    print(f"details -> {out}")


if __name__ == "__main__":
    main()