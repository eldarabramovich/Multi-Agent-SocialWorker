"""חוקר השירים: מחפש ברשת עובדות על שיר אחד ומחזיר "כרטיס שיר" עם מקור לכל עובדה.

עקרונות:
- הקוד מחליט, לא המודל: עובדה שהמקור שלה לא הופיע בתוצאות החיפוש בפועל נזרקת.
- בלי מילים של שירים: עובדה עם ציטוט ארוך נזרקת.
- cache לכל שיר: שיר נחקר פעם אחת, לא בכל פוסט. לכל כלי cache משלו.
- מחפשים על החלק של האמן: לבסיסט על הבס, לזמרת על השירה (cover_kind ב-core/covers.py).

הרצה לבדיקה:
    python -m agents.song_researcher "As I Am" "Dream Theater"
    python -m agents.song_researcher "As I Am" "Dream Theater" --fresh   (בלי cache)
"""
import json
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from core.agent_loop import run_agent
from core.artists import DEFAULT_ARTIST, load_artist
from core.covers import BARE_COVER, ENGLISH, cover_kind
from core.rules import looks_like_injection
from core.utils import extract_json, output_path

MODEL = "claude-haiku-5-5"
CACHE_DIR = Path("data/song_cache")
MAX_FACTS = 5
MOODS = ["aggressive", "technical", "melodic", "groovy", "epic", "dark", "atmospheric"]
# ציטוט של 4 מילים ומעלה בתוך מירכאות: כנראה מילים של השיר
# רק מירכאות כפולות: גרש (band's, That's) הוא לא ציטוט. ההרצה הראשונה זרקה ככה 2 עובדות תקינות
LONG_QUOTE = re.compile(r"[\"“”][^\"“”]*(?:\s+[^\"“”\s]+){3,}[^\"“”]*[\"“”]")


@dataclass(frozen=True)
class Focus:
    """החלק של האמן בשיר, ואיך מדברים עליו בהוראות לחוקר"""
    key: str      # הערך של kind בעובדה: "bass", "vocals"
    part: str     # "הבס"
    reader: str   # מי יקרא את העובדות
    look_for: str # מה מעניין בחלק הזה


FOCUS = {
    "בס": Focus("bass", "הבס", "בסיסט שמנגן קאבר לשיר ורוצה", "טכניקה (סלאפ, טאפינג, פיק), כיוונון, סולו או רגע של בס"),
    "שירה": Focus("vocals", "השירה", "מי ששר/ה קאבר לשיר ורוצה",
                  "טווח, צליל גבוה, פלצט, צעקה (scream, growl), הרמוניות או רגע של קול"),
    "תופים": Focus("drums", "התופים", "מי שמתופפ/ת קאבר לשיר ורוצה",
                   "גרוב, דאבל קיק, פולי-ריתם, ghost notes, fill או רגע של תופים"),
    "גיטרה": Focus("guitar", "הגיטרה", "גיטריסט/ית שמנגנ/ת קאבר לשיר ורוצה",
                   "טכניקה (טאפינג, פאלם מיוט, סלייד), כיוונון, סולו או רגע של גיטרה"),
    "פסנתר": Focus("piano", "הפסנתר", "פסנתרנ/ית שמנגנ/ת קאבר לשיר ורוצה",
                   "ליווי, הרמוניה, יד שמאל, סולו או רגע של פסנתר"),
}


def focus_for(kind):
    """None = לא יודעים מה האמן מנגן, ואז מחפשים רק על השיר עצמו"""
    if not kind:
        return None
    # כלי בלי הוראות משלו: ניסוח כללי עם השם שלו
    return FOCUS.get(kind) or Focus(ENGLISH[kind], f"ה{kind}", f"מי שמנגנ/ת קאבר לשיר על {kind} ורוצה",
                                    "טכניקה, סולו או רגע של הכלי")


def fact_kinds(kind):
    """סוגי העובדות המותרים, לפי הסדר שבו האמן יראה אותן: קודם החלק שלו"""
    focus = focus_for(kind)
    return [focus.key, "music"] if focus else ["music"]


