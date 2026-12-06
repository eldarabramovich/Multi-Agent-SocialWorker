# דף שלישי בדשבורד: פרסום לאינסטגרם, עכשיו או בתזמון.
# כאן מעלים קבצים גדולים (רילס של כמה דקות), שלא עוברים דרך בוט טלגרם.
import json
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import streamlit as st

from core.artists import ArtistError, list_artists
from core.instagram import InstagramError
from core.media import MediaError, inspect
from core.publisher import cancel_post, create_post, current_account, list_posts, publish_post
from dashboard.components import render_versions
from pipeline import MAX_HUMAN_ROUNDS, last_event, resume_pipeline, stream_pipeline
from dashboard import queries as q

st.set_page_config(page_title="BandMate AI – Publish", layout="wide")
st.title("Publish to Instagram")
st.markdown("<style>textarea { direction: rtl; text-align: right; }</style>", unsafe_allow_html=True)


@st.cache_data(ttl=300)
def account(artist_id):
    return current_account(artist_id)


artist_id = st.selectbox("Artist", list_artists())
try:
    username = account(artist_id)
except (InstagramError, ArtistError) as e:
    st.error(f"Instagram connection failed for {artist_id}: {e}")
    st.stop()
st.caption(f"Connected account: **@{username}**")


def approved_captions():
    """כיתובים מהרצות שאדם אישר או ערך: הטקסט הסופי + ההאשטאגים"""
    runs = q.load_runs(None)
    options = {}
    for _, row in runs.iterrows():
        if row["artist_id"] != artist_id or not isinstance(row["human_decision"], str):
            continue
        decision = json.loads(row["human_decision"])
        if decision["decision"] not in ("approved", "edited") or decision.get("excluded"):
            continue
        result = json.loads(row["result_json"]) if isinstance(row["result_json"], str) else {}
        tags = " ".join((result.get("drafts") or {}).get("hashtags", []))
        label = f"{row['started_at']:%m-%d %H:%M} · {decision['text'][:40]}"
        options[label] = (row["run_id"], decision["text"] + ("\n\n" + tags if tags else ""))
    return options


# ---------- 1. מדיה ----------
st.subheader("1. Media")
uploaded = st.file_uploader("Image (JPG/PNG) or video (MP4/MOV)", type=["jpg", "jpeg", "png", "mp4", "mov", "m4v"])
media_ok = False
if uploaded:
    # Streamlit מחזיק את הקובץ בזיכרון. שומרים אותו לקובץ זמני כדי ש-Pillow ו-ffmpeg יוכלו לקרוא
    source = Path(tempfile.gettempdir()) / uploaded.name
    source.write_bytes(uploaded.getbuffer())
    try:
        media_type, warnings = inspect(source)
        media_ok = True
        st.success(f"{media_type} · {uploaded.size / 1_000_000:.1f}MB")
        for w in warnings:
            st.warning(w)
        if media_type == "IMAGE":
            st.image(str(source), width=300)
        else:
            st.video(str(source))
    except MediaError as e:
        st.error(str(e))

# ---------- 2. כיתוב ----------
st.subheader("2. Caption")

# הכיתוב נשמר ב-session_state תחת מפתח אחד, כדי שגם בחירת פוסט מאושר וגם גרסה מהסוכנים
# יוכלו למלא אותו. ב-Streamlit משנים ערך של שדה דרך session_state, לפני שהשדה מצויר
st.session_state.setdefault("caption", "")
st.session_state.setdefault("source_run", None)   # מאיזו הרצה הגיע הכיתוב, אם בכלל
st.session_state.setdefault("generated", None)    # הרצה של הסוכנים שמחכה להחלטה


def dismiss_generated():
    """גרסאות שלא נבחרו: סוגרים את ההרצה בלי ללמוד ממנה (לא אישור ולא דחייה)"""
    gen = st.session_state.generated
    if gen:
        try:
            last_event(resume_pipeline(gen["run_id"], {"decision": "dismissed"}))
        except ValueError:
            pass  # כבר לא מחכה
    st.session_state.generated = None


with st.expander("✨ Write with the agents", expanded=st.session_state.generated is not None):
    about = st.text_input("What is the post about?", placeholder="e.g. Jamming Seven Nation Army on my 5-string bass")
    st.caption("Generate starts a new run. To fix the versions below, use the note instead: it is cheaper and teaches the memory.")
    if st.button("Generate", disabled=not about.strip()):
        dismiss_generated()
        with st.spinner("The agents are writing (30-70 seconds)..."):
            event, data = last_event(stream_pipeline(about.strip(), artist_id))
        if event == "waiting":
            st.session_state.generated = {"run_id": data["run_id"], "summary": data["summary"]}
        else:
            st.error("The agents did not return drafts")

    gen = st.session_state.generated
    if gen:
        drafts, critique = gen["summary"]["drafts"], gen["summary"]["critique"]
        rounds = len(gen["summary"].get("human_history", []))
        if rounds:
            st.caption(f"Rewrite {rounds} of {MAX_HUMAN_ROUNDS}, based on your notes")
        render_versions(drafts, critique)
        styles = [v["style"] for v in drafts["versions"]]
        best = critique["best_style"] if critique else styles[0]

        use_col, fix_col = st.columns(2)
        with fix_col:
            # דחייה עם הערה: אותה הרצה ממשיכה. הקופירייטר כותב מחדש לפי ההערה,
            # בלי חוקר ובלי לולאת תיקונים, וזה זול בהרבה מ-Generate חדש.
            # ההערה נשמרת, והזיכרון לומד ממנה מה להימנע ממנו
            note = st.text_input("Not good? What should change?",
                                 placeholder="e.g. shorter, in English, less emojis, the song is by The White Stripes")
            if st.button("❌ Rewrite with this note", disabled=not note.strip()):
                with st.spinner("Rewriting (10-30 seconds)..."):
                    event, data = last_event(resume_pipeline(
                        gen["run_id"], {"decision": "rejected", "reason": note.strip()}
                    ))
                if event == "waiting":
                    st.session_state.generated = {"run_id": gen["run_id"], "summary": data["summary"]}
                else:
                    st.session_state.generated = None
                    st.warning(f"Reached {MAX_HUMAN_ROUNDS} rewrites. Generate again with a new description.")
                st.rerun()
        with use_col:
            picked = st.radio("Use version", styles, index=styles.index(best), horizontal=True)
            use_clicked = st.button("Use this version")
        if use_clicked:
            text = next(v["text"] for v in drafts["versions"] if v["style"] == picked)
            tags = " ".join(drafts.get("hashtags", []))
            proposal = text + ("\n\n" + tags if tags else "")
            st.session_state.caption = proposal
            st.session_state.source_run = gen["run_id"]
            gen["proposal"] = proposal  # כדי לדעת בסוף אם ערכת או אישרת כמו שזה
            st.rerun()

