"""Research agent: an LLM with a web search tool, so facts are current and sourced.

Uses OpenAI's built-in `web_search` tool through the Responses API: the model decides
what to search, reads the results, and writes the facts. The tool loop runs on
OpenAI's side, so this is a single call from our code.
"""

import os
from datetime import date

from dotenv import load_dotenv
from openai import OpenAI

from storysmith_agent.models import Brief

load_dotenv()
client = OpenAI()

INSTRUCTIONS = """You research facts for a short explainer video. Use web search.
Return 12-18 concise, verifiable facts that answer the brief's key questions,
including the most recent developments as of today's date.
Format: one fact per line, exactly: - <fact> (<date or period>) [<source url>]
Only include facts supported by pages found in your searches.
For contested or political topics: attribute claims ("according to ..."),
include each side's stated position, and avoid loaded wording."""


def execute_research(brief: Brief) -> str:
    response = client.responses.create(
        model=os.environ["OPENAI_MODEL"],
        tools=[{"type": "web_search"}],
        instructions=INSTRUCTIONS,
        input=f"Today's date: {date.today().isoformat()}\n\nBrief:\n{brief.model_dump_json(indent=2)}",
    )
    print("RESEARCH :\n")
    print(response.output_text)
    return response.output_text
