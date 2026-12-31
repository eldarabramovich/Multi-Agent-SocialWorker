"""מחיקת אמן: הכול שלו נמחק, שום דבר של אחרים לא, ולפני כן יש גיבוי ואישור."""
import json
import sqlite3
from contextlib import closing

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

import core.artists as artists
import core.logger as logger
from core import health, invites
from scripts import backup, delete_artist, restore

SECRET = "משפט-אישי-של-נועה"


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    db = folder / "bandmate.db"
    monkeypatch.setattr(logger, "DB_PATH", str(db))
    monkeypatch.setattr(invites, "load_artist", lambda _: {})
    monkeypatch.setattr(health, "HEARTBEAT", folder / ".heartbeat")
    for module in (backup, delete_artist, restore):
        monkeypatch.setattr(module, "DATA", folder)
    monkeypatch.setattr(backup, "BACKUPS", tmp_path / "backups")
    logger.init_db()
    with closing(sqlite3.connect(folder / "checkpoints.db", check_same_thread=False)) as conn, conn:
        SqliteSaver(conn).setup()
    (folder / "research_cache").mkdir()
    (folder / "media").mkdir()
    for artist in ("noa", "noa_2", "dan"):      # noa_2: שם דומה, אמן אחר
        add_artist(folder, artist)
        invites.create_invite(artist)
    with closing(sqlite3.connect(db)) as conn, conn:
        for chat, artist in enumerate(("noa", "noa_2", "dan"), 1):
            artists.save_link(conn, artist, chat)
    return folder


def add_artist(folder, artist):
    home = folder / "artists" / artist
    home.mkdir(parents=True)
    config = {"name": artist, "chat_env": f"CHAT_{artist.upper()}", "instagram": {"token_env": "T", "user_env": "U"}}
    (home / "artist.json").write_text(json.dumps(config), encoding="utf-8")
    (home / "profile.md").write_text(SECRET, encoding="utf-8")
    (folder / "research_cache" / f"2026-12-28-{artist}.json").write_text("{}", encoding="utf-8")
    media = folder / "media" / f"{artist}.mp4"
    media.write_bytes(b"x")
    text = SECRET if artist == "noa" else "שלום"
    with closing(sqlite3.connect(folder / "bandmate.db")) as conn, conn:
        conn.execute("INSERT INTO runs (run_id, started_at, artist_id, song, status) VALUES (?, 't', ?, ?, 'approved')",
                     (f"run-{artist}", artist, text))
        conn.execute("INSERT INTO drafts (created_at, artist_id, song, output_json) VALUES ('t', ?, ?, '{}')", (artist, text))
        conn.execute("INSERT INTO llm_calls (created_at, artist_id, agent, model) VALUES ('t', ?, 'a', 'm')", (artist,))
        conn.execute("INSERT INTO posts (created_at, artist_id, media_type, media_path, caption, account, scheduled_at, "
                     "status) VALUES ('t', ?, 'REELS', ?, ?, 'a', 't', 'published')", (artist, str(media), text))
    with closing(sqlite3.connect(folder / "checkpoints.db")) as conn, conn:
        conn.execute("INSERT INTO checkpoints (thread_id, checkpoint_id, checkpoint) VALUES (?, '1', ?)",
                     (f"run-{artist}", text.encode()))
        conn.execute("INSERT INTO writes (thread_id, checkpoint_id, task_id, idx, channel, value) "
                     "VALUES (?, '1', 't', 0, 'c', ?)", (f"run-{artist}", text.encode()))


def artists_in(folder, table):
    with closing(sqlite3.connect(folder / "bandmate.db")) as conn:
        return {r[0] for r in conn.execute(f"SELECT artist_id FROM {table}")}


def threads_in(folder, table):
    with closing(sqlite3.connect(folder / "checkpoints.db")) as conn:
        return {r[0] for r in conn.execute(f"SELECT thread_id FROM {table}")}


def run(artist, answer):
    return delete_artist.main([artist], ask=lambda _: answer)


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_everything_of_the_artist_is_gone_and_nothing_else(data):
    assert run("noa", "noa") == 0
    for table in ("runs", "drafts", "llm_calls", "posts", "invites", "chats"):
        assert artists_in(data, table) == {"noa_2", "dan"}, table
    for table in ("checkpoints", "writes"):
        assert threads_in(data, table) == {"run-noa_2", "run-dan"}, table
    left = snapshot(data)
    assert not [name for name in left if "noa" in name and "noa_2" not in name]
    assert {"artists/noa_2/profile.md", "artists/dan/artist.json", "media/dan.mp4",
            "research_cache/2026-12-28-noa_2.json"} <= set(left)


def test_the_text_itself_is_not_left_inside_the_db_files(data):
    """DELETE ב-SQLite משאיר את התוכן בדפים פנויים. בלי VACUUM אפשר עדיין לקרוא אותו מהקובץ"""
    assert SECRET.encode() in (data / "bandmate.db").read_bytes()
    run("noa", "noa")
    for name in ("bandmate.db", "checkpoints.db"):
        assert SECRET.encode() not in (data / name).read_bytes(), name


