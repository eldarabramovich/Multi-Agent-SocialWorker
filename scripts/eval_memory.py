# שלב 5, צעד 2: האם הזיכרון באמת עוזר?
# אותם מקרים בדיוק, פעם בלי זיכרון ופעם עם זיכרון. המבקר נותן ציון לשניהם, ומשווים.
# הפעלה מתיקיית השורש:  python -m scripts.eval_memory 5
# המספר = כמה מקרים מתוך data/eval_cases.json (ברירת מחדל 5)
import csv
import json
import sys
from datetime import datetime
from pathlib import Path
from statistics import mean

from agents.copywriter import ARTIST_ID, write_post
from agents.critic import CRITERIA, review
from core.logger import new_run_id
from core.memory import load_memory

COST_PER_PAIR = 0.065  # בערך: 2 טיוטות (זול) + 2 ביקורות (רוב העלות)
MODES = ("without", "with")


def scores_of(critique):
    """ממוצע של כל קריטריון על פני שלוש הגרסאות, וגם הממוצע של הגרסה הטובה ביותר"""
    result = {c: mean(v[c] for v in critique["versions"]) for c in CRITERIA}
    result["best"] = max(v["average"] for v in critique["versions"])
    return result


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    cases = json.loads(Path("data/eval_cases.json").read_text(encoding="utf-8"))[:limit]

    memory, size = load_memory(ARTIST_ID)
    if not memory:
        sys.exit("Memory is empty: approve or edit a few posts first")

    print(f"Memory: {size} human decisions")
    print(f"Cases: {len(cases)}, estimated cost ~${len(cases) * COST_PER_PAIR:.2f}")
    if input("Continue? [y/N] ").strip().lower() != "y":
        sys.exit()

    run_id = new_run_id()
    results = []   # שורה לכל מקרה ומצב
    rows = []      # לקובץ ה-CSV: כל הטקסטים, כדי שאדם יוכל לקרוא ולהשוות

    for case in cases:
        for mode in MODES:
            print(f"{case['id']:<22} {mode:<8}", end=" ", flush=True)
            drafts, _ = write_post(case["input"], run_id=run_id, memory=memory if mode == "with" else None)
            if drafts is None:
                print("copywriter failed")
                continue
            critique, _ = review(case["input"], drafts, run_id=run_id)
            if critique is None:
                print("critic failed")
                continue
            s = scores_of(critique)
            print(f"voice={s['voice']:.2f} best={s['best']:.2f}")
            results.append({"case": case["id"], "mode": mode, **s})
            for v in critique["versions"]:
                text = next(d["text"] for d in drafts["versions"] if d["style"] == v["style"])
                rows.append([case["id"], mode, v["style"], v["voice"], v["format"], v["facts"], v["average"], text, v["feedback"]])

    # ---------- סיכום ----------
    print("\n=== Average per criterion (all versions) ===")
    print(f"{'':<8}" + "".join(f"{c:>9}" for c in [*CRITERIA, "best"]))
    summary = {}
    for mode in MODES:
        mine = [r for r in results if r["mode"] == mode]
        if not mine:
            continue
        summary[mode] = {c: mean(r[c] for r in mine) for c in [*CRITERIA, "best"]}
        print(f"{mode:<8}" + "".join(f"{summary[mode][c]:>9.2f}" for c in [*CRITERIA, "best"]))
    if len(summary) == 2:
        delta = {c: summary["with"][c] - summary["without"][c] for c in summary["with"]}
        print(f"{'delta':<8}" + "".join(f"{delta[c]:>+9.2f}" for c in delta))

    # בכמה מקרים הזיכרון עזר, הזיק, או לא שינה (לפי voice)
    by_case = {}
    for r in results:
        by_case.setdefault(r["case"], {})[r["mode"]] = r["voice"]
    pairs = [v for v in by_case.values() if len(v) == 2]
    better = sum(v["with"] > v["without"] for v in pairs)
    worse = sum(v["with"] < v["without"] for v in pairs)
    print(f"\nvoice per case: better {better}, worse {worse}, same {len(pairs) - better - worse}")

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    out_path = f"data/eval_memory_{stamp}.csv"
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["case_id", "memory", "style", "voice", "format", "facts", "average", "text", "critic_feedback"])
        writer.writerows(rows)
    print(f"Texts side by side: {out_path}")
    print(f"Trace: python -m scripts.trace {run_id}")


if __name__ == "__main__":
    main()