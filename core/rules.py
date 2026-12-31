# כללים קשיחים שנבדקים בקוד, לא רק מבוקשים בפרומפט.
# הסט הקבוע הראה שהמודל מפר כללים שכתובים בפרופיל ("Tell me in the comments" למרות "בלי קריאות לפעולה").
# אז מה שחייב לקרות נאכף כאן. אותן בדיקות רצות בפרודקשן (copywriter) ובסט הבדיקות (scripts/golden_set.py).
#
# הכללים של כל אמן נמצאים ב-artist.json, תחת "rules":
#   "banned_phrases":  ביטויים אסורים, כמילים שלמות (בלי תלות באותיות גדולות). כוכבית בסוף = קידומת: "negotiat*"
#   "banned_patterns": ביטויים רגולריים, לרעיון שלם ולא למשפט אחד (למשל כל אזכור של comments)
#   "no_questions":    true = אסור "?" בטקסט
import re

from core.artists import load_artist
from core.covers import BARE_COVER, credit_suffix
from core.facts import FACTS_MARK, missing_facts

DETAIL_MARK = "מה האמן אמר"
READY_MARK = "פוסט מוכן מהאמן:"
# עובדה מחוקר השירים שהאמן בחר. היא כן פרט (אפשר לכתוב סביבה), אבל לא המילים של האמן
FACT_MARK = "עובדה על השיר (האמן בחר מהמחקר):"
# הטקסט שכבר מופיע על הסרטון (מם, אתגר). הפוסט משלים אותו, ולא מעתיק אותו
HOOK_MARK = "הטקסט על המסך:"
MAX_HASHTAGS = 5
# סוג הפוסט, כשורה בנושא (agents/intake.py, build_topic): "סוג פוסט: ג'אם / תרגול".
# קאבר לא מקבל שורה כזאת: הוא בפורמט של שורת הקרדיט
TYPE_MARK = "סוג פוסט:"
# שפת הפוסט, כשורה בנושא שהכותב מקבל: "שפת הפוסט: English"
LANG_MARK = "שפת הפוסט:"
LANG_NAMES = {"en": "English", "he": "Hebrew"}
# שורת קרדיט, של כל סוג קאבר (core/covers.py): "Exile by TesseracT bass cover."
CREDIT_LINE = re.compile(r"^.+ by .+ cover\.$")
# מהי המצאה. הבודק בקוד (ungrounded) תופס רק שמות ומספרים, אז את השאר הכותב והמבקר מקבלים בפרומפט.
# משפט אחד לשניהם: כשההגדרות שונות, המבקר מאשר את מה שהכותב המציא
INVENTED = (
    "פרט מומצא הוא כל דבר על מה שקרה שלא כתוב בתיאור: מי היה שם, מה ראו או שמעו, איפה, מתי, "
    "כמה זמן זה לקח, איך האמן עבד ומה השתבש. גם אם הוא קטן, סביר ומתאים לאווירה. "
    "הדוגמאות בפרופיל מספרות על ימים אחרים: חפץ, מקום, אדם או תקלה מתוכן לא עוברים לפוסט הזה."
)


def load_rules(artist_id):
    return load_artist(artist_id).get("rules", {})


def has_detail(song):
    return any(mark in song for mark in (DETAIL_MARK, FACT_MARK, HOOK_MARK))


def with_language(song, language):
    """מוסיף לנושא את שורת השפה. לא נוגע אם כבר יש, או אם אין שפה"""
    if not language or LANG_MARK in song:
        return song
    return f"{song.rstrip()}\n{LANG_MARK} {LANG_NAMES[language]}"


def switch_language(song, language):
    """אותו נושא, בשפה אחרת: מחליף את שורת השפה (בשביל הכפתור 🔁 בטיוטה)"""
    # רק שורת השפה יורדת: פרטי החובה צריכים להישאר גם בשפה השנייה
    kept = "\n".join(line for line in song.splitlines() if not line.startswith(LANG_MARK))
    return with_language(kept, language)


