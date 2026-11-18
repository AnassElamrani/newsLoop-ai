from langgraph.graph import StateGraph, START, END
from storysmith_agent.state import ReelState
from storysmith_agent.nodes import make_brief, make_research ,write_script
from storysmith_agent.models import Script

builder = StateGraph(ReelState)
builder.add_node("Brief", make_brief)
builder.add_node("Research", make_research)
builder.add_node("Script", write_script)

builder.add_edge(START, "Brief")
builder.add_edge("Brief", "Research")
builder.add_edge("Research", "Script")
builder.add_edge("Script", END)

graph = builder.compile()


def run(idea: str) -> Script:
    final_state = graph.invoke({"idea": idea})  # returns a dict of the state's fields
    return final_state["script"]


if __name__ == "__main__":
    run("how diesel engine works ?")