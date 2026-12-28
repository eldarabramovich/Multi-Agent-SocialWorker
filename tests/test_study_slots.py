"""מה שיצא ממחקר הכיסוי (docs/coverage_study.md): יוצא בקרוב, שיתוף פעולה, וטקסט על המסך."""
import pytest

from agents.copywriter import build_user_message
from agents.intake import build_topic, type_words, normalize
from core.facts import missing_facts, required_facts
from core.post_types import PostTypeError, _validate, load_catalog, missing_required
from core.rules import HOOK_MARK, artist_words, credit_line, has_detail

COVER = {"song": "Schism", "original_artist": "Tool"}


def cover(**extra):
    return build_topic({"type": "cover", "slots": {**COVER, **extra}}, "ההודעה המקורית",
                       {"role": "player", "instrument": "bass"})


# ---------- יוצא בקרוב: חלק מ-release, לא סוג חדש ----------

def test_release_date_is_optional_but_must_appear_when_known():
    assert missing_required("release", {"title": "Low Tide"}) == []
    topic = build_topic({"type": "release", "slots": {"title": "Low Tide", "date": "ביום שישי"}}, "x")
    assert required_facts(topic) == ["Low Tide", "מתי: ביום שישי"]
    assert missing_facts(required_facts(topic), "Low Tide is coming") == ["מתי: ביום שישי"]


def test_coming_soon_alone_is_not_a_title():
    assert normalize("יוצא בקרוב") in type_words()


def test_must_appear_has_to_be_a_real_slot():
    with pytest.raises(PostTypeError, match="must_appear"):
        _validate("broken", {"label": "x", "required": {"a": "?"}, "must_appear": ["z"]})


# ---------- with: בכל הסוגים ----------

def test_every_type_can_have_a_collaborator():
    for name, spec in load_catalog().items():
        assert "with" in spec["optional"], name


@pytest.mark.parametrize("partner, line", [("Noa Levi", "with Noa Levi"), ("נועה על תופים", "עם נועה על תופים")])
def test_cover_keeps_the_collaborator(partner, line):
    # קאבר לא מעביר את ההודעה המקורית, אז בלי זה השותף נעלם
    topic = cover(**{"with": partner})
    assert line in topic and has_detail(topic)
    assert credit_line(topic) is None


def test_english_collaborator_reads_well_in_the_post():
    assert artist_words(cover(**{"with": "Noa Levi"})) == "Schism by Tool bass cover.\nWith Noa Levi."
    assert artist_words(cover(twist="dropped to B", **{"with": "Noa"})) == (
        "Schism by Tool bass cover.\nDropped to B, with Noa.")


def test_plain_cover_is_still_only_a_credit_line():
    assert credit_line(cover()) == "Schism by Tool bass cover."


# ---------- hook: הטקסט על המסך ----------

@pytest.mark.parametrize("topic", [
    cover(hook="POV: nobody invited the bassist"),
    build_topic({"type": "jam", "slots": {"what": "funk jam", "hook": "when the drummer is late"}}, "funk jam"),
])
def test_hook_goes_to_the_writer_and_is_not_the_caption(topic):
    assert HOOK_MARK in topic and has_detail(topic)
    assert artist_words(topic) is None and credit_line(topic) is None
    assert "אל תחזור" in build_user_message(topic)


def test_no_hook_no_instruction():
    assert "אל תחזור" not in build_user_message(cover(twist="בדרופ C"))


def test_only_playing_videos_have_a_hook():
    assert [n for n, s in load_catalog().items() if "hook" in s["optional"]] == ["cover", "jam"]