def post_language(song):
    """השפה שבנושא: "en" / "he", או None"""
    for line in song.splitlines():
        if line.startswith(LANG_MARK):
            name = line[len(LANG_MARK):].strip()
            return next((code for code, n in LANG_NAMES.items() if n == name), None)
    return None


def is_cover_topic(song):
    """נושא של קאבר, או נושא בלי סוג (נושאי אימון, פורמט ישן). רק נושא עם סוג אחר הוא לא קאבר"""
    for line in song.splitlines():
        if line.startswith(TYPE_MARK):
            return line[len(TYPE_MARK):].strip() == "קאבר"
    return True


def strip_meta(song):
    """הנושא בלי שורות שהן הוראות למערכת (שפה, פרטי חובה), בשביל בדיקות שמסתכלות על התוכן"""
    return "\n".join(line for line in song.splitlines() if not line.startswith((LANG_MARK, FACTS_MARK)))


def text_language(text):
    """באיזו שפה הטקסט כתוב, לפי רוב המילים. None אם אין מילים, או תיקו.

    מילים ולא אותיות: פוסט בעברית עם שמות באנגלית ("ג'אם על Exile של TesseracT")
    יש בו יותר אותיות לטיניות (14 מול 7), אבל רוב המילים בעברית (3 מול 2).
    תיקו = לא בטוחים, אז לא אוכפים: עדיף לפספס מאשר לשלוח לתיקון פוסט תקין"""
    hebrew = latin = 0
    for word in text.split():
        if any("\u0590" <= c <= "\u05ff" for c in word):
            hebrew += 1
        elif any(c.isascii() and c.isalpha() for c in word):
            latin += 1
    if hebrew == latin:
        return None
    return "he" if hebrew > latin else "en"


def credit_line(song):
    """אם הנושא הוא רק "קאבר בס ל-X של Y", הפוסט הוא שורת קרדיט שנבנית בקוד.
    בלי פרט מהאמן אין לסוכן מה להגיד, וכל משפט נוסף שהוא כותב הוא מילוי (הסט הראה 3 מתוך 6)"""
    match = BARE_COVER.match(strip_meta(song).strip())
    if not match:
        return None
    return f"{match['song']} by {match['artist']}{credit_suffix(match['kind'])}"


def is_credit_line(text):
    """הפוסט הוא רק שורת קרדיט (בלי פרט מהאמן)"""
    text = (text or "").strip()
    return bool(CREDIT_LINE.match(text)) and len(text.splitlines()) == 1


def ready_post(song):
    """האמן כתב את הפוסט בעצמו: משתמשים בו כמו שהוא. הסוכן לא משכתב, רק בוחר האשטאגים"""
    if READY_MARK not in song:
        return None
    text = strip_meta(song.split(READY_MARK, 1)[1]).strip()     # הבוט מוסיף את שורת השפה אחרי הפוסט
    # שורות שהן רק האשטאגים יורדות מהטקסט: ההאשטאגים הולכים לשדה שלהם, אחרת הם יופיעו פעמיים
    lines = [l for l in text.splitlines() if not (l.split() and all(w.startswith("#") for w in l.split()))]
    return "\n".join(lines).strip()


# בקשה לבוט ("post about my new bass", "can you write a caption for..."), ולא המילים של הפוסט.
# רק בתחילת ההודעה, ורק עם post או caption: "I write every riff on bass" הוא פוסט רגיל
REQUEST = re.compile(
    r"^\W*(?:(?:please|can you|could you|i need|i want|write|make|create|give me|me|a|an|new|short|quick|instagram)\s+)*"
    r"(?:post|caption)\s+(?:about|for|on)\b", re.I)


def is_request(text):
    return bool(REQUEST.search(text or ""))


