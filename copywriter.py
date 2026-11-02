from dotenv import load_dotenv
from pathlib import Path
import anthropic

load_dotenv()
client = anthropic.Anthropic()

profile = Path("data/artist_profile.md").read_text(encoding="utf-8")

SYSTEM_PROMPT = f"""
אתה כותב את הפוסטים לאינסטגרם של האמן שמתואר למטה.
כתוב בדיוק בקול שלו, לפי הדוגמאות.

{profile}

## המשימה שלך
כתוב פוסט אחד בלבד, בשורות קצרות כמו בדוגמאות.
אל תמציא עובדות שלא הופיעו בתיאור השיר.
"""

song = "השיר 'פרגולות' מתוך האלבום החדש. יוצא בשבוע הבא."

response = client.messages.create(
    model="claude-haiku-5-5",
    max_tokens=600,
    system=SYSTEM_PROMPT,
    messages=[{"role": "user", "content": f"כתוב פוסט על השיר החדש:\n{song}"}],
)

with open("output.txt", "w", encoding="utf-8") as f:
    f.write(response.content[0].text)

print(response.stop_reason)
print(response.usage.input_tokens, response.usage.output_tokens)