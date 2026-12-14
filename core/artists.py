# כמה אמנים במערכת אחת. כל אמן הוא תיקייה ב-data/artists/<id>/ עם שני קבצים:
#   artist.json: שם, ז'אנר לחוקר, איפה ב-.env נמצאים פרטי האינסטגרם שלו, ו-chat_ids בטלגרם
#   profile.md:  הפרופיל שהקופירייטר והמבקר מקבלים (הקול, הדוגמאות, מה אסור)
# הסודות (טוקנים) לא כאן: רק השמות של המשתנים ב-.env
import json
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ARTISTS_DIR = Path("data/artists")
# האמן שבו משתמשים כשלא צוין אחר (סקריפטים, evals)
DEFAULT_ARTIST = os.getenv("DEFAULT_ARTIST", "bason")


# שלושת הסגנונות שהקופירייטר כותב, אם ב-artist.json אין "styles" משלו.
# כל אמן יכול להגדיר שלושה משלו: סגנון שלא מתאים לקול שלו (למשל "funny") מייצר רעש קבוע
DEFAULT_STYLES = {
    "hype": "אנרגטית, עם קריאה לפעולה",
    "personal": "אישית ורגשית",
    "funny": "עם הומור",
}


class ArtistError(Exception):
    pass


@lru_cache  # נקרא פעם אחת לכל אמן, ונשמר בזיכרון
def load_artist(artist_id):
    folder = ARTISTS_DIR / artist_id
    try:
        config = json.loads((folder / "artist.json").read_text(encoding="utf-8"))
        profile = (folder / "profile.md").read_text(encoding="utf-8")
    except FileNotFoundError as e:
        raise ArtistError(f"artist '{artist_id}' is missing {Path(e.filename).name}") from None
    return {"id": artist_id, **config, "profile": profile}


def styles_for(artist_id):
    """{שם סגנון: תיאור} של האמן. בדיוק 3, כי ככה בנוי הפורמט והתצוגה"""
    styles = load_artist(artist_id).get("styles") or DEFAULT_STYLES
    if len(styles) != 3:
        raise ArtistError(f"artist '{artist_id}' must define exactly 3 styles, got {len(styles)}")
    return styles


def list_artists():
    return sorted(p.parent.name for p in ARTISTS_DIR.glob("*/artist.json"))


def artist_for_chat(chat_id):
    """איזה אמן שולח את ההודעה בטלגרם. None אם ה-chat_id לא שייך לאף אמן"""
    for artist_id in list_artists():
        if chat_id in load_artist(artist_id).get("chat_ids", []):
            return artist_id
    return None


def instagram_credentials(artist_id):
    """(טוקן, IG_ID) של האמן, מתוך .env. זורק שגיאה אם לאמן אין חשבון מחובר"""
    names = load_artist(artist_id).get("instagram")
    if not names:
        raise ArtistError(f"artist '{artist_id}' has no Instagram account configured")
    token, ig_id = os.getenv(names["token_env"]), os.getenv(names["user_env"])
    if not token or not ig_id:
        raise ArtistError(f"{names['token_env']} or {names['user_env']} missing in .env")
    return token, ig_id