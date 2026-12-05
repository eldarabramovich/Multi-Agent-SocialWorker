# שלב 6: הכנת תמונה לאינסטגרם והעלאה לאחסון ציבורי (Cloudinary).
# אינסטגרם לא מקבל קובץ: הוא מוריד את התמונה מכתובת ציבורית, ורק בפורמט JPEG.
import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image, ImageOps

load_dotenv()  # חייב לפני import cloudinary: הספרייה קוראת את CLOUDINARY_URL מהסביבה

import cloudinary
import cloudinary.uploader

MAX_SIDE = 1440        # רוחב מקסימלי שאינסטגרם מציג. גדול מזה רק מבזבז מקום
JPEG_QUALITY = 90
FOLDER = "bandmate"
# יחסי גובה-רוחב שאינסטגרם מקבל לפוסט בפיד: מ-4:5 (לאורך) עד 1.91:1 (לרוחב)
MIN_RATIO, MAX_RATIO = 4 / 5, 1.91


class MediaError(Exception):
    pass


def prepare_image(path):
    """ממיר כל תמונה ל-JPEG מתאים לאינסטגרם. מחזיר נתיב לקובץ זמני"""
    try:
        image = Image.open(path)
    except Exception as e:
        raise MediaError(f"cannot open image: {e}") from None

    # תמונות מהטלפון שומרות את הסיבוב ב-EXIF. בלי זה תמונה לאורך עלולה לעלות שוכבת
    image = ImageOps.exif_transpose(image)
    if image.mode != "RGB":
        image = image.convert("RGB")  # PNG שקוף או HEIC לא נשמרים ישר כ-JPEG

    ratio = image.width / image.height
    if not MIN_RATIO <= ratio <= MAX_RATIO:
        raise MediaError(
            f"aspect ratio {ratio:.2f} is outside Instagram's range "
            f"({MIN_RATIO:.2f} to {MAX_RATIO}). Crop the image first"
        )

    image.thumbnail((MAX_SIDE, MAX_SIDE))  # מקטין רק אם צריך, ושומר על היחס
    out = Path(tempfile.gettempdir()) / f"{Path(path).stem}_ig.jpg"
    image.save(out, "JPEG", quality=JPEG_QUALITY)
    return out


def upload_image(path):
    """מעלה ל-Cloudinary ומחזיר (כתובת ציבורית, מזהה למחיקה)"""
    if not os.getenv("CLOUDINARY_URL"):
        raise MediaError("CLOUDINARY_URL missing in .env")
    jpeg = prepare_image(path)
    try:
        # שם אקראי (ברירת המחדל): הכתובת ציבורית, אבל אי אפשר לנחש אותה
        result = cloudinary.uploader.upload(str(jpeg), folder=FOLDER, resource_type="image")
    except Exception as e:
        raise MediaError(f"upload failed: {e}") from None
    finally:
        jpeg.unlink(missing_ok=True)
    return result["secure_url"], result["public_id"]


def delete_image(public_id):
    """אחרי שאינסטגרם פרסם, הוא כבר לא צריך את הכתובת. מוחקים כדי לא להשאיר תמונות ציבוריות"""
    try:
        cloudinary.uploader.destroy(public_id, resource_type="image")
    except Exception as e:
        print(f"WARNING: could not delete {public_id} from Cloudinary: {e}")