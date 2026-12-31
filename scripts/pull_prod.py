"""make pull-prod: עותק של נתוני PROD ל-DEV. PROD -> DEV בלבד, אף פעם לא חזרה.

    python -m scripts.pull_prod

1. גיבוי טרי בשרת, דרך השירות backup. ה-DB של PROD רק נקרא
2. scp ל-backups/prod/, והשוואת sha256 בין הקובץ בשרת לקובץ שהגיע
3. שחזור ל-data/ המקומי (scripts/restore.py), רק אם הבוט והדשבורד המקומיים כבויים.
   מה שהיה לא נמחק: הוא עובר ל-data/before-restore-<זמן>/

הכתובת של השרת לא נמצאת בריפו: PROD_SSH=user@host ב-.env המקומי.

אין כאן מסלול שכותב נתונים לשרת: הפקודות הן רשימה סגורה (remote_commands), scp תמיד מהשרת
לכאן, ולאף פקודה אין קלט. tests/test_pull_prod.py בודק את זה, וגם שאין קוד אחר שמדבר עם שרת.
"""
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tarfile
from contextlib import closing
from pathlib import Path

from dotenv import load_dotenv

from core import health
from scripts import backup, restore

DATA = Path("data")
COPIES = Path("backups/prod")
# ב-Windows רק ה-ssh המובנה מכיר את ה-agent עם המפתח. זה של Git לא
WINDOWS_SSH = Path("C:/Windows/System32/OpenSSH")
SSH, SCP = (str(WINDOWS_SSH / f"{p}.exe") if WINDOWS_SSH.exists() else p for p in ("ssh", "scp"))
OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
ADDRESS = re.compile(r"(?!-)[\w.-]+@[\w.-]+")   # בלי רווח או "-" בהתחלה: הערך נכנס לשורת הפקודה
FOLDER = ".pull-prod"                           # בתיקיית הבית בשרת, זמנית, רק לקריאה שלנו
TIMEOUT = 300


class PullError(Exception):
    pass


def remote_commands(name):
    """כל מה שמותר להריץ בשרת. פקודה שלא כאן לא יוצאת מהמחשב"""
    if not backup.NAME.match(name):
        raise PullError(f"not a backup name: {name[:80]}")
    compose = "sudo -n docker compose -f docker-compose.yml -f docker-compose.prod.yml"
    return {
        "backup": f"cd /opt/bandmate && {compose} exec -T backup python -m scripts.backup",
        "hash": f"cd /opt/bandmate && {compose} exec -T backup sha256sum backups/{name}",
        # הגיבויים ב-volume של Docker, ש-scp לא יכול לקרוא. מוציאים עותק אחד, ו-clean מוחק אותו
        "stage": f"mkdir -m 700 -p ~/{FOLDER} && cd /opt/bandmate && {compose} cp backup:/app/backups/{name} ~/{FOLDER}/{name}",
        "clean": f"rm -f ~/{FOLDER}/{name} && rmdir ~/{FOLDER}",
    }


def address():
    load_dotenv()
    value = os.getenv("PROD_SSH", "")
    if not ADDRESS.fullmatch(value):
        raise PullError("PROD_SSH is missing or invalid in .env. It should look like PROD_SSH=user@host")
    return value


def _run(command, what):
    """מריץ בלי קלט (DEVNULL): אין צינור שדרכו קובץ מקומי יכול לצאת"""
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PullError(f"{what} failed: {type(e).__name__}") from e
    if result.returncode != 0:
        raise PullError(f"{what} failed: {(result.stderr or result.stdout).strip()[-400:]}")
    return result.stdout


def on_server(host, name, step):
    return _run([SSH, *OPTIONS, host, remote_commands(name)[step]], f"server {step}")


def fetch(host, name, target):
    """מהשרת לכאן. אין פונקציה הפוכה, בכוונה"""
    _run([SCP, *OPTIONS, f"{host}:{FOLDER}/{name}", str(target)], "scp")


def check_local_is_off():
    if health.is_alive():
        raise PullError("the local bot is running. Stop it first: make down")
    try:
        services = _run(["docker", "compose", "ps", "--status", "running", "--services"], "docker").split()
    except PullError:
        return      # Docker סגור, אז גם אין קונטיינרים שמחזיקים את ה-DB
    if services:
        raise PullError(f"local containers are running ({', '.join(services)}). Stop them first: make down")


def download(host):
    """גיבוי טרי מהשרת, אחרי שה-hash זהה בשני הצדדים. מחזיר את הנתיב המקומי"""
    print("1/3 Fresh backup on the server...", flush=True)
    # השם נקבע רק כשהגיבוי מוכן. הפקודה עצמה לא תלויה בו
    out = on_server(host, "bandmate-00000000-000000.tar.gz", "backup")
    found = re.search(r"Backup: backups/(\S+)", out)
    if not found:
        raise PullError(f"the server did not say where the backup is: {out[-200:]}")
    name = found[1]
    expected = on_server(host, name, "hash").split()[0]

    print(f"2/3 Copying {name}...", flush=True)
    COPIES.mkdir(parents=True, exist_ok=True)
    part, final = COPIES / f"{name}.part", COPIES / name
    try:
        on_server(host, name, "stage")
        fetch(host, name, part)
        actual = hashlib.sha256(part.read_bytes()).hexdigest()
        if actual != expected:
            raise PullError(f"the hash is different: server {expected[:12]}, here {actual[:12]}")
        part.replace(final)
    finally:
        part.unlink(missing_ok=True)
        try:
            on_server(host, name, "clean")
        except PullError as e:      # לא מסתיר את השגיאה המקורית
            print(f"WARNING: a copy may be left on the server in ~/{FOLDER}: {e}")
    print(f"    sha256 is the same on both sides: {expected[:12]}...")
    return final


def expected_rows(archive):
    with tarfile.open(archive) as tar:
        return json.loads(tar.extractfile(backup.MANIFEST).read())["rows"]


def scheduled_posts():
    with closing(sqlite3.connect(DATA / backup.MAIN_DB)) as conn:
        return conn.execute("SELECT count(*) FROM posts WHERE status = 'scheduled'").fetchone()[0]


def report(archive, kept):
    print(f"    previous data: {kept}" if kept else "    there was no previous data")
    print("\nRows here, the same as in PROD:")
    for db, tables in expected_rows(archive).items():
        here = backup.count_rows(DATA / db)
        if here != tables:
            raise PullError(f"{db} does not have the same rows as PROD")
        print(f"  {db}")
        for table, count in tables.items():
            print(f"    {table:<18}{count:>7}")
    waiting = scheduled_posts()
    if waiting:
        print(f"\nWARNING: {waiting} scheduled posts came from PROD. A local bot publishes them when their time comes.\n"
              "Before make up: cancel them in the local dashboard or with /unschedule, only here")


def main():
    try:
        host = address()
        check_local_is_off()        # לפני השרת: אין טעם לגבות ולהעתיק אם אי אפשר לשחזר
        archive = download(host)
        print("3/3 Restoring to data/...", flush=True)
        kept = restore.restore_live(archive)
        report(archive, kept)
    except (PullError, restore.RestoreError, backup.BackupError, sqlite3.Error, OSError) as e:
        sys.exit(f"pull-prod stopped: {e}")


if __name__ == "__main__":
    main()
