# דף שני בדשבורד: מריצים את ה-pipeline ורואים כל שלב בזמן אמת.
# Streamlit מוסיף אוטומטית כל קובץ בתיקייה pages/ כדף בתפריט הצד.
import sys
from pathlib import Path

# הקובץ נמצא שתי תיקיות מתחת לשורש: dashboard/pages/
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import streamlit as st

from dashboard.components import render_versions, rtl
from core.artists import DEFAULT_ARTIST, list_artists
from pipeline import stream_pipeline, MAX_REVISIONS

st.set_page_config(page_title="BandMate AI – Run", layout="wide")
st.title("Run the agents")

# תיבת הטקסט בעברית: מימין לשמאל
st.markdown("<style>textarea { direction: rtl; text-align: right; }</style>", unsafe_allow_html=True)

artists = list_artists()
artist_id = st.selectbox("Artist", artists, index=artists.index(DEFAULT_ARTIST) if DEFAULT_ARTIST in artists else 0)

song = st.text_area(
    "What is the post about?",
    value="השיר 'פרגולות' מתוך האלבום החדש. יוצא ביום חמישי.",
    height=100,
)
st.caption(f"Each run costs about $0.03–0.10 (up to {MAX_REVISIONS} revisions). "
           "Refreshing the page during a run stops it.")

if not st.button("Run", type="primary", disabled=not song.strip()):
    st.stop()

round_no = 0
for event, data in stream_pipeline(song.strip(), artist_id):

    if event == "start":
        st.caption(f"run_id: {data['run_id']}")

    elif event == "memory":
        size = data.get("memory_size", 0)
        with st.status(f"Memory: {size} human decisions loaded", state="complete"):
            if data.get("memory"):
                rtl(data["memory"])
            else:
                st.caption("No human decisions yet")

    elif event == "researcher":
        research = data.get("research") or {}
        with st.status("Researcher: trends ready", state="complete"):
            for key in ("trends", "hashtags", "caption_tips"):
                if research.get(key):
                    st.markdown(f"**{key}**")
                    for item in research[key]:
                        rtl(f"• {item}")

    elif event == "copywriter":
        round_no += 1
        label = "Copywriter: first draft" if round_no == 1 else f"Copywriter: revision {round_no - 1}"
        st.subheader(label)
        if data.get("drafts"):
            render_versions(data["drafts"])
        else:
            st.error("Copywriter failed: no drafts")

    elif event == "critic":
        critique = data.get("critique")
        if critique is None:
            st.error("Critic failed: no review")
            continue
        best = next(v for v in critique["versions"] if v["style"] == critique["best_style"])
        verdict = "approved" if critique["approved"] else "not approved"
        st.markdown(f"**Critic:** best = {critique['best_style']}, avg = {best['average']} → {verdict}")
        with st.expander("Critic scores and feedback"):
            for v in critique["versions"]:
                st.caption(f"{v['style']}: voice={v['voice']} format={v['format']} facts={v['facts']}  avg={v['average']}")
                rtl(v["feedback"])
        st.divider()

    elif event == "flag":
        st.warning(data["flag_reason"])

    elif event == "human":
        pass  # הצומת הזה רץ רק כשממשיכים הרצה שעצרה, לא בדף הזה

    elif event in ("waiting", "done"):
        summary = data["summary"]
        st.header("Result")
        if event == "waiting":
            st.info("⏸ The run is paused, waiting for a human decision. "
                    f"Decide in Telegram with /pending, or: python -m pipeline --resume {data['run_id']}")
        if summary["flagged"]:
            st.warning(f"Flagged for human review · cost ${data['total_cost']:.3f}")
        else:
            st.success(f"Approved by the critic · cost ${data['total_cost']:.3f}")
        st.caption(f"Best score per round: {summary['best_scores']}")
        if summary["drafts"]:
            render_versions(summary["drafts"], summary["critique"])
        # הדף הראשי שומר נתונים ב-cache. מנקים כדי שההרצה החדשה תופיע בו מיד
        st.cache_data.clear()