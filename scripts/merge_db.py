# איחוד הנתונים משני מחשבים: מוסיף ל-data/ שלך את מה שיש רק במחשב השני.
# לא מוחק כלום ולא כופל: מה שכבר קיים נשאר, ומה שחסר נוסף.
# לפני שמשנים משהו נשמר גיבוי ב-data/backup-<זמן>/
#
# הפעלה מתיקיית השורש (הבוט והדשבורד כבוים!):
#   python -m scripts.merge_db "C:\path\to\laptop\data" --dry-run    קודם: מה היה מתווסף, בלי לשנות כלום
#   python -m scripts.merge_db "C:\path\to\laptop\data"              האיחוד עצמו
# התיקייה שמעבירים = תיקיית data שהגיעה מהמחשב השני (עם bandmate.db ו-checkpoints.db)
import json
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path

from core.artists import create_chats_table
from core.logger import DB_PATH, init_db

DATA = Path("data")
DECISIONS = ("approved", "edited", "rejected")   # dismissed = הרצה שבוטלה, לא החלטה של האמן


def columns(conn, schema, table):
    return [row[1] for row in conn.execute(f"PRAGMA {schema}.table_info({table})")]


def common_columns(conn, table, skip=()):
    """רק עמודות שקיימות בשני הצדדים: אחד המחשבים אולי לפני מיגרציה"""
    other = set(columns(conn, "other", table))
    return [c for c in columns(conn, "main", table) if c in other and c not in skip]


def read_only(path):
    """פותחים את הקובץ של המחשב השני לקריאה בלבד. checkpoints.db ישן (לפני 28.12) שמור במצב WAL,
    ובפתיחה רגילה SQLite מנסה ליצור לידו קבצי עזר. מקובץ שחולץ מארכיון זה נכשל"""
    return Path(path).resolve().as_uri() + "?mode=ro&immutable=1"


def backup():
    folder = DATA / f"backup-{datetime.now():%Y%m%d-%H%M%S}"
    folder.mkdir(exist_ok=True)
    for name in ("bandmate.db", "checkpoints.db"):
        if (DATA / name).exists():
            shutil.copy2(DATA / name, folder / name)
    print(f"Backup: {folder}")


