# הפעלה מתיקיית השורש של הפרויקט:
#   streamlit run dashboard/app.py
import html
import sys
from pathlib import Path

# Streamlit מריץ את הקובץ הזה כסקריפט, לא כ-package.
# כדי ש-"from core..." יעבוד, מוסיפים את תיקיית השורש לרשימת המקומות שפייתון מחפש בהם.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import streamlit as st

from dashboard import queries as q

st.set_page_config(page_title="BandMate AI – NOC", layout="wide")

# dir="rtl" לבד הופך את סדר המילים, אבל Streamlit מיישר לשמאל. צריך גם text-align
RTL = 'dir="rtl" style="text-align:right"'
st.title("BandMate AI – NOC")

# ---------- סינון ----------
PERIODS = {"24 hours": 1, "7 days": 7, "30 days": 30, "All": None}
with st.sidebar:
    period = st.radio("Period", list(PERIODS), index=1)
    if st.button("Refresh"):
        st.cache_data.clear()


# cache: לא קוראים מה-DB מחדש בכל לחיצה, רק פעם ב-30 שניות או ב-Refresh
@st.cache_data(ttl=30)
def load(days):
    return q.load_runs(days), q.load_calls(days)


try:
    runs, calls = load(PERIODS[period])
except FileNotFoundError as e:
    st.error(str(e))
    st.stop()

# ---------- התראות ----------
stuck = q.stuck_runs(runs)
if len(stuck):
    st.error(f"{len(stuck)} stuck run(s): still 'running' after {q.STUCK_AFTER_MINUTES} minutes — "
             + ", ".join(stuck["run_id"]))

# ---------- מספרים מרכזיים ----------
s = q.summary(runs, calls)
fmt = lambda v, pattern: "-" if v is None else pattern.format(v)
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Runs", s["runs"])
c2.metric("Approved by critic", fmt(s["approved_pct"], "{:.0f}%"))
c3.metric("Total cost", f"${s['total_cost']:.3f}")
c4.metric("Avg cost per run", fmt(s["avg_run_cost"], "${:.3f}"))
c5.metric("Failed calls", fmt(s["failed_calls_pct"], "{:.1f}%"))

# ---------- גרפים ----------
left, right = st.columns(2)
with left:
    st.subheader("Cost per run by agent")
    if len(runs):
        st.bar_chart(q.cost_by_run(calls, runs), x="run", y="cost_usd", color="agent")
    else:
        st.caption("No calls in this period")
with right:
    st.subheader("Critic score per run")
    scored = runs.dropna(subset=["best_average"]).sort_values("started_at")
    if len(scored):
        st.line_chart(scored, x="started_at", y="best_average")
    else:
        st.caption("No scored runs in this period")

# ---------- הרצות ----------
st.subheader("Runs")
table = runs.drop(columns=["result_json", "song"]).assign(
    duration_s=(runs["duration_ms"] / 1000).round(1)
).drop(columns=["duration_ms"])
st.dataframe(table, hide_index=True)

failed = q.failures(calls)
if len(failed):
    with st.expander(f"Failed calls ({len(failed)})"):
        st.dataframe(failed, hide_index=True)

# ---------- פרטי הרצה ----------
st.subheader("Run details")
if len(runs) == 0:
    st.caption("No runs in this period")
    st.stop()

run_id = st.selectbox("run_id", runs["run_id"])
row, result = q.run_details(runs, run_id)

# עמודה עם None הופכת ב-pandas למספר עשרוני (1.0), אז ממירים חזרה למספר שלם
revisions = "-" if pd.isna(row["revisions"]) else int(row["revisions"])
st.markdown(f"**Status:** {row['status']}  ·  **Revisions:** {revisions}")
if row["flag_reason"]:
    st.warning(row["flag_reason"])
st.markdown(f'<div {RTL}>{html.escape(row["song"])}</div>', unsafe_allow_html=True)

st.markdown("**Calls in this run**")
st.dataframe(
    calls[calls["run_id"] == run_id][
        ["agent", "model", "stop_reason", "input_tokens", "output_tokens", "cost_usd", "duration_ms", "success", "error_type"]
    ],
    hide_index=True,
)

if result and result.get("drafts"):
    critique = result.get("critique") or {}
    scores = {v["style"]: v for v in critique.get("versions", [])}
    if result.get("best_scores"):
        st.caption(f"Best score per round: {result['best_scores']}")
    cols = st.columns(len(result["drafts"]["versions"]))
    for col, version in zip(cols, result["drafts"]["versions"]):
        with col:
            v = scores.get(version["style"])
            title = version["style"]
            if version["style"] == critique.get("best_style"):
                title += " ★"
            st.markdown(f"**{title}**")
            if v:
                st.caption(f"voice={v['voice']} format={v['format']} facts={v['facts']}  avg={v['average']}"
                           + ("  PASS" if v["passed"] else "  FAIL"))
            # dir="rtl" כדי שהעברית תוצג נכון. html.escape כדי שטקסט מהמודל לא יפורש כ-HTML
            text = html.escape(version["text"]).replace("\n", "<br>")
            st.markdown(f'<div {RTL}>{text}</div>', unsafe_allow_html=True)
            if v:
                st.markdown(
                    f'<div dir="rtl" style="text-align:right; opacity:0.7; margin-top:0.8em; '
                    f'border-right:3px solid gray; padding-right:0.6em">'
                    f'<b>המבקר:</b> {html.escape(v["feedback"])}</div>',
                    unsafe_allow_html=True,
                )
    tags = result["drafts"].get("hashtags", [])
    if tags:
        st.caption(" ".join(tags))
elif row["status"] == "running":
    st.info("Run has not finished, so there are no results to show")