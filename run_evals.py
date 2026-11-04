import json
import csv
from pathlib import Path
from datetime import datetime
from copywriter import write_post

cases = json.loads(Path("data/eval_cases.json").read_text(encoding="utf-8"))

rows = []
total_cost = 0

for case in cases:
    print(f"מריץ: {case['id']}")
    data, cost = write_post(case["input"])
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

print(f"סיום: {len(cases)} מקרים, עלות כוללת ${total_cost:.4f}")
print(f"הקובץ לדירוג: {out_path}")