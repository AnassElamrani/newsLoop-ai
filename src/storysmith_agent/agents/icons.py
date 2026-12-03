"""Icons agent: makes sure every icon the storyboard asks for exists in the library (data/icons/).

An icon already in the library is reused as is. A missing one is drawn by the LLM as an SVG following icons.SPEC,
checked in plain Python (icons.problems), and sent back once with what is wrong. If it still fails, the reel goes
on without that icon: the map shows the place and its words without the picture.
"""

from pydantic import BaseModel, Field

from storysmith_agent import icons
from storysmith_agent.llm import llm
from storysmith_agent.models import Storyboard

MAX_NEW = 6          # icons drawn per reel at most (each is one or two LLM calls)
TRIES = 2

SYSTEM_PROMPT = f"""You draw icons for map explainer reels: small flat pictograms shown on a map next to a place,
while the narrator says what the place has or does (oil, phosphate, a port, a dam, an army...).

First choose the picture. Many things have no shape of their own: show what people recognize them by.
- a raw material: how it is extracted or used (phosphate: a mound of ore with a mining truck, or a fertilizer
  sack with a sprout; oil: a pump jack or a barrel with a drop; natural gas: a flame or a pipeline with a valve)
- an activity or an institution: its most typical object (trade: a container ship; an army: a tank)
Never use letters, numbers, flags or logos to say what it is.

Then draw it as an SVG that follows this spec exactly:
{icons.SPEC}

Give the icon a short name (1-3 words), the tags it should be found by (the thing itself, its plural, synonyms,
closely related words a narrator might say), and one sentence describing the picture."""


class IconDraft(BaseModel):
    name: str = Field(description="1-3 words, what the icon stands for, e.g. 'phosphate'")
    idea: str = Field(description="One sentence: what the picture shows")
    tags: list[str] = Field(description="3-8 words or short phrases a narrator might use for it")
    svg: str = Field(description="The whole SVG, one <svg> element following the spec")


draw_llm = llm.with_structured_output(IconDraft)


def execute_icons(storyboard: Storyboard) -> dict[str, str]:
    """{thing: icon file} for every icon of the storyboard that exists or could be drawn."""
    wanted = list(dict.fromkeys(ic.thing for sc in storyboard.scenes if sc.visual.kind == "map"
                                for ic in sc.visual.icons))
    found, drawn_now = {}, 0
    for thing in wanted:
        path = icons.find(thing)
        if path is None and drawn_now < MAX_NEW:
            path = draw(thing)
            drawn_now += 1
        if path is not None:
            found[thing] = path.name
        print(f"ICON : {thing!r} -> {path.name if path else 'none'}")
    return found


def draw(thing: str):
    messages = [("system", SYSTEM_PROMPT), ("user", f"Draw the icon for: {thing}")]
    for attempt in range(TRIES):
        draft = draw_llm.invoke(messages)
        issues = icons.problems(draft.svg)
        if not issues:
            return icons.add(draft.svg, draft.name, [thing, *draft.tags], draft.idea, source="generated")
        print(f"ICON : {thing!r} attempt {attempt + 1} rejected: {'; '.join(issues)}")
        messages += [("assistant", draft.model_dump_json()),
                     ("user", "This icon breaks the spec:\n- " + "\n- ".join(issues) + "\nDraw it again, fixed.")]
    return None
