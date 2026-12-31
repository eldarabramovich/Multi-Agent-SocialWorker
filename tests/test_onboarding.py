"""ה-core של האונבורדינג, בלי שום ממשק: שאלות, תשובות, וקונפיג שהמערכת באמת טוענת."""
import pytest

import core.artists as artists
from core import onboarding as ob

EXAMPLES = "Exile by TesseracT bass cover.\n\nThe riff in the bridge.\nSo good.\n\nDrop A, five strings."


def answer_all(answers):
    """עונה לפי הסדר על כל שאלה, לפי ה-id שלה. שגיאה = הטסט נכשל"""
    state = ob.new_state()
    while (q := ob.next_question(state)) is not None:
        state, error = ob.apply_answer(state, answers.get(q["id"], ""))
        assert error is None, f"{q['id']}: {error}"
    return state


PLAYER = {"name": "Eldar", "instagram": "@ldbass37", "role": "2", "instrument": "בס",
          "genre": "מטאלקור ופרוג", "language": "אנגלית", "examples": EXAMPLES, "never": "keep coming back, epic",
          "bands": "TesseracT, Spiritbox", "dislikes": "מטאפורות, גם מוצלחות\nבקשות לעקוב"}
SINGER = {"name": "אורי", "instagram": "bason.music", "role": "זמר/ת",
          "genre": "היפ הופ", "language": "he", "examples": EXAMPLES}


# ---------- סדר השאלות ----------

def test_instrument_only_for_players():
    asked_player = [q["id"] for q in _walk(PLAYER)]
    asked_singer = [q["id"] for q in _walk(SINGER)]
    assert "instrument" in asked_player
    assert "instrument" not in asked_singer


def _walk(answers):
    state, asked = ob.new_state(), []
    while (q := ob.next_question(state)) is not None:
        asked.append(q)
        state, _ = ob.apply_answer(state, answers.get(q["id"], ""))
    return asked


def test_progress_counts_only_relevant_questions():
    assert ob.progress(ob.new_state()) == (0, 9)          # שאלת הכלי נספרת רק אחרי שנבחר "נגן"
    singer = answer_all(SINGER)
    assert ob.progress(singer) == (9, 9)                  # לזמר אין שאלת כלי
    assert ob.progress(answer_all(PLAYER)) == (10, 10)


def test_done_after_all_answers():
    assert ob.is_done(answer_all(PLAYER))
    assert not ob.is_done(ob.new_state())


# ---------- תשובות ----------

@pytest.mark.parametrize("answer", ["player", "נגן/ית", "נגן", "2", " 2 "])
def test_choice_accepts_value_label_or_number(answer):
    state = ob.new_state()
    state, _ = ob.apply_answer(state, "Eldar")
    state, _ = ob.apply_answer(state, "ldbass37")
    state, error = ob.apply_answer(state, answer)
    assert error is None and state["answers"]["role"] == "player"


def test_invalid_choice_returns_error_and_same_state():
    state, _ = ob.apply_answer(ob.new_state(), "Eldar")
    state, _ = ob.apply_answer(state, "ldbass37")
    same, error = ob.apply_answer(state, "מתופף")
    assert same is state and "לא הבנתי" in error


def test_required_question_cannot_be_skipped():
    state, error = ob.apply_answer(ob.new_state(), "   ")
    assert error == "זו שאלת חובה 🙏" and state["answers"] == {}


@pytest.mark.parametrize("handle, expected", [("@LdBass37", "ldbass37"), ("bason.music", "bason.music")])
def test_handle_is_normalized(handle, expected):
    state, _ = ob.apply_answer(ob.new_state(), "x")
    state, error = ob.apply_answer(state, handle)
    assert error is None and state["answers"]["instagram"] == expected


def test_bad_handle_is_rejected():
    state, _ = ob.apply_answer(ob.new_state(), "x")
    _, error = ob.apply_answer(state, "אלדר בס")
    assert "אנגלית" in error


def test_examples_split_on_blank_lines_and_need_three():
    state = answer_all({**PLAYER})
    assert len(state["answers"]["examples"]) == 3   # כיתוב של שתי שורות נשאר כיתוב אחד
    assert state["answers"]["examples"][1] == "The riff in the bridge.\nSo good."
    partial = ob.new_state()
    for key in ["name", "instagram", "role", "instrument", "genre", "bands", "language"]:
        partial, _ = ob.apply_answer(partial, PLAYER[key])
    _, error = ob.apply_answer(partial, "only one caption")
    assert "לפחות 3" in error


def test_optional_never_can_be_skipped():
    assert answer_all(SINGER)["answers"]["never"] == []


def test_apply_answer_does_not_mutate_state():
    state = ob.new_state()
    ob.apply_answer(state, "Eldar")
    assert state == {"answers": {}}


# ---------- הקונפיג ----------

