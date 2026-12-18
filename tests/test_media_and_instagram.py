"""טסטים לשלב 6: חיתוך תמונות, וזיהוי טוקן שהפסיק לעבוד. בלי אינסטגרם ובלי רשת.

הרצה:  python -m pytest tests/test_media_and_instagram.py -v
"""
import io
import json
import urllib.error

import pytest
from PIL import Image

import core.instagram as instagram
from core.media import MAX_RATIO, MIN_RATIO, crop_to_instagram


# ---------- crop_to_instagram ----------

@pytest.mark.parametrize("width, height, expected_ratio, cropped", [
    (1080, 1920, 4 / 5, True),     # תמונת טלפון 9:16: גבוהה מדי -> 4:5
    (3000, 1000, 1.91, True),      # פנורמה 3:1: רחבה מדי -> 1.91:1
    (1080, 1080, 1.0, False),      # ריבוע: בטווח, לא נוגעים
    (1080, 1350, 4 / 5, False),    # בדיוק 4:5: על הגבול, לא נוגעים (boundary)
])
def test_crop_to_instagram(width, height, expected_ratio, cropped):
    image, warnings = crop_to_instagram(Image.new("RGB", (width, height)))
    assert image.width / image.height == pytest.approx(expected_ratio, abs=0.01)
    assert bool(warnings) == cropped  # חיתוך תמיד מגיע עם אזהרה, כדי שהאדם יראה


def test_cropped_image_is_always_in_instagrams_range():
    for size in [(500, 3000), (4000, 500), (999, 1251)]:
        image, _ = crop_to_instagram(Image.new("RGB", size))
        assert MIN_RATIO - 0.01 <= image.width / image.height <= MAX_RATIO + 0.01


# ---------- InstagramError.code ----------

def meta_error(code):
    """שגיאה כמו ש-Meta מחזירה: HTTP 400 עם JSON שמסביר מה קרה"""
    body = json.dumps({"error": {"type": "OAuthException", "code": code, "message": "Invalid token"}})
    return urllib.error.HTTPError("https://graph", 400, "Bad Request", {}, io.BytesIO(body.encode()))


def test_invalid_token_keeps_metas_code(monkeypatch):
    def fake_urlopen(*args, **kwargs):
        raise meta_error(instagram.TOKEN_INVALID)

    monkeypatch.setattr(instagram.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(instagram.InstagramError) as error:
        instagram._request(("fake-token", "123"), "GET", "me")

    assert error.value.code == 190  # בזכות הקוד, publisher יודע לשלוח התראה על טוקן
    assert "fake-token" not in str(error.value)  # הטוקן אף פעם לא מגיע להודעת השגיאה