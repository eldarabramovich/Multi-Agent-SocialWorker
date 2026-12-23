"""השאלות שהבוט שואל מגיעות מ-artist.json, עם ברירת מחדל כללית לכל סוג אמן."""
import json
import re

import pytest

import core.artists as artists


@pytest.fixture
def artists_dir(tmp_path, monkeypatch):
    """תיקיית אמנים זמנית, כדי לא לגעת ב-data/ האמיתי"""
    monkeypatch.setattr(artists, "ARTISTS_DIR", tmp_path)
    return tmp_path


def make_artist(folder, artist_id, **config):
    d = folder / artist_id
    d.mkdir()
    (d / "artist.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    (d / "profile.md").write_text("# test", encoding="utf-8")


def test_defaults_when_artist_has_no_questions(artists_dir):
    make_artist(artists_dir, "singer", genre="pop")
    q = artists.questions_for("singer")
    assert q["detail"] == artists.DEFAULT_DETAIL_QUESTION
    assert q["practice"] == artists.DEFAULT_PRACTICE_QUESTIONS


def test_artist_questions_override_defaults(artists_dir):
    make_artist(artists_dir, "bassist", genre="metal",
                detail_question="איזו טכניקה?", practice_questions=["באיזה כיוון ניגנת?"])
    q = artists.questions_for("bassist")
    assert q["detail"] == "איזו טכניקה?"
    assert q["practice"] == ["באיזה כיוון ניגנת?"]


def test_empty_list_falls_back_to_defaults(artists_dir):
    # רשימה ריקה תפיל את random.choice בבוט, אז היא נחשבת "לא הוגדר"
    make_artist(artists_dir, "producer", genre="lofi", practice_questions=[])
    assert artists.questions_for("producer")["practice"] == artists.DEFAULT_PRACTICE_QUESTIONS


def test_default_questions_are_not_about_bass():
    # ברירת המחדל צריכה להתאים לכל אמן, לא רק לנגן בס
    # מילה שלמה, לא תת-מחרוזת: "בס" נמצא גם בתוך "בסרטון" (הטסט הראשון שכתבתי נפל על זה).
    # עם אות שימוש אופציונלית לפני: "הבס", "לבס"
    all_text = artists.DEFAULT_DETAIL_QUESTION + " " + " ".join(artists.DEFAULT_PRACTICE_QUESTIONS)
    assert not re.search(r"(?<!\w)[הובלכמש]?בס(?!\w)|\bbass\b", all_text, re.IGNORECASE)