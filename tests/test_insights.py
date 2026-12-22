"""טסטים לחישובים של דף Insights. בלי Streamlit ובלי DB: טבלת הרצות מזויפת.

הרצה:  python -m pytest tests/test_insights.py -v
"""
import json

import pandas as pd
import pytest

from dashboard import queries as q


def run(i, decisions, critic=None):
    """הרצה כמו שהיא שמורה ב-DB: ההחלטה האחרונה בעמודה, וכל ההיסטוריה ב-result_json"""
    history = [{"decision": d} for d in decisions]
    if critic:
        history[0].update(critic_average=critic[0], critic_approved=critic[1])
    return {"run_id": f"r{i}", "started_at": pd.Timestamp("2026-12-01") + pd.Timedelta(hours=i),
            "human_decision": json.dumps(history[-1]), "result_json": json.dumps({"human_history": history})}


def test_first_decision_counts_not_the_final_one():
    # נדחה ואז אושר: לא "אושר בפעם הראשונה". זה ההבדל בין המדד הזה לבין "אושר בסוף"
    runs = pd.DataFrame([run(0, ["rejected", "approved"]), run(1, ["approved"])])
    first = q.first_decisions(runs)
    assert first["first_approved"].tolist() == [False, True]


def test_undecided_and_forgotten_runs_are_left_out():
    forgotten = run(2, ["approved"])
    forgotten["human_decision"] = json.dumps({"decision": "approved", "excluded": True})
    undecided = {"run_id": "r3", "started_at": pd.Timestamp("2026-12-02"),
                 "human_decision": None, "result_json": None}
    runs = pd.DataFrame([run(0, ["approved"]), forgotten, undecided])
    assert q.first_decisions(runs)["run_id"].tolist() == ["r0"]


def test_trend_needs_a_full_window():
    runs = pd.DataFrame([run(i, ["approved" if i % 2 else "rejected"]) for i in range(12)])
    trend = q.approval_over_time(q.first_decisions(runs), window=10)
    assert len(trend) == 3  # רק מההרצה העשירית יש חלון מלא
    assert trend["approval_pct"].iloc[0] == 50


def test_critic_vs_artist_splits_by_the_critics_verdict():
    runs = pd.DataFrame([
        run(0, ["approved"], critic=(4.7, True)),
        run(1, ["rejected"], critic=(4.5, True)),
        run(2, ["approved"], critic=(3.3, False)),
        run(3, ["approved"]),  # הרצה ישנה בלי ציון מבקר: לא נכנסת לכיול
    ])
    table = q.critic_vs_artist(q.first_decisions(runs)).set_index("critic")
    assert table.loc["critic approved", "runs"] == 2
    assert table.loc["critic approved", "artist approved"] == "50%"
    assert table.loc["critic flagged", "artist approved"] == "100%"


def test_cost_per_post_ignores_test_set_and_experiments():
    # הבאג שנמצא בדשבורד: עלות של הרצות Sonnet וסט הבדיקות נספרה כעלות של פוסטים
    runs = pd.DataFrame([run(0, ["approved"])])
    calls = pd.DataFrame({"run_id": ["r0", "r0", "golden-123", None], "cost_usd": [0.002, 0.001, 0.237, 0.001]})
    assert q.pipeline_cost(calls, runs) == pytest.approx(0.003)


def test_old_golden_files_without_a_model_count_as_haiku(tmp_path):
    pd.DataFrame({"case": [1], "style": ["a"], "passed": [True], "problems": [""], "text": [""]}).to_csv(
        tmp_path / "golden_eldar_20261218-1404.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame({"case": [1], "style": ["a"], "passed": [False], "problems": [""], "text": [""],
                  "model": ["claude-sonnet-5-5"], "mode": ["recent"]}).to_csv(
        tmp_path / "golden_eldar_20261222-0855.csv", index=False, encoding="utf-8-sig")
    history = q.golden_history(tmp_path)
    assert history["model"].tolist() == ["haiku-5-5", "sonnet-5-5"]