# שלב 6: פרסום לאינסטגרם דרך Instagram API (Unified login, טוקן של משתמש מערכת).
# בלי ספריות חיצוניות: urllib מגיע עם פייתון, כמו ב-notify.py.
#
# כל פונקציה מקבלת creds = (טוקן, IG_ID) של אמן, מתוך core/artists.py.
# בדיקה (רק קריאה, לא מפרסם כלום):  python -m core.instagram check eldar
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


# Unified login עובד מול graph.facebook.com (במסלול הישן זה היה graph.instagram.com)
API_VERSION = "v27.0"
BASE_URL = f"https://graph.facebook.com/{API_VERSION}"

# התיעוד ממליץ לבדוק סטטוס של container לא יותר מ-5 דקות
STATUS_CHECK_EVERY = 10   # שניות
STATUS_TIMEOUT = 300      # שניות
VIDEO_STATUS_TIMEOUT = 900


class InstagramError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code  # הקוד של Meta. 190 = הטוקן לא תקף (בוטל, שונתה סיסמה, או בדיקת אבטחה)


TOKEN_INVALID = 190


def _request(creds, method, path, params=None):
    """קריאה ל-API. לעולם לא מדפיסים את הכתובת: היא מכילה את הטוקן"""
    token, _ = creds
    params = dict(params or {}, access_token=token)
    url = f"{BASE_URL}/{path}"
    data = None
    if method == "GET":
        url += "?" + urllib.parse.urlencode(params)
    else:
        data = urllib.parse.urlencode(params).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # Meta מחזירה הסבר מסודר בגוף התשובה. מציגים אותו במקום "HTTP 400" סתמי
        code = None
        try:
            error = json.loads(e.read().decode("utf-8")).get("error", {})
            code = error.get("code")
            message = f"{error.get('type')} (code {code}): {error.get('message')}"
        except Exception:
            message = f"HTTP {e.code}"
        raise InstagramError(message, code=code) from None


def whoami(creds):
    """פרטי החשבון שהטוקן מחובר אליו. הבדיקה הכי בטוחה: רק קוראת"""
    _, ig_id = creds
    return _request(creds, "GET", ig_id, {"fields": "id,username,name,media_count,followers_count"})


def publishing_limit(creds):
    """כמה פוסטים פורסמו דרך ה-API ב-24 השעות האחרונות, ומה המגבלה"""
    _, ig_id = creds
    return _request(creds, "GET", f"{ig_id}/content_publishing_limit", {"fields": "config,quota_usage"})


def publish_media(creds, media_type, url, caption, ai_label=False):
    """מפרסם תמונה (IMAGE) או רילס (REELS) מכתובת ציבורית.
    מחזיר את המזהה ואת הקישור של הפוסט שפורסם."""
    # שלב 1: container. אינסטגרם מוריד את המדיה מהכתובת ומכין את הפוסט, עוד בלי לפרסם
    params = {"caption": caption}
    if media_type == "IMAGE":
        params["image_url"] = url
        timeout = STATUS_TIMEOUT
    else:
        params.update({"media_type": "REELS", "video_url": url, "share_to_feed": "true"})
        timeout = VIDEO_STATUS_TIMEOUT  # וידאו עובר עיבוד אצל אינסטגרם, וזה לוקח זמן
    if ai_label:
        params["is_ai_generated"] = "true"
    _, ig_id = creds
    container_id = _request(creds, "POST", f"{ig_id}/media", params)["id"]

    # שלב 2: מחכים שה-container יהיה מוכן
    waited = 0
    while True:
        status = _request(creds, "GET", container_id, {"fields": "status_code"})["status_code"]
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise InstagramError(f"container {container_id} status {status}")
        if waited >= timeout:
            raise InstagramError(f"container {container_id} not ready after {timeout}s")
        time.sleep(STATUS_CHECK_EVERY)
        waited += STATUS_CHECK_EVERY

    # שלב 3: פרסום. מכאן הפוסט באוויר
    media_id = _request(creds, "POST", f"{ig_id}/media_publish", {"creation_id": container_id})["id"]
    permalink = _request(creds, "GET", media_id, {"fields": "permalink"}).get("permalink")
    return {"media_id": media_id, "permalink": permalink}


if __name__ == "__main__":
    from core.artists import ArtistError, instagram_credentials

    if len(sys.argv) < 3 or sys.argv[1] != "check":
        sys.exit("Usage: python -m core.instagram check <artist_id>")
    try:
        creds = instagram_credentials(sys.argv[2])
        account = whoami(creds)
        print(f"Connected to @{account.get('username')} (id {account.get('id')})")
        print(f"Posts: {account.get('media_count')}, followers: {account.get('followers_count')}")
        limit = publishing_limit(creds)
        print(f"Publishing limit: {json.dumps(limit.get('data', limit))}")
    except (InstagramError, ArtistError) as e:
        sys.exit(f"ERROR: {e}")