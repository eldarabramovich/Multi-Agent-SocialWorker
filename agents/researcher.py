import json
from datetime import date
from pathlib import Path
from core.agent_loop import run_agent
from core.artists import DEFAULT_ARTIST, load_artist
from core.utils import extract_json, output_path

ARTIST_ID = DEFAULT_ARTIST
MODEL = "claude-haiku-5-5"
GENRE = load_artist(DEFAULT_ARTIST)["genre"]  # לתאימות. הז'אנר של כל אמן נמצא ב-artist.json
CACHE_DIR = Path("data/research_cache")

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
{"trends": ["..."], "hashtags": ["#..."], "caption_tips": ["..."], "notes": "מה לא מצאת או מה לא בטוח"}
"""


def research(genre, run_id=None, artist_id=DEFAULT_ARTIST):
    response = run_agent(
        artist_id=artist_id,
        agent_name="researcher",
        model=MODEL,
        system=SYSTEM_PROMPT,
        user_message=f"הז'אנר: {genre}. מה עובד עכשיו?",
        tools=[WEB_SEARCH_TOOL],
        tool_functions={},
        max_tokens=4000,
        run_id=run_id,
    )
    raw = "".join(block.text for block in response.content if block.type == "text")
    try:
        return extract_json(raw)
    except json.JSONDecodeError:
        with open(output_path("output.txt"), "w", encoding="utf-8") as f:
            f.write(raw)
        print("Researcher did not return valid JSON. Raw answer saved to outputs/output.txt")
        return None


def get_research(genre, run_id=None, artist_id=DEFAULT_ARTIST):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # cache לכל אמן בנפרד: לכל אחד ז'אנר אחר
    cache_file = CACHE_DIR / f"{date.today().isoformat()}-{artist_id}.json"

    if cache_file.exists():
        print(f"Using cached research: {cache_file}")
        return json.loads(cache_file.read_text(encoding="utf-8"))

    data = research(genre, run_id, artist_id)
    if data is not None:
        cache_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Research cached: {cache_file}")
    return data


if __name__ == "__main__":
    data = get_research(GENRE)
    if data:
        with open(output_path("research.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print("Research saved to outputs/research.json")