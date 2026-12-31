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


# ---------- דחייה בגלל פרט חסר ----------
# "חסרים תאריך ומקום": הכותב לא יכול לתקן את זה בלי הפרט. ב-31.12 הוא כתב "[date] at [venue]".
# גם בקשה היא דחייה כזאת: "תוסיף תאריך ומקום".
# הזיהוי בקוד: רק 1 מתוך 50 סיבות הדחייה השמורות היא כזאת, אז מודל על כל דחייה הוא בזבוז.
# ניסוח שלא מזוהה הולך לכותב, כמו קודם.

DETAILS = {
    "date": r"(?<!\w)(?:[ובהלש]{0,3}(?:תאריך|תאריכים|מתי|שעה)|באיזה יום)(?!\w)|\b(?:date|when)\b",
    # "במקום" זה גם "instead", ו"אין מקום ל..." זה לא מקום של הופעה
    "venue": r"(?<!\w)(?:[וה]{0,2}מקום(?! ל)|ו?המקום(?= לפוסט)|ו?איפה)(?!\w)|\b(?:venue|location|where)\b",
    "name": r"(?<!\w)[וה]?שם (?:השיר|האלבום|הסינגל|הלהקה|ההופעה)|איך קוראים|\b(?:song|band|album) name\b",
    "with": r"(?<!\w)ו?עם מי(?!\w)|\bwith who",
}
DETAIL_QUESTIONS = {"date": "מתי?", "venue": "איפה?", "name": "מה השם?", "with": "עם מי?"}
# מילה חזקה: הפרט יכול להיות בכל מקום במשפט ("התאריך והמקום חסרים"). חלשה: רק מיד אחריה ("אין תאריך")
LACKS = re.compile(r"(?<!\w)[והש]{0,3}חסר(?:ה|ים|ות)?(?!\w)|\bmissing\b", re.I)
LACKS_NEXT = re.compile(
    r"(?<!\w)(?:אין|שכחת|לא (?:כתוב|כתבת|מופיע\w*|מוזכר\w*|הזכרת|ציינת))(?!\w)(?P<next>.{0,25})"
    r"|\b(?:forgot|doesn['’]t (?:say|mention)|no(?= (?:date|venue|location)\b))(?P<next_en>.{0,25})", re.I)

# בקשה: "תוסיף תאריך ומקום". הפרט חייב לבוא מיד אחרי הפועל, חוץ ממילות קישור:
# "תוסיף בדיחה ותוריד את התאריך" ו-"add a joke when the riff drops" הן לא בקשות לפרט.
# בלי name: שם השיר כבר בנושא, אז הכותב יכול להוסיף אותו לבד
ASKS = re.compile(
    r"(?<!\w)[ושה]{0,2}(?:ת(?:וסיפ|כתב|כניס|ציינ|גיד|זכיר|רשמ|פרט)[יו]|ת(?:וסיף|כתוב|כניס|ציין|גיד|זכיר|רשום|פרט)"
    r"|ל(?:הוסיף|כתוב|הכניס|ציין|הגיד|הזכיר|רשום|פרט)|צריך|צריכה|צריכים|חייב|חייבים)(?!\w)"
    r"|\b(?:add|mention|include|write|say|put|needs?)\b", re.I)
NOT_ASKING = re.compile(r"(?<!\w)(?:לא|אל|בלי|not|don['’]t|no need)\s+(?:[\w'’]+\s+){0,2}$", re.I)
ASKED = re.compile("|".join(f"(?P<{name}>{DETAILS[name]})" for name in ("date", "venue", "with")), re.I)
LINKS = re.compile(r"(?:[\s,/&]+|(?<!\w)(?:ו?(?:גם|את|עוד|רק|פשוט|בבקשה|לי|שם|לפוסט|בפוסט|לאנשים|לקהל)"
                   r"|the|a|and|also|please|in|it|us|people)(?!\w))*", re.I)
