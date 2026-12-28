"""הפרומפט לא מבקש מהכותב מה שהכללים של האמן אוסרים.

הבאג מ-28.12: הפרומפט ביקש שגרסה אחת תסתיים בבקשה לתגובות, והכללים של אלדר אוסרים את זה.
המודל הפר כלל כי ביקשנו ממנו, ואז שילמנו על סבב תיקון.
"""
import json

import pytest

import core.artists as artists
from agents.copywriter import system_prompt

ASKS = "מסתיימת בבקשה מהקהל לכתוב בתגובות"
BASON_PHRASE = "תכתבו לי אתם"


@pytest.fixture
def prompt_for(tmp_path, monkeypatch):
    monkeypatch.setattr(artists, "ARTISTS_DIR", tmp_path)

    def build(config):
        folder = tmp_path / "a"
        folder.mkdir()
        (folder / "artist.json").write_text(json.dumps({"name": "A", **config}), encoding="utf-8")
        (folder / "profile.md").write_text("# A", encoding="utf-8")
        return system_prompt("a")

    artists.load_artist.cache_clear()
    system_prompt.cache_clear()
    yield build
    artists.load_artist.cache_clear()
    system_prompt.cache_clear()


def test_default_still_asks_in_one_version(prompt_for):
    prompt = prompt_for({})
    assert ASKS in prompt and BASON_PHRASE in prompt


def test_artist_can_turn_it_off(prompt_for):
    prompt = prompt_for({"ask_for_comments": False})
    assert ASKS not in prompt and BASON_PHRASE not in prompt
    assert "אף גרסה לא מבקשת מהקהל" in prompt


@pytest.mark.parametrize("config", [{}, {"ask_for_comments": False}])
def test_no_placeholder_is_left_in_the_prompt(prompt_for, config):
    prompt = prompt_for(config)
    assert "{" not in prompt and "}" not in prompt


def test_eldar_turned_it_off():
    config = json.loads(open("data/artists/eldar/artist.json", encoding="utf-8").read())
    assert config["ask_for_comments"] is False
