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
from core.logger import DB_PATH
from core.utils import output_path

DETAIL_MARK = "מה האמן אמר"
MAX_CASES = 12
MAX_HASHTAGS = 5
SIMILAR_TO_REJECTED = 0.6  # דמיון (0 עד 1) לטקסט שהאמן כבר דחה

# הכללים ההתחלתיים לכל אמן. אחרי build הם נשמרים ב-golden.json, ושם עורכים אותם
DEFAULT_RULES = {
    "eldar": {
        "banned_phrases": [
            "keep coming back", "for a while", "something new every time", "notice something new",
            "one of the bands i play", "wanted to try", "drop a comment", "let me know",
            "follow for more", "turn it up", "asking for a raise", "negotiat",
        ],
        # הכללות על קושי ("השיר קשה", "מטורף"). עובדה טכנית כמו "the hardest part was the muting" מותרת
        "banned_patterns": [r"\b(so|is|was|pretty|really|super) (hard|difficult|tricky)\b",
                            r"\bcrazy\b", r"\beasy\b"],
        "no_questions": True,
    },
}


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
    data = {"cases": [{"song": s} for s in cases], **DEFAULT_RULES.get(artist_id, {})}
    golden_path(artist_id).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {len(cases)} cases ({len(with_detail[: MAX_CASES - 3])} with the artist's detail) "
          f"to {golden_path(artist_id)}")
    print("Read it once: remove cases that don't make sense, and edit the rules if needed.")


# ---------- run: הקופירייטר על כל הסט, ובדיקת הכללים בקוד ----------

def rejected_texts(artist_id):
    from core.memory import _decisions
    return [d["original"] for d in _decisions(artist_id, limit_runs=500)
            if d.get("decision") == "rejected" and d.get("original")]


def check_version(text, hashtags, rules, has_detail, rejected):
    """מחזיר רשימה של הכללים שהגרסה הפרה. ריקה = עברה"""
    problems = []
    low = text.lower()
    for phrase in rules.get("banned_phrases", []):
        if phrase.lower() in low:
            problems.append(f"phrase:{phrase}")
    for pattern in rules.get("banned_patterns", []):
        if re.search(pattern, low):
            problems.append(f"pattern:{pattern}")
    if rules.get("no_questions") and "?" in text:
        problems.append("question")
    if len(hashtags) > MAX_HASHTAGS:
        problems.append(f"hashtags:{len(hashtags)}")
    if "#" in text:
        problems.append("hashtag_in_text")
    if not has_detail:
        # בלי פרט מהאמן: שורת קרדיט אחת בלבד, בלי משפטי מילוי
        sentences = [s for s in re.split(r"[.!?\n]+", text) if s.strip()]
        if len(sentences) > 1:
            problems.append("filler_without_detail")
    for old in rejected:
        if SequenceMatcher(None, low, old.lower()).ratio() >= SIMILAR_TO_REJECTED:
            problems.append("similar_to_rejected")
            break
    return problems


def run(artist_id):
    from agents.copywriter import write_post
    from core.memory import load_memory

    data = json.loads(golden_path(artist_id).read_text(encoding="utf-8"))
    memory, _ = load_memory(artist_id)  # כמו בפרודקשן: הקופירייטר מקבל את הזיכרון
    rejected = rejected_texts(artist_id)
    expected_styles = sorted(styles_for(artist_id))

    rows, broken = [], Counter()
    total_cost = 0.0
    for i, case in enumerate(data["cases"], 1):
        song = case["song"]
        has_detail = DETAIL_MARK in song
        print(f"[{i}/{len(data['cases'])}] {song.splitlines()[0][:60]}")
        try:
            drafts, cost = write_post(song, memory=memory, artist_id=artist_id)
        except Exception as e:
            rows.append({"case": i, "style": "-", "passed": False, "problems": f"error:{type(e).__name__}", "text": ""})
            broken["error"] += 1
            continue
        total_cost += cost or 0
        styles = sorted(v["style"] for v in drafts["versions"])
        if styles != expected_styles:
            broken["wrong_styles"] += 1
        for v in drafts["versions"]:
            problems = check_version(v["text"], drafts["hashtags"], data, has_detail, rejected)
            for p in problems:
                broken[p.split(":")[0]] += 1
            rows.append({"case": i, "style": v["style"], "passed": not problems,
                         "problems": " | ".join(problems), "text": v["text"]})

    versions = [r for r in rows if r["style"] != "-"]
    passed = sum(r["passed"] for r in versions)
    print(f"\nPassed: {passed}/{len(versions)} versions ({100 * passed / max(len(versions), 1):.0f}%)"
          f"  ·  cost ${total_cost:.3f}")
    if broken:
        print("Broken rules:")
        for rule, n in broken.most_common():
            print(f"  {rule:<24} {n}")
    for r in rows:
        if not r["passed"]:
            print(f"\n  case {r['case']} · {r['style']} · {r['problems']}\n  {r['text']}")

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    path = output_path(f"golden_{artist_id}_{stamp}.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: עברית נפתחת נכון באקסל
        writer = csv.DictWriter(f, fieldnames=["case", "style", "passed", "problems", "text"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nSaved {path}")


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("build", "run"):
        print("Usage: python -m scripts.golden_set build|run <artist_id>")
        sys.exit(1)
    {"build": build, "run": run}[sys.argv[1]](sys.argv[2])