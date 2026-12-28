# שלב 6: ניהול הפוסטים. יוצרים פוסט (מיידי או מתוזמן), ומפרסמים כשהזמן מגיע.
# כל הממשקים (דשבורד, בוט) עוברים דרך הקובץ הזה, כמו שכל ההרצות עוברות דרך pipeline.py
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from core.artists import ArtistError, instagram_credentials
from core.instagram import TOKEN_INVALID, InstagramError, publish_media, whoami
from core.notify import send_alert
from core.logger import DB_PATH, init_db, now
from core.media import MediaError, delete_upload, prepare, upload

init_db()

# הסטטוסים של פוסט:
#   scheduled  -> מחכה לזמן שלו
#   publishing -> בתהליך (אם נתקע כאן, משהו קרס באמצע)
#   published  -> באוויר, יש permalink
#   failed     -> נכשל, יש error
#   cancelled  -> בוטל לפני הפרסום


def current_account(artist_id):
    """שם המשתמש שהטוקן של האמן מחובר אליו. נשמר עם כל פוסט, ונבדק שוב ברגע הפרסום"""
    return whoami(instagram_credentials(artist_id))["username"]


def create_post(source_path, caption, scheduled_at, artist_id, run_id=None, ai_label=False):
    """מכין את המדיה, שומר אותה ב-data/media, ויוצר פוסט מתוזמן.
    מחזיר (post_id, פרטי המדיה, אזהרות). זורק MediaError אם אינסטגרם ידחה את הקובץ."""
    account = current_account(artist_id)
    path, media_type, info, warnings = prepare(source_path, uuid.uuid4().hex[:12])
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            """INSERT INTO posts (created_at, artist_id, run_id, media_type, media_path, caption, account,
                                  ai_label, scheduled_at, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'scheduled')""",
            (now(), artist_id, run_id, media_type, str(path), caption, account, int(ai_label),
             scheduled_at.isoformat(timespec="seconds")),
        )
    return cursor.lastrowid, info, warnings


def _set(post_id, **fields):
    columns = ", ".join(f"{k} = ?" for k in fields)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(f"UPDATE posts SET {columns} WHERE id = ?", (*fields.values(), post_id))


def _claim(post_id):
    """מסמן פוסט כ-publishing רק אם הוא עדיין scheduled.
    ככה אותו פוסט לא יתפרסם פעמיים, גם אם הבוט והדשבורד מנסים באותו רגע"""
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            "UPDATE posts SET status = 'publishing' WHERE id = ? AND status = 'scheduled'", (post_id,)
        )
    return cursor.rowcount == 1


def get_post(post_id):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    return dict(row) if row else None


def publish_post(post_id):
    """מפרסם פוסט. מחזיר את הפוסט המעודכן (status = published או failed)"""
    if not _claim(post_id):
        return get_post(post_id)  # כבר בטיפול, פורסם או בוטל
    post = get_post(post_id)
    public_id = None
    try:
        # הגנה: אם הטוקן הוחלף לחשבון אחר מאז שהפוסט תוזמן, לא מפרסמים
        creds = instagram_credentials(post["artist_id"])
        account = whoami(creds)["username"]
        if account != post["account"]:
            raise InstagramError(f"token is now for @{account}, post was scheduled for @{post['account']}")
        url, public_id = upload(post["media_path"], post["media_type"])
        result = publish_media(creds, post["media_type"], url, post["caption"], bool(post["ai_label"]))
        _set(post_id, status="published", media_id=result["media_id"],
             permalink=result["permalink"], published_at=now())
        Path(post["media_path"]).unlink(missing_ok=True)  # פורסם: כבר לא צריך את הקובץ המקומי
    except (InstagramError, MediaError, ArtistError, OSError) as e:
        _set(post_id, status="failed", error=str(e))
        if getattr(e, "code", None) == TOKEN_INVALID:
            # טוקן Unified login לא פג מעצמו, אז זה תמיד אירוע: בוטל, סיסמה שונתה, או בדיקת אבטחה.
            # בלי התראה מגלים את זה רק כשפוסט מתוזמן לא עלה
            send_alert(
                f"הטוקן של אינסטגרם של {post['artist_id']} הפסיק לעבוד, ופוסט {post_id} לא פורסם.\n"
                "צריך להיכנס לאינסטגרם (אולי יש בדיקת אבטחה), ליצור טוקן חדש ולעדכן את .env"
            )
    finally:
        if public_id:
            delete_upload(public_id, post["media_type"])
    return get_post(post_id)


def due_posts():
    """פוסטים שהזמן שלהם הגיע"""
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            "SELECT id FROM posts WHERE status = 'scheduled' AND scheduled_at <= ? ORDER BY scheduled_at",
            (datetime.now().isoformat(timespec="seconds"),),
        ).fetchall()
    return [r[0] for r in rows]


def cancel_post(post_id):
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            "UPDATE posts SET status = 'cancelled' WHERE id = ? AND status = 'scheduled'", (post_id,)
        )
    if cursor.rowcount == 1:
        post = get_post(post_id)
        Path(post["media_path"]).unlink(missing_ok=True)
        return True
    return False


def list_posts(statuses=None, limit=20, artist_id=None):
    """artist_id=None: של כל האמנים"""
    where, params = [], []
    if statuses:
        where.append(f"status IN ({','.join('?' * len(statuses))})")
        params += statuses
    if artist_id:
        where.append("artist_id = ?")
        params.append(artist_id)
    query = "SELECT * FROM posts" + (f" WHERE {' AND '.join(where)}" if where else "")
    query += " ORDER BY scheduled_at DESC LIMIT ?"
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(query, (*params, limit)).fetchall()
    return [dict(r) for r in rows]