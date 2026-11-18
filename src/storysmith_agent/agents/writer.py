from storysmith_agent.llm import llm
from storysmith_agent.models import Brief, Script

SYSTEM_PROMPT = """You write the spoken narration for a short vertical explainer reel from the brief.
Split it into beats: the first beat is the hook, the last is the outro; in between come
context, the steps, and one "aha" beat.
Each beat is one idea in 1-2 short sentences.
Length: about 2.5 spoken words per second of the brief's duration_s (60 s = about 150 words).
The hook teases; do not answer it in the first beat.
Write for the ear: no markdown, no parentheses, numbers and units as spoken ("500 degrees").
Narration only: no visuals, no on-screen text, no sources.
If research facts are provided, every factual claim must come from them.
For contested or political topics, stay neutral: attribute claims and give each side's stated position."""

writer_llm = llm.with_structured_output(Script)


def execute_writer(brief: Brief, facts: str | None = None, feedback: str | None = None) -> Script:
    user = brief.model_dump_json(indent=2)
    if facts:
        user += f"\n\nResearch facts (use only these for factual claims):\n{facts}"
    if feedback:
        user += f"\n\nRevision request (your previous script was rejected):\n{feedback}"
    script = writer_llm.invoke([("system", SYSTEM_PROMPT), ("user", user)])

    print("WRITER :\n")
    print(script.model_dump_json(indent=2))
    return script

