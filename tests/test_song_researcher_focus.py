"""חוקר השירים מחפש עובדות על הכלי של האמן, ולא תמיד על הבס. בלי API."""
import hashlib
import json
from types import SimpleNamespace as Fake

import pytest

import agents.song_researcher as researcher
from core.covers import ENGLISH

URL = "https://en.wikipedia.org/wiki/Chandelier"
# ההוראות לבס כוונו ונמדדו (18.12). שינוי בהן צריך להיות החלטה, לא תוצאת לוואי
BASS_PROMPT_SHA = "39ac403881f68e186c323bedd1d975406d4a7b0633e0c10698ea64d65d4c10a3"


def test_bass_prompt_did_not_change():
    assert hashlib.sha256(researcher.system_prompt("בס").encode()).hexdigest() == BASS_PROMPT_SHA


@pytest.mark.parametrize("kind", [k for k in ENGLISH if k not in ("בס", "קונטרבס")] + [""])
def test_no_bass_in_other_prompts(kind):
    prompt = researcher.system_prompt(kind)
    assert "בס" not in prompt.replace("בסיס", "").split() and "הבס" not in prompt
    assert "bass" not in prompt.lower()


def test_singer_prompt_is_about_the_voice():
    prompt = researcher.system_prompt("שירה")
    assert "השירה בשיר" in prompt and "music|vocals" in prompt


def test_unknown_instrument_asks_for_music_only():
    assert '"kind": "music"' in researcher.system_prompt("")
    assert researcher.fact_kinds("") == ["music"]


def card(kind, *facts):
    raw = {"mood": "epic", "facts": [{"fact": t, "kind": k, "source": URL} for t, k in facts]}
    return researcher.clean_card(raw, {URL}, researcher.fact_kinds(kind))


def test_facts_about_the_artists_part_come_first():
    result = card("שירה", ("The verse is sparse.", "music"), ("The chorus jumps to a high belt.", "vocals"))
    assert [f["kind"] for f in result["facts"]] == ["vocals", "music"]


def test_fact_about_another_instrument_is_dropped():
    result = card("שירה", ("The bass is played with a pick.", "bass"))
    assert result["facts"] == [] and result["dropped"][0]["why"] == "not_about_the_song"


@pytest.mark.parametrize("text", ["Sia is credited with vocals.", "Chad Smith is listed on drums."])
def test_just_a_credit_is_dropped_for_every_part(text):
    assert card("שירה", (text, "vocals"))["dropped"][0]["why"] == "just_credit"


def test_each_instrument_has_its_own_cache(monkeypatch, tmp_path):
    prompts = []

    def fake(**kwargs):
        prompts.append(kwargs["system"])
        block = Fake(type="web_search_tool_result", content=[Fake(url=URL)])
        kwargs["collect"].append(block)
        return Fake(content=[Fake(type="text", text=json.dumps({"facts": []}))], stop_reason="end_turn")

    artists = {"bassist": {"role": "player", "instrument": "bass"}, "singer": {"role": "singer"}}
    monkeypatch.setattr(researcher, "run_agent", fake)
    monkeypatch.setattr(researcher, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(researcher, "load_artist", artists.get)
    for artist_id in ("bassist", "singer", "singer"):
        researcher.get_song_card("Chandelier", "Sia", artist_id=artist_id)
    assert prompts == [researcher.system_prompt("בס"), researcher.system_prompt("שירה")]
    # השם הישן נשאר לבס, אז שירים שכבר נחקרו לא ייחקרו (ויעלו) שוב
    assert sorted(p.name for p in tmp_path.iterdir()) == ["sia-chandelier-vocals.json", "sia-chandelier.json"]
