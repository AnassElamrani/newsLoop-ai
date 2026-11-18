from storysmith_agent.llm import llm
from storysmith_agent.models import Brief

SYSTEM_PROMPT = """You turn a rough video idea into a production brief for a
short vertical explainer reel (30-120 seconds).
Do NOT explain the topic or add facts. Only clarify the request.
If something is not specified, choose a sensible default and list it in `assumptions`.
Keep the language of the user's idea."""


brief_llm = llm.with_structured_output(Brief)


def execute_brief(idea: str) -> Brief:
    brief = brief_llm.invoke([("system", SYSTEM_PROMPT), ("user", idea)])

    print("BRIEF :\n")
    print(brief.model_dump_json(indent=2))
    return brief


if __name__ == "__main__":
    execute_brief("how diesel engine works ?")