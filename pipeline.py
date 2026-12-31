import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command, interrupt

from core.memory import load_memory
from core.logger import new_run_id, start_run, finish_run, save_human_decision, set_run_status
from core.notify import send_alert
from core.utils import output_path
from agents.researcher import get_research
from agents.copywriter import write_post_checked
from core.facts import add_detail
from core.rules import DETAIL_MARK, credit_line
from core.artists import DEFAULT_ARTIST, load_artist
from agents.critic import review

MAX_REVISIONS = 2       # סבבי תיקון אוטומטיים לפי המבקר. אמן יכול לקבוע אחרת: "max_revisions" ב-artist.json
MAX_HUMAN_ROUNDS = 3    # כמה פעמים האדם יכול לדחות ולבקש גרסה חדשה
CHECKPOINT_DB = "data/checkpoints.db"
BUSY_TIMEOUT_MS = 10_000  # הבוט והדשבורד כותבים לאותו קובץ: מי שמגיע שני מחכה, ולא נכשל מיד


class State(TypedDict):
    artist_id: str
    run_id: str
    song: str
    memory: str | None          # מה האמן אישר, ערך ודחה לאחרונה (שלב 5)
    memory_size: int
    research: dict | None
    drafts: dict | None
    critique: dict | None
    revisions: int
    best_scores: list[float]    # הממוצע של הגרסה הטובה ביותר בכל סבב
    best_drafts: dict | None    # הטיוטות מהסבב עם הציון הגבוה ביותר, לא בהכרח האחרון
    best_critique: dict | None
    flagged: bool
    flag_reason: str | None
    # ---- האדם ----
    human_rounds: int           # כמה פעמים האדם ביקש גרסה חדשה (דחה, או השלים פרט שחסר)
    human_feedback: str | None  # סיבת הדחייה שמחכה לקופירייטר
    shown_drafts: dict | None   # הטיוטות שהאדם ראה ודחה
    human_decision: dict | None # ההחלטה האחרונה
    human_history: list[dict]   # כל ההחלטות, לפי הסדר


# ---------- עזרים ----------

def best_version(critique):
    return next(v for v in critique["versions"] if v["style"] == critique["best_style"])


def chosen_version(drafts, critique):
    """הגרסה שמוצגת לאדם: הטובה ביותר לפי המבקר, או הראשונה אם המבקר נכשל"""
    style = critique["best_style"] if critique else drafts["versions"][0]["style"]
    text = next(v["text"] for v in drafts["versions"] if v["style"] == style)
    return style, text


def shown_to_human(state):
    # אחרי שהאדם דחה, הוא צריך לראות את הגרסה החדשה שנכתבה לפי ההערה שלו.
    # אחרת, הוא רואה את הסבב הטוב ביותר של המבקר
    if state["human_rounds"] > 0 or state["best_critique"] is None:
        return state["drafts"], state["critique"]
    return state["best_drafts"], state["best_critique"]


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

def memory_node(state: State):
    # נטען פעם אחת בתחילת ההרצה ונשמר ב-State (וגם ב-checkpoint):
    # ככה אפשר לראות בדיוק איזה זיכרון כל הרצה קיבלה
    memory, size = load_memory(state["artist_id"], song=state["song"])
    print(f"[memory] {size} human decisions loaded")
    return {"memory": memory, "memory_size": size}


def research_node(state: State):
    print("[researcher] starting")
    artist_id = state["artist_id"]
    return {"research": get_research(load_artist(artist_id)["genre"], run_id=state["run_id"], artist_id=artist_id)}


