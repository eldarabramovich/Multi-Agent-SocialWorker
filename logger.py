import sqlite3
import json
import uuid
from datetime import datetime
from pathlib import Path

DB_PATH = "data/bandmate.db"

# מחירים בדולר למיליון טוקנים: (input, output)
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

WEB_SEARCH_PRICE = 0.01  # 10$ לכל 1,000 חיפושים


def new_run_id():
    return uuid.uuid4().hex[:12]


def init_db():
    Path("data").mkdir(exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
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

        # מיגרציה: הוספת עמודת run_id לטבלה שכבר קיימת
        columns = [row[1] for row in conn.execute("PRAGMA table_info(llm_calls)")]
        if "run_id" not in columns:
            conn.execute("ALTER TABLE llm_calls ADD COLUMN run_id TEXT")
            print("Migration: added run_id column to llm_calls")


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
