# דף רביעי בדשבורד: אונבורדינג של אמן חדש.
# זה adapter דק מעל core/onboarding.py. כל הלוגיקה שם, וכאן רק תצוגה:
# שואלים את השאלה הבאה, שולחים את התשובה ל-core, ומציגים שגיאה אם יש.
# בשלב 8 העמוד הזה יוחלף ב-React + PWA, וה-core לא ישתנה (Ports and Adapters)
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import streamlit as st

from core import onboarding as ob

st.set_page_config(page_title="BandMate AI – Onboarding", layout="centered")
st.title("New artist")
st.markdown("<style>textarea, input { direction: rtl; text-align: right; }</style>", unsafe_allow_html=True)

# ה-state של ה-core נשמר ב-session של Streamlit. ה-core לא יודע על זה כלום
if "onboarding" not in st.session_state:
    st.session_state.onboarding = ob.new_state()
    st.session_state.onboarding_saved = None
state = st.session_state.onboarding

if st.button("התחל מחדש"):
    st.session_state.onboarding = ob.new_state()
    st.session_state.onboarding_saved = None
    st.rerun()

done, total = ob.progress(state)
st.progress(done / total, text=f"{done} / {total}")

# ---------- שלב 1: השאלות ----------
question = ob.next_question(state)
if question is not None:
    with st.form(key=f"q_{question['id']}", clear_on_submit=True):
        st.markdown(f"**{question['prompt']}**")
        kind = question["kind"]
        if kind == "choice":
            labels = [o["label"] for o in question["options"]]
            answer = st.radio("", labels, index=None, label_visibility="collapsed")
        elif kind == "examples":
            answer = st.text_area("", height=260, label_visibility="collapsed")
        else:
            answer = st.text_input("", label_visibility="collapsed")
        submitted = st.form_submit_button("הבא" if question.get("required") else "הבא (אפשר לדלג)")
    if submitted:
        new_state, error = ob.apply_answer(state, answer or "")
        if error:
            st.error(error)
        else:
            st.session_state.onboarding = new_state
            st.rerun()
    st.stop()

# ---------- שלב 2: סיכום ושמירה ----------
artist_id, config, profile = ob.build_artist(state)
saved = st.session_state.onboarding_saved

if saved is None:
    st.subheader("סיכום")
    st.caption("ככה ייראה האמן במערכת. אפשר להתחיל מחדש אם משהו לא נכון")
    st.markdown(f"**מזהה:** `{artist_id}`")
    st.code(json.dumps(config, ensure_ascii=False, indent=2), language="json")
    with st.expander("profile.md"):
        st.markdown(profile)
    if st.button("צור אמן", type="primary"):
        try:
            st.session_state.onboarding_saved = ob.save_artist(state)
        except ob.OnboardingError as e:
            st.error(str(e))
        else:
            st.rerun()
else:
    st.success(f"האמן {saved} נוצר ✅")
    st.markdown(
        "**מה עוד צריך, ידנית:**\n"
        f"1. ב-`.env`: `{config['instagram']['token_env']}` ו-`{config['instagram']['user_env']}`\n"
        f"2. ה-chat_id של האמן בטלגרם, תחת `chat_ids` ב-`data/artists/{saved}/artist.json`\n"
        "3. להפעיל את הבוט מחדש, כי פרטי האמן נשמרים בזיכרון"
    )