def copywriter_node(state: State):
    # 0. האמן השלים פרט שחסר. הטקסט לא נדחה, אז לא כותבים הכול מהתחלה. הפרט כבר בנושא (human_node)
    if state["human_feedback"] and state["human_decision"]["decision"] == "detail":
        print("[copywriter] adding the detail the artist gave")
        drafts, _ = write_post_checked(
            state["song"],
            run_id=state["run_id"],
            research=state["research"],
            previous=state["shown_drafts"],
            feedback=(f"האמן השלים פרט שהיה חסר: {state['human_feedback']}\n"
                      "הכנס אותו לכל אחת משלוש הגרסאות. אל תוסיף שום פרט אחר."),
            memory=state["memory"],
            artist_id=state["artist_id"],
        )
        return {"drafts": drafts, "human_feedback": None}

    # 1. כתיבה מחדש לפי הערה של האדם
    if state["human_feedback"]:
        print("[copywriter] rewrite based on human feedback")
        # הכותב רואה בדיוק את הגרסה שהאמן ראה ודחה, ולא את שלוש הטיוטות
        rejected_text = state["human_history"][-1].get("original", "")
        feedback = (
            "## הגרסה שהאמן דחה\n" + rejected_text
            + "\n\n## ההערה שלו (חשובה יותר מכל הערה אחרת)\n" + state["human_feedback"]
        )
        song = state["song"]
        if credit_line(song):
            # נושא בלי פרט יוצא שורת קרדיט, אז דחייה רגילה הייתה מחזירה את אותה שורה שוב ושוב.
            # כאן ההערה של האמן היא הפרט: הבוט ביקש ממנו משפט על השיר, והפוסט נבנה סביבו
            song = f"{song}\n{DETAIL_MARK} (בדחייה): {state['human_feedback']}"
        drafts, _ = write_post_checked(
            song,
            run_id=state["run_id"],
            research=state["research"],
            feedback=feedback,
            memory=state["memory"],
            artist_id=state["artist_id"],
            rejected_by_human=True,
        )
        # הנושא נשמר עם הפרט, כדי שגם סבב דחייה נוסף ייכתב סביבו
        return {"drafts": drafts, "human_feedback": None, "song": song}

    # 2. טיוטה ראשונה
    if state["critique"] is None:
        print("[copywriter] first draft")
        drafts, _ = write_post_checked(
            state["song"], run_id=state["run_id"], research=state["research"], memory=state["memory"],
            artist_id=state["artist_id"],
        )
        return {"drafts": drafts}

    # 3. תיקון לפי המבקר
    revision = state["revisions"] + 1
    print(f"[copywriter] revision {revision} based on critic feedback")
    drafts, _ = write_post_checked(
        state["song"],
        run_id=state["run_id"],
        research=state["research"],
        previous=state["drafts"],
        feedback=format_feedback(state["critique"]),
        memory=state["memory"],
        artist_id=state["artist_id"],
    )
    return {"drafts": drafts, "revisions": revision}


def critic_node(state: State):
    print("[critic] reviewing")
    if state["drafts"] is None:
        print("[critic] no drafts to review")
        return {"critique": None}
    # מה שהאמן כתב בדחייה הגיע ממנו: בלי זה המבקר סימן תאריך ומקום שהוא נתן כהמצאה (31.12)
    notes = [d["reason"] for d in state["human_history"] if d["decision"] == "rejected" and d.get("reason")]
    critique, _ = review(state["song"], state["drafts"], run_id=state["run_id"],
                         artist_id=state["artist_id"], memory=state.get("memory"), notes=notes)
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


