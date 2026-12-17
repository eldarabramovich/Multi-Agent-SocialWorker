# כל השאילתות של הדשבורד. בלי Streamlit כאן: רק SQL שמחזיר טבלאות (DataFrame).
# ככה אפשר לבדוק את הנתונים בלי להפעיל את הממשק.
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from core.logger import DB_PATH

STUCK_AFTER_MINUTES = 10


def connect():
    # mode=ro: הדשבורד רק קורא. הוא לא יכול למחוק או לשנות נתונים, גם בטעות.
    if not Path(DB_PATH).exists():
        raise FileNotFoundError(f"{DB_PATH} not found. Run the pipeline first.")
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)


def since(days):
    if days is None:
        return "0000"
    return (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")


def load_runs(days=None):
    with connect() as conn:
        df = pd.read_sql_query(
            """SELECT run_id, artist_id, started_at, COALESCE(updated_at, started_at) AS updated_at, status, revisions, best_style, best_average,
                      total_cost_usd, duration_ms, flag_reason, song, result_json, human_decision
               FROM runs WHERE started_at >= ? ORDER BY started_at DESC""",
            conn,
            params=(since(days),),
        )
    df["started_at"] = pd.to_datetime(df["started_at"])
    df["updated_at"] = pd.to_datetime(df["updated_at"])
    # מה האדם החליט: approved / edited / rejected, או ריק אם עוד לא החליט.
    # שימו לב: ערך חסר ב-pandas הוא NaN, ו-NaN נחשב True ב-if. לכן בודקים שזה טקסט
    df["human"] = df["human_decision"].apply(lambda d: json.loads(d)["decision"] if isinstance(d, str) else None)
    return df


def load_calls(days=None):
    with connect() as conn:
        df = pd.read_sql_query(
            """SELECT id, created_at, run_id, agent, model, input_tokens, output_tokens,
                      cost_usd, duration_ms, stop_reason, success, error_type
               FROM llm_calls WHERE created_at >= ? ORDER BY id""",
            conn,
            params=(since(days),),
        )
    df["created_at"] = pd.to_datetime(df["created_at"])
    df["cost_usd"] = df["cost_usd"].fillna(0)
    return df


def stuck_runs(runs):
    # הרצה שעדיין 'running' בלי תזוזה 10 דקות כנראה קרסה או נתקעה.
    # updated_at ולא started_at: הרצה שהמשיכה אחרי החלטה של אדם התחילה מזמן, אבל היא לא תקועה
    limit = datetime.now() - timedelta(minutes=STUCK_AFTER_MINUTES)
    return runs[(runs["status"] == "running") & (runs["updated_at"] < limit)]


def summary(runs, calls):
    finished = runs[runs["status"].isin(["approved", "flagged"])]
    return {
        "runs": len(runs),
        "approved_pct": (finished["status"] == "approved").mean() * 100 if len(finished) else None,
        "total_cost": calls["cost_usd"].sum(),
        "avg_run_cost": finished["total_cost_usd"].mean() if len(finished) else None,
        "failed_calls_pct": (calls["success"] == 0).mean() * 100 if len(calls) else None,
    }


def cost_by_run(calls, runs):
    # התווית היא זמן ההתחלה בפורמט שממוין נכון גם כטקסט, כדי שהעמודות יופיעו לפי סדר הזמן
    labels = runs.set_index("run_id")["started_at"].dt.strftime("%m-%d %H:%M")
    df = calls[calls["run_id"].isin(labels.index)]
    df = df.groupby(["run_id", "agent"], as_index=False)["cost_usd"].sum()
    df["run"] = df["run_id"].map(labels)
    return df


def failures(calls):
    # שני סוגי הכישלון: שגיאת API (יש error_type) ופלט לא תקין (אין error_type)
    failed = calls[calls["success"] == 0].copy()
    failed["kind"] = failed["error_type"].apply(lambda e: e if e else "bad output")
    return failed[["created_at", "run_id", "agent", "kind", "stop_reason"]]


def run_details(runs, run_id):
    row = runs[runs["run_id"] == run_id].iloc[0]
    # הרצה שנכשלה לפני הסוף (למשל ArtistError) נשמרת בלי result_json.
    # pandas הופך את ה-NULL ל-NaN, ו-NaN הוא float "אמיתי": אותה מלכודת כמו בשלב 3.5
    result = json.loads(row["result_json"]) if isinstance(row["result_json"], str) else None
    return row, result