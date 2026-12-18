"""חוקר השירים: מחפש ברשת עובדות על שיר אחד ומחזיר "כרטיס שיר" עם מקור לכל עובדה.

עקרונות:
- הקוד מחליט, לא המודל: עובדה שהמקור שלה לא הופיע בתוצאות החיפוש בפועל נזרקת.
- בלי מילים של שירים: עובדה עם ציטוט ארוך נזרקת.
- cache לכל שיר: שיר נחקר פעם אחת, לא בכל פוסט.

הרצה לבדיקה:
    python -m agents.song_researcher "As I Am" "Dream Theater"
    python -m agents.song_researcher "As I Am" "Dream Theater" --fresh   (בלי cache)
"""
import json
import re
import sys
from pathlib import Path

from core.agent_loop import run_agent
from core.artists import DEFAULT_ARTIST
from core.rules import BARE_COVER
from core.utils import extract_json

MODEL = "claude-haiku-5-5"
CACHE_DIR = Path("data/song_cache")
MAX_FACTS = 5
MOODS = ["aggressive", "technical", "melodic", "groovy", "epic", "dark", "atmospheric"]
# ציטוט של 4 מילים ומעלה בתוך מירכאות: כנראה מילים של השיר
LONG_QUOTE = re.compile(r"[\"“”'‘’][^\"“”'‘’]*(?:\s+\S+){3,}[^\"“”'‘’]*[\"“”'‘’]")

WEB_SEARCH_TOOL = {"type": "web_search_20250305", "name": "web_search", "max_uses": 4}

SYSTEM_PROMPT = f"""
אתה חוקר מוזיקה. מקבלים שם שיר ושם להקה, ומחפשים ברשת עובדות שבסיסט שמנגן קאבר לשיר ירצה לדעת.

## מה לחפש, לפי סדר חשיבות
1. הבס בשיר: מי הבסיסט שהקליט, כיוונון (tuning), טכניקה (סלאפ, טאפינג, פיק), כמה מיתרים
2. ההקלטה: מאיזה אלבום, איזו שנה, סיפור מאחורי ההקלטה
3. מקום השיר אצל הלהקה: סינגל, שיר שמנגנים בהופעות, שיר שמשהו מיוחד קרה סביבו

## כללים
- רק עובדות שמצאת בחיפוש. כל עובדה עם כתובת ה-URL המדויקת שבה מצאת אותה.
- אם לא מצאת משהו, השאר null או רשימה ריקה. עדיף כרטיס ריק מעובדה מומצאת.
- אסור לצטט מילים של השיר (lyrics), אפילו שורה אחת.
- כל עובדה: משפט קצר אחד, באנגלית, בלי שיפוט ("amazing", "legendary").
- עד {MAX_FACTS} עובדות.
- mood: מילה אחת שמתארת את אופי השיר, מתוך: {", ".join(MOODS)}

## פורמט התשובה
JSON בלבד, בלי טקסט לפני או אחרי:
{{"song": "...", "artist": "...", "album": "..." או null, "year": מספר או null,
  "bassist": "..." או null, "tuning": "..." או null, "mood": "...",
  "facts": [{{"fact": "...", "source": "https://..."}}],
  "notes": "מה לא מצאת או מה לא בטוח"}}
"""


def slug(song, artist):
    return re.sub(r"[^a-z0-9]+", "-", f"{artist}-{song}".lower()).strip("-")


def parse_topic(topic):
    """'קאבר בס ל-As I Am של Dream Theater' -> ('As I Am', 'Dream Theater'). נושא אחר (ג'אם) -> None"""
    first_line = topic.strip().splitlines()[0]
    m = BARE_COVER.match(first_line)
    return (m["song"].strip(), m["artist"].strip()) if m else None


def searched_urls(blocks):
    """כל הכתובות שחזרו בפועל מהחיפוש, מכל הסבבים"""
    urls = set()
    for block in blocks:
        if getattr(block, "type", None) == "web_search_tool_result":
            content = block.content if isinstance(block.content, list) else []
            for item in content:
                url = getattr(item, "url", None)
                if url:
                    urls.add(url.rstrip("/"))
    return urls


def clean_card(card, urls):
    """אכיפה בקוד: עובדה נשארת רק אם המקור שלה באמת חזר מהחיפוש ואין בה ציטוט ארוך.
    מחזיר את הכרטיס ואת רשימת מה שנזרק, כדי שנוכל למדוד כמה המודל ממציא"""
    kept, dropped = [], []
    for f in card.get("facts") or []:
        fact = (f.get("fact") or "").strip()
        source = (f.get("source") or "").strip().rstrip("/")
        if not fact:
            continue
        if source not in urls:
            dropped.append({"fact": fact, "why": "source_not_searched"})
        elif LONG_QUOTE.search(fact):
            dropped.append({"fact": fact, "why": "long_quote"})
        else:
            kept.append({"fact": fact, "source": source})
    card["facts"] = kept[:MAX_FACTS]
    if card.get("mood") not in MOODS:
        card["mood"] = None
    card["dropped"] = dropped
    return card


def research_song(song, artist, run_id=None, artist_id=DEFAULT_ARTIST):
    blocks = []
    response = run_agent(
        artist_id=artist_id,
        agent_name="song_researcher",
        model=MODEL,
        system=SYSTEM_PROMPT,
        user_message=f'השיר: "{song}" של {artist}',
        tools=[WEB_SEARCH_TOOL],
        tool_functions={},
        max_tokens=3000,
        run_id=run_id,
        collect=blocks,
    )
    raw = "".join(b.text for b in response.content if b.type == "text")
    try:
        card = extract_json(raw)
    except json.JSONDecodeError:
        print("[song_researcher] no valid JSON")
        return None
    return clean_card(card, searched_urls(blocks))


def get_song_card(song, artist, run_id=None, artist_id=DEFAULT_ARTIST, fresh=False):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / f"{slug(song, artist)}.json"
    if cache_file.exists() and not fresh:
        return json.loads(cache_file.read_text(encoding="utf-8"))
    card = research_song(song, artist, run_id, artist_id)
    if card is not None:
        cache_file.write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
    return card


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--fresh"]
    if len(args) != 2:
        print('usage: python -m agents.song_researcher "<song>" "<artist>" [--fresh]')
        sys.exit(1)
    card = get_song_card(args[0], args[1], fresh="--fresh" in sys.argv)
    if card is None:
        sys.exit(1)
    print(json.dumps({k: v for k, v in card.items() if k != "dropped"}, ensure_ascii=False, indent=2))
    print(f"\nkept {len(card['facts'])} facts, dropped {len(card['dropped'])}:")
    for d in card["dropped"]:
        print(f"  - [{d['why']}] {d['fact']}")