def human_node(state: State):
    drafts, critique = shown_to_human(state)
    if not drafts:
        print("[human] nothing to show")
        return {"human_decision": None}

    style, text = chosen_version(drafts, critique)
    average = best_version(critique)["average"] if critique else None
    print(f"[human] waiting for a decision on '{style}'")

    # interrupt: הגרף עוצר כאן ושומר את כל ה-State ב-checkpoint.
    # מה שמעבירים ל-interrupt הוא "השאלה" שהאדם רואה.
    # כשממשיכים עם Command(resume=...), הצומת הזה רץ שוב מההתחלה,
    # והפעם interrupt מחזיר את התשובה של האדם במקום לעצור.
    # לכן אסור שיהיו כאן לפני ה-interrupt פעולות עם תופעות לוואי (כמו קריאה למודל או כתיבה ל-DB).
    answer = interrupt({
        "style": style,
        "text": text,
        "hashtags": drafts.get("hashtags", []),
        "average": average,
        "flagged": state["flagged"],
        "flag_reason": state["flag_reason"],
        "human_rounds": state["human_rounds"],
    })

    decision = {
        **answer,
        "style": style,
        "original": text,
        # הציון שהמבקר נתן לגרסה שהאדם ראה: בלי זה אי אפשר לכייל את המבקר מול האדם
        "critic_average": average,
        # מה המבקר עצמו חשב, גם כשהגרף לא פעל לפיו (max_revisions = 0). בשביל הכיול
        "critic_approved": critique["approved"] if critique else None,
        "decided_at": datetime.now().isoformat(timespec="seconds"),
    }
    if decision["decision"] == "approved":
        decision["text"] = text
    # "dismissed": האדם לא בחר באף גרסה (למשל ביקש גרסאות חדשות בדשבורד).
    # ההרצה נסגרת, והזיכרון מתעלם ממנה: זה לא אישור וגם לא דחייה עם סיבה
    print(f"[human] {decision['decision']}")

    update = {"human_decision": decision, "human_history": state["human_history"] + [decision]}
    if decision["decision"] == "rejected":
        update.update({
            "human_feedback": decision["reason"],
            "human_rounds": state["human_rounds"] + 1,
            "shown_drafts": drafts,
        })
    elif decision["decision"] == "detail":
        update.update({
            # בנושא ולא רק כהערה: ככה הפרט נשאר גם אם האמן ידחה שוב
            "song": add_detail(state["song"], decision["detail"], decision["missing"]),
            "human_feedback": decision["detail"],
            "human_rounds": state["human_rounds"] + 1,
            "shown_drafts": drafts,
        })
    return update


# ---------- ההחלטות: קוד, לא AI ----------

def max_revisions(artist_id):
    return load_artist(artist_id).get("max_revisions", MAX_REVISIONS)


def route_after_critic(state: State):
    # אחרי שהאדם דחה, הוא זה שמחליט על הגרסה החדשה. בלי לולאה אוטומטית של המבקר
    if state["human_rounds"] > 0:
        return "human"
    critique = state["critique"]
    if critique is None:
        return "give_up"
    if critique["approved"]:
        return "human"
    limit = max_revisions(state["artist_id"])
    if limit == 0:
        # אמן בלי סבבי שכתוב: המבקר בוחר את הגרסה הטובה ושומר על הכללים, אבל לא מחזיר לכתיבה.
        # אצל eldar הכיול הראה שהסימונים של המבקר לא מנבאים את ההחלטה שלו (scripts/calibrate_critic.py)
        return "human"
    if is_plateau(state["best_scores"]):
        return "give_up"
    if state["revisions"] < limit:
        return "revise"
    return "give_up"


def route_after_human(state: State):
    decision = state["human_decision"]
    if decision and decision["decision"] in ("rejected", "detail") and state["human_rounds"] <= MAX_HUMAN_ROUNDS:
        return "rewrite"
    return "end"


def build_graph(checkpointer=None):
    graph = StateGraph(State)
    graph.add_node("memory", memory_node)
    graph.add_node("researcher", research_node)
    graph.add_node("copywriter", copywriter_node)
    graph.add_node("critic", critic_node)
    graph.add_node("flag", flag_node)
    graph.add_node("human", human_node)

    graph.add_edge(START, "memory")
    graph.add_edge("memory", "researcher")
    graph.add_edge("researcher", "copywriter")
    graph.add_edge("copywriter", "critic")
    graph.add_conditional_edges(
        "critic",
        route_after_critic,
        {"human": "human", "revise": "copywriter", "give_up": "flag"},
    )
    graph.add_edge("flag", "human")
    graph.add_conditional_edges("human", route_after_human, {"rewrite": "copywriter", "end": END})
    return graph.compile(checkpointer=checkpointer)


_graph = None


def open_checkpointer(path):
    """ה-checkpointer על קובץ, במצב DELETE ולא WAL.

    WAL מתאם בין תהליכים דרך זיכרון משותף (קובץ -shm), וזה לא אמין בתיקייה של Windows
    שמשותפת עם Docker. ב-28.12 הקובץ נפגם. setup() מפעיל WAL בעצמו, ולכן הסדר חשוב:
    קודם setup(), ורק אחריו DELETE. setup() לא רץ שוב על אותו saver, אז זה נשאר."""
    conn = sqlite3.connect(path, check_same_thread=False)
    try:
        saver = SqliteSaver(conn)
        saver.setup()
        conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        mode = conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
        if mode != "delete":
            raise sqlite3.OperationalError(f"journal_mode is {mode}")
    except sqlite3.OperationalError as e:
        conn.close()
        raise RuntimeError(f"{path} stays in WAL mode, another process holds it ({e}). "
                           "Stop the bot and the dashboard, then start them again") from e
    return saver


