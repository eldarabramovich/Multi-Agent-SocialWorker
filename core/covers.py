"""איך קוראים לקאבר של האמן: "bass cover", "vocal cover", "piano cover".

הסוג נקבע פעם אחת, מ-role ו-instrument ב-artist.json, ונכנס לנושא: "קאבר שירה ל-X של Y".
משם כולם קוראים אותו מהנושא (שורת הקרדיט, האשטאג הקאבר, חוקר השירים, הזיכרון), ואף אחד מהם לא צריך להכיר את האמן.

לא בטוחים? "cover" בלי כלי. "cover" תמיד נכון, ו-"bass cover" לזמרת הוא טעות שמתפרסמת.
"""
import re

# (המילה בנושא, המילה בפוסט, איך מזהים את הכלי בטקסט החופשי של האמן). הסדר חשוב: בס לפני גיטרה
KINDS = [
    ("קונטרבס", "double bass", r"קונטרבס|double bass|upright bass|contrabass"),
    ("בס", "bass", r"(?:גיטר[הת] )?בס|bass(?: guitar)?"),
    ("גיטרה", "guitar", r"גיטרה|guitar"),
    ("פסנתר", "piano", r"פסנתר|piano"),
    ("קלידים", "keyboard", r"קלידים|אורגן|keyboards?|keys"),
    ("סינתיסייזר", "synth", r"סינת\S*|synth\w*"),
    ("תופים", "drum", r"תופים|מערכת תופים|drums?|drum kit"),
    ("כינור", "violin", r"כינור|violin"),
    ("צ'לו", "cello", r"צ['׳]?לו|cello"),
    ("סקסופון", "sax", r"סקסופון|sax(?:ophone)?"),
    ("חצוצרה", "trumpet", r"חצוצרה|trumpet"),
    ("חליל", "flute", r"חליל|flute"),
]
VOCAL = ("שירה", "vocal")
ENGLISH = {hebrew: english for hebrew, english, _ in KINDS} | dict([VOCAL])

# "קאבר ל-X" בלי סוג רק עם מקף: "קאבר לשיר של Tool" היא הודעה גולמית, ולא שם של שיר
BARE_COVER = re.compile(
    rf"^קאבר (?:(?P<kind>{'|'.join(map(re.escape, ENGLISH))}) ל-?|ל-)\s*(?P<song>.+?)\s+של\s+(?P<artist>.+?)\s*$")


def cover_kind(artist):
    """המילה בעברית לסוג הקאבר ("בס", "שירה"), או "" אם לא יודעים"""
    if artist.get("role") == "singer":
        return VOCAL[0]
    text = (artist.get("instrument") or "").lower()
    found = []
    for hebrew, _, pattern in KINDS:
        # מילה שלמה ("בסון" הוא לא בס), ומותרת ו' החיבור ("גיטרה ופסנתר")
        text, count = re.subn(rf"(?<!\w)ו?(?:{pattern})(?!\w)", " ", text)
        if count:
            found.append(hebrew)
    # שני כלים: לא יודעים על איזה מהם ניגן הפעם
    return found[0] if len(found) == 1 else ""


def cover_prefix(artist):
    kind = cover_kind(artist)
    return f"קאבר {kind} ל-" if kind else "קאבר ל-"


def credit_suffix(kind):
    return f" {ENGLISH[kind]} cover." if kind else " cover."


def topic_kind(song):
    """סוג הקאבר שכתוב בנושא: "שירה", "" אם זה קאבר בלי כלי, או None אם הנושא הוא לא קאבר מוכר"""
    lines = (song or "").strip().splitlines()
    match = BARE_COVER.match(lines[0]) if lines else None
    return (match["kind"] or "") if match else None


# האשטאג של קאבר בכלי מסוים: "#basscover", "#קאבר_בס". הכלים מ-KINDS, בלי רווחים כמו בהאשטאג.
# רק התאמה מלאה: "#arcticmonkeyscover" נגמר ב-"keyscover", אבל הוא לא קאבר קלידים
COVER_TAGS = [
    (kind, re.compile(rf"#(?:(?:{pattern})covers?|קאבר_?(?:{pattern}))".replace(" ", ""), re.I))
    for kind, _, pattern in [*KINDS, (*VOCAL, "שירה|vocals?")]
]


def foreign_cover_tags(hashtags, kind):
    """ההאשטאגים שטוענים לקאבר בכלי אחר. kind=None: לא יודעים שזה קאבר, אז לא בודקים"""
    if kind is None:
        return []
    return [tag for tag in hashtags if any(other != kind and rx.fullmatch(tag) for other, rx in COVER_TAGS)]
