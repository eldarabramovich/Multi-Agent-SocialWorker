"""make pull-prod: עותק של נתוני PROD ל-DEV, בכיוון אחד בלבד. בלי רשת: השרת מזויף.

הטסטים החשובים כאן הם אלה שמוכיחים שאין מסלול חזרה, מ-DEV לשרת.
"""
import hashlib
import re
import shutil
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import health
from scripts import backup, pull_prod, restore

ROOT = Path(__file__).parent.parent
NAME = "bandmate-20261231-160000.tar.gz"
HOST = "someone@prod.example"


def make_data(folder, runs, scheduled=0):
    (folder / "artists" / "noa").mkdir(parents=True)
    (folder / "artists" / "noa" / "artist.json").write_text(f'{{"runs": {runs}}}', encoding="utf-8")
    with closing(sqlite3.connect(folder / "bandmate.db")) as conn, conn:
        conn.execute("CREATE TABLE runs (x TEXT)")
        conn.executemany("INSERT INTO runs VALUES (?)", [("שורה",)] * runs)
        conn.execute("CREATE TABLE posts (id INTEGER, status TEXT)")
        conn.executemany("INSERT INTO posts VALUES (?, 'scheduled')", [(i,) for i in range(scheduled)])


def runs_in(folder):
    with closing(sqlite3.connect(folder / "bandmate.db")) as conn:
        return conn.execute("SELECT count(*) FROM runs").fetchone()[0]


class FakeServer:
    """במקום subprocess.run. זוכר כל פקודה, ומגיש את הגיבוי של PROD"""
    def __init__(self, archive):
        self.archive, self.calls, self.fail, self.damage, self.local_services = archive, [], None, False, ""

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        text = " ".join(command)
        if self.fail and self.fail in text:
            return SimpleNamespace(returncode=1, stdout="", stderr="it broke")
        out = ""
        if command[0] == "docker":
            out = self.local_services
        elif "scripts.backup" in text:
            out = f"Backup: backups/{NAME} (678 KB), 3 kept\n"
        elif "sha256sum" in text:
            out = f"{hashlib.sha256(self.archive.read_bytes()).hexdigest()}  backups/{NAME}\n"
        elif command[0] == pull_prod.SCP:
            shutil.copy(self.archive, command[-1])
            if self.damage:
                Path(command[-1]).write_bytes(b"cut in the middle")
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    def remote(self):
        return [command for command, _ in self.calls if command[0] != "docker"]


@pytest.fixture
def server(tmp_path, monkeypatch):
    prod = tmp_path / "prod"
    make_data(prod, runs=5)
    monkeypatch.setattr(backup, "DATA", prod)
    monkeypatch.setattr(backup, "BACKUPS", tmp_path / "server-backups")
    fake = FakeServer(backup.create())

    dev = tmp_path / "data"
    make_data(dev, runs=2)
    monkeypatch.setattr(backup, "DATA", dev)
    monkeypatch.setattr(restore, "DATA", dev)
    monkeypatch.setattr(pull_prod, "DATA", dev)
    monkeypatch.setattr(pull_prod, "COPIES", tmp_path / "backups" / "prod")
    monkeypatch.setattr(health, "HEARTBEAT", dev / ".heartbeat")
    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setenv("PROD_SSH", HOST)
    fake.dev, fake.tmp = dev, tmp_path
    return fake


# ---------- המסלול הרגיל ----------

def test_prod_data_replaces_dev_and_the_old_data_is_kept(server, capsys):
    pull_prod.main()
    assert runs_in(server.dev) == 5
    kept = list(server.dev.glob("before-restore-*"))
    assert len(kept) == 1 and runs_in(kept[0]) == 2
    assert (server.tmp / "backups" / "prod" / NAME).exists()
    out = capsys.readouterr().out
    assert re.search(r"runs\s+5", out)
    assert "WARNING" not in out


def test_scheduled_posts_are_a_warning(server, capsys, tmp_path, monkeypatch):
    prod = tmp_path / "prod2"
    make_data(prod, runs=5, scheduled=2)
    monkeypatch.setattr(backup, "DATA", prod)
    server.archive = backup.create(now=datetime(2026, 12, 31, 16))
    pull_prod.main()
    out = capsys.readouterr().out
    assert "WARNING" in out and "2 scheduled" in out


# ---------- כישלון לא נוגע בנתונים ----------

def test_running_bot_stops_before_the_server_is_touched(server):
    health.beat()
    with pytest.raises(SystemExit, match="bot is running"):
        pull_prod.main()
    assert server.remote() == [] and runs_in(server.dev) == 2


def test_running_container_stops_before_the_server_is_touched(server):
    server.local_services = "dashboard\n"       # מחזיק את ה-DB פתוח, גם כשהבוט כבוי
    with pytest.raises(SystemExit, match="dashboard"):
        pull_prod.main()
    assert server.remote() == [] and runs_in(server.dev) == 2


