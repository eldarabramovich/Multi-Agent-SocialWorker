import sqlite3
import json
import uuid
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = "data/bandmate.db"

# מחירים בדולר למיליון טוקנים: (input, output)
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

WEB_SEARCH_PRICE = 0.01  # 10$ לכל 1,000 חיפושים


def now():
    return datetime.now().isoformat(timespec="seconds")


def new_run_id():
    return uuid.uuid4().hex[:12]


def init_db(path=None):
    """path: קובץ אחר במקום ה-DB הרגיל. merge_db --dry-run עובד על עותק"""
    path = path or DB_PATH
    Path(path).parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path)) as conn, conn:   # with לבד שומר אבל לא סוגר, ו-Windows נועל את הקובץ
        conn.execute("""
            CREATE TABLE IF NOT EXISTS llm_calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                artist_id TEXT NOT NULL,
                agent TEXT NOT NULL,
                model TEXT NOT NULL,
                input_tokens INTEGER,
                output_tokens INTEGER,
                cost_usd REAL,
                duration_ms INTEGER,
                stop_reason TEXT,
                success INTEGER
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                artist_id TEXT NOT NULL,
                call_id INTEGER REFERENCES llm_calls(id),
                song TEXT NOT NULL,
                output_json TEXT NOT NULL
            )
        """)

        # שורה אחת לכל הרצה של ה-pipeline. llm_calls מקושרת אליה דרך run_id
        conn.execute("""
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                artist_id TEXT NOT NULL,
                song TEXT NOT NULL,
                status TEXT NOT NULL,
                revisions INTEGER,
                best_style TEXT,
                best_average REAL,
                flag_reason TEXT,
                total_cost_usd REAL,
                duration_ms INTEGER,
                result_json TEXT,
                human_decision TEXT
            )
        """)

        # שלב 6: פוסט אחד לכל פרסום באינסטגרם (מיידי או מתוזמן)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                run_id TEXT REFERENCES runs(run_id),
                media_type TEXT NOT NULL,
                media_path TEXT NOT NULL,
                caption TEXT NOT NULL,
                account TEXT NOT NULL,
                ai_label INTEGER NOT NULL DEFAULT 0,
                scheduled_at TEXT NOT NULL,
                status TEXT NOT NULL,
                media_id TEXT,
                permalink TEXT,
                error TEXT,
                published_at TEXT
            )
        """)

        # מיגרציות: עמודות שנוספו אחרי שהטבלה כבר נוצרה
        add_column_if_missing(conn, "llm_calls", "run_id", "TEXT")
        add_column_if_missing(conn, "llm_calls", "error_type", "TEXT")
        # מתי ההרצה זזה לאחרונה. הרצה שהמשיכה אחרי יום היא לא "תקועה" רק כי started_at ישן
        add_column_if_missing(conn, "runs", "updated_at", "TEXT")
        # multi-artist: לכל פוסט האמן שלו. הפוסטים שנוצרו לפני כן היו כולם של @ldbass37, כלומר של eldar
        add_column_if_missing(conn, "posts", "artist_id", "TEXT DEFAULT 'eldar'")


def add_column_if_missing(conn, table, column, col_type):
    columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
        print(f"Migration: added {column} column to {table}")


def calc_cost(model, input_tokens, output_tokens):
    if model not in PRICES:
        print(f"WARNING: no price for model {model}")
        return None
    price_in, price_out = PRICES[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def log_call(artist_id, agent, model, response, duration_ms, success, run_id=None):
    usage = response.usage
    cost = calc_cost(model, usage.input_tokens, usage.output_tokens)

    searches = usage.server_tool_use.web_search_requests if usage.server_tool_use else 0
    if cost is not None:
        cost += searches * WEB_SEARCH_PRICE

    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            """INSERT INTO llm_calls
               (created_at, artist_id, agent, model, input_tokens, output_tokens,
                cost_usd, duration_ms, stop_reason, success, run_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(timespec="seconds"),
                artist_id,
                agent,
                model,
                usage.input_tokens,
                usage.output_tokens,
                cost,
                duration_ms,
                response.stop_reason,
                int(success),
                run_id,
            ),
        )
        call_id = cursor.lastrowid
    return cost, call_id


def log_error(artist_id, agent, model, duration_ms, error, run_id=None):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """INSERT INTO llm_calls
               (created_at, artist_id, agent, model, input_tokens, output_tokens,
                cost_usd, duration_ms, stop_reason, success, run_id, error_type)
               VALUES (?, ?, ?, ?, 0, 0, 0, ?, 'error', 0, ?, ?)""",
            (
                datetime.now().isoformat(timespec="seconds"),
                artist_id,
                agent,
                model,
                duration_ms,
                run_id,
                type(error).__name__,
            ),
        )


