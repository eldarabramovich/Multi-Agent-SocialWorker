from dotenv import load_dotenv
import anthropic

load_dotenv()
client = anthropic.Anthropic()

response = client.messages.create(
    model="claude-haiku-5-5",
    max_tokens=200,
    messages=[{"role": "user", "content": "כתוב משפט פתיחה לפוסט על שיר מטאל חדש , אין צורך לתת רשימה מספיק רק משפט פתיחה שהייה קצר  וענייני"}],
)

print(response.content[0].text)
print(response.usage)
with open("output.txt", "w", encoding="utf-8") as f:
    f.write(response.content[0].text)
print(response.stop_reason)
