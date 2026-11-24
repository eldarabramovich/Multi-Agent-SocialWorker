import json
from agent_loop import run_agent

ARTIST_ID = "bason"
MODEL = "claude-haiku-5-5"
GENRE = "ראפ והיפ-הופ ישראלי בעברית, עם השפעות רוק"

WEB_SEARCH_TOOL = {
    "type": "web_search_20250305",
    "name": "web_search",
    "max_uses": 3,
}

SYSTEM_PROMPT = """
אתה חוקר טרנדים ברשתות חברתיות עבור אמנים בז'אנר שתקבל.
המשימה שלך: לגלות מה עובד עכשיו באינסטגרם ובטיקטוק בז'אנר הזה.

## מה לחקור
- פורמטים של Reels שעובדים עכשיו לאמנים בז'אנר
- האשטאגים רלוונטיים, בעברית ובאנגלית
- סגנונות כיתוב שמקבלים הרבה תגובות

## כללים
- חקור רק את הז'אנר והפורמט. אל תחפש מידע על אמן מסוים או על שירים מסוימים.
- אם לא מצאת משהו, כתוב את זה בשדה notes בלבד, לא בתוך הרשימות. אל תמציא.
- בכל רשימה עד 5 פריטים, וכל פריט משפט קצר אחד.

## פורמט התשובה
החזר JSON בלבד, בלי שום טקסט לפני או אחרי:
{"trends": ["..."], "hashtags": ["#..."], "caption_tips": ["..."], , "notes": "מה לא מצאת או מה לא בטוח"}
"""


def research(genre):
    response = run_agent(
        artist_id=ARTIST_ID,
        agent_name="researcher",
        model=MODEL,
        system=SYSTEM_PROMPT,
        user_message=f"הז'אנר: {genre}. מה עובד עכשיו?",
        tools=[WEB_SEARCH_TOOL],
        tool_functions={},
        max_tokens=4000,
    )
    raw = "".join(block.text for block in response.content if block.type == "text")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        with open("output.txt", "w", encoding="utf-8") as f:
            f.write(raw)
        print("החוקר לא החזיר JSON תקין. התשובה נשמרה ב-output.txt")
        return None


if __name__ == "__main__":
    data = research(GENRE)
    if data:
        with open("research.json", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print("המחקר נשמר ב-research.json")
