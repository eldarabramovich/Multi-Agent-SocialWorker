import sqlite3
import sys
from core.logger import DB_PATH, init_db

init_db()

with sqlite3.connect(DB_PATH) as conn:
    if len(sys.argv) > 1:
        run_id = sys.argv[1]
    else:
        row = conn.execute(
            "SELECT run_id FROM llm_calls WHERE run_id IS NOT NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            print("No runs with run_id yet")
            sys.exit()
        run_id = row[0]

    rows = conn.execute(
        """SELECT agent, stop_reason, input_tokens, output_tokens, cost_usd, duration_ms,
                  success, error_type
           FROM llm_calls WHERE run_id = ? ORDER BY id""",
        (run_id,),
    ).fetchall()

print(f"Run {run_id}: {len(rows)} calls")

total_cost = 0
total_ms = 0
failed = 0
for i, (agent, stop, tokens_in, tokens_out, cost, ms, success, error_type) in enumerate(rows, 1):
    cost = cost or 0
    line = f"  {i}. {agent:<12} {stop:<10} in={tokens_in:<6} out={tokens_out:<6} ${cost:.5f}  {ms}ms"
    if error_type:
        line += f"  <-- {error_type}"
    elif not success:
        line += "  <-- FAILED (bad output)"
    if not success:
        failed += 1
    print(line)
    total_cost += cost
    total_ms += ms

print(f"Total: ${total_cost:.5f}, {total_ms / 1000:.1f}s, {failed} failed")
