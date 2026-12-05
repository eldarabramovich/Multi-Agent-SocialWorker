# שלב 6: פרסום לאינסטגרם דרך Instagram API (Unified login, טוקן של משתמש מערכת).
# בלי ספריות חיצוניות: urllib מגיע עם פייתון, כמו ב-notify.py.
#
# בדיקה (רק קריאה, לא מפרסם כלום):  python -m core.instagram check
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("INSTAGRAM_ACCESS_TOKEN")
IG_ID = os.getenv("INSTAGRAM_USER_ID")

# Unified login עובד מול graph.facebook.com (במסלול הישן זה היה graph.instagram.com)
API_VERSION = "v27.0"
BASE_URL = f"https://graph.facebook.com/{API_VERSION}"

# התיעוד ממליץ לבדוק סטטוס של container לא יותר מ-5 דקות
STATUS_CHECK_EVERY = 10   # שניות
STATUS_TIMEOUT = 300      # שניות
VIDEO_STATUS_TIMEOUT = 900


class InstagramError(Exception):
    pass


def _request(method, path, params=None):
    """קריאה ל-API. לעולם לא מדפיסים את הכתובת: היא מכילה את הטוקן"""
    if not TOKEN or not IG_ID:
        raise InstagramError("INSTAGRAM_ACCESS_TOKEN or INSTAGRAM_USER_ID missing in .env")
    params = dict(params or {}, access_token=TOKEN)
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
        try:
            error = json.loads(e.read().decode("utf-8")).get("error", {})
            message = f"{error.get('type')} (code {error.get('code')}): {error.get('message')}"
        except Exception:
            message = f"HTTP {e.code}"
        raise InstagramError(message) from None


def whoami():
    """פרטי החשבון שהטוקן מחובר אליו. הבדיקה הכי בטוחה: רק קוראת"""
    return _request("GET", IG_ID, {"fields": "id,username,name,media_count,followers_count"})


def publishing_limit():
    """כמה פוסטים פורסמו דרך ה-API ב-24 השעות האחרונות, ומה המגבלה"""
    return _request("GET", f"{IG_ID}/content_publishing_limit", {"fields": "config,quota_usage"})


def publish_media(media_type, url, caption, ai_label=False):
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
    container_id = _request("POST", f"{IG_ID}/media", params)["id"]

    # שלב 2: מחכים שה-container יהיה מוכן
    waited = 0
    while True:
        status = _request("GET", container_id, {"fields": "status_code"})["status_code"]
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise InstagramError(f"container {container_id} status {status}")
        if waited >= timeout:
            raise InstagramError(f"container {container_id} not ready after {timeout}s")
        time.sleep(STATUS_CHECK_EVERY)
        waited += STATUS_CHECK_EVERY

    # שלב 3: פרסום. מכאן הפוסט באוויר
    media_id = _request("POST", f"{IG_ID}/media_publish", {"creation_id": container_id})["id"]
    permalink = _request("GET", media_id, {"fields": "permalink"}).get("permalink")
    return {"media_id": media_id, "permalink": permalink}


def publish_image(image_url, caption, ai_label=False):
    return publish_media("IMAGE", image_url, caption, ai_label)


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] != "check":
        sys.exit("Usage: python -m core.instagram check")
    try:
        account = whoami()
        print(f"Connected to @{account.get('username')} (id {account.get('id')})")
        print(f"Posts: {account.get('media_count')}, followers: {account.get('followers_count')}")
        limit = publishing_limit()
        print(f"Publishing limit: {json.dumps(limit.get('data', limit))}")
    except InstagramError as e:
        sys.exit(f"ERROR: {e}")