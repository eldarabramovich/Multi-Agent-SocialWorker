import json
import sys
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from core.logger import new_run_id
from core.utils import output_path
from agents.researcher import get_research, GENRE
from agents.copywriter import write_post, ARTIST_ID
from agents.critic import review

MAX_REVISIONS = 2


class State(TypedDict):
    artist_id: str
    run_id: str
    song: str
    research: dict | None
    drafts: dict | None
    critique: dict | None
    revisions: int
    flagged: bool
    flag_reason: str | None


def format_feedback(critique):
    lines = []
    for v in critique["versions"]:
        status = "עבר" if v["passed"] else "לא עבר"
        lines.append(f"- {v['style']} ({status}, ממוצע {v['average']}): {v['feedback']}")
    lines.append(f"- האשטאגים: {critique['hashtags_feedback']}")
    return "\n".join(lines)


# ---------- התחנות ----------

def research_node(state: State):
    print("[researcher] starting")
    return {"research": get_research(GENRE, run_id=state["run_id"])}


def copywriter_node(state: State):
    if state["critique"] is None:
        print("[copywriter] first draft")
        drafts, _ = write_post(state["song"], run_id=state["run_id"], research=state["research"])
        return {"drafts": drafts}

    revision = state["revisions"] + 1
    print(f"[copywriter] revision {revision} based on critic feedback")
    drafts, _ = write_post(
        state["song"],
        run_id=state["run_id"],
        research=state["research"],
        previous=state["drafts"],
        feedback=format_feedback(state["critique"]),
    )
    return {"drafts": drafts, "revisions": revision}


def critic_node(state: State):
    print("[critic] reviewing")
    if state["drafts"] is None:
        print("[critic] no drafts to review")
        return {"critique": None}
    critique, _ = review(state["song"], state["drafts"], run_id=state["run_id"])
    if critique:
        best = next(v for v in critique["versions"] if v["style"] == critique["best_style"])
        print(f"[critic] best={critique['best_style']} avg={best['average']} approved={critique['approved']}")
    return {"critique": critique}


def flag_node(state: State):
    if state["critique"] is None:
        reason = "critic failed, drafts go to human without a review"
    else:
        reason = f"not approved after {state['revisions']} revisions, best version goes to human"
    print(f"[flag] {reason}")
    return {"flagged": True, "flag_reason": reason}


# ---------- ההחלטה: קוד, לא AI ----------

def route_after_critic(state: State):
    critique = state["critique"]
    if critique is None:
        return "give_up"
    if critique["approved"]:
        return "approved"
    if state["revisions"] < MAX_REVISIONS:
        return "revise"
    return "give_up"


def build_graph():
    graph = StateGraph(State)
    graph.add_node("researcher", research_node)
    graph.add_node("copywriter", copywriter_node)
    graph.add_node("critic", critic_node)
    graph.add_node("flag", flag_node)

    graph.add_edge(START, "researcher")
    graph.add_edge("researcher", "copywriter")
    graph.add_edge("copywriter", "critic")
    graph.add_conditional_edges(
        "critic",
        route_after_critic,
        {"approved": END, "revise": "copywriter", "give_up": "flag"},
    )
    graph.add_edge("flag", END)
    return graph.compile()


if __name__ == "__main__":
    app = build_graph()

    if "--diagram" in sys.argv:
        print(app.get_graph().draw_mermaid())
        sys.exit()

    run_id = new_run_id()
    result = app.invoke(
        {
            "artist_id": ARTIST_ID,
            "run_id": run_id,
            "song": "השיר 'פרגולות' מתוך האלבום החדש. יוצא ביום חמישי.",
            "research": None,
            "drafts": None,
            "critique": None,
            "revisions": 0,
            "flagged": False,
            "flag_reason": None,
        },
        config={"recursion_limit": 15},
    )

    critique = result["critique"]
    print("\n=== Result ===")
    print(f"revisions: {result['revisions']}")
    print(f"flagged: {result['flagged']}")
    if result["flag_reason"]:
        print(f"reason: {result['flag_reason']}")
    if critique:
        print(f"best version: {critique['best_style']}")

    with open(output_path("output.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "drafts": result["drafts"],
                "critique": critique,
                "revisions": result["revisions"],
                "flagged": result["flagged"],
                "flag_reason": result["flag_reason"],
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    print("Saved to outputs/output.json")
    print(f"Trace: python -m scripts.trace {run_id}")