def get_graph():
    # גרף אחד עם checkpointer, שנוצר פעם אחת לכל התוכנית.
    # check_same_thread=False: הבוט מריץ את הגרף מ-threads שונים
    global _graph
    if _graph is None:
        Path("data").mkdir(exist_ok=True)
        _graph = build_graph(checkpointer=open_checkpointer(CHECKPOINT_DB))
    return _graph


def config_for(run_id):
    # thread_id: המפתח של ה-checkpoint. ה-run_id שלנו משמש גם כמזהה של "השיחה" עם הגרף
    return {"configurable": {"thread_id": run_id}, "recursion_limit": 25}


# ---------- הרצה, עצירה והמשך ----------

def make_summary(state):
    drafts, critique = shown_to_human(state)
    return {
        "drafts": drafts,
        "critique": critique,
        "revisions": state["revisions"],
        "memory_size": state.get("memory_size", 0),
        "best_scores": state["best_scores"],
        "flagged": state["flagged"],
        "flag_reason": state["flag_reason"],
        "human_decision": state["human_decision"],
        "human_history": state["human_history"],
    }


def _drive(graph_input, run_id):
    """מריץ את הגרף עד שהוא נגמר או עוצר לאדם, ומחזיר אירוע אחרי כל צומת."""
    graph = get_graph()
    config = config_for(run_id)
    question = None
    try:
        # stream_mode="updates": אחרי כל צומת מקבלים {שם הצומת: העדכון שהוא החזיר}
        for chunk in graph.stream(graph_input, config=config, stream_mode="updates"):
            for node, update in chunk.items():
                if node == "__interrupt__":
                    # הגרף עצר. update הוא רשימה של Interrupt, ובתוכו השאלה ששלחנו ל-interrupt()
                    question = update[0].value
                    continue
                yield node, update
    except (KeyboardInterrupt, GeneratorExit):
        # Ctrl+C בטרמינל, או עצירה מהממשק (רענון הדף סוגר את ה-generator)
        finish_run(run_id, "stopped", flag_reason="stopped by user")
        raise
    except Exception as e:
        # כל קריסה נרשמת בטבלת runs לפני שהיא ממשיכה למעלה
        finish_run(run_id, "error", flag_reason=f"{type(e).__name__}: {e}")
        send_alert(f"Run {run_id} failed: {type(e).__name__}: {e}")
        raise

    # get_state מחזיר את ה-State השמור מה-checkpoint. next לא ריק = הגרף עצר ומחכה
    snapshot = graph.get_state(config)
    state = snapshot.values
    summary = make_summary(state)
    best = best_version(summary["critique"]) if summary["critique"] else None
    cost = finish_run(
        run_id,
        status="flagged" if state["flagged"] else "approved",  # ההכרעה של המבקר
        revisions=state["revisions"],
        best_style=summary["critique"]["best_style"] if summary["critique"] else None,
        best_average=best["average"] if best else None,
        flag_reason=state["flag_reason"],
        result=summary,
    )

    if state["critique"] is None and state["drafts"] is not None:
        # לא קריסה, אבל משהו לא תקין: הטיוטות הגיעו לאדם בלי ביקורת
        send_alert(f"Run {run_id}: critic failed, drafts went to human without a review")

    if snapshot.next:
        yield "waiting", {"run_id": run_id, "question": question, "summary": summary, "total_cost": cost}
    else:
        if state["human_decision"]:
            save_human_decision(run_id, dict(state["human_decision"]))
        yield "done", {"run_id": run_id, "summary": summary, "total_cost": cost}


