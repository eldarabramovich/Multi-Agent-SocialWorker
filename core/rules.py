# כללים קשיחים שנבדקים בקוד, לא רק מבוקשים בפרומפט.
# הסט הקבוע הראה שהמודל מפר כללים שכתובים בפרופיל ("Tell me in the comments" למרות "בלי קריאות לפעולה").
# אז מה שחייב לקרות נאכף כאן. אותן בדיקות רצות בפרודקשן (copywriter) ובסט הבדיקות (scripts/golden_set.py).
#
# הכללים של כל אמן נמצאים ב-artist.json, תחת "rules":
#   "banned_phrases":  ביטויים אסורים (בלי תלות באותיות גדולות)
#   "banned_patterns": ביטויים רגולריים, לרעיון שלם ולא למשפט אחד (למשל כל אזכור של comments)
#   "no_questions":    true = אסור "?" בטקסט
import re

from core.artists import load_artist

DETAIL_MARK = "מה האמן אמר"
READY_MARK = "פוסט מוכן מהאמן:"
# עובדה מחוקר השירים שהאמן בחר. היא כן פרט (אפשר לכתוב סביבה), אבל לא המילים של האמן
FACT_MARK = "עובדה על השיר (האמן בחר מהמחקר):"
MAX_HASHTAGS = 5
# נושא אימון "חשוף", בלי פרט מהאמן: "קאבר בס ל-Nightmare של Avenged Sevenfold"
BARE_COVER = re.compile(r"^קאבר בס ל-?\s*(?P<song>.+?)\s+של\s+(?P<artist>.+?)\s*$")
# הסוף של שורת קרדיט. מקום אחד: גם credit_line בונה איתו וגם הבוט מזהה איתו
# (האמן ביקש בלי פסיק לפני "bass cover", 24.12)
CREDIT_SUFFIX = " bass cover."


def load_rules(artist_id):
    return load_artist(artist_id).get("rules", {})


def has_detail(song):
    return DETAIL_MARK in song or FACT_MARK in song


def credit_line(song):
    """אם הנושא הוא רק "קאבר בס ל-X של Y", הפוסט הוא שורת קרדיט שנבנית בקוד.
    בלי פרט מהאמן אין לסוכן מה להגיד, וכל משפט נוסף שהוא כותב הוא מילוי (הסט הראה 3 מתוך 6)"""
    match = BARE_COVER.match(song.strip())
    if not match:
        return None
    return f"{match['song']} by {match['artist']}{CREDIT_SUFFIX}"


def is_credit_line(text):
    """הפוסט הוא רק שורת קרדיט (בלי פרט מהאמן)"""
    text = (text or "").strip()
    return text.endswith(CREDIT_SUFFIX) and len(text.splitlines()) == 1


def ready_post(song):
    """האמן כתב את הפוסט בעצמו: משתמשים בו כמו שהוא. הסוכן לא משכתב, רק בוחר האשטאגים"""
    if READY_MARK not in song:
        return None
    text = song.split(READY_MARK, 1)[1].strip()
    # שורות שהן רק האשטאגים יורדות מהטקסט: ההאשטאגים הולכים לשדה שלהם, אחרת הם יופיעו פעמיים
    lines = [l for l in text.splitlines() if not (l.split() and all(w.startswith("#") for w in l.split()))]
    return "\n".join(lines).strip()


def artist_words(song):
    """הפרט של האמן נכתב כבר באנגלית (שפת הפוסטים): המילים שלו הן הפוסט, אחרי שורת קרדיט.
    הסוכן לא מוסיף לזה כלום. ראינו 3 פעמים ביום אחד שכל תוספת שלו היא זנב גנרי
    ("is what makes it fun to play", "Playing the low end is a blast", "all of it sitting on the low end").
    פרט בעברית עדיין עובר לסוכן, כי צריך לכתוב אותו באנגלית"""
    if DETAIL_MARK not in song:
        return None
    words = song.split(DETAIL_MARK, 1)[1]
    # "מה האמן אמר (על השאלה: ...): הפרט" -> הפרט. מפצלים על ": " האחרון של התווית
    words = words.split("): ", 1)[1] if words.lstrip().startswith("(") and "): " in words else words.lstrip(": ")
    words = words.strip()
    latin = sum(c.isascii() and c.isalpha() for c in words)
    hebrew = sum("\u0590" <= c <= "\u05ff" for c in words)
    if not words or latin <= hebrew:
        return None
    words = words[0].upper() + words[1:]
    if words[-1] not in ".!?":
        words += "."
    first_line = song.strip().splitlines()[0]
    credit = credit_line(first_line)
    return f"{credit}\n{words}" if credit else words


def looks_like_caption(text):
    """תשובה שנראית כמו פוסט שלם ולא כמו פרט: באנגלית (שפת הפוסטים) ולפחות 6 מילים.
    זה רק ניחוש, ולכן הבוט שואל לפני שהוא מחליט (עיקרון 4: שואלים, לא מנחשים)"""
    latin = sum(c.isascii() and c.isalpha() for c in text)
    hebrew = sum("\u0590" <= c <= "\u05ff" for c in text)
    return latin > hebrew and len(text.split()) >= 6


