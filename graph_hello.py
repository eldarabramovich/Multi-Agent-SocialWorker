from typing import TypedDict
from langgraph.graph import StateGraph, START, END


class State(TypedDict):
    song: str
    research: str
    draft: str


def researcher(state: State):
    print(f"researcher: got song = {state['song']}")
    return {"research": "short live clips work well"}


def copywriter(state: State):
    print(f"copywriter: read research = {state['research']}")
    return {"draft": f"Post about {state['song']}, using: {state['research']}"}




graph = StateGraph(State)
graph.add_node("researcher", researcher)
graph.add_node("copywriter", copywriter)


graph.add_edge(START, "researcher")
graph.add_edge("researcher", "copywriter")
graph.add_edge("copywriter", END)

app = graph.compile()

result = app.invoke({"song": "Pergolot"})
print("\nFinal state:")
print(result)

print("\nGraph diagram:")
print(app.get_graph().draw_mermaid())