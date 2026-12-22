# Insights: האם המערכת משתפרת? שלוש שאלות, כל אחת עם מספר שאפשר לבדוק.
# הדף הראשון שמי שפותח את הדשבורד צריך לראות: תוצאות, לא לוגים.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import altair as alt
import streamlit as st

from dashboard import queries as q

st.set_page_config(page_title="BandMate AI – Insights", layout="wide")
st.title("Insights")
st.caption("Is the system getting better? Every number here comes from the artist's own decisions "
           "or from the fixed test set, not from the model grading itself.")


@st.cache_data(ttl=60)
def load():
    runs = q.load_runs(None)
    return runs, q.load_calls(None), q.first_decisions(runs), q.golden_history()


try:
    runs, calls, first, golden = load()
except FileNotFoundError as e:
    st.error(str(e))
    st.stop()

if first.empty:
    st.info("No decisions from the artist yet. Approve or reject a few posts in Telegram first.")
    st.stop()

# ---------- המספרים המרכזיים ----------
approved = first[first["first_approved"]]
recent = first.sort_values("started_at").tail(20)
cost_per_approved = q.pipeline_cost(calls, runs) / max(len(approved), 1)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Posts decided by the artist", len(first))
c2.metric("Approved as first version (all time)", f"{first['first_approved'].mean():.0%}")
c3.metric("Approved as first version (last 20)", f"{recent['first_approved'].mean():.0%}",
          help="The number that should go up as the system learns the artist's voice")
c4.metric("Cost per approved post", f"${cost_per_approved:.3f}",
          help="Model calls of real posts (including drafts that were rejected), divided by approved posts. "
               "Test-set runs and experiments are not counted")

# ---------- 1. האם הקול משתפר? ----------
st.subheader("1. Does the artist approve the first version more often?")
trend = q.approval_over_time(first)
if len(trend):
    # Altair ולא st.line_chart: צריך ציר Y קבוע 0-100. אחרת הגרף נמתח עד 180
    chart = alt.Chart(trend).mark_line(point=True).encode(
        x=alt.X("run:Q", title="Run #"),
        y=alt.Y("approval_pct:Q", title="% approved (last 10 runs)", scale=alt.Scale(domain=[0, 100])),
        tooltip=["run", alt.Tooltip("approval_pct:Q", format=".0f"), "started_at"],
    )
    st.altair_chart(chart, use_container_width=True)
    st.caption("Moving average over the last 10 runs. The artist is the only judge of the voice.")
else:
    st.caption("Needs at least 10 decisions for a trend.")

left, right = st.columns(2)

# ---------- 2. האם אפשר לסמוך על המבקר? ----------
with left:
    st.subheader("2. Does the critic predict the artist?")
    calibration = q.critic_vs_artist(first)
    if len(calibration):
        st.dataframe(calibration, hide_index=True)
        st.caption("If both rows are close, the critic's verdict tells us little about what the artist "
                   "will approve. That finding is why the critic no longer sends drafts back for rewrites.")
    else:
        st.caption("Critic verdicts are recorded from Dec 17 on.")

# ---------- 3. האם הכללים נשמרים? ----------
with right:
    st.subheader("3. Does the fixed test set still pass?")
    if len(golden):
        # צבע לפי מודל: הרצה של Sonnet היא ניסוי, לא נקודה על אותו קו כמו Haiku
        chart = alt.Chart(golden).mark_line(point=True).encode(
            x=alt.X("run_at:T", title=""),
            y=alt.Y("pass_pct:Q", title="% versions passing", scale=alt.Scale(domain=[0, 100])),
            color=alt.Color("model:N", title="model"),
            tooltip=["run_at", "model", "passed", "total"],
        )
        st.altair_chart(chart, use_container_width=True)
        last = golden.iloc[-1]
        st.caption(f"Last run ({last['model']}): {last['passed']}/{last['total']} versions passed. "
                   "The set checks hard rules in code (no calls to action, no invented details), not the voice.")
    else:
        st.caption("Run `python -m scripts.golden_set run <artist>` to fill this chart.")