# בדיקת פרסום מקצה לקצה, מהטרמינל: תמונה מהמחשב, ואז Cloudinary, ואז אינסטגרם.
# הפעלה מתיקיית השורש:
#   python -m scripts.test_publish path/to/photo.jpg "הכיתוב"
import sys

from core.instagram import InstagramError, publish_image, whoami
from core.media import MediaError, delete_image, upload_image


def main():
    if len(sys.argv) < 3:
        sys.exit('Usage: python -m scripts.test_publish photo.jpg "caption"')
    path, caption = sys.argv[1], sys.argv[2]

    try:
        account = whoami()["username"]
        url, public_id = upload_image(path)
    except (InstagramError, MediaError) as e:
        sys.exit(f"ERROR: {e}")

    print(f"Image uploaded: {url}")
    print("Open the link above to check the image.")
    # פרסום יוצא לעולם. תמיד אישור מפורש, ותמיד עם שם החשבון כדי לא לפרסם בחשבון הלא נכון
    answer = input(f"Publish to @{account}? Type the username to confirm: ").strip()
    if answer != account:
        delete_image(public_id)
        sys.exit("Cancelled. Image deleted from Cloudinary.")

    try:
        result = publish_image(url, caption)
    except InstagramError as e:
        delete_image(public_id)
        sys.exit(f"ERROR: {e}")

    delete_image(public_id)
    print(f"Published: {result['permalink']}")


if __name__ == "__main__":
    main()