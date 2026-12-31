"""merge_db --dry-run: מראה מה איחוד היה מוסיף, בלי לשנות אף ביט באף אחד מהצדדים.

הפקודה רצה כאן בתהליך נפרד, כמו שמריצים אותה ביד: ככה נתפס גם קוד שכותב ל-DB בזמן import.
"""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from core import logger

ROOT = Path(__file__).parent.parent
T = "2026-12-01T10:00:00"


def add_run(conn, run_id, artist, decision=None, at=T):
    decided = json.dumps({"decision": decision}) if decision else None
    conn.execute("INSERT INTO runs (run_id, started_at, updated_at, artist_id, song, status, human_decision) "
                 "VALUES (?, ?, ?, ?, 'song', 'flagged', ?)", (run_id, at, at, artist, decided))


def add_call(conn, artist, run_id, at):
    conn.execute("INSERT INTO llm_calls (created_at, artist_id, agent, model, run_id) "
                 "VALUES (?, ?, 'copywriter', 'm', ?)", (at, artist, run_id))


def add_checkpoints(path, *threads, wal=False):
    with closing(sqlite3.connect(path)) as conn, conn:
        if wal:
            conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE checkpoints (thread_id TEXT, checkpoint_id TEXT, "
                     "PRIMARY KEY (thread_id, checkpoint_id))")
        conn.executemany("INSERT INTO checkpoints VALUES (?, ?)", [(t, c) for t in threads for c in ("a", "b")])


@pytest.fixture
def sides(tmp_path, monkeypatch):
    """data/ שלי, ו-other/ שהגיעה מהמחשב השני. shared קיימת בשניהם, ובשני כבר יש לה החלטה"""
    mine, other = tmp_path / "data", tmp_path / "other"
    for folder in (mine, other):
        folder.mkdir()
        monkeypatch.setattr(logger, "DB_PATH", str(folder / "bandmate.db"))
        logger.init_db()
    with closing(sqlite3.connect(mine / "bandmate.db")) as conn, conn:
        add_run(conn, "shared", "dan")
        add_run(conn, "mine", "dan", "approved")
    with closing(sqlite3.connect(other / "bandmate.db")) as conn, conn:
        add_run(conn, "shared", "dan", "approved", at="2026-12-02T10:00:00")
        add_run(conn, "new1", "dan", "rejected")
        add_run(conn, "new2", "dan")
        add_run(conn, "new3", "noa", "edited")
        add_run(conn, "new4", "noa", "dismissed")      # הרצה שבוטלה היא לא החלטה של האמן
        add_call(conn, "dan", "new1", "2026-12-01T10:00:01")
        add_call(conn, "dan", None, "2026-12-01T10:00:02")
        add_call(conn, "dan", "golden-run", "2026-12-01T10:00:03")   # סט בדיקות: run_id שאין לו הרצה
        add_call(conn, "noa", "new3", "2026-12-01T10:00:04")
    add_checkpoints(mine / "checkpoints.db", "shared")
    add_checkpoints(other / "checkpoints.db", "shared", "new1")
    return mine, other


def snapshot(*folders):
    """כל קובץ בתיקיות וה-hash שלו: תופס שינוי של ביט, קובץ חדש וקובץ שנעלם"""
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in folders for p in folder.rglob("*") if p.is_file()}


def merge(cwd, *args):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8", "ANTHROPIC_API_KEY": "test-key-not-real"}
    return subprocess.run([sys.executable, "-m", "scripts.merge_db", *args], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8")


def rows(output):
    """שורות הטבלה: {אמן: [מספרים]}"""
    found = {}
    for line in output.splitlines():
        parts = line.split()
        if parts and parts[0] in ("dan", "noa"):
            found[parts[0]] = [int(x) for x in parts[1:]]
    return found


def test_not_one_bit_changes(sides, tmp_path):
    before = snapshot(tmp_path)
    done = merge(tmp_path, "other", "--dry-run")
    assert done.returncode == 0, done.stderr
    assert snapshot(tmp_path) == before
    assert "nothing was changed" in done.stdout


def test_not_one_bit_changes_with_an_open_wal(sides, tmp_path):
    """DB במצב WAL: פתיחה רגילה וסגירה היו כותבות את ה-WAL לתוך הקובץ הראשי"""
    mine, _ = sides
    (mine / "checkpoints.db").unlink()
    add_checkpoints(mine / "checkpoints.db", "shared", wal=True)
    with closing(sqlite3.connect(mine / "checkpoints.db")) as holder:
        holder.execute("INSERT INTO checkpoints VALUES ('new1', 'a')")
        holder.commit()
        before = snapshot(tmp_path)
        assert any(p.endswith("checkpoints.db-wal") for p in before)
        done = merge(tmp_path, "other", "--dry-run")
        assert done.returncode == 0, done.stderr
        assert snapshot(tmp_path) == before
    assert "checkpoints.db: +1 rows" in done.stdout     # השורה שב-WAL נספרה כקיימת


def test_old_database_is_not_migrated(sides, tmp_path):
    """DB מלפני מיגרציה: init_db מוסיף עמודות, וזה מותר רק בעותק"""
    mine, _ = sides
    with closing(sqlite3.connect(mine / "bandmate.db")) as conn, conn:
        conn.execute("ALTER TABLE posts DROP COLUMN artist_id")
    before = snapshot(tmp_path)
    assert merge(tmp_path, "other", "--dry-run").returncode == 0
    assert snapshot(tmp_path) == before


def test_counts_per_artist(sides, tmp_path):
    """הרצות חדשות, הרצות שיתעדכנו, החלטות, קריאות למודל, וכמה מהן ממדידות"""
    out = merge(tmp_path, "other", "--dry-run").stdout
    assert rows(out) == {"dan": [2, 1, 2, 3, 2], "noa": [2, 0, 1, 1, 0]}


def test_checkpoints_are_reported_separately(sides, tmp_path):
    out = merge(tmp_path, "other", "--dry-run").stdout
    assert "checkpoints.db: +2 rows, 1 new conversations" in out


def test_the_real_merge_adds_what_the_dry_run_said(sides, tmp_path):
    mine, _ = sides
    promised = rows(merge(tmp_path, "other", "--dry-run").stdout)
    assert promised
    count = "SELECT artist_id, count(*) FROM {} GROUP BY 1"
    def counts(table):
        with closing(sqlite3.connect(mine / "bandmate.db")) as conn:
            return dict(conn.execute(count.format(table)))
    runs, calls = counts("runs"), counts("llm_calls")
    done = merge(tmp_path, "other")
    assert done.returncode == 0, done.stderr
    for artist, (new, _, _, llm, _) in promised.items():
        assert counts("runs")[artist] - runs.get(artist, 0) == new
        assert counts("llm_calls")[artist] - calls.get(artist, 0) == llm
    # אחרי האיחוד אין מה להוסיף
    assert rows(merge(tmp_path, "other", "--dry-run").stdout) == {}


def test_missing_database_here_is_an_error(sides, tmp_path):
    """תיקייה לא נכונה: בלי זה הכול היה נראה כמו "חדש" """
    mine, _ = sides
    (mine / "bandmate.db").unlink()
    done = merge(tmp_path, "other", "--dry-run")
    assert done.returncode != 0 and "No bandmate.db" in done.stdout + done.stderr


def test_unknown_option_does_not_merge(sides, tmp_path):
    """טעות הקלדה ב---dry-run לא מריצה איחוד אמיתי"""
    before = snapshot(tmp_path)
    assert merge(tmp_path, "other", "--dryrun").returncode != 0
    assert snapshot(tmp_path) == before
