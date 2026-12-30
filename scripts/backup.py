"""גיבוי: שני מסדי הנתונים ותיקיות האמנים, לקובץ אחד ב-backups/. עובד גם כשהבוט רץ.

    python -m scripts.backup            גיבוי אחד עכשיו
    python -m scripts.backup --daemon   גיבוי פעם ביממה (השירות backup ב-docker-compose.prod.yml)
    python -m scripts.backup --check    קוד יציאה 0 אם יש גיבוי טרי (ה-health check של השירות)

לא מעתיקים את קובץ ה-DB כמו שהוא: העתקה באמצע כתיבה יוצאת פגומה. SQLite backup API נותן עותק עקבי.
בגיבוי אין .env ואין מדיה. הוא כן כולל נתונים אמיתיים, אז הוא לא נכנס לגיט.
השחזור: scripts/restore.py
"""
import json
import re
import sqlite3
import sys
import tarfile
import tempfile
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from core.notify import send_alert

DATA = Path("data")
BACKUPS = Path("backups")
MAIN_DB = "bandmate.db"
DATABASES = (MAIN_DB, "checkpoints.db")
MANIFEST = "manifest.json"
KEEP_DAYS = 7
EVERY = timedelta(hours=24)
STALE_AFTER = timedelta(hours=26)       # ל---check: יממה ועוד מרווח
LOOK_EVERY = 600                        # שניות
RETRY_AFTER = 6 * 3600
NAME = re.compile(r"^bandmate-(\d{8}-\d{6})\.tar\.gz$")


class BackupError(Exception):
    pass


def count_rows(path):
    """{טבלה: מספר שורות}. קודם בדיקת תקינות: DB פגום לא נחשב גיבוי"""
    try:
        with closing(sqlite3.connect(path)) as conn:
            problem = conn.execute("PRAGMA integrity_check(1)").fetchone()[0]
            if problem != "ok":
                raise BackupError(f"{path.name} is damaged: {problem[:200]}")
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            return {t: conn.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables}
    except sqlite3.DatabaseError as e:
        raise BackupError(f"{path.name} is damaged: {e}") from e


def copy_db(source, target):
    try:
        # mode=rw: קובץ שלא קיים הוא שגיאה, ולא DB ריק חדש
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=rw", uri=True, timeout=30)) as src, \
                closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
    except sqlite3.DatabaseError as e:
        raise BackupError(f"{source.name} could not be copied: {e}") from e


def create(now=None):
    """יוצר גיבוי ומחזיר את הנתיב. הקובץ מקבל את השם הסופי רק כשהוא שלם ונבדק"""
    now = now or datetime.now()
    if not (DATA / MAIN_DB).exists():
        raise BackupError(f"{MAIN_DB} is missing in {DATA}")
    BACKUPS.mkdir(parents=True, exist_ok=True)
    final = BACKUPS / f"bandmate-{now:%Y%m%d-%H%M%S}.tar.gz"
    with tempfile.TemporaryDirectory(dir=BACKUPS, prefix=".tmp-") as tmp:
        tmp = Path(tmp)
        rows = {}
        for name in DATABASES:
            if (DATA / name).exists():
                copy_db(DATA / name, tmp / name)
                rows[name] = count_rows(tmp / name)
        manifest = {"created_at": now.isoformat(timespec="seconds"), "rows": rows}
        (tmp / MANIFEST).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        with tarfile.open(tmp / "archive", "w:gz") as tar:
            for name in (MANIFEST, *rows):
                tar.add(tmp / name, arcname=name)
            if (DATA / "artists").exists():
                tar.add(DATA / "artists", arcname="artists")
        (tmp / "archive").replace(final)
    return final


def taken_at(path):
    return datetime.strptime(NAME.match(path.name)[1], "%Y%m%d-%H%M%S")


def archives():
    """הגיבויים שלנו, מהישן לחדש. קבצים אחרים בתיקייה לא נספרים ולא נמחקים"""
    return sorted(p for p in BACKUPS.glob("*.tar.gz") if NAME.match(p.name))


def age(now=None):
    found = archives()
    return (now or datetime.now()) - taken_at(found[-1]) if found else None


def is_due(now=None):
    since = age(now)
    return since is None or since >= EVERY


def run_once():
    """גיבוי, ורק אם הצליח מוחקים ישנים. כישלון = התראה למפעיל, לא שתיקה"""
    try:
        path = create()
        for old in archives():
            if (datetime.now().date() - taken_at(old).date()).days > KEEP_DAYS:
                old.unlink()
    except Exception as e:
        print(f"Backup failed: {e}", flush=True)
        send_alert(f"Backup failed: {e}")
        return False
    print(f"Backup: {path} ({path.stat().st_size / 1024:.0f} KB), {len(archives())} kept", flush=True)
    return True


def daemon():
    while True:
        # לפי גיל הגיבוי האחרון ולא לפי שעה קבועה: שרת שהיה כבוי בלילה מגבה כשהוא עולה
        ok = run_once() if is_due() else True
        time.sleep(LOOK_EVERY if ok else RETRY_AFTER)


def main():
    if "--check" in sys.argv:
        since = age()
        sys.exit(0 if since is not None and since < STALE_AFTER else 1)
    if "--daemon" in sys.argv:
        daemon()
    sys.exit(0 if run_once() else 1)


if __name__ == "__main__":
    main()
