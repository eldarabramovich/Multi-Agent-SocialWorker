# קיצורי דרך לפקודות שחוזרות. `make test` במקום לזכור את כל הפקודה.
# אותן פקודות רצות אצלך, ב-CI ובשרת, ולכן אין "אצלי זה עובד".
# הערה: בתוך Makefile ההזחה חייבת להיות טאב, לא רווחים.

.PHONY: help install test lint fix build up down logs pull-prod

help:            ## מציג את רשימת הפקודות
	@grep -E '^[a-z-]+:.*##' Makefile | sed 's/:.*## /\t/'

install:         ## מתקין חבילות לפיתוח (כולל pytest ו-ruff)
	python -m pip install -r requirements-dev.txt

test:            ## מריץ את כל הטסטים
	python -m pytest

lint:            ## בודק את הקוד בלי לשנות אותו (מה שה-CI מריץ)
	python -m ruff check .

fix:             ## מתקן אוטומטית מה ש-ruff יודע לתקן
	python -m ruff check . --fix

build:           ## בונה את ה-image של Docker
	docker compose build

up:              ## מריץ בוט ודשבורד ברקע
	docker compose up -d --build

down:            ## עוצר הכול (הנתונים ב-data/ נשארים)
	docker compose down

logs:            ## לוגים של הבוט בזמן אמת (Ctrl+C ליציאה)
	docker compose logs -f bot

pull-prod:       ## מעתיק את נתוני PROD לכאן, בכיוון אחד בלבד. קודם make down
	python -m scripts.pull_prod