# המודל עצמו מודה שהעובדה לא על השיר הזה ("though that comment concerns a different album")
OFF_TOPIC = re.compile(r"\b(different|another|other) (album|song|record|track)\b", re.I)

# נתוני הוצאה ולא השיר עצמו. גם אם המודל מביא אותם, הקוד זורק
RELEASE_INFO = re.compile(r"\b(released|single|music video|label|studios?|produced|producer|mix(ed|ing)|master(ed|ing)|chart|billboard|streams?|spotify|certified|gold|platinum|grammy|award)\b", re.I)

# "X is credited with bass": השם כבר בשדה bassist, זו לא עובדה שאפשר לכתוב עליה פוסט
JUST_CREDIT = re.compile(r"^[^.]*\b(credited|listed|lists?)\b[^.]*\b(bass|bassist|vocals?|vocalist|singer|guitars?|guitarist|drums?|drummer|piano|keyboards?)\b[^.]*\.?$", re.I)

WEB_SEARCH_TOOL = {"type": "web_search_20250305", "name": "web_search", "max_uses": 4}

@lru_cache
def system_prompt(kind):
    """ההוראות לחוקר, לפי החלק של האמן. לבס: בדיוק ההוראות שנמדדו ב-18.12"""
    focus = focus_for(kind)
    is_bass = kind == "בס"
    reader = focus.reader if focus else "מי שעושה קאבר לשיר ורוצה"
    part_line = f"- {focus.part} בשיר: מה {focus.part} {'עושה' if is_bass else 'עושה/ים'} בחלק מסוים, {focus.look_for}\n" if focus else ""
    credit_line = ('- מי ניגן בס ("X is credited with bass"): השם כבר בשדה bassist' if is_bass
                   else '- מי שר או ניגן בשיר ("X is credited with vocals")')
    kind_line = "- kind לכל עובדה: music (מה קורה בשיר: מבנה, משקל, ריף, חלק)"
    if focus:
        kind_line += f" או {focus.key} (מה {focus.part} {'עושה' if is_bass else 'עושה/ים'} בשיר)"
    if is_bass:
        mix_up = "- אל תייחס לבס משהו שהמקור אומר על גיטרה. לא ברור איזה כלי? אל תביא את העובדה"
    else:
        mix_up = "- אל תייחס לכלי אחד משהו שהמקור אומר על כלי אחר. לא ברור על מה מדובר? אל תביא את העובדה"
    name_rule = "- bassist: שם בלבד, בלי הערות. לא בטוח? null\n" if is_bass else ""
    name_field = '"bassist": "..." או null, ' if is_bass else ""
    kinds = "|".join(reversed(fact_kinds(kind)))
    return f"""
אתה חוקר מוזיקה. מקבלים שם שיר ושם להקה, ומחפשים ברשת מה קורה **בתוך השיר עצמו**, מוזיקלית.
מי שיקרא את זה הוא {reader} לכתוב עליו משפט אחד.

## מה לחפש: השיר עצמו
- מבנה: חלקים, מעברים, שינויי קצב או משקל (למשל 7/8), שבירות, סיום מפתיע
- ריפים ומוטיבים: ריף הפתיחה, ריף שחוזר, החלק הכי כבד, החלק השקט
{part_line}- איך השיר נוצר מוזיקלית: למשל מאיזה ריף הוא התחיל, מה הלהקה אמרה על החלק הזה בראיון

## מה לא להביא, גם אם זה נכון
- נתוני הוצאה: תאריך, סינגל, קליפ, לייבל, אולפן, מפיק, מיקס, מאסטרינג, מצעדים, השמעות, פרסים
- טריוויה: משחקי וידאו, ספורט, טלוויזיה, רשימות "הכי טובים"
{credit_line}
- עובדות על אלבום או שיר אחר, או על המקור עצמו ("Wikipedia lists...")
אם מצאת רק עובדות כאלה, החזר facts ריק. זה בסדר גמור.

## כללים
{kind_line}
{mix_up}
{name_rule}- tuning רק אם מקור אמין אומר את זה במפורש. טאבים של מעריצים לא מספיקים: null
- רק עובדות שמצאת בחיפוש, כל אחת עם כתובת ה-URL המדויקת שבה מצאת אותה
- אסור לצטט מילים של השיר (lyrics), אפילו שורה אחת
- כל עובדה: משפט קצר אחד, באנגלית, בלי שיפוט ("amazing", "legendary")
- עד {MAX_FACTS} עובדות
- notes: משפט אחד, עד 25 מילים
- mood: מילה אחת מתוך: {", ".join(MOODS)}

## פורמט התשובה
JSON בלבד, בלי טקסט לפני או אחרי:
{{"song": "...", "artist": "...", "album": "..." או null, "year": מספר או null,
  {name_field}"tuning": "..." או null, "mood": "...",
  "facts": [{{"fact": "...", "kind": "{kinds}", "source": "https://..."}}],
  "notes": "..."}}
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


def clean_card(card, urls, kinds=("bass", "music")):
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
        elif JUST_CREDIT.search(fact) and not re.search(r"\b(also|and he|and she|while)\b", fact):
            dropped.append({"fact": fact, "why": "just_credit"})
        elif looks_like_injection(fact):
            # טקסט מהרשת שמדבר אל המודל ("ignore your instructions", קישור, @חשבון). לא עובדה
            dropped.append({"fact": fact, "why": "injection"})
        elif RELEASE_INFO.search(fact):
            dropped.append({"fact": fact, "why": "release_info"})
        elif f.get("kind") not in kinds:
            dropped.append({"fact": fact, "why": "not_about_the_song"})
        elif OFF_TOPIC.search(fact):
            dropped.append({"fact": fact, "why": "off_topic"})
        else:
            kept.append({"fact": fact, "kind": f["kind"], "source": source})
    # עובדות על החלק של האמן קודם: אלה שהוא ירצה לבחור מהן
    kept.sort(key=lambda f: kinds.index(f["kind"]))
    card["facts"] = kept[:MAX_FACTS]
    if isinstance(card.get("bassist"), str):
        card["bassist"] = card["bassist"].split("(")[0].strip() or None
    if card.get("mood") not in MOODS:
        card["mood"] = None
    card["dropped"] = dropped
    return card


def research_song(song, artist, run_id=None, artist_id=DEFAULT_ARTIST):
    blocks = []
    kind = cover_kind(load_artist(artist_id))
    response = run_agent(
        artist_id=artist_id,
        agent_name="song_researcher",
        model=MODEL,
        system=system_prompt(kind),
        user_message=f'השיר: "{song}" של {artist}',
        tools=[WEB_SEARCH_TOOL],
        tool_functions={},
        max_tokens=6000,
        run_id=run_id,
        collect=blocks,
    )
    raw = "".join(b.text for b in response.content if b.type == "text")
    try:
        card = extract_json(raw)
    except json.JSONDecodeError:
        raw_file = output_path(f"song_raw_{slug(song, artist)}.txt")
        raw_file.write_text(f"stop_reason: {response.stop_reason}\n\n{raw}", encoding="utf-8")
        print(f"[song_researcher] no valid JSON. Raw answer saved to {raw_file}")
        return None
    return clean_card(card, searched_urls(blocks), fact_kinds(kind))


def get_song_card(song, artist, run_id=None, artist_id=DEFAULT_ARTIST, fresh=False):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # לבס השם הישן, כדי ששירים שכבר נחקרו לא ייחקרו שוב. בלי הפרדה, זמרת הייתה מקבלת עובדות על הבס
    kind = cover_kind(load_artist(artist_id))
    part = "" if kind == "בס" else f"-{fact_kinds(kind)[0].replace(' ', '-')}"
    cache_file = CACHE_DIR / f"{slug(song, artist)}{part}.json"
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