"""placeholder ("[date] at [venue]") לא מגיע לאמן. קרה ב-31.12, בהרצה 2e148b51e48d. בלי API."""
import pytest

from agents import copywriter
from core.rules import check_text, violations, violations_feedback

TOPIC = "סוג פוסט: מאחורי הקלעים\nמה האמן אמר: קטע מהחזרות להופעת הבכורה\nשפת הפוסט: English"
GOOD = {"identity": "A snippet from rehearsals.", "contrast": "Rehearsal room now, stage later.",
        "signature": "From the rehearsal room."}
BAD = "Rehearsal snippet for the album release show, [date] at [venue]."


def drafts(**changes):
    return {"versions": [{"style": s, "text": t} for s, t in {**GOOD, **changes}.items()], "hashtags": ["#metalcore"]}


def texts(result):
    return {v["style"]: v["text"] for v in result["versions"]}


@pytest.fixture
def write(monkeypatch):
    """write_post_checked עם תשובות מוכנות של המודל, לפי הסדר. מחזיר (הטיוטות, ההערות שהכותב קיבל)"""
    def run(*answers, topic=TOPIC):
        answers, feedback = list(answers), []

        def fake(song, **kwargs):
            feedback.append(kwargs.get("feedback"))
            return answers.pop(0), 0.001
        monkeypatch.setattr(copywriter, "write_post", fake)
        monkeypatch.setattr("core.rules.load_rules", lambda artist_id: {})
        result, _ = copywriter.write_post_checked(topic, artist_id="eldar")
        assert not answers
        return result, feedback
    return run


@pytest.mark.parametrize("text, found", [
    (BAD, ["placeholder:[date]", "placeholder:[venue]"]),
    ("ההופעה ב[תאריך], נתראה שם", ["placeholder:[תאריך]"]),
    ("Live at {venue} soon", ["placeholder:{venue}"]),
    ("Live at <venue name> soon", ["placeholder:<venue name>"]),
    ("Release show, date TBD", ["placeholder:TBD"]),
    ("Release show, venue tba.", ["placeholder:tba"]),
])
def test_placeholder_breaks_a_rule(text, found):
    assert check_text(text, [], {}, detail=True) == found


@pytest.mark.parametrize("text", ["I <3 this riff", "Tuned to drop A (again)", "Tbilisi was loud", "15.1 at Gagarin"])
def test_regular_text_is_not_a_placeholder(text):
    assert check_text(text, [], {}, detail=True) == []


def test_brackets_the_artist_wrote_are_allowed():
    """שם שיר עם סוגריים: בלי זה כל הגרסאות היו נפסלות"""
    song = "סוג פוסט: ג'אם / תרגול\nמה האמן אמר: מנגן את Exile [Live], התאריך TBA"
    assert check_text("Playing Exile [live], date TBA", [], {}, detail=True, song=song) == []
    assert check_text("Playing Exile [Live] at [venue]", [], {}, detail=True, song=song) == ["placeholder:[venue]"]


def test_feedback_asks_for_a_sentence_without_the_detail():
    """"תוסיף את הפרט" היה מזמין המצאה"""
    bad = drafts(identity=BAD)
    assert "בלי הפרט" in violations_feedback(bad, violations(bad, {}, True))
    assert "בלי הפרט" not in violations_feedback(bad, {"identity": ["question"]})


def test_placeholder_gets_a_fix_round(write):
    result, feedback = write(drafts(identity=BAD), drafts())
    assert texts(result) == GOOD
    assert "[venue]" in feedback[1]


def test_fix_round_that_adds_a_placeholder_goes_back(write):
    first = drafts(identity="A snippet #metal")
    result, _ = write(first, drafts(identity=BAD))
    assert texts(result)["identity"] == "A snippet #metal"


def test_version_that_keeps_its_placeholder_is_not_shown(write, capsys):
    result, _ = write(drafts(identity=BAD), drafts(identity=BAD))
    assert texts(result) == {k: v for k, v in GOOD.items() if k != "identity"}
    assert "identity" in capsys.readouterr().out     # לא נכשלים בשקט


def test_all_three_with_placeholders_is_an_invalid_answer(write):
    """בדיוק מה שקרה ב-31.12, אם גם סבב התיקון לא עזר"""
    bad = {s: BAD for s in GOOD}
    result, _ = write(drafts(**bad), drafts(**bad))
    assert result is None


@pytest.mark.parametrize("broken", [BAD, ""])
def test_failed_fix_round_does_not_let_it_through(write, broken):
    """סבב התיקון החזיר תשובה לא תקינה: הטיוטה הראשונה חוזרת, אבל לא הגרסה השבורה שבה"""
    result, _ = write(drafts(identity=broken), None)
    assert "identity" not in texts(result) and len(result["versions"]) == 2
