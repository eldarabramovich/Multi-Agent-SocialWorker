# שלב 5, צעד 2: סט בדיקות קבוע (golden set)
# אותם נושאים בכל פעם, והקוד בודק את הכללים. אחרי כל שינוי בפרומפט מריצים, ורואים אם משהו נשבר.
# זה לא בודק אם הפוסט "טוב": את זה האמן שופט. זה בודק שאף כלל קשיח לא הופר.
#
# הפעלה מתיקיית השורש:
#   python -m scripts.golden_set build eldar     בונה את הסט מתוך פוסטי האימון (פעם אחת)
#   python -m scripts.golden_set run eldar       מריץ את הקופירייטר על כל הסט ובודק (בערך 1-2 סנט לנושא)
import csv
import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from core.artists import ARTISTS_DIR, styles_for
from core.rules import DETAIL_MARK, FACT_MARK, check_text, credit_line, has_detail as detail_in, load_rules, ungrounded
from core.logger import DB_PATH
from core.utils import output_path

MAX_CASES = 12
SIMILAR_TO_REJECTED = 0.6  # דמיון (0 עד 1) לטקסט שהאמן כבר דחה

def golden_path(artist_id):
    return ARTISTS_DIR / artist_id / "golden.json"


# ---------- build: בחירת הנושאים מתוך פוסטי האימון ----------

def build(artist_id):
    with sqlite3.connect(DB_PATH) as conn:
        songs = [row[0] for row in conn.execute(
            "SELECT song FROM runs WHERE artist_id = ? ORDER BY started_at DESC", (artist_id,))]
    unique = list(dict.fromkeys(s.strip() for s in songs if s and s.strip()))
    with_detail = [s for s in unique if DETAIL_MARK in s]
    without = [s for s in unique if DETAIL_MARK not in s]
    # רוב הסט עם פרט מהאמן, וכמה בלי: שני המצבים צריכים לעבוד
    cases = with_detail[: MAX_CASES - 3] + without[:3]
    data = {"cases": [{"song": s} for s in cases]}
    golden_path(artist_id).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {len(cases)} cases ({len(with_detail[: MAX_CASES - 3])} with the artist's detail) "
          f"to {golden_path(artist_id)}")
    print("Read it once and remove cases that don't make sense. The rules live in artist.json under \"rules\".")


def add_facts(artist_id, count=3):
    """מוסיף לסט נושאים עם עובדה מהמחקר, מתוך פוסטי אימון אמיתיים שהאמן כבר עשה.
    בלי זה הסט מודד רק את מסלול "פרט מהאמן", ולא את המסלול שבו האמן רק לוחץ על עובדה"""
    path = golden_path(artist_id)
    data = json.loads(path.read_text(encoding="utf-8"))
    existing = {c["song"] for c in data["cases"]}
    with sqlite3.connect(DB_PATH) as conn:
        songs = [row[0] for row in conn.execute(
            "SELECT song FROM runs WHERE artist_id = ? AND song LIKE ? ORDER BY started_at DESC",
            (artist_id, f"%{FACT_MARK}%"))]
    new = [s for s in dict.fromkeys(songs) if s not in existing][:count]
    if not new:
        print(f"No new researched-fact topics found. Do a /practice with 🔎 first.")
        return
    data["cases"].extend({"song": s} for s in new)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Added {len(new)} researched-fact cases. The set now has {len(data['cases'])} cases:")
    for s in new:
        print(f"  {s.splitlines()[0]}")


# ---------- run: הקופירייטר על כל הסט, ובדיקת הכללים בקוד ----------

def rejected_texts(artist_id):
    from core.memory import _decisions
    return [d["original"] for d in _decisions(artist_id, limit_runs=500)
            if d.get("decision") == "rejected" and d.get("original")]


def check_version(text, hashtags, rules, has_detail, rejected):
    """הבדיקות של core/rules.py, ועוד דמיון לפוסטים שהאמן דחה (רק כאן: צריך את ה-DB)"""
    problems = check_text(text, hashtags, rules, has_detail)
    for old in rejected:
        if SequenceMatcher(None, text.lower(), old.lower()).ratio() >= SIMILAR_TO_REJECTED:
            problems.append("similar_to_rejected")
            break
    return problems