def test_docker_that_is_closed_is_not_a_problem(server):
    server.fail = "docker compose ps"
    pull_prod.main()
    assert runs_in(server.dev) == 5


def test_different_hash_leaves_dev_untouched(server):
    server.damage = True
    with pytest.raises(SystemExit, match="hash"):
        pull_prod.main()
    assert runs_in(server.dev) == 2
    assert not list((server.tmp / "backups" / "prod").iterdir())


@pytest.mark.parametrize("step", ["scripts.backup", "sha256sum", " cp ", pull_prod.SCP])
def test_failed_step_leaves_dev_untouched(server, step):
    server.fail = step
    with pytest.raises(SystemExit, match="it broke"):
        pull_prod.main()
    assert runs_in(server.dev) == 2


@pytest.mark.parametrize("step", [None, pull_prod.SCP])
def test_the_copy_on_the_server_is_always_removed(server, step):
    server.fail = step
    try:
        pull_prod.main()
    except SystemExit:
        pass
    assert server.remote()[-1][-1] == pull_prod.remote_commands(NAME)["clean"]


@pytest.mark.parametrize("value", ["", "-oProxyCommand=calc", "a b", "host;rm"])
def test_bad_address_is_refused(server, monkeypatch, value):
    monkeypatch.setenv("PROD_SSH", value)
    with pytest.raises(SystemExit, match="PROD_SSH"):
        pull_prod.main()
    assert server.remote() == []


@pytest.mark.parametrize("name", ["x.tar.gz", "../bandmate-20261231-160000.tar.gz", NAME + "; reboot"])
def test_only_a_backup_name_gets_into_a_command(name):
    with pytest.raises(pull_prod.PullError):
        pull_prod.remote_commands(name)


# ---------- אין מסלול מ-DEV לשרת ----------

def test_nothing_is_ever_sent_to_the_server(server):
    """כל מה שיוצא לשרת בריצה מלאה: פקודות מהרשימה הסגורה, בלי קלט ובלי אף נתיב מקומי"""
    pull_prod.main()
    allowed = set(pull_prod.remote_commands(NAME).values())
    copies = 0
    for command, kwargs in server.calls:
        if command[0] == "docker":
            continue
        assert kwargs["stdin"] == subprocess.DEVNULL and "input" not in kwargs    # אין צינור שאפשר להזרים בו קובץ
        if command[0] == pull_prod.SCP:
            source, target = command[-2:]
            assert source.startswith(HOST + ":") and not target.startswith(HOST)    # תמיד מהשרת, תמיד לכאן
            assert Path(target).is_relative_to(server.tmp)
            copies += 1
        else:
            assert command[0] == pull_prod.SSH and command[-2] == HOST
            assert command[-1] in allowed
            assert str(server.tmp) not in command[-1]
    assert copies == 1


def test_remote_commands_only_read_the_data():
    """הגיבוי קורא את ה-DB ויוצר קובץ. שחזור, איחוד, הפעלה או כתיבה לקונטיינר לא נמצאים ברשימה"""
    commands = pull_prod.remote_commands(NAME)
    assert set(commands) == {"backup", "hash", "stage", "clean"}
    text = " ".join(commands.values())
    for forbidden in ("restore", "merge", "delete_artist", "sqlite", " up ", " down", " run ", ">", "|", "/app/data", "tar x"):
        assert forbidden not in text
    # docker compose cp: רק מהקונטיינר החוצה
    assert re.search(r" cp backup:/app/backups/\S+ \S+", commands["stage"]) and commands["stage"].count(" cp ") == 1
    assert "backup:" not in commands["clean"]


def test_no_other_code_talks_to_a_server():
    """קובץ אחד מכיר את השרת. סקריפט חדש עם ssh או scp מפיל את הטסט הזה, ואז מחליטים בכוונה"""
    word = re.compile(r"(?<![\w-])(ssh|scp|sftp|rsync|paramiko|fabric|DOCKER_HOST|PROD_SSH)(?![\w-])(?:\.exe)?")
    skip = {".venv", ".git", "node_modules", "__pycache__", "data", "outputs", "backups"}
    found = set()
    tops = [p for p in ROOT.iterdir() if p.name not in skip]
    for path in [f for top in tops for f in ([top] if top.is_file() else top.rglob("*")) if f.is_file()]:
        if path.suffix in {".py", ".yml", ".yaml", ".ps1", ".sh", ".bat", ".cmd", ".toml"} or path.name in {"Makefile", "Dockerfile"}:
            if word.search(path.read_text(encoding="utf-8", errors="replace")):
                found.add(path.relative_to(ROOT).as_posix())
    assert found == {"scripts/pull_prod.py", "tests/test_pull_prod.py"}