def save_draft(artist_id, call_id, song, data):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """INSERT INTO drafts (created_at, artist_id, call_id, song, output_json)
               VALUES (?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(timespec="seconds"),
                artist_id,
                call_id,
                song,
                json.dumps(data, ensure_ascii=False),
            ),
        )


def start_run(run_id, artist_id, song):
    # נרשם כבר בהתחלה עם status='running'.
    # אם התוכנית קורסת באמצע, השורה נשארת 'running' ורואים שמשהו נתקע.
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """INSERT INTO runs (run_id, started_at, updated_at, artist_id, song, status)
               VALUES (?, ?, ?, ?, ?, 'running')""",
            (run_id, now(), now(), artist_id, song),
        )


def finish_run(run_id, status, duration_ms=None, revisions=None, best_style=None,
               best_average=None, flag_reason=None, result=None):
    # אפשר לקרוא לה כמה פעמים לאותה הרצה: כשהגרף עוצר לאדם, ושוב כשהוא ממשיך ונגמר
    with sqlite3.connect(DB_PATH) as conn:
        # העלות והזמן מחושבים מהקריאות עצמן, לא מועברים מבחוץ. מקור אמת אחד.
        # הזמן הוא זמן העבודה של המודלים, בלי הזמן שבו ההרצה חיכתה לאדם
        total_cost, calls_ms = conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0), COALESCE(SUM(duration_ms), 0) FROM llm_calls WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        if duration_ms is None:
            duration_ms = calls_ms
        conn.execute(
            """UPDATE runs SET finished_at = ?, updated_at = finished_at, status = ?, revisions = ?,
                   best_style = ?, best_average = ?, flag_reason = ?, total_cost_usd = ?,
                   duration_ms = ?, result_json = ?
               WHERE run_id = ?""",
            (
                now(),
                status,
                revisions,
                best_style,
                best_average,
                flag_reason,
                total_cost,
                duration_ms,
                json.dumps(result, ensure_ascii=False) if result is not None else None,
                run_id,
            ),
        )
    return total_cost


def load_run_result(run_id):
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT result_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if row is None or row[0] is None:
        return None
    return json.loads(row[0])


def save_human_decision(run_id, decision):
    # ההחלטה של האדם נשמרת בנפרד מה-status של המבקר: אלה שני שופטים שונים,
    # ובהמשך נשווה ביניהם כדי לכייל את המבקר
    decision["decided_at"] = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "UPDATE runs SET human_decision = ? WHERE run_id = ?",
            (json.dumps(decision, ensure_ascii=False), run_id),
        )


def set_run_status(run_id, status):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE runs SET status = ?, updated_at = ? WHERE run_id = ?", (status, now(), run_id))


def run_artist(run_id):
    """של איזה אמן ההרצה. None אם אין הרצה כזאת"""
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT artist_id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    return row[0] if row else None


def list_undecided_runs(limit=10, artist_id=None):
    """artist_id=None: של כל האמנים"""
    # הרצות שהמבקר כבר סיים איתן, אבל אין עדיין החלטה של אדם.
    # חלקן מחכות באמת, וחלקן ישנות מלפני שהיה checkpoint. הבוט בודק את זה מול הגרף
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            """SELECT run_id FROM runs
               WHERE status IN ('approved', 'flagged') AND human_decision IS NULL
                 AND (? IS NULL OR artist_id = ?)
               ORDER BY started_at DESC LIMIT ?""",
            (artist_id, artist_id, limit),
        ).fetchall()
    return [r[0] for r in rows]


def list_stuck_runs(minutes=10):
    # 'running' בלי שום תזוזה כבר X דקות: כנראה קרסה או נתקעה
    limit = (datetime.now() - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            """SELECT run_id FROM runs
               WHERE status = 'running' AND COALESCE(updated_at, started_at) < ?""",
            (limit,),
        ).fetchall()
    return [r[0] for r in rows]


def exclude_from_memory(run_id):
    """מסמן החלטה כ"לא ללמוד ממנה". לא מוחקים: ההיסטוריה נשארת, רק הזיכרון מדלג עליה"""
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT human_decision FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None or row[0] is None:
            return False
        decision = json.loads(row[0])
        decision["excluded"] = True
        conn.execute(
            "UPDATE runs SET human_decision = ? WHERE run_id = ?",
            (json.dumps(decision, ensure_ascii=False), run_id),
        )
    return True


def close_stuck_run(run_id):
    """סגירה ידנית של הרצה תקועה (acknowledge). רק הרצה ב-running: לא סוגרים בטעות הרצה שנגמרה"""
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            """UPDATE runs SET status = 'stopped', updated_at = ?,
                   flag_reason = 'stuck run closed manually'
               WHERE run_id = ? AND status = 'running'""",
            (now(), run_id),
        )
    return cursor.rowcount == 1