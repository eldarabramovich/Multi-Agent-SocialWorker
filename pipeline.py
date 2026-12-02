import json
import sys
import time
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from core.logger import new_run_id, start_run, finish_run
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
    best_scores: list[float]   # הממוצע של הגרסה הטובה ביותר בכל סבב
    best_drafts: dict | None    # הטיוטות מהסבב עם הציון הגבוה ביותר, לא בהכרח האחרון
    best_critique: dict | None
    flagged: bool
    flag_reason: str | None


def best_version(critique):
    return next(v for v in critique["versions"] if v["style"] == critique["best_style"])


def format_feedback(critique):
    lines = []
    for v in critique["versions"]:
        status = "עבר" if v["passed"] else "לא עבר"
        lines.append(f"- {v['style']} ({status}, ממוצע {v['average']}): {v['feedback']}")
    lines.append(f"- האשטאגים: {critique['hashtags_feedback']}")
    return "\n".join(lines)


def is_plateau(scores):
    # אם הסבב האחרון לא שיפר את הציון, עוד סבב כנראה לא יעזור
    return len(scores) >= 2 and scores[-1] <= scores[-2]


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
    if critique is None:
        return {"critique": None}
    avg = best_version(critique)["average"]
    print(f"[critic] best={critique['best_style']} avg={avg} approved={critique['approved']}")
    # מחזירים רשימה חדשה ולא משנים את הישנה: צומת מחזיר עדכון, לא נוגע ב-State ישירות
    update = {"critique": critique, "best_scores": state["best_scores"] + [avg]}
    # תיקון יכול גם להחמיר. שומרים בצד את הסבב הטוב ביותר עד עכשיו
    if not state["best_scores"] or avg > max(state["best_scores"]):
        update["best_drafts"] = state["drafts"]
        update["best_critique"] = critique
    return update


def flag_node(state: State):
    scores = state["best_scores"]
    if state["critique"] is None:
        reason = "critic failed, drafts go to human without a review"
    elif is_plateau(scores):
        reason = f"score stopped improving ({scores[-2]} -> {scores[-1]}), best version goes to human"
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
    if is_plateau(state["best_scores"]):
        return "give_up"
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


def stream_pipeline(song, artist_id=ARTIST_ID):
    """מריץ את הגרף ומחזיר אירוע אחרי כל צומת: (שם הצומת, העדכון שלו).
    generator: הקוד שקורא לו מקבל כל שלב ברגע שהוא מסתיים, ולא רק בסוף."""
    app = build_graph()
    run_id = new_run_id()
    start_run(run_id, artist_id, song)
    start = time.time()
    state = {
        "artist_id": artist_id,
        "run_id": run_id,
        "song": song,
        "research": None,
        "drafts": None,
        "critique": None,
        "revisions": 0,
        "best_scores": [],
        "best_drafts": None,
        "best_critique": None,
        "flagged": False,
        "flag_reason": None,
    }
    yield "start", {"run_id": run_id}

    try:
        # stream_mode="updates": אחרי כל צומת מקבלים {שם הצומת: העדכון שהוא החזיר}
        for chunk in app.stream(dict(state), config={"recursion_limit": 15}, stream_mode="updates"):
            for node, update in chunk.items():
                state.update(update or {})
                yield node, update
    except (KeyboardInterrupt, GeneratorExit):
        # Ctrl+C בטרמינל, או עצירה מהממשק (רענון הדף סוגר את ה-generator)
        finish_run(run_id, "stopped", int((time.time() - start) * 1000),
                   flag_reason="stopped by user")
        raise
    except Exception as e:
        # כל קריסה נרשמת בטבלת runs לפני שהיא ממשיכה למעלה
        finish_run(run_id, "error", int((time.time() - start) * 1000),
                   flag_reason=f"{type(e).__name__}: {e}")
        raise

    # לאדם נשלח הסבב עם הציון הגבוה ביותר. אם המבקר נכשל, אין ציונים, אז שולחים את הטיוטה האחרונה
    critique = state["best_critique"]
    drafts = state["best_drafts"] if critique else state["drafts"]
    best = best_version(critique) if critique else None
    summary = {
        "drafts": drafts,
        "critique": critique,
        "revisions": state["revisions"],
        "best_scores": state["best_scores"],
        "flagged": state["flagged"],
        "flag_reason": state["flag_reason"],
    }
    total_cost = finish_run(
        run_id,
        status="flagged" if state["flagged"] else "approved",
        duration_ms=int((time.time() - start) * 1000),
        revisions=state["revisions"],
        best_style=critique["best_style"] if critique else None,
        best_average=best["average"] if best else None,
        flag_reason=state["flag_reason"],
        result=summary,
    )
    yield "done", {"run_id": run_id, "summary": summary, "total_cost": total_cost}


def run_pipeline(song, artist_id=ARTIST_ID):
    # אותה הרצה, בלי להציג שלבים: מחכים לאירוע האחרון ומחזירים את התוצאה
    for event, data in stream_pipeline(song, artist_id):
        if event == "done":
            return data["run_id"], data["summary"], data["total_cost"]


if __name__ == "__main__":
    if "--diagram" in sys.argv:
        print(build_graph().get_graph().draw_mermaid())
        sys.exit()

    song = "השיר 'פרגולות' מתוך האלבום החדש. יוצא ביום חמישי."
    run_id, summary, total_cost = run_pipeline(song)

    print("\n=== Result ===")
    print(f"revisions: {summary['revisions']}")
    print(f"scores: {summary['best_scores']}")
    print(f"flagged: {summary['flagged']}")
    if summary["flag_reason"]:
        print(f"reason: {summary['flag_reason']}")
    if summary["critique"]:
        print(f"best version: {summary['critique']['best_style']}")
    print(f"total cost: ${total_cost:.4f}")

    with open(output_path("output.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("Saved to outputs/output.json")
    print(f"Trace: python -m scripts.trace {run_id}")
    print("All runs: python -m scripts.runs")