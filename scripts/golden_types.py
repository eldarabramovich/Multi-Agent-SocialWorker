# שלב 6.5: סט בדיקות לכל סוג פוסט, לא רק קאברים.
# golden_set.py מודד קאברים, והמספרים שלו מושווים להיסטוריה. לכן זה סט נפרד ולא תוספת אליו.
# נבדק הכותב בלבד: הסוג נתון, וסוכן הקליטה נמדד לבד ב-eval_intake.
#
# בנוסף לכללים של האמן: השפה, בלי "קאבר" בפוסט שהוא לא קאבר, והאם הפרטים החשובים נכנסו.
#
# הפעלה מתיקיית השורש (בערך 2 סנט):
#   python -m scripts.golden_types eldar
# סט משלו לאמן: data/artists/<id>/golden_types.json, באותו מבנה
import csv
import json
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from agents.intake import build_topic
from core.artists import ARTISTS_DIR, language_for, load_artist
from core.rules import check_text, is_request, load_rules, ungrounded, with_language
from core.utils import output_path

CASES_PATH = Path(__file__).with_name("golden_types.json")
WORKERS = 4  # במקביל: פחות המתנה, ועדיין רחוק ממגבלת הקצב של ה-API
CALLED_COVER = re.compile(r"\bcover\b|קאבר", re.I)


def load_cases(artist_id=None):
    """הסט של האמן, אם יש לו (data/artists/<id>/golden_types.json), אחרת הסט הכללי"""
    own = ARTISTS_DIR / artist_id / "golden_types.json" if artist_id else None
    path = own if own and own.exists() else CASES_PATH
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def topic_for_case(case, artist_id):
    """(הנושא לכותב, השפה), בדיוק כמו שהבוט בונה אחרי הקליטה"""
    language = language_for(artist_id, case["type"], case.get("language"))
    topic = build_topic({"type": case["type"], "slots": case.get("slots", {})}, case["message"], load_artist(artist_id))
    return with_language(topic, language), language


def check(case, text, hashtags, rules, language):
    """כל הבעיות בגרסה אחת. ריק = עברה"""
    problems = check_text(text, hashtags, rules, detail=True, language=language, cover=False)
    if CALLED_COVER.search(text):
        problems.append("called_cover")
    if is_request(text):   # ההוראה לבוט הגיעה לפוסט כמו שהיא
        problems.append("echoed_request")
    low = text.lower()
    problems += [f"missing:{options[0]}" for options in case["must_mention"] if not any(o in low for o in options)]
    problems += [f"must_not:{phrase}" for phrase in case.get("must_not", []) if phrase in low]
    return problems


def run_case(number, case, artist_id):
    from agents.copywriter import write_post_checked
    from core.memory import load_memory

    base = {"case": number, "type": case["type"]}
    topic, language = topic_for_case(case, artist_id)
    try:
        memory, _ = load_memory(artist_id, song=topic)
        drafts, cost = write_post_checked(topic, memory=memory, artist_id=artist_id)
    except Exception as e:
        return [{**base, "style": "-", "passed": False, "problems": f"error:{type(e).__name__}", "text": str(e)[:200]}], 0, False
    if drafts is None:
        return [{**base, "style": "-", "passed": False, "problems": "error:invalid_answer", "text": ""}], cost or 0, False
    rules = load_rules(artist_id)
    # הפרטים באנגלית הם גם מקור: "Friday" הוא תרגום של "שישי" ולא המצאה
    sources = [topic, load_artist(artist_id).get("genre", ""), *(o for options in case["must_mention"] for o in options)]
    rows = []
    for v in drafts["versions"]:
        problems = check(case, v["text"], drafts["hashtags"], rules, language)
        rows.append({**base, "style": v["style"], "passed": not problems, "problems": " | ".join(problems),
                     "ungrounded": " | ".join(ungrounded(v["text"], sources)),
                     "text": v["text"], "hashtags": " ".join(drafts["hashtags"])})
    return rows, cost or 0, bool(drafts.get("rule_fix_round"))


def run(artist_id):
    cases = load_cases(artist_id)
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(lambda pair: run_case(*pair, artist_id), enumerate(cases, 1)))
    rows = [r for case_rows, _, _ in results for r in case_rows]

    print("\nBy type:")
    for kind in dict.fromkeys(c["type"] for c in cases):
        mine = [r for r in rows if r["type"] == kind]
        # נושא שנכשל לגמרי = 3 גרסאות שנכשלו, כמו ב-golden_set
        print(f"  {kind:<8} {sum(r['passed'] for r in mine)}/{sum(3 if r['style'] == '-' else 1 for r in mine)}")
    total = sum(3 if r["style"] == "-" else 1 for r in rows)
    print(f"Passed: {sum(r['passed'] for r in rows)}/{total} versions  ·  cost ${sum(c for _, c, _ in results):.3f}")
    print(f"First drafts that needed a rule fix: {sum(f for _, _, f in results)}/{len(cases)}")
    for rule, n in Counter(p.split(":")[0] for r in rows for p in r["problems"].split(" | ") if p).most_common():
        print(f"  {rule:<20} {n}")

    print("\nAll versions (the rules can't judge the voice, so read them):")
    for r in rows:
        mark = "OK  " if r["passed"] else "FAIL"
        extra = f" · ungrounded: {r['ungrounded']}" if r.get("ungrounded") else ""
        print(f"\n{mark} case {r['case']} · {r['type']} · {r['style']} {r['problems']}{extra}\n{r['text']}\n{r.get('hashtags', '')}")

    # לא golden_*: הדף Insights קורא את השם הזה, והיה מערבב קאברים עם שאר הסוגים באותו גרף
    path = output_path(f"types_{artist_id}_{datetime.now():%Y%m%d-%H%M}.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f, fieldnames=["case", "type", "style", "passed", "problems", "ungrounded", "text", "hashtags"], restval="")
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nSaved {path}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m scripts.golden_types <artist_id>")
    run(sys.argv[1])
