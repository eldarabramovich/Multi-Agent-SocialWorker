import json
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from core.logger import new_run_id
from core.utils import output_path
from agents.researcher import get_research, GENRE
from agents.copywriter import write_post, ARTIST_ID


class State(TypedDict):
    artist_id: str
    run_id: str
    song: str
    research: dict | None
    drafts: dict | None


def research_node(state: State):
    print("[researcher] starting")
    research = get_research(GENRE, run_id=state["run_id"])
    return {"research": research}


def copywriter_node(state: State):
    print("[copywriter] starting")
    drafts, cost = write_post(state["song"], run_id=state["run_id"], research=state["research"])
    return {"drafts": drafts}


def build_graph():
    graph = StateGraph(State)
    graph.add_node("researcher", research_node)
    graph.add_node("copywriter", copywriter_node)
    graph.add_edge(START, "researcher")
    graph.add_edge("researcher", "copywriter")
    graph.add_edge("copywriter", END)
    return graph.compile()


if __name__ == "__main__":
    run_id = new_run_id()
    app = build_graph()
    result = app.invoke({
        "artist_id": ARTIST_ID,
        "run_id": run_id,
        "song": "השיר 'פרגולות' מתוך האלבום החדש. יוצא ביום חמישי.",
    })

    if result["drafts"]:
        with open(output_path("output.json"), "w", encoding="utf-8") as f:
            json.dump(result["drafts"], f, ensure_ascii=False, indent=2)
        print("Drafts saved to outputs/output.json")

    print(f"Trace: python -m scripts.trace {run_id}")