def merge_main(other_path, target=None):
    target = target or DB_PATH
    init_db(target)  # מוודא שהטבלאות והעמודות קיימות אצלך
    conn = sqlite3.connect(target, uri=True)
    conn.execute("ATTACH DATABASE ? AS other", (read_only(other_path),))
    counts = {}

    # runs: אותו run_id בשני הצדדים = הגרסה שזזה אחרונה מנצחת (למשל החלטה שנוספה אחר כך)
    cols = common_columns(conn, "runs")
    col_list = ", ".join(cols)
    last = "COALESCE({t}.updated_at, {t}.finished_at, {t}.started_at)"
    before = conn.total_changes
    conn.execute(f"""
        INSERT OR REPLACE INTO main.runs ({col_list})
        SELECT {col_list} FROM other.runs o
        WHERE NOT EXISTS (SELECT 1 FROM main.runs m WHERE m.run_id = o.run_id)
           OR {last.format(t='o')} > (SELECT {last.format(t='m')} FROM main.runs m WHERE m.run_id = o.run_id)
    """)
    counts["runs"] = conn.total_changes - before

    # llm_calls: id נוצר מחדש. קריאה זהה = אותו זמן, סוכן והרצה. שומרים מיפוי id ישן -> חדש בשביל drafts
    cols = common_columns(conn, "llm_calls", skip=("id",))
    id_map, added = {}, 0
    for row in conn.execute(f"SELECT id, {', '.join(cols)} FROM other.llm_calls").fetchall():
        old_id, values = row[0], dict(zip(cols, row[1:]))
        found = conn.execute(
            "SELECT id FROM main.llm_calls WHERE created_at = ? AND agent = ? AND run_id IS ?",
            (values["created_at"], values["agent"], values.get("run_id")),
        ).fetchone()
        if found:
            id_map[old_id] = found[0]
            continue
        cur = conn.execute(
            f"INSERT INTO main.llm_calls ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            list(values.values()),
        )
        id_map[old_id] = cur.lastrowid
        added += 1
    counts["llm_calls"] = added

    # drafts: מקושרות ל-llm_calls דרך call_id, אז מתרגמים את ה-id
    cols = common_columns(conn, "drafts", skip=("id",))
    added = 0
    for row in conn.execute(f"SELECT {', '.join(cols)} FROM other.drafts").fetchall():
        values = dict(zip(cols, row))
        if conn.execute("SELECT 1 FROM main.drafts WHERE created_at = ? AND song = ?",
                        (values["created_at"], values["song"])).fetchone():
            continue
        values["call_id"] = id_map.get(values.get("call_id"))
        conn.execute(f"INSERT INTO main.drafts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                     list(values.values()))
        added += 1
    counts["drafts"] = added

    # posts: פוסט זהה = אותו זמן יצירה ואותו קובץ
    cols = common_columns(conn, "posts", skip=("id",))
    added = 0
    for row in conn.execute(f"SELECT {', '.join(cols)} FROM other.posts").fetchall():
        values = dict(zip(cols, row))
        if conn.execute("SELECT 1 FROM main.posts WHERE created_at = ? AND media_path = ?",
                        (values["created_at"], values["media_path"])).fetchone():
            continue
        conn.execute(f"INSERT INTO main.posts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                     list(values.values()))
        added += 1
    counts["posts"] = added

    # chats: חיבורים לטלגרם. צ'אט שכבר מחובר אצלך נשאר כמו שהוא
    create_chats_table(conn)
    before = conn.total_changes
    if columns(conn, "other", "chats"):
        conn.execute("INSERT OR IGNORE INTO main.chats SELECT chat_id, artist_id, linked_at FROM other.chats")
    counts["chats"] = conn.total_changes - before

    conn.commit()
    conn.execute("DETACH DATABASE other")
    conn.close()
    return counts


def merge_checkpoints(other_path, target=None):
    """טבלאות של LangGraph. לכל שורה יש מפתח ייחודי, אז INSERT OR IGNORE מספיק"""
    target = target or DATA / "checkpoints.db"
    if not target.exists():
        shutil.copy2(other_path, target)
        return "copied"
    with closing(sqlite3.connect(target, uri=True)) as conn:
        conn.execute("ATTACH DATABASE ? AS other", (read_only(other_path),))
        tables = [r[0] for r in conn.execute("SELECT name FROM other.sqlite_master WHERE type = 'table'")]
        before = conn.total_changes
        for table in tables:
            if not conn.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                continue
            cols = ", ".join(common_columns(conn, table))
            conn.execute(f"INSERT OR IGNORE INTO main.{table} ({cols}) SELECT {cols} FROM other.{table}")
        conn.commit()
        return conn.total_changes - before


# ---------- dry-run ----------

def copy_as_is(name, folder):
    """העתקת קבצים רגילה, בלי לפתוח את המקור ב-SQLite: גם פתיחה וסגירה יכולות לשנות אותו (WAL)"""
    for side in ("", "-wal", "-journal"):
        if (DATA / (name + side)).exists():
            shutil.copyfile(DATA / (name + side), folder / (name + side))


def snapshot(path):
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        runs = {r["run_id"]: dict(r) for r in conn.execute("SELECT * FROM runs")}
        calls = {r["id"]: dict(r) for r in conn.execute("SELECT id, artist_id, run_id FROM llm_calls")}
    return runs, calls


def decided(run):
    return bool(run and run["human_decision"]) and json.loads(run["human_decision"]).get("decision") in DECISIONS


def per_artist(before, after):
    """{אמן: Counter}. measured = קריאות שלא שייכות לאף הרצה: סטים של בדיקות, וגם פיתוח מוקדם"""
    (old_runs, old_calls), (runs, calls) = before, after
    found = {}
    for run_id, run in runs.items():
        old = old_runs.get(run_id)
        if run == old:
            continue
        counts = found.setdefault(run["artist_id"], Counter())
        counts["updated" if old else "new"] += 1
        counts["decisions"] += decided(run) and not decided(old)
    for call_id in calls.keys() - old_calls.keys():
        counts = found.setdefault(calls[call_id]["artist_id"], Counter())
        counts["calls"] += 1
        counts["measured"] += calls[call_id]["run_id"] not in runs
    return found


def threads(path):
    with closing(sqlite3.connect(path)) as conn:
        return {r[0] for r in conn.execute("SELECT DISTINCT thread_id FROM checkpoints")}


def dry_run(other):
    """אותו קוד איחוד, על עותק בתיקייה זמנית. ככה המספרים הם מה שבאמת יקרה"""
    if not (DATA / "bandmate.db").exists():
        sys.exit(f"No bandmate.db in {DATA.resolve()}")
    with tempfile.TemporaryDirectory(prefix="merge-dry-run-") as tmp:
        tmp = Path(tmp)
        for name in ("bandmate.db", "checkpoints.db"):
            copy_as_is(name, tmp)
        copy = tmp / "bandmate.db"
        init_db(copy)
        before = snapshot(copy)
        counts = merge_main(other / "bandmate.db", copy)
        found = per_artist(before, snapshot(copy))

        print("DRY RUN: what a merge would add")
        columns_ = (("new", "new runs"), ("updated", "updated runs"), ("decisions", "decisions"),
                    ("calls", "llm calls"), ("measured", "of them measurements"))
        width = max([len(a) for a in found] + [6])
        print("artist".ljust(width), *(title.rjust(len(title)) for _, title in columns_), sep="  ")
        for artist, c in sorted(found.items()):
            print(artist.ljust(width), *(str(c[key]).rjust(len(title)) for key, title in columns_), sep="  ")
        print("also: " + ", ".join(f"{k} +{counts[k]}" for k in ("drafts", "posts", "chats")))

        target = tmp / "checkpoints.db"
        if not (other / "checkpoints.db").exists():
            print("checkpoints.db: not in the other folder")
        else:
            try:
                old = threads(target) if target.exists() else set()
                added = merge_checkpoints(other / "checkpoints.db", target)
                rows = "whole file copied" if added == "copied" else f"+{added} rows"
                print(f"checkpoints.db: {rows}, {len(threads(target) - old)} new conversations")
            except sqlite3.DatabaseError as e:
                print(f"checkpoints.db: would be skipped ({e})")
    print("This was a dry run: nothing was changed.")


def main():
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    # ארגומנט לא מוכר עוצר: טעות הקלדה ב---dry-run לא תריץ איחוד אמיתי
    if len(args) != 1 or args[0].startswith("-"):
        print('Usage: python -m scripts.merge_db "<path to the other computer\'s data folder>" [--dry-run]')
        sys.exit(1)
    other = Path(args[0])
    if other.resolve() == DATA.resolve():
        print("That's your own data folder. Point to the folder that came from the other computer.")
        sys.exit(1)
    if not (other / "bandmate.db").exists():
        print(f"No bandmate.db in {other}")
        sys.exit(1)
    if "--dry-run" in sys.argv:
        dry_run(other)
        return

    backup()
    counts = merge_main(other / "bandmate.db")
    print("bandmate.db: " + ", ".join(f"{k} +{v}" for k, v in counts.items()))
    if (other / "checkpoints.db").exists():
        try:
            result = merge_checkpoints(other / "checkpoints.db")
            print(f"checkpoints.db: {result if result == 'copied' else '+' + str(result) + ' rows'}")
        except sqlite3.DatabaseError as e:
            # בדרך כלל: הקובץ הועתק בזמן שהבוט רץ, בלי קובץ ה-WAL שלידו. ההיסטוריה כבר עברה,
            # ו-checkpoints רלוונטי רק להרצות שמחכות להחלטה
            print(f"checkpoints.db skipped ({e}). Runs from the other computer that were still "
                  "waiting for a decision can't be resumed here: close them with /close.")
    print("Done. Start the dashboard and check yesterday's runs.")


if __name__ == "__main__":
    main()