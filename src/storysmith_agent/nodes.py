from storysmith_agent.state import ReelState
from storysmith_agent.agents.brief import execute_brief
from storysmith_agent.agents.writer import execute_writer
from storysmith_agent.agents.research import execute_research

def make_brief(state: ReelState) -> dict:
    return {"brief": execute_brief(state.idea)}


def make_research(state: ReelState) -> dict:
    return {"facts": execute_research(state.brief)}

def write_script(state: ReelState) -> dict:
    return {"script": execute_writer(state.brief, state.facts)}
