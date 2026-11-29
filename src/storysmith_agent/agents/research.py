"""Research agent: an LLM with a web search tool, so facts are current and sourced.

Uses OpenAI's built-in `web_search` tool through the Responses API: the model decides
what to search, reads the results, and writes the facts. The tool loop runs on
OpenAI's side, so this is a single call from our code.
"""

import os
from datetime import date

from dotenv import load_dotenv
from openai import OpenAI

from storysmith_agent import style
from storysmith_agent.models import Brief

load_dotenv()
client = OpenAI()

INSTRUCTIONS = """You research facts for a short explainer video. Use web search.
Return 12-18 concise, verifiable facts that answer the brief's key questions,
including the most recent developments as of today's date.
Format: one fact per line, exactly: - <fact> (<date or period>) [<source url>]
Only include facts supported by pages found in your searches.
For contested or political topics: attribute claims ("according to ..."),
include each side's stated position, and avoid loaded wording.

When the brief's format is "news", return two sections, in this order:
LATEST EVENT: 4-7 facts on the most recent event about the subject: exactly what happened, where (the town,
province or border area, not only the country), when (the exact date), who acted, the numbers. Start each with one
tag: [confirmed] when independent reliable sources (wire agencies, official records, several outlets) agree;
[claimed by <who>] when it rests on one side or one source; [unknown] for what is not yet known or disputed (say
what). Casualty figures and accusations are never [confirmed] on one side's word.
BACKGROUND: 8-12 facts that explain the subject behind the event: why it happens, its causes and its history in
brief, the sides and what each wants, the stakes, the places. Undated or older facts belong here."""


def execute_research(brief: Brief) -> str:
    response = client.responses.create(
        model=os.environ["OPENAI_MODEL"],
        tools=[{"type": "web_search"}],
        instructions=INSTRUCTIONS + style.prompt_section("research", brief.style),   # rules read now
        input=f"Today's date: {date.today().isoformat()}\n\nBrief:\n{brief.model_dump_json(indent=2)}",
    )
    print("RESEARCH :\n")
    print(response.output_text)
    return response.output_text
