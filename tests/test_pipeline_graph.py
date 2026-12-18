"""Integration tests לגרף: memory -> researcher -> copywriter -> critic -> human, ובחזרה אחרי דחייה.

ההבדל מ-unit test: כאן לא בודקים פונקציה אחת, אלא שהחלקים עובדים ביחד:
הניתוב בין הצמתים, העצירה לאדם (interrupt), וההמשך אחרי ההחלטה שלו (Command(resume=...)).

כל הסוכנים מזויפים (mock): בלי מודל, בלי רשת, בלי DB אמיתי.
ה-checkpoint נשמר בזיכרון (InMemorySaver) ולא ב-data/checkpoints.db.

הרצה:  python -m pytest tests/test_pipeline_graph.py -v
"""
import pytest
from langgraph.types import Command

try:
    from langgraph.checkpoint.memory import InMemorySaver
except ImportError:  # גרסאות ישנות של langgraph
    from langgraph.checkpoint.memory import MemorySaver as InMemorySaver

import pipeline
from core.rules import DETAIL_MARK

BARE = "קאבר בס ל-Pull Me Under של Dream Theater"
STYLES = ["identity", "contrast", "signature"]


def drafts(text="Pull Me Under by Dream Theater, bass cover."):
    return {"versions": [{"style": s, "text": f"{text} ({s})"} for s in STYLES],
            "hashtags": ["#basscover"]}


def critique(approved=True, average=4.5):
    return {
        "approved": approved,
        "best_style": "identity",
        "versions": [{"style": s, "average": average, "passed": approved, "feedback": "ok"} for s in STYLES],
        "hashtags_feedback": "ok",
    }


@pytest.fixture
def graph(monkeypatch):
    """הגרף האמיתי, עם סוכנים מזויפים. מחזיר את הגרף ואת רשימת הנושאים שהקופירייטר קיבל (spy)"""
    songs_seen = []

    def fake_writer(song, **kwargs):
        songs_seen.append(song)
        return drafts(), 0.0

    monkeypatch.setattr(pipeline, "load_memory", lambda artist_id, song=None: ("", 0))
    monkeypatch.setattr(pipeline, "get_research", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "load_artist", lambda artist_id: {"genre": "metal", "max_revisions": 0})
    monkeypatch.setattr(pipeline, "write_post_checked", fake_writer)
    monkeypatch.setattr(pipeline, "review", lambda *a, **k: (critique(), 0.0))

    g = pipeline.build_graph(checkpointer=InMemorySaver())
    g.songs_seen = songs_seen
    return g


def start(graph, song=BARE, run_id="test-run"):
    config = {"configurable": {"thread_id": run_id}}
    initial = {
        "artist_id": "eldar", "run_id": run_id, "song": song,
        "memory": None, "memory_size": 0, "research": None, "drafts": None, "critique": None,
        "revisions": 0, "best_scores": [], "best_drafts": None, "best_critique": None,
        "flagged": False, "flag_reason": None, "human_rounds": 0, "human_feedback": None,
        "shown_drafts": None, "human_decision": None, "human_history": [],
    }
    graph.invoke(initial, config)
    return config


def waiting_for_human(graph, config):
    """next לא ריק = הגרף עצר ב-interrupt ומחכה להחלטה"""
    return graph.get_state(config).next == ("human",)


# ---------- הטסטים ----------

def test_run_stops_and_waits_for_the_human(graph):
    config = start(graph)
    assert waiting_for_human(graph, config)
    assert len(graph.songs_seen) == 1  # טיוטה ראשונה אחת, בלי סבבי מבקר (max_revisions = 0)


def test_approval_ends_the_run(graph):
    config = start(graph)
    graph.invoke(Command(resume={"decision": "approved"}), config)

    state = graph.get_state(config)
    assert state.next == ()  # הגרף הסתיים
    assert state.values["human_decision"]["decision"] == "approved"
    # הכיול צריך את מה שהמבקר חשב על הגרסה שהאדם ראה
    assert state.values["human_decision"]["critic_average"] == 4.5


def test_rejection_rewrites_and_asks_again(graph):
    config = start(graph)
    graph.invoke(Command(resume={"decision": "rejected", "reason": "too generic"}), config)

    assert waiting_for_human(graph, config)  # חזר לאדם עם גרסה חדשה, לא נגמר
    assert graph.get_state(config).values["human_rounds"] == 1
    assert len(graph.songs_seen) == 2


def test_rejecting_a_credit_line_turns_the_reason_into_the_artists_detail(graph):
    # הבאג מהיום, הפעם דרך הגרף המלא: דחייה של שורת קרדיט החזירה את אותה שורה שוב ושוב
    config = start(graph, song=BARE)
    graph.invoke(Command(resume={"decision": "rejected", "reason": "the intro riff is crushing"}), config)

    rewrite_song = graph.songs_seen[-1]
    assert DETAIL_MARK in rewrite_song
    assert "the intro riff is crushing" in rewrite_song
    # הפרט נשמר ב-State, כדי שגם דחייה נוספת תיכתב סביבו
    assert graph.get_state(config).values["song"] == rewrite_song


def test_too_many_rejections_close_the_run(graph):
    config = start(graph)
    for i in range(pipeline.MAX_HUMAN_ROUNDS + 1):
        graph.invoke(Command(resume={"decision": "rejected", "reason": f"no {i}"}), config)

    state = graph.get_state(config)
    assert state.next == ()  # נסגר, לא ממשיך לכתוב לנצח
    assert state.values["human_rounds"] == pipeline.MAX_HUMAN_ROUNDS + 1
    # טיוטה ראשונה + כתיבה מחדש אחרי כל דחייה מותרת. הדחייה האחרונה לא כותבת
    assert len(graph.songs_seen) == 1 + pipeline.MAX_HUMAN_ROUNDS