def test_build_artist_player():
    artist_id, config, profile = ob.build_artist(answer_all(PLAYER))
    assert artist_id == "ldbass37"
    assert config["role"] == "player" and config["instrument"] == "בס"
    assert config["language"] == {"default": "en"}
    assert config["rules"]["banned_phrases"] == ["keep coming back", "epic"]
    assert config["instagram"]["token_env"] == "INSTAGRAM_ACCESS_TOKEN_LDBASS37"
    assert "> The riff in the bridge.\n> So good." in profile


def test_build_artist_singer_has_no_instrument_and_safe_id():
    artist_id, config, _ = ob.build_artist(answer_all(SINGER))
    assert artist_id == "bason_music"   # בלי נקודה: שם תיקייה ומשתנה סביבה
    assert "instrument" not in config and config["language"] == {"default": "he"}


def test_bands_are_context_and_not_post_content():
    # בלי הסייג הזה הכותב עלול להזכיר בפוסט להקות שלא קשורות אליו
    _, config, profile = ob.build_artist(answer_all(PLAYER))
    (line,) = [x for x in profile.splitlines() if "TesseracT, Spiritbox" in x]
    assert "לא תוכן לפוסט" in line
    assert "bands" not in config


def test_dislikes_are_guidance_and_not_banned_phrases():
    # "מטאפורות" זה רעיון. כביטוי אסור בקוד הוא לא היה תופס כלום. פסיק לא שובר משפט
    _, config, profile = ob.build_artist(answer_all(PLAYER))
    never = profile.split("## מה לא\n")[1].splitlines()
    assert never == ["- מטאפורות, גם מוצלחות", "- בקשות לעקוב", "- keep coming back", "- epic"]
    assert config["rules"]["banned_phrases"] == ["keep coming back", "epic"]


def test_skipped_interview_leaves_no_empty_lines_in_the_profile():
    state = answer_all(SINGER)
    assert state["answers"]["bands"] == [] and state["answers"]["dislikes"] == ""
    _, _, profile = ob.build_artist(state)
    assert "להקות" not in profile
    assert profile.endswith("## מה לא\n- (עוד לא הוגדר)\n")


def test_build_before_done_raises():
    with pytest.raises(ob.OnboardingError):
        ob.build_artist(ob.new_state())


# ---------- סוף לסוף: הקונפיג נטען כמו אמן אמיתי ----------

@pytest.fixture
def artists_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(artists, "ARTISTS_DIR", tmp_path)
    artists.load_artist.cache_clear()
    yield tmp_path
    artists.load_artist.cache_clear()


def test_saved_artist_works_with_the_rest_of_the_system(artists_dir):
    artist_id = ob.save_artist(answer_all(SINGER), base_dir=artists_dir)
    loaded = artists.load_artist(artist_id)
    assert loaded["name"] == "אורי"
    assert len(artists.styles_for(artist_id)) == 3          # ברירת המחדל של הסגנונות
    assert artists.language_for(artist_id) == "he"
    assert artists.questions_for(artist_id)["detail"] == artists.DEFAULT_DETAIL_QUESTION


def test_save_never_overwrites_an_existing_artist(artists_dir):
    ob.save_artist(answer_all(SINGER), base_dir=artists_dir)
    with pytest.raises(ob.OnboardingError, match="כבר יש אמן"):
        ob.save_artist(answer_all(SINGER), base_dir=artists_dir)


# ---------- בקשה לתגובות: לפי הכיתובים שהאמן הדביק ----------

def captions_config(*examples):
    state = answer_all(SINGER)
    state = {**state, "answers": {**state["answers"], "examples": list(examples)}}
    return ob.build_artist(state)[1]


@pytest.mark.parametrize("caption", [
    "תכתבו לי אתם עד לאיפה הייתם באים", "ספרו לי בתגובות", "מה דעתכם?", "איזה שיר אתם רוצים לשמוע?",
    "New riff.\nLet me know what you think", "Which one is your favorite?", "Tell me in the comments",
])
def test_one_caption_that_asks_is_enough(caption):
    assert captions_config("יום באולפן.", "שיר חדש.", caption)["ask_for_comments"] is True


@pytest.mark.parametrize("caption", [
    "כתבו את הריף הזה ב-2008", "למה אני עושה את זה לעצמי?", "Why do I do this?",
    "תודה על כל התגובות", "They tell me it is too loud",
])
def test_captions_that_do_not_ask_turn_it_off(caption):
    assert captions_config("יום באולפן.", "שיר חדש.", caption)["ask_for_comments"] is False


@pytest.mark.parametrize("artist_id, asks", [("bason", True), ("synthetic_singer_tg", False)])
def test_real_artists_match_their_captions(artist_id, asks):
    """מה שכתוב בקונפיג מתאים למה שהאונבורדינג היה קובע מהפרופיל שלהם"""
    from core.artists import load_artist
    from core.rules import asks_audience
    artist = load_artist(artist_id)
    assert artist.get("ask_for_comments", True) is asks
    assert asks_audience(artist["profile"].split("## מה לא")[0]) is asks
