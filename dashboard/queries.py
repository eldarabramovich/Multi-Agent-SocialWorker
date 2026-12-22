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


# ---------- Insights: המספרים שמראים אם המערכת משתפרת ----------

def first_decisions(runs):
    """לכל הרצה: מה האמן החליט על הגרסה הראשונה שראה, ומה המבקר חשב עליה.
    "אושר בפעם הראשונה" הוא המדד שבאמת חשוב: פוסט שנשמע כמו האמן בלי סבבים.
    critic_average ו-critic_approved נשמרים מ-17 בדצמבר, בהרצות ישנות הם ריקים"""
    rows = []
    for _, r in runs.iterrows():
        if not isinstance(r["human_decision"], str):
            continue  # עוד לא הוחלט
        final = json.loads(r["human_decision"])
        if final.get("excluded"):
            continue  # סומן כטעות ב-/forget
        result = json.loads(r["result_json"]) if isinstance(r["result_json"], str) else None
        history = (result or {}).get("human_history") or [final]
        first = history[0]
        rows.append({
            "run_id": r["run_id"],
            "started_at": r["started_at"],
            "first": first.get("decision"),
            "first_approved": first.get("decision") in ("approved",),
            "critic_average": first.get("critic_average"),
            "critic_approved": first.get("critic_approved"),
        })
    return pd.DataFrame(rows, columns=["run_id", "started_at", "first", "first_approved",
                                       "critic_average", "critic_approved"])


def approval_over_time(first, window=10):
    """אחוז האישור בפעם הראשונה, כממוצע נע על 10 ההרצות האחרונות.
    ממוצע נע ולא לפי יום: יש ימים עם 15 הרצות וימים בלי אף אחת"""
    df = first.sort_values("started_at").reset_index(drop=True)
    # ציר X לפי מספר הרצה ולא לפי זמן: לפי זמן, ימים בלי הרצות נמתחו לקווים ישרים ארוכים,
    # והרצות שקרו באותה דקה יצרו קפיצות אנכיות
    df["run"] = df.index + 1
    df["approval_pct"] = df["first_approved"].rolling(window, min_periods=window).mean() * 100
    return df.dropna(subset=["approval_pct"])


def critic_vs_artist(first):
    """כיול המבקר: כשהמבקר אישר או סימן, כמה פעמים האמן אישר? אם שני המספרים קרובים,
    הציון של המבקר לא מנבא את האמן"""
    df = first.dropna(subset=["critic_approved"])
    if df.empty:
        return df
    out = df.groupby("critic_approved")["first_approved"].agg(["count", "mean"]).reset_index()
    out["critic"] = out["critic_approved"].map({True: "critic approved", False: "critic flagged"})
    out["artist approved"] = (out["mean"] * 100).round(0).astype(int).astype(str) + "%"
    return out.rename(columns={"count": "runs"})[["critic", "runs", "artist approved"]]


def golden_history(outputs_dir="outputs"):
    """תוצאות סט הבדיקות לאורך זמן, מקובצי ה-CSV שכל הרצה של golden_set שומרת"""
    rows = []
    for path in sorted(Path(outputs_dir).glob("golden_*_*.csv")):
        try:
            when = datetime.strptime(path.stem.rsplit("_", 1)[1], "%Y%m%d-%H%M")
            df = pd.read_csv(path, encoding="utf-8-sig")
        except (ValueError, pd.errors.ParserError):
            continue  # קובץ עם שם או תוכן לא צפוי: מדלגים, לא מפילים את הדף
        passed = df["passed"].astype(str).str.lower().isin(["true", "1"]).sum()
        # קבצים ישנים לא שמרו את המודל: כולם רצו עם Haiku
        model = df["model"].iloc[0] if "model" in df.columns and len(df) else "claude-haiku-5-5"
        rows.append({"run_at": when, "model": model.replace("claude-", ""), "passed": int(passed),
                     "total": len(df), "pass_pct": round(100 * passed / max(len(df), 1), 1)})
    return pd.DataFrame(rows, columns=["run_at", "model", "passed", "total", "pass_pct"])


def pipeline_cost(calls, runs):
    """עלות של פוסטים אמיתיים בלבד. בלי זה נכנסו גם הרצות של סט הבדיקות, Sonnet והזיקוק,
    ו"עלות לפוסט" יצאה פי 10 מהמציאות"""
    return calls[calls["run_id"].isin(runs["run_id"])]["cost_usd"].sum()