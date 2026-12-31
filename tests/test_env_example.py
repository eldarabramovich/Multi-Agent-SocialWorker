"""‏.env.example נכנס לריפו ציבורי: רק שמות, בלי ערכים, ומסונכרן עם מה שהקוד קורא"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
# לא חובה בשרת: פרסום (השרת לא מפרסם), ו-DEFAULT_ARTIST שנקבע ב-docker-compose.yml
NOT_ON_SERVER = {"CLOUDINARY_URL", "DEFAULT_ARTIST"}


def example():
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line.strip() and not line.startswith("#"))


def test_no_values():
    assert [name for name, value in example().items() if value.strip()] == []


def test_no_publishing_secrets():
    assert [n for n in example() if n.startswith("INSTAGRAM") or n == "CLOUDINARY_URL"] == []


def test_names_match_the_code():
    files = [p for d in ("agents", "bot", "core") for p in (ROOT / d).glob("*.py")]
    used = {n for p in files for n in re.findall(r'os\.getenv\("(\w+)"', p.read_text(encoding="utf-8"))}
    configs = [json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "data/artists").glob("*/artist.json")]
    used |= {c["chat_env"] for c in configs if c.get("chat_env")}
    used.add("ANTHROPIC_API_KEY")  # הספרייה של Anthropic קוראת אותו בעצמה
    assert set(example()) == used - NOT_ON_SERVER
