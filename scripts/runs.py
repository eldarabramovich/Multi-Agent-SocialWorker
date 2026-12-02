import sqlite3
import sys
from core.logger import DB_PATH, init_db

init_db()

limit = int(sys.argv[1]) if len(sys.argv) > 1 else 10

with sqlite3.connect(DB_PATH) as conn:
    rows = conn.execute(
        """SELECT run_id, started_at, status, revisions, best_style, best_average,
                  total_cost_usd, duration_ms, flag_reason
           FROM runs ORDER BY started_at DESC LIMIT ?""",
        (limit,),
    ).fetchall()

if not rows:
    print("No pipeline runs yet")
    sys.exit()

print(f"Last {len(rows)} runs:")
for run_id, started, status, revs, style, avg, cost, ms, reason in rows:
    line = f"  {run_id}  {started}  {status:<9}"
    if status != "running":
        line += f" rev={revs if revs is not None else '-'}  best={style or '-':<9} avg={avg if avg is not None else '-':<5}"
        line += f" ${cost or 0:.4f}  {(ms or 0) / 1000:.1f}s"
    if reason:
        line += f"  <-- {reason}"
    print(line)