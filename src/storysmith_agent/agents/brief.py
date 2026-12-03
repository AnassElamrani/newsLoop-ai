from storysmith_agent import style
from storysmith_agent.llm import llm
from storysmith_agent.models import Brief

SYSTEM_PROMPT = """You turn a rough video idea into a production brief for a
short vertical explainer reel (30-120 seconds).
Do NOT explain the topic or add facts. Only clarify the request.
If something is not specified, choose a sensible default and list it in `assumptions`.
Keep the language of the user's idea.
THE ANGLE IS A STORY, NOT A TOPIC. A broad idea ("religions across the world", "Africa's economy") must be narrowed
to one angle a viewer can retell in one sentence: a surprise, a tension, a "why", or a claim the reel proves, e.g.
"why the country with the most Muslims is not in the Middle East". Never "an overview" or "a broad look". The
hook_idea sets up that angle, and key_questions all serve it: the reel answers one question well rather than listing
facts about many.
FORMAT FOLLOWS THE IDEA'S WORDING. "news" when the idea names an event or asks for news: a headline, something that
happened or is happening ("Kim visits China", "Algeria closes its airspace"), or words like latest, news, this week,
today, just. "explainer" when the idea names a subject, even a topical one ("algeria borders issues", "Morocco's
World Cup 2030 challenges", "why Kashmir is disputed"): do not turn a subject into news.
NEWS. In the news format, the reel opens on the
latest event (research will find it and its date), then steps back to explain the subject behind it, then comes back
to what the event changes. The angle is the question behind the event, never a recap of the headline. Among the
key_questions: what exactly happened and when; why it happens (the background); what it changes or what comes next;
what is still unknown or disputed."""

PICK_STYLE = """

Pick `style`, the look of the reel, from this list (the description says when it fits):
"""


brief_llm = llm.with_structured_output(Brief)


def execute_brief(idea: str, forced_style: str | None = None, forced_format: str | None = None) -> Brief:
    """`forced_format`: set by code when the source already says what the idea is (a Scout headline is news). The
    model is told before it writes, so the angle and key questions fit; otherwise it decides from the wording."""
    system = SYSTEM_PROMPT + style.prompt_section("brief") + PICK_STYLE + style.menu()   # rules read now
    user = idea
    if forced_format:
        user += f'\n\n(This idea is a {"news headline" if forced_format == "news" else "subject"}: `format` is "{forced_format}".)'
    brief = brief_llm.invoke([("system", system), ("user", user)])
    if forced_style in style.names():   # chosen by the user: wins over the model's pick
        brief.style = forced_style
    if forced_format:                   # known from the source: wins over the model's pick
        brief.format = forced_format

    print("BRIEF :\n")
    print(brief.model_dump_json(indent=2))
    return brief


if __name__ == "__main__":
    execute_brief("how diesel engine works ?")