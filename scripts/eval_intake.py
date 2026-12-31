"""מדידה של סוכן הקליטה על סט קבוע של הודעות (scripts/intake_cases.json).

שלושה מספרים:
  type accuracy   בכמה הודעות הסוג זוהה נכון
  ask precision   מכל הפעמים שהבוט ישאל שאלה, בכמה באמת היה חסר משהו
                  (נמוך = הבוט מציק, כמו ספירת המילים)
  ask recall      מכל הפעמים שבאמת היה חסר משהו, בכמה הבוט שאל
                  (נמוך = הכותב ממציא, כי לא שאלו)
  event           בכמה הודעות זוהה נכון מה לשאול על אירוע עתידי (או שאין מה)
  exact missing   בכמה הודעות רשימת החסרים זהה בדיוק לתווית
                  (מחמיר יותר: "הופעה הלילה" שחסר בה רק מקום, ולא גם תאריך)

קריאה שנכשלה (רשת, API) לא נספרת בשום מדד: היא מדווחת בנפרד.
אחרת תקלת אינטרנט נראית כמו טעות של המודל (קרה ב-24.12: 9 מתוך 20 נכשלו, ו-55% במקום 100%).

מה חשוב יותר? recall: שאלה מיותרת עולה לאמן שנייה, פרט חסר עולה פוסט עם המצאה.

שני סטים:
  intake_cases.json    סט הכוונון: הפרומפט שופר מולו, אז 100% שם הוא לא הוכחה
  intake_holdout.json  סט holdout: לא מכווננים מולו. אם גם כאן הציון גבוה, השיפור כללי
                       ולא overfitting. הודעה שתיקנו לפיה את הפרומפט עוברת לסט הכוונון

הודעה עם "language" בתווית בודקת גם זיהוי של בקשה מפורשת לשפה ("בעברית").

הפעלה:
  python -m scripts.eval_intake eldar             סט הכוונון (בערך 2 סנט)
  python -m scripts.eval_intake eldar --holdout   סט ה-holdout
"""
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from agents.intake import missing_event, parse_message
from core.logger import new_run_id
from core.utils import output_path

CASES_PATH = Path(__file__).with_name("intake_cases.json")
HOLDOUT_PATH = Path(__file__).with_name("intake_holdout.json")


def ratio(good, total):
    return f"{good}/{total} ({good / total:.0%})" if total else "–"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    holdout = "--holdout" in sys.argv
    artist_id = args[0] if args else "eldar"
    path = HOLDOUT_PATH if holdout else CASES_PATH
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    print(f"set: {path.name} ({len(cases)} messages)")
    run_id = new_run_id()
    rows = []
    with ThreadPoolExecutor(4) as pool:   # במקביל: אותן קריאות, פחות המתנה
        results = list(pool.map(lambda c: parse_message(c["text"], artist_id, run_id=run_id), cases))
    for i, (case, result) in enumerate(zip(cases, results), 1):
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
            "should_ask": bool(case["missing"] or case.get("event_missing")),
            "would_ask": bool(got_missing or missing_event(result)) if result else None,
            "event_expected": case.get("event_missing", []),
            "event_got": missing_event(result) if result else None,
            "event": json.dumps(result.get("event"), ensure_ascii=False) if result else "",
            "slots": json.dumps(result["slots"], ensure_ascii=False) if result else "",
            # משבצות רשות שחייבות להימצא. missing לא מכסה אותן, כי הן רשות
            "slots_not_found": [s for s in case.get("slots", []) if result and s not in result["slots"]],
            # with ו-hook שהמודל מילא בלי שהתווית אומרת כך: לבדוק בעין אם זו המצאה
            "slots_extra": [s for s in ("with", "hook") if result and s in result["slots"] and s not in case.get("slots", [])],
            # רק להודעות שבהן ביקשו שפה במפורש. בשאר אין מה לבדוק
            "language_expected": case.get("language", ""),
            "language_got": (result.get("language") or "") if result else "",
        })
        print(f"{i:2}/{len(cases)} type={got_type} missing={got_missing} event_missing={missing_event(result)}")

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
    print(f"event:          {ratio(sum(r['event_got'] == r['event_expected'] for r in ok), len(ok))}")
    for r in ok:
        if r["event_got"] != r["event_expected"]:
            print(f"  wrong event: case {r['case']} got={r['event_got']} expected={r['event_expected']} event={r['event']}")
    labeled = sum(len(c.get("slots", [])) for c, result in zip(cases, results) if result)
    if labeled:
        lost = sum(len(r["slots_not_found"]) for r in rows)
        print(f"optional slots: {ratio(labeled - lost, labeled)}")
    for r in ok:
        if r["slots_not_found"] or r["slots_extra"]:
            print(f"  slots: case {r['case']} not found={r['slots_not_found']} extra={r['slots_extra']} got={r['slots']}")
    asked_language = [r for r in ok if r["language_expected"]]
    if asked_language:
        good = sum(r["language_got"] == r["language_expected"] for r in asked_language)
        print(f"language asked: {ratio(good, len(asked_language))}")
        for r in asked_language:
            if r["language_got"] != r["language_expected"]:
                print(f"  wrong language: case {r['case']} got={r['language_got'] or 'none'} "
                      f"expected={r['language_expected']}  text={r['text']}")
    # הכיוון ההפוך: הודעה בעברית בלי בקשה לא אמורה להחזיר "he"
    false_language = [r for r in ok if not r["language_expected"] and r["language_got"]]
    if false_language:
        print(f"language false alarms: {len(false_language)} "
              f"(cases {', '.join(str(r['case']) for r in false_language)})")
    if failed:
        print(f"failed calls:   {failed} of {len(rows)} - not counted. Rerun for real numbers")
    for r in ok:
        if not r["type_ok"] or sorted(r["missing_got"]) != sorted(r["missing_expected"]):
            print(f"  wrong: case {r['case']} type={r['type_got']} missing={r['missing_got']} "
                  f"expected {r['type_expected']} {r['missing_expected']}")
            # המשבצות שהמודל מילא: בלי זה צריך לפתוח את ה-CSV כדי להבין למה
            print(f"         slots={r['slots']}")

    name = "holdout" if holdout else "eval"
    out = output_path(f"intake_{name}_{artist_id}_{datetime.now():%Y%m%d-%H%M}.csv")
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    # הטרמינל של Windows הופך עברית: הפירוט המלא בקובץ, ונפתח יפה באקסל
    print(f"details -> {out}")


if __name__ == "__main__":
    main()
