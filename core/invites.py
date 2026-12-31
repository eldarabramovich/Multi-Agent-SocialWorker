"""הזמנה לטלגרם: קישור אישי, חד-פעמי, שמחבר צ'אט לאמן.

טלגרם קובע את ה-chat_id, ואי אפשר לדעת אותו לפני שהאמן כותב לבוט. לכן הכיוון הפוך:
  1. create_invite(artist_id)     קוד אקראי. נכנס לקישור https://t.me/<bot>?start=<code>
  2. האמן לוחץ Start             טלגרם שולח לבוט /start <code>, ואז ה-chat_id ידוע
  3. redeem_invite(code, chat_id) בודק את הקוד, ושומר את ה-chat_id ב-DB (לא בגיט)

הקישור הוא גם ההרשאה להשתמש בבוט (כל הרצה עולה כסף), ולכן הוא חד-פעמי ועם תוקף.
ב-DB נשמר רק hash של הקוד: מי שרואה את ה-DB לא יכול להשתמש בהזמנה.
"""
import hashlib
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from core import logger
from core.artists import artist_for_chat, load_artist, save_link

VALID_DAYS = 7


class InviteError(Exception):
    """הודעה שאפשר להציג לאמן כמו שהיא"""


def _connect():
    conn = sqlite3.connect(logger.DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS invites (
            code_hash TEXT PRIMARY KEY,
            artist_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used_at TEXT
        )
    """)
    return conn


def _hash(code):
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def create_invite(artist_id, now=None):
    """קוד חדש לאמן קיים. הקוד מוחזר פעם אחת, ואי אפשר לשחזר אותו מה-DB"""
    load_artist(artist_id)  # ArtistError אם אין אמן כזה
    now = now or datetime.now(timezone.utc)
    code = secrets.token_urlsafe(16)  # 22 תווים. טלגרם מרשה עד 64, רק אותיות, ספרות, _ ו--
    with closing(_connect()) as conn, conn:
        conn.execute("INSERT INTO invites (code_hash, artist_id, expires_at) VALUES (?, ?, ?)",
                     (_hash(code), artist_id, (now + timedelta(days=VALID_DAYS)).isoformat()))
    return code


def invite_link(bot_username, code):
    return f"https://t.me/{bot_username}?start={code}"


def redeem_invite(code, chat_id):
    """מחבר את הצ'אט לאמן ומחזיר artist_id. InviteError אם הקוד לא טוב או שהצ'אט כבר תפוס"""
    now = datetime.now(timezone.utc).isoformat()
    # הכול ב-transaction אחד: אם החיבור נכשל, ה-rollback משאיר את הקוד בתוקף
    with closing(_connect()) as conn, conn:
        # UPDATE עם התנאים בפנים, ולא SELECT ואז UPDATE: שתי לחיצות במקביל לא ינצלו קוד פעמיים
        used = conn.execute(
            "UPDATE invites SET used_at = ? WHERE code_hash = ? AND used_at IS NULL AND expires_at > ?",
            (now, _hash(code), now)).rowcount
        if not used:
            raise InviteError("הקישור לא תקף, או שכבר השתמשו בו. בקש קישור חדש 🙏")
        (artist_id,) = conn.execute("SELECT artist_id FROM invites WHERE code_hash = ?", (_hash(code),)).fetchone()
        current = artist_for_chat(chat_id)
        if current not in (None, artist_id):
            raise InviteError(f"הטלגרם הזה כבר מחובר לאמן {load_artist(current)['name']}. "
                              "הקישור עדיין בתוקף: העבר אותו לאמן החדש")
        if current is None:
            save_link(conn, artist_id, chat_id)
    load_artist.cache_clear()   # אחרי ה-commit, אחרת אפשר לשמור ב-cache את המצב הישן
    return artist_id