def run(artist_id, mode=None, model=None):
    from agents.copywriter import write_post_checked
    from core.memory import load_memory

    data = json.loads(golden_path(artist_id).read_text(encoding="utf-8"))
    # הכללים מ-artist.json, כמו בפרודקשן. golden.json ישן שעוד מחזיק כללים: הם נוספים
    rules = {**{k: data[k] for k in ("banned_phrases", "banned_patterns", "no_questions") if k in data},
             **load_rules(artist_id)}
    # recent / relevant (RAG). ברירת המחדל: מה שכתוב ב-artist.json, כמו בפרודקשן
    from core.memory import memory_mode
    mode = mode or memory_mode(artist_id)
    print(f"memory mode: {mode}" + (f" · model: {model}" if model else ""))
    rejected = rejected_texts(artist_id)
    expected_styles = sorted(styles_for(artist_id))
    from core.artists import load_artist
    artist_genre = load_artist(artist_id).get("genre", "")

    rows, broken = [], Counter()
    total_cost = 0.0
    fix_rounds = 0
    for i, case in enumerate(data["cases"], 1):
        song = case["song"]
        has_detail = detail_in(song)  # פרט מהאמן או עובדה שהוא בחר מהמחקר
        print(f"[{i}/{len(data['cases'])}] {song.splitlines()[0][:60]}")
        try:
            # אותה פונקציה כמו בפרודקשן: כולל שורת הקרדיט וסבב התיקון של הכללים
            # כמו בפרודקשן: זיכרון לכל נושא בנפרד, כי ב-relevant הוא תלוי בשיר
            memory, _ = load_memory(artist_id, song=song, mode=mode)
            drafts, cost = write_post_checked(song, memory=memory, artist_id=artist_id, model=model)
        except Exception as e:
            rows.append({"case": i, "style": "-", "passed": False, "problems": f"error:{type(e).__name__}", "text": ""})
            broken["error"] += 1
            continue
        total_cost += cost or 0
        if drafts is not None and drafts.get("rule_fix_round"):
            fix_rounds += 1
        if drafts is None:
            # גם אחרי ניסיון חוזר לא היו 3 גרסאות: נספר ככישלון, לא מפיל את כל ההרצה
            rows.append({"case": i, "style": "-", "passed": False, "problems": "error:invalid_answer", "text": ""})
            broken["error"] += 1
            continue
        styles = sorted(v["style"] for v in drafts["versions"])
        if styles != expected_styles:
            broken["wrong_styles"] += 1
        for v in drafts["versions"]:
            # שורת קרדיט נבנית בקוד בכוונה. דמיון שלה לפוסט שנדחה ידוע ולא נספר ככישלון
            problems = check_version(v["text"], drafts["hashtags"], rules, has_detail,
                                     [] if credit_line(song) else rejected)
            for p in problems:
                broken[p.split(":")[0]] += 1
            # עיגון: נמדד בנפרד ולא נכנס ל-Passed. קודם בודקים כמה מהאזעקות אמיתיות (precision),
            # ורק אם הבודק מדויק מספיק הופכים אותו לכלל שנאכף בבוט
            # מקורות: הנושא (כולל הפרט או העובדה) והז'אנר של האמן. בהרצה הראשונה "5" מ-"5-string"
            # סומן, אבל הוא הגיע מה-genre ב-artist.json: לא המצאה, אלא מידע מהפרופיל
            claims = ungrounded(v["text"], [song, artist_genre])
            rows.append({"case": i, "style": v["style"], "passed": not problems,
                         "problems": " | ".join(problems), "text": v["text"],
                         "ungrounded": " | ".join(claims)})

    versions = [r for r in rows if r["style"] != "-"]
    passed = sum(r["passed"] for r in versions)
    # נושא שנכשל לגמרי = 3 גרסאות שנכשלו. אחרת הוא נעלם מהמכנה והאחוז עולה בלי סיבה
    total = len(versions) + 3 * sum(r["style"] == "-" for r in rows)
    print(f"\nPassed: {passed}/{total} versions ({100 * passed / max(total, 1):.0f}%)"
          f"  ·  cost ${total_cost:.3f}")
    # המדד שבאמת זז בין הרצות: כמה טיוטות ראשונות הפרו כלל והיו צריכות סבב תיקון
    print(f"First drafts that needed a rule fix: {fix_rounds}/{len(data['cases'])}")
    if broken:
        print("Broken rules:")
        for rule, n in broken.most_common():
            print(f"  {rule:<24} {n}")
    for r in rows:
        if not r["passed"]:
            print(f"\n  case {r['case']} · {r['style']} · {r['problems']}\n  {r['text']}")

    flagged = [r for r in rows if r.get("ungrounded")]
    print(f"\nUngrounded claims: {len(flagged)}/{len(versions)} versions "
          "(names or numbers that appear in no input. For each: real invention, or false alarm?)")
    for r in flagged:
        print(f"  case {r['case']} · {r['style']} · {r['ungrounded']}\n    {r['text']}")

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    path = output_path(f"golden_{artist_id}_{stamp}.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: עברית נפתחת נכון באקסל
        # model ו-mode בכל שורה: בלי זה, דף Insights ערבב הרצות של Haiku ו-Sonnet באותו גרף
        writer = csv.DictWriter(f, fieldnames=["case", "style", "passed", "problems", "ungrounded", "text", "model", "mode"],
                                restval="")
        writer.writeheader()
        from agents.copywriter import MODEL as DEFAULT_MODEL
        writer.writerows({**r, "model": model or DEFAULT_MODEL, "mode": mode} for r in rows)
    print(f"\nSaved {path}")


if __name__ == "__main__":
    # python -m scripts.golden_set run eldar [recent|relevant] [--model claude-sonnet-5-5]
    args = sys.argv[1:]
    model = None
    if "--model" in args:
        i = args.index("--model")
        model = args[i + 1]
        del args[i:i + 2]
    if len(args) < 2 or args[0] not in ("build", "run", "add-facts"):
        print("Usage: python -m scripts.golden_set build|run|add-facts <artist_id> [recent|relevant] [--model <name>]")
        sys.exit(1)
    if args[0] == "run":
        run(args[1], args[2] if len(args) > 2 else None, model)
    elif args[0] == "add-facts":
        add_facts(args[1])
    else:
        build(args[1])