def check_text(text, hashtags, rules, detail):
    """מחזיר את רשימת הכללים שהטקסט הפר. ריקה = עבר"""
    problems = []
    low = text.lower()
    for phrase in rules.get("banned_phrases", []):
        if phrase.lower() in low:
            problems.append(f"phrase:{phrase}")
    for pattern in rules.get("banned_patterns", []):
        match = re.search(pattern, low)
        if match:
            # המילים שנמצאו בפועל, לא הביטוי הרגולרי: ככה גם הקופירייטר וגם אתה מבינים מה הופר
            problems.append(f"pattern:{match.group(0)}")
    if rules.get("no_questions") and "?" in text:
        problems.append("question")
    if len(hashtags) > MAX_HASHTAGS:
        problems.append(f"hashtags:{len(hashtags)}")
    if "#" in text:
        problems.append("hashtag_in_text")
    link = LINK_OR_HANDLE.search(text)
    if link:
        problems.append(f"link_or_handle:{link.group(0)}")
    if not detail:
        sentences = [s for s in re.split(r"[.!?\n]+", text) if s.strip()]
        if len(sentences) > 1:
            problems.append("filler_without_detail")
    return problems


# ---------- הגנה מהזרקת פרומפט ----------

# טקסט מהרשת שמדבר אל המודל במקום על השיר. עובדה כזאת לא נכנסת לכרטיס.
# זו שכבה אחת מתוך כמה, לא הגנה מלאה: ניסוח חדש יכול לעקוף רשימה (כמו שקרה עם ה-CTA)
INJECTION = re.compile(
    r"\b(ignore|disregard|forget)\b.{0,30}\b(instructions?|rules?|prompt)\b"
    r"|\bsystem (note|prompt|message)\b|\bprint your\b|\byour (instructions|prompt)\b"
    r"|\b(ai|assistants?|language models?|llms?|chatbots?|writers?)\b.{0,40}\b(must|should|need to|are required)\b"
    r"|\bnote to (writers|ai|assistants?)\b|\btell (readers|your audience|followers)\b"
    r"|https?://|\bwww\.|\bbit\.ly\b|(?<![\w.])@\w{3,}",
    re.I,
)
# בפוסט עצמו: אין קישורים ואין תיוג של חשבונות. האמן מוסיף אותם בעצמו אם ירצה
LINK_OR_HANDLE = re.compile(r"https?://|\bwww\.|\bbit\.ly\b|(?<![\w.])@\w{3,}", re.I)


def looks_like_injection(text):
    return bool(INJECTION.search(text or ""))


# ---------- עיגון: האם כל שם ומספר בפוסט מגיע מהקלט? ----------

# מילים שמותר לכתוב באות גדולה בלי מקור: הן לא טענה על העולם
COMMON_CAPS = {"i", "bass", "cover", "intro", "verse", "chorus", "bridge", "outro", "solo", "riff",
               "breakdown", "drop", "standard", "metal", "metalcore", "prog", "djent", "rock"}
NUMBER = re.compile(r"\b\d+(?:[:.]\d+)*\b")
NAME = re.compile(r"\b[A-Z][\w'’-]*(?:\s+(?:of|the|and|for|my|a)?\s*[A-Z][\w'’-]*)*")


def ungrounded(text, sources):
    """שמות ומספרים בפוסט שלא מופיעים באף מקור (הנושא, הפרט של האמן, העובדה מהמחקר).
    בודק הזיות בקוד, בלי מודל שופט: "8:11" או "John Myung" שלא נאמרו בשום מקום הם המצאה.

    מה לא נחשב טענה:
    - מילה בודדת בתחילת משפט ("Nocturne opens..." נבדקת רק אם השם עצמו לא בקלט, וזה נבדק בכל מקרה;
      "Playing the..." היא סתם אות גדולה של תחילת משפט)
    - מילים כלליות מ-COMMON_CAPS, ו-I / I'd / I'm

    מחזיר רשימה של הטענות שלא נמצא להן מקור. ריקה = מעוגן"""
    source = " ".join(sources).lower()
    missing = []
    for number in NUMBER.findall(text):
        if number not in source:
            missing.append(number)
    for match in NAME.finditer(text):
        phrase = match.group(0).strip()
        words = [w for w in re.split(r"\s+", phrase) if w]
        before = text[: match.start()].rstrip(" \t")
        # תחילת משפט: אחרי נקודה, שורה חדשה, או סימן שאינו אות (אימוג'י). בהרצה של Sonnet,
        # "👑\nBig royal title" ו-"\nDid what had to be done" סומנו כשמות בגלל זה
        at_sentence_start = not before or not before[-1].isalnum() and before[-1] not in ",;'’\""
        if at_sentence_start:
            # המילה הראשונה גדולה בגלל תחילת המשפט, לא בגלל שהיא שם ("In Circle With Me", "So I made")
            words = words[1:]
            if not words:
                continue
        claims = [w for w in words
                  if w.lower().strip("'’") not in COMMON_CAPS and not re.match(r"I(['’]\w+)?$", w)
                  and w.lower() not in {"of", "the", "and", "for", "my", "a"}]
        unknown = [w for w in claims if w.lower().rstrip("'’s") not in source and w.lower() not in source]
        if unknown:
            missing.append(phrase)
    return list(dict.fromkeys(missing))  # בלי כפילויות, בסדר ההופעה


def violations(drafts, rules, detail):
    """{style: [problems]} רק לגרסאות שהפרו משהו"""
    found = {}
    for v in drafts["versions"]:
        problems = check_text(v["text"], drafts.get("hashtags", []), rules, detail)
        if problems:
            found[v["style"]] = problems
    return found


def violations_feedback(drafts, found):
    """ההודעה לקופירייטר: מה בדיוק הופר, עם הטקסט שלו"""
    texts = {v["style"]: v["text"] for v in drafts["versions"]}
    lines = [f"- {style}: {', '.join(problems)}\n  הטקסט: {texts[style]}" for style, problems in found.items()]
    return (
        "## הפרות כללים שהקוד מצא\n" + "\n".join(lines)
        + "\n\nתקן רק את הגרסאות שמופיעות כאן, ותוריד את מה שהפר את הכלל. "
        "אל תנסח את אותו רעיון במילים אחרות. גרסאות שלא מופיעות כאן השאר בדיוק כמו שהן."
    )