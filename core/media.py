# שלב 6: הכנת מדיה לאינסטגרם, והעלאה לאחסון ציבורי (Cloudinary).
# אינסטגרם לא מקבל קובץ: הוא מוריד אותו מכתובת ציבורית.
#   תמונה: JPEG, יחס בין 4:5 ל-1.91:1
#   רילס: MP4 עם H.264 ו-AAC, moov atom בתחילת הקובץ, 3 שניות עד 15 דקות, עד 300MB
import os
import re
import subprocess
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image, ImageOps

load_dotenv()  # חייב לפני import cloudinary: הספרייה קוראת את CLOUDINARY_URL מהסביבה

import cloudinary
import cloudinary.uploader
import imageio_ffmpeg

FOLDER = "bandmate"
MEDIA_DIR = Path("data/media")   # הקבצים המוכנים מחכים כאן עד הפרסום

# ---- תמונה ----
MAX_SIDE = 1440
JPEG_QUALITY = 90
MIN_RATIO, MAX_RATIO = 4 / 5, 1.91

# ---- וידאו ----
MIN_SECONDS, MAX_SECONDS = 3, 15 * 60
REELS_TAB_SECONDS = 90        # ארוך מזה: מתפרסם, אבל אולי לא יופיע בלשונית הרילס
MAX_VIDEO_MB = 300           # המגבלה של אינסטגרם
CLOUD_VIDEO_MB = 95          # המגבלה של Cloudinary בתוכנית החינמית היא 100MB. משאירים מרווח
VIDEO_WIDTH = 1080
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v"}


class MediaError(Exception):
    pass


def media_type_of(path):
    return "REELS" if Path(path).suffix.lower() in VIDEO_EXTENSIONS else "IMAGE"


# ---------- תמונה ----------

def prepare_image(path, out_path):
    try:
        image = Image.open(path)
    except Exception as e:
        raise MediaError(f"cannot open image: {e}") from None

    # תמונות מהטלפון שומרות את הסיבוב ב-EXIF. בלי זה תמונה לאורך עלולה לעלות שוכבת
    image = ImageOps.exif_transpose(image)
    if image.mode != "RGB":
        image = image.convert("RGB")  # PNG שקוף לא נשמר ישר כ-JPEG

    image, warnings = crop_to_instagram(image)
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    image.save(out_path, "JPEG", quality=JPEG_QUALITY)
    return {"width": image.width, "height": image.height}, warnings


def crop_to_instagram(image):
    """תמונה מחוץ לטווח של אינסטגרם נחתכת מהמרכז, במקום שגיאה.
    גבוהה מדי (תמונת טלפון 9:16) -> 4:5. רחבה מדי (פנורמה) -> 1.91:1.
    מחזיר (תמונה, אזהרות): האדם רואה שהתמונה נחתכה לפני שהוא מאשר"""
    ratio = image.width / image.height
    if MIN_RATIO <= ratio <= MAX_RATIO:
        return image, []
    target = MIN_RATIO if ratio < MIN_RATIO else MAX_RATIO
    if ratio < target:   # גבוהה מדי: חותכים למעלה ולמטה
        width, height = image.width, round(image.width / target)
    else:                # רחבה מדי: חותכים בצדדים
        width, height = round(image.height * target), image.height
    left, top = (image.width - width) // 2, (image.height - height) // 2
    cropped = image.crop((left, top, left + width, top + height))
    shape = "4:5" if target == MIN_RATIO else "1.91:1"
    return cropped, [f"image was cropped from the center to {shape} (ratio was {ratio:.2f})"]


# ---------- וידאו ----------

def probe_video(path):
    """אורך ומידות של סרטון. ffmpeg -i מדפיס את הפרטים, ואנחנו קוראים אותם מהפלט"""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    result = subprocess.run([ffmpeg, "-i", str(path)], capture_output=True, text=True, errors="ignore")
    info = result.stderr
    duration = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", info)
    size = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", info)
    if not duration or not size:
        raise MediaError("cannot read video (is it a valid video file?)")
    h, m, s = duration.groups()
    width, height = int(size.group(1)), int(size.group(2))
    # טלפונים שומרים סרטון לאורך כרוחב + "סיבוב 90". ffmpeg מסובב בזמן ההמרה, אז גם כאן
    if re.search(r"rotation of -?90", info) or re.search(r"rotate\s*:\s*-?90|rotate\s*:\s*270", info):
        width, height = height, width
    return {"seconds": int(h) * 3600 + int(m) * 60 + float(s), "width": width, "height": height}


