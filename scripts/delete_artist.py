"""מוחק את כל הנתונים של אמן, כי הבטחנו שאפשר להוריד הכול.

    python -m scripts.delete_artist <artist_id>

עוצרים קודם את הבוט והדשבורד. הסקריפט מראה מה יימחק, מבקש להקליד את שם האמן, מגבה, ורק אז מוחק:
  - data/artists/<id>/, ה-cache של המחקר שלו, וקובצי המדיה של הפוסטים שלו
  - כל השורות שלו ב-bandmate.db (הרצות, טיוטות, קריאות למודל, פוסטים, הזמנות)
  - ה-checkpoints של ההרצות שלו ב-checkpoints.db, גם כאלה שאין להם שורה ב-runs

בסוף הוא אומר מה נשאר במקומות שהוא לא מוחק: הגיבויים, .env, דוחות וההיסטוריה של git.
"""
import json
import re
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from core import health
from scripts import backup

DATA = Path("data")
# כמו שהאונבורדינג יוצר. בלי / . או *: השם נכנס לנתיב שנמחק
SAFE_ID = re.compile(r"[a-z0-9_]+")


class DeleteError(Exception):
    pass


def connect():
    """שני מסדי הנתונים בחיבור אחד, כדי שהמחיקה בשניהם תהיה transaction אחד: הכול או כלום"""
    if not (DATA / backup.MAIN_DB).exists():
        raise DeleteError(f"{backup.MAIN_DB} is missing in {DATA}")
    conn = sqlite3.connect(DATA / backup.MAIN_DB, timeout=30)
    # בלי checkpoints.db: מסד זמני ריק, ואז אין שם מה למחוק
    checkpoints = DATA / "checkpoints.db"
    conn.execute("ATTACH DATABASE ? AS cp", (str(checkpoints) if checkpoints.exists() else ":memory:",))
    return conn


