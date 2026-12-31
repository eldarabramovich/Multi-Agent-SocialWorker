"""גרסה ריקה לא מגיעה לאמן. ב-31.12 סבב תיקון החזיר טקסט ריק לגרסה אחת, והכללים לא תפסו את זה. בלי API."""
import pytest

from agents import copywriter
from core.rules import check_text, violations, violations_feedback

TOPIC = "סוג פוסט: ג'אם / תרגול\nמה האמן אמר: עובדים על המעבר בין ראפ לשירה"
GOOD = {"direct": "עובדים על המעבר", "honest": "זה לא תמיד הולך חלק", "wink": "עוד סיבוב"}


def drafts(**changes):
    return {"versions": [{"style": s, "text": t} for s, t in {**GOOD, **changes}.items()], "hashtags": ["#rap"]}


def texts(result):
    return {v["style"]: v["text"] for v in result["versions"]}


@pytest.fixture
def write(monkeypatch):
    """write_post_checked עם תשובות מוכנות של המודל, לפי הסדר. מחזיר (הטיוטות, ההערות שהכותב קיבל)"""
    def run(*answers):
        answers, feedback = list(answers), []

        def fake(song, **kwargs):
            feedback.append(kwargs.get("feedback"))
            return answers.pop(0), 0.001
        monkeypatch.setattr(copywriter, "write_post", fake)
        result, _ = copywriter.write_post_checked(TOPIC, artist_id="bason")
        assert not answers                      # בלי קריאות שלא נוצלו, ובלי קריאות מיותרות (IndexError)
        return result, feedback
    return run


@pytest.mark.parametrize("text", ["", "  \n ", "😜", "..."])
def test_text_without_words_breaks_a_rule(text):
    assert check_text(text, [], {}, detail=True) == ["empty_text"]


@pytest.mark.parametrize("text", ["שבת שלום", "Exile", "1000"])
def test_short_text_is_not_empty(text):
    assert check_text(text, [], {}, detail=True) == []


def test_feedback_asks_to_write_and_not_to_remove():
    empty = drafts(wink="")
    assert "תכתוב" in violations_feedback(empty, violations(empty, {}, True))
    assert "תכתוב" not in violations_feedback(empty, {"direct": ["question"]})


def test_empty_first_draft_gets_a_fix_round(write):
    result, feedback = write(drafts(wink=""), drafts())
    assert texts(result) == GOOD
    assert "empty_text" in feedback[1]


def test_empty_version_after_the_fix_round_goes_back_to_the_draft(write, capsys):
    """המקרה מ-31.12: האשטאג בתוך הטקסט, והתיקון החזיר גרסה ריקה. שתי הגרסאות שתוקנו נשארות"""
    first = drafts(direct="עובדים #rap", wink="עוד סיבוב #rap")
    result, _ = write(first, drafts(wink=""))
    assert texts(result) == {**GOOD, "wink": "עוד סיבוב #rap"}
    assert "wink" in capsys.readouterr().out    # לא נכשלים בשקט


def test_empty_twice_is_an_invalid_answer(write, capsys):
    """אין טקסט להציג: כמו כל תשובה לא תקינה, ולא פוסט ריק"""
    result, _ = write(drafts(wink=""), drafts(wink=" "))
    assert result is None
    assert "wink" in capsys.readouterr().out