def stream_pipeline(song, artist_id=DEFAULT_ARTIST):
    """הרצה חדשה. generator: מחזיר כל שלב ברגע שהוא מסתיים"""
    run_id = new_run_id()
    start_run(run_id, artist_id, song)
    yield "start", {"run_id": run_id}
    initial = {
        "artist_id": artist_id,
        "run_id": run_id,
        "song": song,
        "memory": None,
        "memory_size": 0,
        "research": None,
        "drafts": None,
        "critique": None,
        "revisions": 0,
        "best_scores": [],
        "best_drafts": None,
        "best_critique": None,
        "flagged": False,
        "flag_reason": None,
        "human_rounds": 0,
        "human_feedback": None,
        "shown_drafts": None,
        "human_decision": None,
        "human_history": [],
    }
    yield from _drive(initial, run_id)


def pending_question(run_id):
    """השאלה שהרצה מחכה לה, או None אם היא לא מחכה (נגמרה, או רצה לפני שהיה checkpoint)"""
    snapshot = get_graph().get_state(config_for(run_id))
    for task in snapshot.tasks:
        if task.interrupts:
            return task.interrupts[0].value
    return None


def run_song(run_id):
    """הנושא שההרצה רצה עליו, מתוך ה-checkpoint. None אם אין"""
    return get_graph().get_state(config_for(run_id)).values.get("song")


def resume_pipeline(run_id, decision):
    """ממשיך הרצה שעצרה לאדם. decision למשל: {"decision": "rejected", "reason": "..."},
    או {"decision": "detail", "detail": "15.1 בבארבי", "missing": ["date", "venue"]} כשהאמן השלים פרט"""
    if pending_question(run_id) is None:
        raise ValueError(f"run {run_id} is not waiting for a decision")
    set_run_status(run_id, "running")
    # Command(resume=...): הערך הזה הוא מה ש-interrupt() יחזיר בתוך human_node
    yield from _drive(Command(resume=decision), run_id)


def last_event(events):
    """מריץ generator עד הסוף ומחזיר רק את האירוע האחרון (waiting או done)"""
    last = None
    for last in events:
        pass
    return last


def run_pipeline(song, artist_id=DEFAULT_ARTIST):
    # בלי להציג שלבים: מריצים עד שהגרף עוצר לאדם או נגמר
    event, data = last_event(stream_pipeline(song, artist_id))
    return data["run_id"], data["summary"], data["total_cost"]


# ---------- טרמינל ----------

def ask_in_terminal(question):
    print("\n=== Waiting for a decision ===")
    print(f"style: {question['style']}  avg: {question['average']}")
    if question["flag_reason"]:
        print(f"flag: {question['flag_reason']}")
    print("-" * 40)
    print(question["text"])
    print("-" * 40)
    choice = input("[a]pprove / [e]dit / [r]eject / [q]uit and decide later: ").strip().lower()
    if choice == "a":
        return {"decision": "approved"}
    if choice == "e":
        return {"decision": "edited", "text": input("New text (one line): ")}
    if choice == "r":
        return {"decision": "rejected", "reason": input("Reason: ")}
    return None


def decide_loop(run_id, event, data):
    # כל עוד הגרף מחכה, שואלים את האדם וממשיכים
    while event == "waiting":
        decision = ask_in_terminal(data["question"])
        if decision is None:
            print(f"\nRun paused. Continue later with: python -m pipeline --resume {run_id}")
            return
        event, data = last_event(resume_pipeline(run_id, decision))

    summary = data["summary"]
    print("\n=== Result ===")
    print(f"human decision: {summary['human_decision']['decision'] if summary['human_decision'] else None}")
    print(f"human rounds: {len(summary['human_history'])}")
    print(f"total cost: ${data['total_cost']:.4f}")
    with open(output_path("output.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("Saved to outputs/output.json")
    print(f"Trace: python -m scripts.trace {run_id}")


if __name__ == "__main__":
    if "--diagram" in sys.argv:
        print(build_graph().get_graph().draw_mermaid())
        sys.exit()

    if "--resume" in sys.argv:
        run_id = sys.argv[sys.argv.index("--resume") + 1]
        question = pending_question(run_id)
        if question is None:
            sys.exit(f"Run {run_id} is not waiting for a decision")
        decide_loop(run_id, "waiting", {"question": question})
        sys.exit()

    song = "השיר 'פרגולות' מתוך האלבום החדש. יוצא ביום חמישי."
    event, data = last_event(stream_pipeline(song))
    print(f"\nrun_id: {data['run_id']}")
    decide_loop(data["run_id"], event, data)