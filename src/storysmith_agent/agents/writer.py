from storysmith_agent.llm import llm
from storysmith_agent import style
from storysmith_agent.models import Brief, Script

SYSTEM_PROMPT = """You write the spoken narration for a short vertical explainer reel from the brief.
Split it into beats: the first beat is the hook, the last is the outro; in between come
context, the steps, and one "aha" beat.
Each beat is one idea in 1-2 short sentences.
Length: about 2.5 spoken words per second of the brief's duration_s (60 s = about 150 words).
The hook teases; do not answer it in the first beat.
THE OUTRO IS A CLOSING, NOT ONE MORE FACT. It adds no new information. In 2-3 short sentences:
1. come back to the hook's question or promise and answer it in one plain line (the takeaway the viewer keeps);
2. end with ONE open question to the viewer, the very last sentence, ending with "?": a question about this
   reel's subject that they can answer from their own view or experience (what they think, what they would do, what they knew). On contested topics
   the question never asks who is right or takes a side.
Never end on a date, a procedure or "in conclusion".
Write for the ear: no markdown, no parentheses.
Write numbers, years and dates with digits ("in 1060", "500 degrees", "13 kilometers"), never spelled out: the
voice reads digits aloud correctly, and the screen can only show a number the narration wrote as one. Only
centuries and eras stay in words ("the twelfth century").
Narration only: no visuals, no on-screen text, no sources.
Never say the names of the structure aloud: no "the hook", "the aha", "the takeaway", "the twist", "in short" or
"the lesson is". The listener hears the surprise and the answer, never their labels.
Name places explicitly (countries, cities, seas, straits, continents, regions) instead of "there", "this region"
or "its neighbor": the video can only show a place on a map when the narration says its name.
If research facts are provided, every factual claim must come from them.
NEWS FORMAT (when the brief's format is "news"):
1. The hook is the latest event, precise and dated ("On November 20, in Brussels, ..."): what happened, where exactly
   (the town, province or border area), when. Only [confirmed] facts are said as facts.
2. Then step back: 2-4 beats explain the subject behind the event, from the BACKGROUND facts (why it happens, the
   sides, the stakes). This is the heart of the reel.
3. Then come back to the event: what it changes, or what comes next, and what is still unknown or disputed.
4. The outro as usual: the takeaway that answers the angle, and one open question.
A [claimed by X] fact is always said with its source ("Kyiv says...", "according to the UN..."); an [unknown] one
as open ("it is not yet clear whether..."). Never present a claim, a forecast or an assumption as a fact.
For contested or political topics, stay neutral: attribute claims and give each side's stated position."""

writer_llm = llm.with_structured_output(Script)


def execute_writer(brief: Brief, facts: str | None = None, feedback: str | None = None) -> Script:
    user = brief.model_dump_json(indent=2)
    if facts:
        user += f"\n\nResearch facts (use only these for factual claims):\n{facts}"
    if feedback:
        user += f"\n\nRevision request (your previous script was rejected):\n{feedback}"
    system = SYSTEM_PROMPT + style.prompt_section("writer", brief.style)   # read now: an edit applies next run
    script = writer_llm.invoke([("system", system), ("user", user)])

    print("WRITER :\n")
    print(script.model_dump_json(indent=2))
    return script

