"""טסט רגרסיה: הקוד נטען גם במקום שאין בו data/ ואין .env.

הבאג: agents/researcher.py קרא את artist.json כבר בזמן import.
אצלי במחשב זה עבד, כי data/ קיימת. ב-CI, בתוך ה-image של Docker,
אין data/ (היא ב-.dockerignore), וה-import נפל עם ArtistError.

הטסט מריץ פייתון חדש בתיקייה ריקה (tmp_path), בדיוק כמו ה-smoke test ב-CI.
subprocess ולא import רגיל: import בתוך pytest כבר נטען קודם מהתיקייה של הפרויקט,
ולא היה תופס את הבאג.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_modules_import_without_data_folder(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "ANTHROPIC_API_KEY": "test-key-not-real"}
    env.pop("DEFAULT_ARTIST", None)  # כמו ב-CI: אין .env
    result = subprocess.run(
        [sys.executable, "-c", "import pipeline, bot.main"],
        cwd=tmp_path,  # תיקייה ריקה: אין בה data/artists
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr[-2000:]