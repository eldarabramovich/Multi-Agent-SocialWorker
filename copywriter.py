from dotenv import load_dotenv
from pathlib import Path
import anthropic
import json

load_dotenv()
client = anthropic.Anthropic()

profile = Path("data/artist_profile.md").read_text(encoding="utf-8")

FORMAT = """
## המשימה שלך
כתוב 3 גרסאות שונות של פוסט, בשורות קצרות כמו בדוגמאות:
1. hype: אנרגטית, עם קריאה לפעולה
2. personal: אישית ורגשית
3. funny: עם הומור
אל תמציא עובדות שלא הופיעו בתיאור השיר.

החזר JSON בלבד, בלי שום טקסט לפני או אחרי, במבנה הזה:
{
  "versions": [
    {"style": "hype", "text": "..."},
    {"style": "personal", "text": "..."},
    {"style": "funny", "text": "..."}
  ],
  "hashtags": ["#rap", "..."]
}
"""

SYSTEM_PROMPT = f"""
אתה כותב את הפוסטים לאינסטגרם של האמן שמתואר למטה.
כתוב בדיוק בקול שלו, לפי הדוגמאות.

{profile}
""" + FORMAT

song = "השיר 'פרגולות' מתוך האלבום החדש. יוצא בשבוע הבא."

response = client.messages.create(
    model="claude-haiku-5-5",
    max_tokens=1500,
    system=SYSTEM_PROMPT,
    messages=[{"role": "user", "content": f"כתוב פוסט על השיר החדש:\n{song}"}],
)

print("בלוקים בתשובה:", [block.type for block in response.content])
raw = "".join(block.text for block in response.content if block.type == "text")

try:
    data = json.loads(raw)
    with open("output.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("JSON תקין. גרסאות:", [v["style"] for v in data["versions"]])
except json.JSONDecodeError:
    with open("output.txt", "w", encoding="utf-8") as f:
        f.write(raw)
    print("המודל לא החזיר JSON תקין. התשובה נשמרה ב-output.txt")

print(response.stop_reason)
print(response.usage.input_tokens, response.usage.output_tokens)