def artist_words(song):
    """הפרט של האמן נכתב כבר באנגלית (שפת הפוסטים): המילים שלו הן הפוסט, אחרי שורת קרדיט.
    הסוכן לא מוסיף לזה כלום. ראינו 3 פעמים ביום אחד שכל תוספת שלו היא זנב גנרי
    ("is what makes it fun to play", "Playing the low end is a blast", "all of it sitting on the low end").
    פרט בעברית עדיין עובר לסוכן, כי צריך לכתוב אותו באנגלית. גם בקשה לבוט עוברת אליו"""
    if DETAIL_MARK not in song or HOOK_MARK in song:
        return None
    if post_language(song) == "he":
        # פרט באנגלית לפוסט בעברית: הסוכן צריך לכתוב, לא להעתיק
        return None
    words = strip_meta(song.split(DETAIL_MARK, 1)[1])
    # "מה האמן אמר (על השאלה: ...): הפרט" -> הפרט. מפצלים על ": " האחרון של התווית
    words = words.split("): ", 1)[1] if words.lstrip().startswith("(") and "): " in words else words.lstrip(": ")
    words = words.strip()
    latin = sum(c.isascii() and c.isalpha() for c in words)
    hebrew = sum("\u0590" <= c <= "\u05ff" for c in words)
    if not words or latin <= hebrew:
        return None
    if is_request(words):
        return None
    words = words[0].upper() + words[1:]
    if words[-1] not in ".!?":
        words += "."
    first_line = song.strip().splitlines()[0]
    credit = credit_line(first_line)
    return f"{credit}\n{words}" if credit else words


# פנייה לקהל שיגיב: "תכתבו לי", "in the comments", או שאלה בגוף שני. שאלה לעצמי ("למה אני עושה את זה?") לא
ASKS_AUDIENCE = re.compile(
    r"\bב?תגובות (למטה|פה)\b|\bבתגובות\b|\b(תכתבו|כתבו|ספרו|תספרו|תגידו) לי\b|\b(תגיבו|הגיבו)\b"
    r"|\b(דעתכם|אתם|לכם|שלכם)\b[^.!?\n]*\?"
    r"|\bin the comments\b|\bcomment below\b|\b(drop|leave) (me )?a comment\b"
    r"|(^|[.!?\n]\s*)(tell me|let me know)\b|\b(you|your)\b[^.!?\n]*\?", re.IGNORECASE)


def asks_audience(text):
    """האם הטקסט מבקש מהקהל לענות. לפי זה נקבע ask_for_comments של אמן חדש"""
    return ASKS_AUDIENCE.search(text) is not None


def looks_like_caption(text):
    """תשובה שנראית כמו פוסט שלם ולא כמו פרט: באנגלית (שפת הפוסטים) ולפחות 6 מילים.
    זה רק ניחוש, ולכן הבוט שואל לפני שהוא מחליט (עיקרון 4: שואלים, לא מנחשים)"""
    latin = sum(c.isascii() and c.isalpha() for c in text)
    hebrew = sum("\u0590" <= c <= "\u05ff" for c in text)
    return latin > hebrew and len(text.split()) >= 6


# אותיות השימוש שנדבקות לתחילת מילה בעברית, עד ארבע ביחד: "האש", "באש", "וכשהאש"
HEBREW_PREFIXES = "[והבלכמש]{0,4}"


def has_phrase(phrase, text):
    """האם הביטוי מופיע בטקסט כמילים שלמות. "אש" תופס את "באש" ולא את "הראשונה".
    מגבלה: מילה אחרת שנראית כמו אות שימוש + הביטוי נתפסת גם היא ("חם" תופס את "לחם")"""
    core = phrase.strip().rstrip("*").strip()
    if not core:
        return False
    # גבול מילה רק ליד אות או ספרה. לאימוג'י אין גבול: "חדש🔥"
    start = r"(?<!\w)" if re.match(r"\w", core) else ""
    if re.match("[א-ת]", core):
        start += HEBREW_PREFIXES
    end = r"(?!\w)" if re.search(r"\w$", core) and not phrase.strip().endswith("*") else ""
    return re.search(start + re.escape(core) + end, text, re.IGNORECASE) is not None


def is_empty(text):
    """אין בטקסט אף אות או ספרה: ריק, רווחים, או רק אימוג'י"""
    return not any(c.isalnum() for c in text)