# מה שיכול לבוא אחרי "המקום" בלי להיות המקום עצמו: "המקום של ההופעה", לעומת "המקום בארבי"
AROUND = re.compile(r"ו?(?:של|ש?ה?הופעה|לבוא|להגיע|לפוסט|בפוסט|בבקשה|גם|זה|שם|ה?שיר|ה?חזרה|ה?אירוע|ה?השקה|ה?בכורה|חסר|חסרים"
                    r"|of|the|to|in|it|show|gig|post|please|too|also)", re.I)

# המקום כתוב לפני הבקשה: "זה בבארבי, תכניס את המקום"
PLACE_GIVEN = re.compile(r"(?<!\w)(?:זה|ה?הופעה) ב\w{2,}|\b(?:it['’]?s|it is|show is) (?:at|in) \w", re.I)


def _requested(sentence):
    """אילו פרטים מבקשים להוסיף. ריק אם הפרט עצמו כתוב אחרי הבקשה"""
    for verb in ASKS.finditer(sentence):
        if NOT_ASKING.search(sentence[:verb.start()]):
            continue
        found, position, last = set(), verb.end(), None
        while detail := ASKED.match(sentence, LINKS.match(sentence, position).end()):
            found.add(detail.lastgroup)
            position, last = detail.end(), detail
        if not found:
            continue
        rest = sentence[position:].strip()
        words = re.findall(r"[\w'’]+", rest)
        # "מתי זה קורה" הוא המשך של השאלה. "המקום בארבי" ו-"מתי: בערב" הם כבר התשובה
        question = re.search(r"(?:מתי|איפה|עם מי|when|where|who)$", last.group(), re.I) and rest[:1] not in tuple(":,-–")
        answered = 0 < len(words) <= 3 and not question and not any(AROUND.fullmatch(w) for w in words)
        return set() if answered else found
    return set()


def missing_details(reason):
    """אילו פרטים האמן אומר שחסרים בפוסט, לפי הסדר של DETAILS. ריק = דחייה רגילה, לכותב"""
    if re.search(r"\d", reason):
        return []       # "חסר תאריך: 15.1": הפרט כבר כאן, אין מה לשאול
    already_there = (PLACE_GIVEN.search(reason)
                     or any(_has_word(form, reason.lower()) for forms in TIMES for form in forms))
    found = set()
    for sentence in re.split(r"[.;!?\n]", reason):
        weak = LACKS_NEXT.search(sentence)
        where = sentence if LACKS.search(sentence) else (weak["next"] or weak["next_en"] or "") if weak else ""
        found |= {name for name, pattern in DETAILS.items() if re.search(pattern, where, re.I)}
        if not where and not already_there:
            found |= _requested(sentence)
    return [name for name in DETAILS if name in found]


def detail_question(missing):
    return " ".join(DETAIL_QUESTIONS[name] for name in missing)


def add_detail(song, answer, missing):
    """התשובה של האמן נכנסת לנושא: גם כמשהו שהוא אמר, וגם כפרט חובה. ככה הכותב, המבקר וכל סבב נוסף רואים אותה"""
    from core.rules import DETAIL_MARK, LANG_MARK, READY_MARK
    answer = " ".join(answer.split())
    lines = [line for line in song.splitlines() if not line.startswith((FACTS_MARK, LANG_MARK))]
    language = [line for line in song.splitlines() if line.startswith(LANG_MARK)]
    if READY_MARK in song:      # האמן כתב את הפוסט בעצמו: התשובה בסוף הטקסט שלו
        lines[-1] += f" {answer}"
        return "\n".join(lines + language)
    spoken = next((i for i, line in enumerate(lines) if line.startswith(DETAIL_MARK)), None)
    if spoken is None:
        lines.append(f"{DETAIL_MARK}: {answer}")
    else:
        # באותה שורה ובלי תווית: פרט באנגלית נכנס לפוסט כמו שהוא (artist_words)
        lines[spoken] = f"{lines[spoken].rstrip(' .')}. {answer}"
    facts = required_facts(song) + [(WHEN if "date" in missing else "") + answer]
    return "\n".join(lines + [facts_line(facts)] + language)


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
