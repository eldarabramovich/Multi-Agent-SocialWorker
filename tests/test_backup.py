"""גיבוי ושחזור. גיבוי שלא שוחזר הוא לא גיבוי, אז כמעט כל טסט כאן גם משחזר."""
import io
import json
import sqlite3
import tarfile
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from core import health
from scripts import backup, restore


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    artist = folder / "artists" / "noa"
    artist.mkdir(parents=True)
    (artist / "artist.json").write_text('{"name": "נועה"}', encoding="utf-8")
    (artist / "references.jsonl").write_text("{}\n", encoding="utf-8")
    fill(folder / "bandmate.db", 3)
    fill(folder / "checkpoints.db", 2)
    monkeypatch.setattr(backup, "DATA", folder)
    monkeypatch.setattr(backup, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(restore, "DATA", folder)
    monkeypatch.setattr(health, "HEARTBEAT", folder / ".heartbeat")
    monkeypatch.setattr(backup, "send_alert", lambda text, icon="": alerts.append(text))
    alerts.clear()
    return folder


alerts = []


def fill(path, rows):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS runs (x TEXT)")
        conn.executemany("INSERT INTO runs VALUES (?)", [("שורה",)] * rows)


def rows(path):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("SELECT count(*) FROM runs").fetchone()[0]


def corrupt(path):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executemany("INSERT INTO runs VALUES (?)", [("x" * 500,)] * 200)
    raw = bytearray(path.read_bytes())
    raw[4096:12288] = b"\xff" * 8192
    path.write_bytes(raw)


def test_backup_and_restore_round_trip(data, tmp_path):
    archive = backup.create()
    restore.restore_to(archive, tmp_path / "drill")
    assert rows(tmp_path / "drill" / "bandmate.db") == 3
    assert rows(tmp_path / "drill" / "checkpoints.db") == 2
    text = (tmp_path / "drill" / "artists" / "noa" / "artist.json").read_text(encoding="utf-8")
    assert json.loads(text) == {"name": "נועה"}
    assert (tmp_path / "drill" / "artists" / "noa" / "references.jsonl").exists()


def test_backup_while_the_bot_holds_the_db_open(data, tmp_path):
    """כתיבה פתוחה שלא נגמרה (commit) לא נכנסת, ומה שכבר נשמר כן. גם בקובץ WAL"""
    with closing(sqlite3.connect(data / "bandmate.db")) as bot:
        bot.execute("PRAGMA journal_mode=WAL")
        bot.execute("INSERT INTO runs VALUES ('saved')")
        bot.commit()
        bot.execute("INSERT INTO runs VALUES ('not yet')")
        archive = backup.create()
        bot.rollback()
    restore.restore_to(archive, tmp_path / "drill")
    assert rows(tmp_path / "drill" / "bandmate.db") == 4


def test_only_known_files_are_in_the_archive(data):
    (data / ".env").write_text("SECRET=1", encoding="utf-8")
    with tarfile.open(backup.create()) as tar:
        names = tar.getnames()
    assert not [n for n in names if ".env" in n]
    assert {"manifest.json", "bandmate.db", "checkpoints.db", "artists/noa/artist.json"} <= set(names)


def test_corrupt_db_fails_loudly_and_keeps_old_backups(data):
    old = backup.create(now=datetime.now() - timedelta(days=30))
    corrupt(data / "checkpoints.db")
    assert not backup.run_once()
    assert "checkpoints.db" in alerts[0]
    assert backup.archives() == [old]       # הישן לא נמחק כשאין חדש, ואין קובץ חצי גמור


def test_missing_main_db_is_an_error_but_missing_checkpoints_is_not(data, tmp_path):
    (data / "checkpoints.db").unlink()
    restore.restore_to(backup.create(), tmp_path / "drill")
    assert not (tmp_path / "drill" / "checkpoints.db").exists()
    assert not (data / "checkpoints.db").exists()      # הגיבוי לא יצר קובץ ריק
    (data / "bandmate.db").unlink()
    with pytest.raises(backup.BackupError, match="bandmate.db"):
        backup.create()


def test_old_backups_are_removed_after_a_week(data):
    now = datetime.now()
    for days in range(10, 0, -1):
        backup.create(now=now - timedelta(days=days))
    stranger = backup.BACKUPS / "my-own-file.tar.gz"
    stranger.write_bytes(b"x")
    assert backup.run_once()
    assert len(backup.archives()) == backup.KEEP_DAYS + 1      # 7 ימים אחורה, והחדש
    assert stranger.exists()


def test_due_only_after_a_day(data):
    assert backup.is_due()
    now = datetime.now()
    backup.create(now=now)
    assert not backup.is_due(now=now + timedelta(hours=23))
    assert backup.is_due(now=now + timedelta(hours=25))


# ---------- שחזור ----------

def test_live_restore_refuses_while_the_bot_runs(data):
    archive = backup.create()
    health.beat()
    with pytest.raises(restore.RestoreError, match="running"):
        restore.restore_live(archive)
    assert rows(data / "bandmate.db") == 3


def test_live_restore_replaces_and_keeps_what_was_there(data):
    archive = backup.create()
    fill(data / "bandmate.db", 5)
    (data / "checkpoints.db-wal").write_bytes(b"leftover")     # שארית של הקובץ הישן: אסור שתישאר ליד החדש
    kept = restore.restore_live(archive)
    assert rows(data / "bandmate.db") == 3
    assert not (data / "checkpoints.db-wal").exists()
    assert rows(kept / "bandmate.db") == 8
    assert (data / "artists" / "noa" / "artist.json").exists()


def test_live_restore_into_an_empty_volume(data, tmp_path, monkeypatch):
    """ככה הנתונים מגיעים לשרת בפעם הראשונה"""
    archive = backup.create()
    monkeypatch.setattr(restore, "DATA", tmp_path / "volume")
    assert restore.restore_live(archive) is None
    assert rows(tmp_path / "volume" / "bandmate.db") == 3


def test_drill_does_not_write_over_an_existing_folder(data):
    with pytest.raises(restore.RestoreError, match="empty"):
        restore.restore_to(backup.create(), data)


def tampered(archive, change):
    """אותו ארכיון, אחרי שינוי ברשימת הקבצים שלו"""
    with tarfile.open(archive) as tar:
        files = {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
    change(files)
    with tarfile.open(archive, "w:gz") as tar:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return archive


@pytest.mark.parametrize("change", [
    lambda f: f.pop("checkpoints.db"),
    lambda f: f.update({"bandmate.db": f["checkpoints.db"]}),       # תקין, אבל לא מה שגובה
    lambda f: f.update({"bandmate.db": b"not a database"}),
    lambda f: f.update({"../outside.txt": b"x"}),
    lambda f: f.pop("manifest.json"),
])
def test_bad_archive_changes_nothing(data, tmp_path, change):
    archive = tampered(backup.create(), change)
    with pytest.raises(restore.RestoreError):
        restore.restore_live(archive)
    assert rows(data / "bandmate.db") == 3
    assert not (tmp_path / "outside.txt").exists()