# סימון של פרט שחסר: "[date] at [venue]", "{venue}", "<venue name>", TBD
PLACEHOLDER = re.compile(
    r"\[[^\[\]\n]{1,40}\]|\{[^{}\n]{1,40}\}|<[^\W\d_][^<>\n]{0,40}>|\b(?:TBD|TBA|TBC)\b", re.IGNORECASE)


def placeholders(text, song=""):
    """הסימונים שבטקסט. מה שהאמן עצמו כתב בנושא מותר: "Exile [Live]" הוא שם, לא פרט חסר"""
    return [p for p in PLACEHOLDER.findall(text) if p.lower() not in song.lower()]


def check_text(text, hashtags, rules, detail, language=None, cover=True, facts=(), song=""):
    """מחזיר את רשימת הכללים שהטקסט הפר. ריקה = עבר.
    language: השפה שהפוסט חייב להיות בה. כלל בקוד, לא רק בקשה בפרומפט.
    cover=False: הפוסט הוא לא קאבר, אז אסור האשטאג עם cover (פוסט על 1000 עוקבים קיבל #basscover, 25.12)
    facts: פרטים שחייבים להופיע בטקסט (core/facts.py)
    song: הנושא, כדי לא לפסול סוגריים שהאמן עצמו כתב"""
    # שאר הבדיקות מחפשות מה אסור, ובטקסט ריק אין כלום: בלי השורה הזאת הוא עובר
    problems = ["empty_text"] if is_empty(text) else []
    problems += [f"placeholder:{p}" for p in placeholders(text, song)]
    problems += [f"missing_fact:{fact}" for fact in missing_facts(facts, text)]
    if not cover:
        problems += [f"hashtag_not_cover:{h}" for h in hashtags if "cover" in h.lower()]
    if language and text_language(text) not in (None, language):
        problems.append(f"language:{LANG_NAMES[language]}")
    low = text.lower()
    for phrase in rules.get("banned_phrases", []):
        if has_phrase(phrase, text):
            problems.append(f"phrase:{phrase.rstrip('*')}")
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


def violations(drafts, rules, detail, language=None, cover=True, facts=(), song=""):
    """{style: [problems]} רק לגרסאות שהפרו משהו"""
    found = {}
    for v in drafts["versions"]:
        problems = check_text(v["text"], drafts.get("hashtags", []), rules, detail, language, cover, facts, song)
        if problems:
            found[v["style"]] = problems
    return found


def violations_feedback(drafts, found):
    """ההודעה לקופירייטר: מה בדיוק הופר, עם הטקסט שלו"""
    texts = {v["style"]: v["text"] for v in drafts["versions"]}
    lines = [f"- {style}: {', '.join(problems)}\n  הטקסט: {texts[style]}" for style, problems in found.items()]
    # "תוריד את מה שהפר" לא מתאים לפרט שחסר: אותו צריך להוסיף
    add = any(p.startswith("missing_fact:") for problems in found.values() for p in problems)
    empty = any("empty_text" in problems for problems in found.values())
    placeholder = any(p.startswith("placeholder:") for problems in found.values() for p in problems)
    return (
        "## הפרות כללים שהקוד מצא\n" + "\n".join(lines)
        + "\n\nתקן רק את הגרסאות שמופיעות כאן, ותוריד את מה שהפר את הכלל. "
        "אל תנסח את אותו רעיון במילים אחרות. גרסאות שלא מופיעות כאן השאר בדיוק כמו שהן."
        + ("\nmissing_fact הוא פרט חובה שחסר בטקסט: תוסיף אותו, בשפת הפוסט." if add else "")
        + ("\nempty_text הוא גרסה בלי טקסט: תכתוב אותה מההתחלה, לפי הסגנון שלה." if empty else "")
        + ("\nplaceholder הוא סימון לפרט שלא נמסר. אין לך אותו: כתוב משפט שלם בלי הפרט, "
           "בלי סוגריים ובלי להמציא אותו." if placeholder else "")
    )