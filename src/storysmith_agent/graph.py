from langgraph.graph import StateGraph, START, END
from storysmith_agent.state import ReelState
from storysmith_agent.nodes import make_brief, make_research ,write_script, record_voice, after_voice, make_storyboard, make_icons, make_video, make_scorecard
from storysmith_agent.models import Script

builder = StateGraph(ReelState)
builder.add_node("Brief", make_brief)
builder.add_node("Research", make_research)
builder.add_node("Script", write_script)
builder.add_node("Voice-over", record_voice)
builder.add_node("Storyboard", make_storyboard)
builder.add_node("Icons", make_icons)
builder.add_node("Render", make_video)
builder.add_node("Scorecard", make_scorecard)

builder.add_edge(START, "Brief")
builder.add_edge("Brief", "Research")
builder.add_edge("Research", "Script")
builder.add_edge("Script", "Voice-over")
builder.add_conditional_edges("Voice-over", after_voice, {"Script": "Script", "Storyboard": "Storyboard"})
builder.add_edge("Storyboard", "Icons")
builder.add_edge("Icons", "Render")
builder.add_edge("Render", "Scorecard")
builder.add_edge("Scorecard", END)

graph = builder.compile()


def run(idea: str) -> Script:
    final_state = graph.invoke({"idea": idea})  # returns a dict of the state's fields
    return final_state["script"]


if __name__ == "__main__":
    run("how diesel engine works ?")