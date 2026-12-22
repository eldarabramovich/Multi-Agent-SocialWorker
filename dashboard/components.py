# חלקי תצוגה שמשותפים לשני הדפים (NOC והרצה), כדי לא לכתוב אותם פעמיים
import html

import streamlit as st

# dir="auto": הדפדפן מחליט לפי האות החזקה הראשונה. עברית מימין לשמאל, אנגלית משמאל לימין.
# קודם היה dir="rtl" קבוע, והפוסטים באנגלית הוצגו הפוכים: נקודה בהתחלה, יישור לימין.
# text-align:start מיישר לפי הכיוון שנבחר
RTL = 'dir="auto" style="text-align:start"'


def rtl(text):
    # html.escape: טקסט מהמודל לא יפורש כ-HTML
    safe = html.escape(text).replace("\n", "<br>")
    st.markdown(f"<div {RTL}>{safe}</div>", unsafe_allow_html=True)


def render_versions(drafts, critique=None):
    """שלוש הגרסאות זו לצד זו. אם יש ביקורת, מציג גם ציונים והערות."""
    critique = critique or {}
    scores = {v["style"]: v for v in critique.get("versions", [])}
    cols = st.columns(len(drafts["versions"]))
    for col, version in zip(cols, drafts["versions"]):
        with col:
            v = scores.get(version["style"])
            title = version["style"]
            if version["style"] == critique.get("best_style"):
                title += " ★"
            st.markdown(f"**{title}**")
            if v:
                st.caption(f"voice={v['voice']} format={v['format']} facts={v['facts']}  avg={v['average']}"
                           + ("  PASS" if v["passed"] else "  FAIL"))
            rtl(version["text"])
            if v:
                st.markdown(
                    '<div dir="auto" style="text-align:start; opacity:0.7; margin-top:0.8em; '
                    'border-right:3px solid gray; padding-right:0.6em">'
                    f'<b>המבקר:</b> {html.escape(v["feedback"])}</div>',
                    unsafe_allow_html=True,
                )
    tags = drafts.get("hashtags", [])
    if tags:
        st.caption(" ".join(tags))