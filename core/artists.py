# כמה אמנים במערכת אחת. כל אמן הוא תיקייה ב-data/artists/<id>/ עם שני קבצים:
#   artist.json: שם, ז'אנר לחוקר, איפה ב-.env נמצאים פרטי האינסטגרם שלו.
#                צ'אטים בטלגרם: מי שהתחבר עם קישור נשמר ב-DB. אפשר גם chat_env: שם משתנה ב-.env
#   profile.md:  הפרופיל שהקופירייטר והמבקר מקבלים (הקול, הדוגמאות, מה אסור)
# הסודות (טוקנים) לא כאן: רק השמות של המשתנים ב-.env
import json
import os
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

from core import logger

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


def _env_chats(config):
    """ה-chat_ids שנשמרים ב-.env ולא בקובץ: "123" או "123, 456". ריק אם המשתנה חסר"""
    name = config.get("chat_env")
    try:
        return [int(x) for x in os.getenv(name, "").split(",") if x.strip()] if name else []
    except ValueError:
        raise ArtistError(f"{name} in .env must be numbers, separated by commas") from None


@lru_cache  # נקרא פעם אחת לכל אמן, ונשמר בזיכרון
def load_artist(artist_id):
    folder = ARTISTS_DIR / artist_id
    try:
        config = json.loads((folder / "artist.json").read_text(encoding="utf-8"))
        profile = (folder / "profile.md").read_text(encoding="utf-8")
    except FileNotFoundError as e:
        raise ArtistError(f"artist '{artist_id}' is missing {Path(e.filename).name}") from None
    chats = list(dict.fromkeys([*config.get("chat_ids", []), *_env_chats(config), *_db_chats(artist_id)]))
    return {"id": artist_id, **config, "chat_ids": chats, "profile": profile}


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


def linked_chats():
    """כל הצ'אטים שמחוברים לאמן כלשהו"""
    return {chat_id for artist_id in list_artists() for chat_id in load_artist(artist_id).get("chat_ids", [])}


def missing_chat_env():
    """{אמן: שם המשתנה} לאמנים שה-chat_id שלהם אמור להיות ב-.env ואינו שם (למשל במחשב השני)"""
    names = {artist_id: load_artist(artist_id).get("chat_env") for artist_id in list_artists()}
    return {artist_id: name for artist_id, name in names.items() if name and not os.getenv(name, "").strip()}


# ---------- צ'אטים שהתחברו עם קישור הזמנה ----------
# נשמרים ב-DB ולא ב-artist.json: הריפו ציבורי, וזה מזהה אישי. ה-DB לא נכנס לגיט, ונכלל בגיבוי.
# לא ב-.env: הבוט רץ בקונטיינר ולא יכול לכתוב אליו, והוא נקרא רק בהפעלה.

def _db_chats(artist_id):
    if not Path(logger.DB_PATH).exists():   # connect היה יוצר קובץ ריק
        return []
    with closing(sqlite3.connect(logger.DB_PATH)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'chats'").fetchone():
            return []
        return [r[0] for r in conn.execute(
            "SELECT chat_id FROM chats WHERE artist_id = ? ORDER BY linked_at, chat_id", (artist_id,))]


def create_chats_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS chats (
            chat_id INTEGER PRIMARY KEY,
            artist_id TEXT NOT NULL,
            linked_at TEXT NOT NULL
        )
    """)


def save_link(conn, artist_id, chat_id):
    """שומר את החיבור ב-transaction של מי שקרא. צ'אט שייך לאמן אחד"""
    create_chats_table(conn)
    conn.execute("INSERT OR IGNORE INTO chats (chat_id, artist_id, linked_at) VALUES (?, ?, ?)",
                 (chat_id, artist_id, logger.now()))
    (owner,) = conn.execute("SELECT artist_id FROM chats WHERE chat_id = ?", (chat_id,)).fetchone()
    if owner != artist_id:
        raise ArtistError(f"this chat is already linked to {owner}")


def link_chat(artist_id, chat_id):
    """מחבר צ'אט לאמן. עובד מיד, בלי להפעיל את הבוט מחדש"""
    if chat_id not in load_artist(artist_id)["chat_ids"]:   # אולי הוא כבר ב-.env
        with closing(sqlite3.connect(logger.DB_PATH)) as conn, conn:
            save_link(conn, artist_id, chat_id)
        load_artist.cache_clear()


def instagram_credentials(artist_id):
    """(טוקן, IG_ID) של האמן, מתוך .env. זורק שגיאה אם לאמן אין חשבון מחובר"""
    names = load_artist(artist_id).get("instagram")
    if not names:
        raise ArtistError(f"artist '{artist_id}' has no Instagram account configured")
    token, ig_id = os.getenv(names["token_env"]), os.getenv(names["user_env"])
    if not token or not ig_id:
        raise ArtistError(f"{names['token_env']} or {names['user_env']} missing in .env")
    return token, ig_id


# ---------- שאלות לאמן ----------
# שאלות שהבוט שואל, לפי אמן. ברירות המחדל כלליות, בלי הנחה על כלי או סוג תוכן:
# הן מתאימות לזמר, לנגן ולמפיק. אמן יכול להחליף אותן ב-artist.json.
DEFAULT_DETAIL_QUESTION = (
    "רוצה להוסיף פרט אחד שרק אתה יודע? למשל מה עשית, באיזו טכניקה, או למה זה חשוב לך"
)
DEFAULT_PRACTICE_QUESTIONS = [
    "מה הרגע שאתה הכי אוהב בזה?",
    "מה עשית אחרת מהמקור?",
    "מה היה הכי קשה לתפוס?",
    "מתי שמעת את זה לראשונה?",
    "איזה חלק יש בסרטון?",
]


def questions_for(artist_id):
    """השאלות של האמן: detail (אחרי /new קצר מדי) ו-practice (לפני פוסט אימון)"""
    config = load_artist(artist_id)
    return {
        "detail": config.get("detail_question") or DEFAULT_DETAIL_QUESTION,
        "practice": config.get("practice_questions") or DEFAULT_PRACTICE_QUESTIONS,
    }


# ---------- שפת הפוסט ----------
# היררכיה, מהספציפי לכללי: בקשה מפורשת לפוסט הזה > שפה לפי סוג פוסט > שפת האמן.
# אף פעם לא לפי השפה שבה נכתבה ההודעה: השפה שבה האמן מדבר עם הבוט
# היא לא השפה שבה הקהל שלו קורא (ג'אם שנכתב בעברית יצא פוסט בעברית, 23.12)
SUPPORTED_LANGUAGES = ("en", "he")


def language_for(artist_id, post_type=None, requested=None):
    """"en" / "he", או None אם לאמן אין הגדרת שפה (ואז לא אוכפים כלום, כמו קודם)"""
    if requested in SUPPORTED_LANGUAGES:
        return requested
    config = load_artist(artist_id).get("language") or {}
    by_type = config.get("by_type") or {}
    if by_type.get(post_type) in SUPPORTED_LANGUAGES:
        return by_type[post_type]
    default = config.get("default")
    return default if default in SUPPORTED_LANGUAGES else None