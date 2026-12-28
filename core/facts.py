"""פרטי חובה בפוסט: שם השיר, המקום והיום. פוסט על הופעה בלי המקום הוא פוסט חסר ערך.

הפרטים מגיעים ממשבצות שסוכן הקליטה מילא (must_appear בקטלוג), ועוברים לכותב כשורה בנושא.

הקושי: ההודעה בעברית והפוסט באנגלית. לכן בודקים רק מה שאפשר לבדוק בוודאות:
  - ימים וזמן יחסי: מילון קטן בשתי השפות ("ביום חמישי" = Thursday)
  - שמות: רק אם הם באותו אלפבית כמו הפוסט. "Barby" בפוסט בעברית יכול להיות "בארבי"
כל השאר (12.1, "עוד שבועיים") רק מבוקש בפרומפט. עדיף לפספס מאשר לשלוח לתיקון פוסט תקין.
"""
import re

FACTS_MARK = "חייב להופיע בפוסט:"
SEPARATOR = " | "
# זמן מסומן, כדי ששיר בשם "שני עולמות" לא ייחשב ליום שני
WHEN = "מתי: "

# כל שורה: צורות שונות של אותו זמן. אחת מהן בפרט, ואחת מהן (לא חייבת להיות אותה אחת) בפוסט
TIMES = [
    ("sunday", "ראשון"), ("monday", "שני"), ("tuesday", "שלישי"), ("wednesday", "רביעי"),
    ("thursday", "חמישי"), ("friday", "שישי"), ("saturday", "שבת"),
    ("tonight", "הלילה", "הערב"), ("tomorrow", "מחר"), ("today", "היום", "out now", "עכשיו"),
]
LATIN_NAME = re.compile(r"[a-z][a-z'’&.\- ]*", re.I)
HEBREW = re.compile(r"[\u0590-\u05ff]")


def facts_line(values):
    """השורה שנכנסת לנושא. ריק אם אין פרטים"""
    cleaned = [" ".join(v.replace("|", " ").split()) for v in values]
    return f"{FACTS_MARK} {SEPARATOR.join(cleaned)}" if cleaned else ""


def required_facts(song):
    for line in song.splitlines():
        if line.startswith(FACTS_MARK):
            return [v.strip() for v in line[len(FACTS_MARK):].split(SEPARATOR) if v.strip()]
    return []


def _has_word(word, text):
    # בעברית מותרת אות שימוש לפני המילה ("בשבת", "ובחמישי")
    prefix = "[ובהלמש]{0,3}" if HEBREW.search(word) else ""
    return re.search(rf"\b{prefix}{re.escape(word)}\b", text) is not None


def _plain(text):
    return " ".join(re.sub(r"[^\w\s]", "", text.lower()).split())


def missing_facts(facts, text):
    """הפרטים שבוודאות לא מופיעים בטקסט"""
    from core.rules import text_language
    low = text.lower()
    language = text_language(text)
    missing = []
    for fact in facts:
        if fact.startswith(WHEN):
            times = [forms for forms in TIMES if any(_has_word(form, fact.lower()) for form in forms)]
            if times and not any(_has_word(form, low) for form in times[0]):
                missing.append(fact)
            continue
        latin = max(LATIN_NAME.findall(fact), key=len, default="").strip()
        if latin and language == "en":
            name = latin
        elif not latin and HEBREW.search(fact) and language == "he" and not re.search(r"\d", fact):
            name = fact
        else:
            continue
        if _plain(name) not in _plain(text):
            missing.append(fact)
    return missing
