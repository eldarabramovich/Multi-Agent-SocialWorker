"""האם הבוט חי: כלומר מקבל הודעות מטלגרם, ולא רק "התהליך קיים".

הבוט שואל את טלגרם כל כמה שניות (polling). כל תשובה תקינה כותבת את השעה לקובץ (heartbeat).
  - Docker מריץ `python -m core.health`: קובץ טרי = healthy. ככה רואים את המצב ב-docker compose ps
  - Docker לא מפעיל מחדש קונטיינר unhealthy. לכן guard, ב-thread נפרד, מוציא את התהליך
    אחרי כמה דקות בלי תשובה, ו-restart: unless-stopped מרים אותו שוב
"""
import os
import sys
import threading
import time
from pathlib import Path

# בתוך data/, כדי שגם השחזור (scripts/restore.py) ידע שהבוט רץ, מקונטיינר אחר
HEARTBEAT = Path("data/.heartbeat")
STALE_AFTER = 90        # שניות. polling רגיל עונה כל 10 שניות לכל היותר
EXIT_AFTER = 300        # תקלת רשת קצרה עוברת לבד, בלי לאבד שיחה שבאמצע
GUARD_EVERY = 30

_last = None            # monotonic: לא מושפע משינוי שעון


def beat(now=None):
    """טלגרם ענה עכשיו. לא זורק: דיסק מלא צריך להפוך את הבוט ל-unhealthy, ולא להפיל אותו"""
    global _last
    _last = time.monotonic()
    try:
        HEARTBEAT.write_text(str(now or time.time()), encoding="utf-8")
    except OSError as e:
        print(f"WARNING: could not write the heartbeat ({type(e).__name__})")


def is_alive(now=None):
    try:
        last = float(HEARTBEAT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (now or time.time()) - last <= STALE_AFTER


def seconds_since_beat():
    return time.monotonic() - _last


def guard(age=seconds_since_beat, sleep=time.sleep, leave=os._exit):
    """יוצא רק אחרי שתי בדיקות מאחרות ברצף: מחשב שהתעורר משינה מאחר פעם אחת, ואז טלגרם עונה.
    os._exit ולא sys.exit: זה thread צדדי, וה-event loop אולי תקוע"""
    late = 0
    while True:
        sleep(GUARD_EVERY)
        late = late + 1 if age() > EXIT_AFTER else 0
        if late == 2:
            print(f"ERROR: no answer from Telegram for over {EXIT_AFTER} seconds, exiting so Docker restarts the bot",
                  flush=True)
            leave(1)


def start():
    """בתחילת הבוט. קובץ מהרצה קודמת נמחק, כדי לא להיראות חי לפני שטלגרם ענה"""
    global _last
    stop()
    _last = time.monotonic()
    threading.Thread(target=guard, daemon=True, name="health-guard").start()


def stop():
    HEARTBEAT.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(0 if is_alive() else 1)
