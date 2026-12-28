# התראות לטלגרם, מכל מקום במערכת: pipeline, דשבורד, טרמינל.
# לא דרך הבוט עצמו: שולחים בקשת HTTP ישירה ל-API של טלגרם, כך שזה עובד גם כשהבוט כבוי.
import json
import logging
import os
import urllib.request
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger("notify")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
# לאן נשלחות התראות. בדרך כלל ה-chat_id שלך, לא של בסון: התראות הן למפעיל, לא לאמן
ADMIN_CHAT_ID = os.getenv("TELEGRAM_ADMIN_CHAT_ID")


def send_alert(text, icon="🚨"):
    """שולח התראה. לעולם לא זורק שגיאה: התראה שנכשלה לא אמורה להפיל את מה שקרה בגללה"""
    if not TOKEN or not ADMIN_CHAT_ID:
        print(f"ALERT (Telegram not configured): {text}")
        return False
    try:
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data=json.dumps({"chat_id": ADMIN_CHAT_ID, "text": f"{icon} {text}"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(request, timeout=10)
        return True
    except Exception as e:
        print(f"WARNING: could not send alert ({type(e).__name__}): {text}")
        return False


@lru_cache
def _fetch_username():
    with urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/getMe", timeout=10) as response:
        return json.load(response)["result"]["username"]


def bot_username():
    """שם המשתמש של הבוט, בשביל קישורי הזמנה. None אם אין טוקן או שטלגרם לא עונה"""
    if not TOKEN:
        return None
    try:
        return _fetch_username()   # רק הצלחה נשמרת ב-cache
    except Exception as e:
        # רק סוג השגיאה: בכתובת של הבקשה נמצא הטוקן
        print(f"WARNING: could not get the bot username ({type(e).__name__})")
        return None


if __name__ == "__main__":
    # בדיקה: python -m core.notify
    ok = send_alert("Test alert from BandMate AI")
    print("sent" if ok else "not sent")