options = approved_captions()
choice = st.selectbox("Or start from an approved post", ["—"] + list(options))
if choice != "—" and st.button("Use this post"):
    st.session_state.source_run, st.session_state.caption = options[choice]
    st.rerun()

caption = st.text_area("Caption", height=180, key="caption")
run_id = st.session_state.source_run
ai_label = st.checkbox("Add Instagram's \"AI info\" label (is_ai_generated)", value=False)

# ---------- 3. מתי ----------
st.subheader("3. When")
when = st.radio("Publish", ["Now", "Schedule"], horizontal=True)
scheduled_at = datetime.now()
publish_here = False
if when == "Now":
    st.caption("The Telegram bot publishes it within a minute, and sends you ✅ with the link. "
               "You can leave this page.")
    # גיבוי למקרה שהבוט לא רץ: פרסום מתוך הדף עצמו. אז אסור לעזוב את הדף עד שזה נגמר
    publish_here = st.checkbox("Bot is not running: publish from this page (stay here until it's done)")
if when == "Schedule":
    tomorrow = datetime.now() + timedelta(days=1)
    c1, c2 = st.columns(2)
    day = c1.date_input("Date", value=tomorrow.date(), min_value=datetime.now().date())
    hour = c2.time_input("Time", value=tomorrow.replace(hour=20, minute=0, second=0).time(), step=900)
    scheduled_at = datetime.combine(day, hour)
    st.caption("Scheduled posts are published by the Telegram bot: it must be running at that time.")

# ---------- 4. אישור ----------
st.subheader("4. Confirm")
confirm = st.text_input(f"Type the account name ({username}) to confirm")
ready = media_ok and caption.strip() and confirm.strip().lstrip("@") == username
if when == "Schedule" and scheduled_at <= datetime.now():
    st.error("The scheduled time is in the past")
    ready = False

if st.button("Publish now" if when == "Now" else "Schedule", type="primary", disabled=not ready):
    try:
        with st.spinner("Preparing media (videos can take a minute)..."):
            post_id, info, _ = create_post(source, caption.strip(), scheduled_at, artist_id,
                                         run_id=run_id, ai_label=ai_label)
    except (MediaError, InstagramError) as e:
        st.error(str(e))
        st.stop()

    # הפרסום הוא האישור: אם הכיתוב הגיע מהסוכנים, סוגרים את ההרצה שלהם עם ההחלטה.
    # כמו שזה = approved. שינית משהו = edited, עם שתי הגרסאות. מזה הזיכרון לומד
    gen = st.session_state.generated
    if gen and gen.get("proposal") and run_id == gen["run_id"]:
        final = caption.strip()
        decision = ({"decision": "approved"} if final == gen["proposal"].strip()
                    else {"decision": "edited", "text": final})
        try:
            last_event(resume_pipeline(gen["run_id"], decision))
            st.caption(f"Saved to memory as {decision['decision']}")
        except ValueError:
            pass
        st.session_state.generated = None
    if publish_here:
        with st.spinner("Publishing. Don't leave this page (videos can take a few minutes)..."):
            post = publish_post(post_id)
        if post["status"] == "published":
            st.success(f"Published! {post['permalink']}")
            st.balloons()
        else:
            st.error(f"Failed: {post['error']}")
    elif when == "Now":
        # הפוסט מתוזמן ל"עכשיו". השומר בבוט יפרסם אותו בבדיקה הבאה (עד דקה)
        st.success(f"Post #{post_id} is queued. The bot will publish it within a minute and message you ✅")
    else:
        st.success(f"Post #{post_id} scheduled for {scheduled_at:%Y-%m-%d %H:%M}")

# ---------- פוסטים ----------
st.divider()
st.subheader("Posts")
posts = list_posts(limit=30)
if posts:
    st.dataframe(
        [{k: p[k] for k in ("id", "artist_id", "scheduled_at", "status", "media_type", "account", "permalink", "error")}
         | {"caption": p["caption"][:50]} for p in posts],
        hide_index=True,
    )
    pending = [p["id"] for p in posts if p["status"] == "scheduled"]
    if pending:
        c1, c2 = st.columns([1, 3])
        to_cancel = c1.selectbox("Cancel scheduled post", pending)
        if c1.button("Cancel post"):
            cancel_post(to_cancel)
            st.rerun()
else:
    st.caption("No posts yet")