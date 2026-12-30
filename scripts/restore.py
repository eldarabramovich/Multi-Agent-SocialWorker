"""שחזור מגיבוי של scripts/backup.py. הארכיון נבדק עד הסוף לפני שנוגעים במשהו.

    python -m scripts.restore <archive> --to <folder>    תרגיל: לתיקייה ריקה. data/ לא משתנה
    python -m scripts.restore <archive> --live           מחליף את הנתונים ב-data/

לפני --live עוצרים את הבוט והדשבורד. מה שהיה לא נמחק: הוא עובר ל-data/before-restore-<זמן>/.
ככה גם מעבירים נתונים למחשב אחר: גיבוי בישן, --live בחדש.
"""
import json
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

from core import health
from scripts.backup import DATABASES, MANIFEST, BackupError, count_rows

DATA = Path("data")
SIDE_FILES = ("", "-wal", "-shm", "-journal")   # קבצי העזר של SQLite שייכים לקובץ הישן וחייבים לזוז איתו


class RestoreError(Exception):
    pass


def unpack(archive, folder):
    """מחלץ ובודק: רק קבצים מוכרים, DB תקין, ואותו מספר שורות כמו ברגע הגיבוי"""
    try:
        with tarfile.open(archive) as tar:
            unknown = [m.name for m in tar.getmembers()
                       if m.name not in (MANIFEST, *DATABASES) and m.name.split("/")[0] != "artists"]
            if unknown:
                raise RestoreError(f"unexpected file in the archive: {unknown[0]}")
            tar.extractall(folder, filter="data")       # data: חוסם יציאה מהתיקייה וקישורים
        expected = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))["rows"]
        for name, rows in expected.items():
            if not (folder / name).exists():
                raise RestoreError(f"{name} is missing in the archive")
            if count_rows(folder / name) != rows:
                raise RestoreError(f"{name} does not have the same rows as when it was backed up")
    except (tarfile.TarError, OSError, ValueError, KeyError, BackupError) as e:
        raise RestoreError(f"bad archive: {e}") from e
    return expected


def restore_to(archive, folder):
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise RestoreError(f"{folder} is not empty")
    folder.mkdir(parents=True, exist_ok=True)
    return unpack(archive, folder)


def restore_live(archive):
    """מחזיר את התיקייה שאליה עבר מה שהיה קודם, או None אם לא היה כלום"""
    if health.is_alive():
        raise RestoreError("the bot is running. Stop the bot and the dashboard first")
    DATA.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DATA, prefix=".restore-") as tmp:
        tmp = Path(tmp)
        unpack(archive, tmp)
        names = [db + side for db in DATABASES for side in SIDE_FILES] + ["artists"]
        current = [name for name in names if (DATA / name).exists()]
        kept = DATA / f"before-restore-{datetime.now():%Y%m%d-%H%M%S}" if current else None
        if kept:
            kept.mkdir()
        for name in current:
            (DATA / name).rename(kept / name)
        for name in (*DATABASES, "artists"):
            if (tmp / name).exists():
                (tmp / name).rename(DATA / name)
    return kept


def main():
    args = sys.argv[1:]
    try:
        if len(args) == 3 and args[1] == "--to":
            print(f"Restored to {args[2]}:", json.dumps(restore_to(args[0], args[2])))
        elif len(args) == 2 and args[1] == "--live":
            kept = restore_live(args[0])
            print("Restored to data/." + (f" The previous data is in {kept}" if kept else ""))
        else:
            sys.exit("usage: python -m scripts.restore <archive> --to <folder> | --live")
    except RestoreError as e:
        sys.exit(f"Restore stopped, nothing was changed: {e}")


if __name__ == "__main__":
    main()