def tables_with(conn, schema, column):
    """כל טבלה עם העמודה. טבלה שתתווסף בעתיד תימחק גם היא, בלי לזכור לעדכן כאן"""
    names = [r[0] for r in conn.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type = 'table'")]
    return [n for n in names if column in [r[1] for r in conn.execute(f'PRAGMA {schema}.table_info("{n}")')]]


def lost_threads(conn):
    """{thread_id: artist_id} ל-checkpoints שאין להם שורה בשום טבלה. הבעלים נקרא מתוך ה-state, ו-None = לא ידוע"""
    known = {r[0] for t in tables_with(conn, "main", "run_id") for r in conn.execute(f'SELECT run_id FROM "{t}"')}
    threads = {r[0] for t in tables_with(conn, "cp", "thread_id") for r in conn.execute(f'SELECT thread_id FROM cp."{t}"')}
    owners = dict.fromkeys(threads - known)
    for thread in owners:
        for kind, blob in conn.execute("SELECT type, checkpoint FROM cp.checkpoints WHERE thread_id = ?", (thread,)):
            try:
                state = JsonPlusSerializer().loads_typed((kind, blob))
                owners[thread] = state["channel_values"].get("artist_id") or owners[thread]
            except Exception:   # checkpoint שלא נקרא: הבעלים לא ידוע, וזה מדווח בסוף ולא נמחק בניחוש
                continue
    return owners


def find(conn, artist_id):
    """מה שייך לאמן: {"rows": {טבלה: כמה}, "runs": מזהי הרצות, "files": קבצים, "folder": התיקייה,
    "unknown": checkpoints שלא ידוע של מי הם}"""
    tables = tables_with(conn, "main", "artist_id")
    rows = {t: conn.execute(f'SELECT count(*) FROM "{t}" WHERE artist_id = ?', (artist_id,)).fetchone()[0] for t in tables}
    runs = {r[0] for t in tables if t in tables_with(conn, "main", "run_id")
            for r in conn.execute(f'SELECT run_id FROM "{t}" WHERE artist_id = ? AND run_id IS NOT NULL', (artist_id,))}
    lost = lost_threads(conn)
    runs |= {thread for thread, owner in lost.items() if owner == artist_id}
    for t in tables_with(conn, "cp", "thread_id"):
        rows[t] = sum(conn.execute(f'SELECT count(*) FROM cp."{t}" WHERE thread_id = ?', (r,)).fetchone()[0] for r in runs)
    files = list((DATA / "research_cache").glob(f"????-??-??-{artist_id}.json"))
    if "posts" in tables:
        media = (DATA / "media").resolve()
        paths = [Path(r[0]) for r in conn.execute("SELECT media_path FROM posts WHERE artist_id = ?", (artist_id,))]
        files += [p for p in paths if p.exists() and p.resolve().parent == media]   # רק עותקים שלנו
    folder = DATA / "artists" / artist_id
    return {"rows": rows, "runs": runs, "files": files, "folder": folder if folder.exists() else None,
            "unknown": sorted(thread for thread, owner in lost.items() if owner is None)}


def delete(conn, artist_id, found):
    with conn:
        for t in tables_with(conn, "cp", "thread_id"):
            conn.executemany(f'DELETE FROM cp."{t}" WHERE thread_id = ?', [(r,) for r in found["runs"]])
        for t in tables_with(conn, "main", "artist_id"):
            conn.execute(f'DELETE FROM "{t}" WHERE artist_id = ?', (artist_id,))
    # DELETE רק מסמן את הדפים כפנויים, והטקסט נשאר בקובץ. VACUUM כותב את הקובץ מחדש בלעדיו
    conn.execute("VACUUM main")
    conn.execute("VACUUM cp")
    for path in found["files"]:
        path.unlink(missing_ok=True)
    if found["folder"]:
        shutil.rmtree(found["folder"])


def env_names(folder):
    """שמות המשתנים של האמן ב-.env, כדי לומר מה להסיר ידנית. רק שמות, לא ערכים"""
    try:
        config = json.loads((folder / "artist.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    return [n for n in (config.get("chat_env"), *(config.get("instagram") or {}).values()) if n]


def run(artist_id, ask):
    if not SAFE_ID.fullmatch(artist_id):
        raise DeleteError(f"not a valid artist id: {artist_id!r}")
    if health.is_alive():
        raise DeleteError("the bot is running. Stop the bot and the dashboard first")
    with closing(connect()) as conn:
        found = find(conn, artist_id)
        if not found["folder"] and not any(found["rows"].values()):
            raise DeleteError(f"nothing found for {artist_id}")
        names = env_names(found["folder"]) if found["folder"] else []

        print(f"About to delete everything of '{artist_id}':")
        print(f"  folder: {found['folder'] or '-'}")
        for table, count in found["rows"].items():
            print(f"  {table}: {count} rows")
        print(f"  files (research cache, media): {len(found['files'])}")
        try:
            answer = ask(f"\nType {artist_id} to delete, anything else to stop: ")
        except EOFError:
            answer = ""
        if answer.strip() != artist_id:
            raise DeleteError("not confirmed")

        archive = backup.create()
        print(f"Backup: {archive}")
        try:
            delete(conn, artist_id, found)
        except (sqlite3.Error, OSError) as e:
            raise DeleteError(f"{type(e).__name__}: {e}. Run it again, or restore from {archive}") from e
        remaining = find(conn, artist_id)
        if remaining["folder"] or remaining["files"] or any(remaining["rows"].values()):
            raise DeleteError(f"some data is still there. Run it again, or restore from {archive}")

    print(f"\nDeleted '{artist_id}'. Still holding data of this artist, delete by hand:")
    print(f"  - backups: {archive.name} and any older backup (also at the cloud provider)")
    print(f"  - .env: {', '.join(names) or 'no variables found'}, then restart the bot")
    if remaining["unknown"]:
        print(f"  - checkpoints.db: owner unknown, not deleted: {', '.join(remaining['unknown'])}")
    print("  - outputs/, data/eval_*.csv, old files in data/: search for the artist's name, in Hebrew too")
    print("  - git: commit the removal of the folder. Old commits still hold it, and the repo is public")
    print("  - the other computer, and posts already on Instagram")


def main(args=None, ask=input):
    args = sys.argv[1:] if args is None else args
    if len(args) != 1:
        print("usage: python -m scripts.delete_artist <artist_id>")
        return 1
    try:
        run(args[0], ask)
    except (DeleteError, backup.BackupError) as e:
        print(f"Stopped: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
