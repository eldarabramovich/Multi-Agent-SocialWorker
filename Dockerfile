# image אחד לבוט ולדשבורד. רק הפקודה שמריצים שונה (ב-docker-compose.yml).
# אותה גרסת פייתון כמו ב-CI, כדי שמה שעובר בטסטים ירוץ גם כאן.
FROM python:3.14-slim

# PYTHONUNBUFFERED: כל print יוצא מיד ל-stdout, ולכן `docker compose logs` מראה אותו בזמן אמת.
# PYTHONDONTWRITEBYTECODE: בלי קבצי __pycache__ בתוך ה-image.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# קודם רק requirements, ואז הקוד. Docker שומר כל שלב (layer) ב-cache:
# כשמשנים קוד ולא חבילות, ההתקנה האיטית לא רצה שוב.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# לא מריצים כ-root: אם מישהו פורץ לבוט, הוא לא מקבל הרשאות מלאות בקונטיינר.
# uid 1000 הוא בדרך כלל המשתמש הראשון בשרת לינוקס, וכך יש לו הרשאה לתיקיית data/ שמחוברת מבחוץ.
RUN useradd --uid 1000 --create-home app \
    && mkdir -p data outputs backups \
    && chown -R app:app /app
USER app

# ברירת מחדל: הבוט. הדשבורד מחליף את הפקודה ב-compose.
CMD ["python", "-m", "bot.main"]