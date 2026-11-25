import json
import csv
from pathlib import Path
from datetime import datetime
from agents.copywriter import write_post
from core.logger import new_run_id

run_id = new_run_id()
cases = json.loads(Path("data/eval_cases.json").read_text(encoding="utf-8"))

rows = []
total_cost = 0

for case in cases:
    print(f"Running: {case['id']}")
    data, cost = write_post(case["input"], run_id=run_id)
    total_cost += cost or 0

    if data is None:
        rows.append([case["id"], case["input"], "ERROR", "", "", ""])
        continue

    for version in data["versions"]:
        rows.append([case["id"], case["input"], version["style"], version["text"], "", ""])

stamp = datetime.now().strftime("%Y%m%d-%H%M")
out_path = f"data/eval_{stamp}.csv"

with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["case_id", "input", "style", "text", "score_1_to_5", "comment"])
    writer.writerows(rows)

print(f"Done: {len(cases)} cases, total cost ${total_cost:.4f}")
print(f"File for scoring: {out_path}")
print(f"Trace: python -m scripts.trace {run_id}")