def video_bitrate_kbps(seconds):
    """הקצב המקסימלי שבו הסרטון עדיין ייכנס ב-CLOUD_VIDEO_MB.
    גודל קובץ = קצב × זמן, ולכן קצב = גודל ÷ זמן (פחות מה שהאודיו לוקח)"""
    total_kbps = CLOUD_VIDEO_MB * 8 * 1000 / seconds
    return int(min(8000, total_kbps - 128))  # לא יותר מ-8Mbps, גם בסרטון קצר


def prepare_video(path, out_path):
    _, warnings = inspect(path)
    seconds = probe_video(path)["seconds"]
    max_kbps = video_bitrate_kbps(seconds)

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    command = [
        ffmpeg, "-y", "-i", str(path),
        "-vf", f"scale='min({VIDEO_WIDTH},iw)':-2",   # עד 1080 רוחב, גובה זוגי
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        # crf קובע איכות. maxrate מגביל את הקצב כך שהקובץ ייכנס ב-Cloudinary
        "-maxrate", f"{max_kbps}k", "-bufsize", f"{max_kbps * 2}k", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
        "-movflags", "+faststart",   # ה-moov atom בתחילת הקובץ, כמו שאינסטגרם דורש
        str(out_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True, errors="ignore")
    if result.returncode != 0:
        raise MediaError(f"ffmpeg failed: {result.stderr[-300:]}")

    size_mb = Path(out_path).stat().st_size / 1_000_000
    if size_mb > min(MAX_VIDEO_MB, CLOUD_VIDEO_MB + 5):
        raise MediaError(f"video is {size_mb:.0f}MB after conversion, the limit is {CLOUD_VIDEO_MB}MB")
    return {**probe_video(out_path), "size_mb": round(size_mb, 1)}, warnings


def inspect(path):
    """בדיקה מהירה לפני ההמרה: מחזירה (סוג, אזהרות). זורקת MediaError אם אינסטגרם ידחה.
    ככה האדם רואה את הבעיות לפני שהוא מאשר פרסום"""
    media_type = media_type_of(path)
    if media_type == "IMAGE":
        try:
            image = ImageOps.exif_transpose(Image.open(path))
        except Exception as e:
            raise MediaError(f"cannot open image: {e}") from None
        _, warnings = crop_to_instagram(image)
        return media_type, warnings

    info = probe_video(path)
    seconds = info["seconds"]
    if not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise MediaError(f"video is {seconds:.0f}s, Instagram accepts {MIN_SECONDS}s to {MAX_SECONDS // 60} minutes")
    warnings = []
    if seconds > REELS_TAB_SECONDS:
        warnings.append(f"Video is {seconds:.0f}s: it will be published, but may not appear in the Reels tab")
    if info["width"] / info["height"] > 0.6:
        warnings.append("Video is not vertical (9:16): Instagram will show it with blank space")
    return media_type, warnings


def prepare(path, name):
    """מכין קובץ לאינסטגרם ושומר אותו ב-data/media. מחזיר (נתיב, סוג, פרטים, אזהרות).
    אזהרה לא חוסמת: האדם מחליט. שגיאה (MediaError) חוסמת: אינסטגרם ידחה את זה בכל מקרה"""
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    media_type = media_type_of(path)
    if media_type == "IMAGE":
        out_path = MEDIA_DIR / f"{name}.jpg"
        info, warnings = prepare_image(path, out_path)
    else:
        out_path = MEDIA_DIR / f"{name}.mp4"
        info, warnings = prepare_video(path, out_path)
    return out_path, media_type, info, warnings


# ---------- אחסון ציבורי ----------

def upload(path, media_type):
    """מעלה ל-Cloudinary ומחזיר (כתובת ציבורית, מזהה למחיקה)"""
    if not os.getenv("CLOUDINARY_URL"):
        raise MediaError("CLOUDINARY_URL missing in .env")
    resource_type = "image" if media_type == "IMAGE" else "video"
    try:
        # upload_large שולח בחלקים, וזה עובד גם לסרטונים גדולים
        result = cloudinary.uploader.upload_large(str(path), folder=FOLDER, resource_type=resource_type)
    except Exception as e:
        raise MediaError(f"upload failed: {e}") from None
    return result["secure_url"], result["public_id"]


def delete_upload(public_id, media_type):
    """אחרי שאינסטגרם פרסם, הוא כבר לא צריך את הכתובת. לא משאירים מדיה ציבורית בלי צורך"""
    resource_type = "image" if media_type == "IMAGE" else "video"
    try:
        cloudinary.uploader.destroy(public_id, resource_type=resource_type)
    except Exception as e:
        print(f"WARNING: could not delete {public_id} from Cloudinary: {e}")