def test_there_is_a_backup_that_brings_the_artist_back(data, tmp_path):
    run("noa", "noa")
    [archive] = backup.archives()
    restore.restore_to(archive, tmp_path / "drill")
    assert (tmp_path / "drill" / "artists" / "noa" / "profile.md").exists()
    assert "noa" in artists_in(tmp_path / "drill", "runs")
    assert "run-noa" in threads_in(tmp_path / "drill", "checkpoints")


@pytest.mark.parametrize("answer", ["", "y", "yes", "כן", "dan", "NOA"])
def test_only_the_exact_name_confirms(data, answer):
    before = snapshot(data)
    assert run("noa", answer) == 1
    assert snapshot(data) == before and not backup.archives()


def test_no_terminal_means_no(data):
    def closed(_):
        raise EOFError
    before = snapshot(data)
    assert delete_artist.main(["noa"], ask=closed) == 1
    assert snapshot(data) == before


def never(_):
    raise AssertionError("should stop before asking")


@pytest.mark.parametrize("artist", ["nobody", "../artists/noa", "..", "", "*"])
def test_unknown_or_unsafe_name_stops_before_asking(data, artist):
    before = snapshot(data)
    assert delete_artist.main([artist], ask=never) == 1
    assert snapshot(data) == before


def test_refuses_while_the_bot_runs(data):
    health.beat()
    assert delete_artist.main(["noa"], ask=never) == 1
    assert "noa" in artists_in(data, "runs")


def test_failed_backup_stops_the_deletion(data, monkeypatch):
    def broken():
        raise backup.BackupError("disk full")
    monkeypatch.setattr(backup, "create", broken)
    before = snapshot(data)
    assert run("noa", "noa") == 1
    assert snapshot(data) == before


def test_failure_in_one_db_changes_neither(data):
    with closing(sqlite3.connect(data / "checkpoints.db")) as conn, conn:
        conn.execute("CREATE TRIGGER stop BEFORE DELETE ON writes BEGIN SELECT RAISE(ABORT, 'no'); END")
    assert run("noa", "noa") == 1
    assert "noa" in artists_in(data, "runs") and "run-noa" in threads_in(data, "checkpoints")
    assert (data / "artists" / "noa").exists()


def test_leftover_rows_can_be_deleted_after_the_folder_is_gone(data):
    import shutil
    shutil.rmtree(data / "artists" / "noa")
    assert run("noa", "noa") == 0
    assert "noa" not in artists_in(data, "runs")


def add_lost_thread(folder, thread, artist):
    """checkpoint בלי שורה ב-runs, כמו שמצאנו בנתונים האמיתיים. הבעלים כתוב רק בתוך ה-state"""
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    kind, blob = JsonPlusSerializer().dumps_typed({"channel_values": {"artist_id": artist, "song": SECRET}})
    with closing(sqlite3.connect(folder / "checkpoints.db")) as conn, conn:
        conn.execute("INSERT INTO checkpoints (thread_id, checkpoint_id, type, checkpoint) VALUES (?, '1', ?, ?)",
                     (thread, kind, blob))
        conn.execute("INSERT INTO writes (thread_id, checkpoint_id, task_id, idx, channel) VALUES (?, '1', 't', 0, 'c')", (thread,))


def test_a_checkpoint_without_a_run_is_found_by_its_state(data):
    add_lost_thread(data, "lost-noa", "noa")
    add_lost_thread(data, "lost-dan", "dan")
    assert run("noa", "noa") == 0
    for table in ("checkpoints", "writes"):
        assert threads_in(data, table) == {"run-noa_2", "run-dan", "lost-dan"}, table


def test_a_checkpoint_of_an_unknown_owner_is_kept_and_reported(data, capsys):
    with closing(sqlite3.connect(data / "checkpoints.db")) as conn, conn:
        conn.execute("INSERT INTO writes (thread_id, checkpoint_id, task_id, idx, channel) VALUES ('mystery', '1', 't', 0, 'c')")
    assert run("noa", "noa") == 0
    assert "mystery" in threads_in(data, "writes")
    assert "mystery" in capsys.readouterr().out


def test_media_outside_the_data_folder_is_not_touched(data, tmp_path):
    outside = tmp_path / "original.mp4"
    outside.write_bytes(b"x")
    with closing(sqlite3.connect(data / "bandmate.db")) as conn, conn:
        conn.execute("UPDATE posts SET media_path = ? WHERE artist_id = 'noa'", (str(outside),))
    assert run("noa", "noa") == 0
    assert outside.exists()


def test_it_says_what_it_could_not_delete(data, capsys):
    run("noa", "noa")
    out = capsys.readouterr().out
    assert backup.archives()[0].name in out         # הגיבוי עצמו מחזיק את הנתונים
    assert "CHAT_NOA" in out and "git" in out
