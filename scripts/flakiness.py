"""תקציב אי-יציבות: כמה רעש יש במודל, ומה נחשב שינוי אמיתי.

הבעיה: אותו סט בדיוק נתן פעם 1 טיוטה שצריכה תיקון מתוך 12, ופעם 4. אם שינינו משהו בפרומפט
וראינו 4 -> 2, זה שיפור או מזל? בלי לדעת כמה המספר קופץ לבד, אי אפשר לענות.

מה הסקריפט עושה: מריץ את אותם נושאים כמה פעמים, בלי לשנות כלום, ומודד:
  - כמה פעמים הטיוטה הראשונה הפרה כלל (לכל נושא, ובממוצע)
  - כמה הגרסאות שונות זו מזו בין הרצות (גיוון: 0 = אותו טקסט, 1 = שונה לגמרי)
  - כמה טענות בלי מקור (בודק העיגון)
ובסוף: טווח הרעש של סט שלם. שינוי בתוך הטווח הוא רעש, לא שיפור.

הרצה:  python -m scripts.flakiness eldar              (3 נושאים × 5 הרצות, בערך 2 סנט)
        python -m scripts.flakiness eldar --cases 5 --runs 8
"""
import json
import math
import sys
from difflib import SequenceMatcher
from itertools import combinations

from agents.copywriter import write_post_checked
from core.artists import ARTISTS_DIR, load_artist
from core.memory import load_memory
from core.rules import credit_line, has_detail, ungrounded


def arg(name, default):
    return int(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def diversity(texts):
    """ממוצע של (1 - דמיון) בין כל זוג טקסטים. 0 = המודל כותב את אותו דבר בכל פעם"""
    pairs = list(combinations(texts, 2))
    if not pairs:
        return 0.0
    return sum(1 - SequenceMatcher(None, a, b).ratio() for a, b in pairs) / len(pairs)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--") and not a.isdigit()]
    if len(args) != 1:
        print("usage: python -m scripts.flakiness <artist_id> [--cases 3] [--runs 5]")
        sys.exit(1)
    artist_id = args[0]
    n_cases, n_runs = arg("--cases", 3), arg("--runs", 5)

    cases = json.loads((ARTISTS_DIR / artist_id / "golden.json").read_text(encoding="utf-8"))["cases"]
    # נושא בלי פרט יוצא שורת קרדיט שנבנית בקוד: הוא תמיד זהה, אין בו מה למדוד
    songs = [c["song"] for c in cases if not credit_line(c["song"]) and has_detail(c["song"])][:n_cases]
    genre = load_artist(artist_id).get("genre", "")
    print(f"{len(songs)} topics × {n_runs} runs, nothing changed between runs\n")

    rates, total_cost = [], 0.0
    for song in songs:
        memory, _ = load_memory(artist_id, song=song)
        fixes, ungrounded_versions, by_style = 0, 0, {}
        for _ in range(n_runs):
            drafts, cost = write_post_checked(song, memory=memory, artist_id=artist_id)
            total_cost += cost or 0
            if drafts is None:
                continue
            fixes += bool(drafts.get("rule_fix_round"))
            for v in drafts["versions"]:
                by_style.setdefault(v["style"], []).append(v["text"])
                ungrounded_versions += bool(ungrounded(v["text"], [song, genre]))
        rate = fixes / n_runs
        rates.append(rate)
        div = sum(diversity(t) for t in by_style.values()) / max(len(by_style), 1)
        print(f"  {song.splitlines()[0][:50]:<50}  rule fix: {fixes}/{n_runs}  "
              f"diversity: {div:.2f}  ungrounded: {ungrounded_versions}/{n_runs * 3}")

    # טווח הרעש של סט של 12 נושאים: כל נושא מפר כלל בהסתברות p, בלי קשר לאחרים (בינומי).
    # סטיית התקן היא sqrt(n·p·(1-p)), ו-95% מההרצות נופלות בטווח של בערך 2 סטיות תקן
    p = sum(rates) / len(rates)
    n = 12
    sd = math.sqrt(n * p * (1 - p))
    low, high = max(0, round(n * p - 2 * sd)), min(n, round(n * p + 2 * sd))
    print(f"\nFirst drafts that break a rule: {p:.0%} of runs")
    print(f"On a {n}-topic set that means {n * p:.1f} on average, and anything from {low} to {high} "
          f"is normal noise (95%).")
    print(f"A change counts as real only if it lands outside {low}-{high} "
          "(or repeats across several runs).")
    print(f"cost ${total_cost:.3f}")


if __name__ == "__main__":
    main()