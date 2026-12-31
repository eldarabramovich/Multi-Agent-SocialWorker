"""המבקר חייב לדרג כל גרסה שקיבל, פעם אחת. תשובה חלקית היא שגיאה ולא תוצאה.

ב-31.12 הוא החזיר ציון לגרסה אחת מתוך שלוש, והקוד בחר ממנה את "הגרסה הטובה ביותר". בלי API.
"""
import json
from types import SimpleNamespace

import pytest

from agents import critic

DRAFTS = {"versions": [{"style": s, "text": s} for s in ("direct", "honest", "wink")], "hashtags": []}


def scored(style, score=4):
    return {"style": style, "voice": score, "format": score, "facts": score, "feedback": ""}


@pytest.fixture
def answer(monkeypatch, tmp_path):
    """review() עם תשובה מוכנה של המודל. מחזיר (התוצאה, האם הקריאה נרשמה כהצלחה)"""
    logged = []
    monkeypatch.setattr(critic, "log_call", lambda *a, **k: logged.append(a[5]) or (0.01, 1))
    monkeypatch.setattr(critic, "output_path", lambda name: tmp_path / name)

    def run(*versions):
        raw = json.dumps({"versions": list(versions), "hashtags_score": 5, "hashtags_feedback": ""})
        response = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=raw)])
        monkeypatch.setattr(critic, "client", SimpleNamespace(messages=SimpleNamespace(create=lambda **_: response)))
        result, _ = critic.review("song", DRAFTS, run_id="r", artist_id="bason")
        return result, logged[-1]
    return run


def test_full_review_is_a_result(answer):
    result, success = answer(scored("direct"), scored("wink", 5), scored("honest"))    # הסדר לא חשוב
    assert success and result["best_style"] == "wink"


@pytest.mark.parametrize("styles, reason", [
    (["direct"], "honest"),
    (["direct", "honest"], "wink"),
    (["direct", "direct", "wink"], "honest"),               # שלוש, אבל אחת פעמיים
    (["direct", "honest", "wink", "wink"], "wink"),
    ([], "direct"),
])
def test_partial_review_is_an_error(answer, capsys, styles, reason):
    result, success = answer(*[scored(s) for s in styles])
    assert result is None and not success
    assert reason in capsys.readouterr().out                 # לא נכשלים בשקט: כתוב מה חסר
