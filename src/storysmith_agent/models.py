from datetime import datetime
from typing import Annotated, Literal, Union

from pydantic import AfterValidator, BaseModel, Field, WithJsonSchema

from storysmith_agent import style


def one_of(kind: str, names: list[str]):
    """A name that must be one of `names` (the files in styles/ or themes/), checked when the model is built."""
    def check(value: str) -> str:
        if value not in names:
            raise ValueError(f"unknown {kind} {value!r}: use one of {', '.join(names)}")
        return value
    return check


# A plain str for type checkers (the names are only known at run time, from the files); Pydantic checks the name, and
# the JSON schema lists the choices (a front end builds its picker from it, the brief LLM picks from it).
StyleName = Annotated[str, AfterValidator(one_of("style", style.names())),
                      WithJsonSchema({"type": "string", "enum": style.names()})]
ThemeName = Annotated[str, AfterValidator(one_of("theme", style.theme_names())),
                      WithJsonSchema({"type": "string", "enum": style.theme_names()})]


# ---------- scout: news items, how the LLM scored them, and the ranked proposals ----------

class NewsItem(BaseModel):
    """One item from a news feed, copied as the feed gives it: the LLM never changes it."""
    id: str
    source: str
    title: str
    summary: str
    link: str
    published: datetime


class Subject(BaseModel):
    id: str = Field(description="the id of the news item, copied exactly, e.g. bbc-3")
    title: str = Field(description="the news title")
    theme_fit: int = Field(ge=1, le=5, description="how well it fits our theme, using the scale in the instructions")
    importance: int = Field(ge=1, le=5, description="how much it matters, using the scale in the instructions")
    has_background: int = Field(ge=1, le=5, description="how much of a story there is behind it to explain, using the scale in the instructions")
    places: list[str] = Field(description="countries, regions, cities, seas or straits the story happens in, by their common English name")
    reason: str = Field(description="one sentence on why this would or would not make a good reel")


class Proposal(BaseModel):
    """One ranked suggestion: the feed item, the LLM's scores for it, and the overall score computed in code."""
    score: float
    subject: Subject
    item: NewsItem


class Brief(BaseModel):
    original_idea: str = Field(description="The user's idea, unchanged")
    topic: str
    format: Literal["news", "explainer"] = Field(description="news: the idea names an event or asks for news (a "
                                                         "headline, something that happened, 'latest', 'this week'); "
                                                         "the reel starts from that event and explains the subject "
                                                         "behind it. explainer: the idea names a subject, however "
                                                         "topical")
    angle: str = Field(description="The one story the reel tells, retellable in a sentence: a surprise, a tension, "
                                   "a 'why', or a claim it proves. Never 'an overview'. For news: the question "
                                   "behind the latest event (why it happens, what is at stake), not the headline")
    audience: str = Field(description='e.g. "curious beginner"')
    tone: str = Field(description='e.g. "energetic, simple"')
    duration_s: int = Field(description="Target length in seconds, 30-120")
    language: str = Field(description="Language of the idea, e.g. en, fr")
    hook_idea: str = Field(description="A surprising angle for the first seconds")
    key_questions: list[str] = Field(description="3-5 questions the reel must answer")
    out_of_scope: list[str] = Field(description="Related subtopics to leave out")
    assumptions: list[str] = Field(description="Details you filled in because the idea did not specify them")
    style: StyleName = Field(description="The visual style preset that fits the idea best")


class Beat(BaseModel):
    id: int
    role: Literal["hook", "context", "step", "aha", "outro"]
    text: str = Field(description="1-2 spoken sentences, exactly as the narrator says them")


class Script(BaseModel):
    title: str = Field(description="Short title for the reel, max 60 characters")
    beats: list[Beat] = Field(description="5-9 beats in speaking order")


# ---------- storyboard: what is shown on screen for each beat ----------
# Every label must be copied word for word from its beat's text, so the viewer only reads what they hear.
class TextCard(BaseModel):
    kind: Literal["text_card"]
    text: str = Field(description="2-8 words copied EXACTLY from the beat's text, the key statement")
    highlight: list[str] = Field(description="0-2 single words from `text` to color")


class Steps(BaseModel):
    kind: Literal["steps"]
    steps: list[str] = Field(description="2-4 short phrases (1-5 words each), each copied EXACTLY from the beat's "
                                         "text, in the order they are spoken")


class Compare(BaseModel):
    kind: Literal["compare"]
    left_title: str = Field(description="1-3 words copied EXACTLY from the beat's text")
    left: list[str] = Field(description="1-3 phrases (1-5 words) copied EXACTLY from the beat's text")
    right_title: str = Field(description="1-3 words copied EXACTLY from the beat's text")
    right: list[str] = Field(description="1-3 phrases (1-5 words) copied EXACTLY from the beat's text")


class BigNumber(BaseModel):
    kind: Literal["big_number"]
    value: str = Field(description="The number exactly as written in the beat's text, e.g. 500 or 1.5 or three")
    label: str = Field(description="1-6 words copied EXACTLY from the beat's text that say what the number counts")


class CauseEffect(BaseModel):
    kind: Literal["cause_effect"]
    cause: str = Field(description="1-6 words copied EXACTLY from the beat's text: what happens first")
    effect: str = Field(description="1-6 words copied EXACTLY from the beat's text: what it leads to")


class TimelineEvent(BaseModel):
    date: str = Field(description="A year, date or period copied EXACTLY from the beat's text, e.g. 1886")
    label: str = Field(description="1-5 words copied EXACTLY from the beat's text: what happened then")


class Timeline(BaseModel):
    kind: Literal["timeline"]
    events: list[TimelineEvent] = Field(description="2-4 events in the order they are spoken")


class Cycle(BaseModel):
    kind: Literal["cycle"]
    stages: list[str] = Field(description="3-4 short phrases (1-4 words) copied EXACTLY from the beat's text, "
                                          "the stages of a process that repeats, in order")


class Definition(BaseModel):
    kind: Literal["definition"]
    term: str = Field(description="1-3 words copied EXACTLY from the beat's text: the word being introduced")
    meaning: str = Field(description="2-10 words copied EXACTLY from the beat's text that explain the term")


class Quote(BaseModel):
    kind: Literal["quote"]
    speaker: str = Field(description="1-5 words copied EXACTLY from the beat's text: the person or body who said it")
    quote: str = Field(description="3-16 words copied EXACTLY from the beat's text: what they said or wrote")


class Document(BaseModel):
    kind: Literal["document"]
    name: str = Field(description="1-6 words copied EXACTLY from the beat's text: the agreement, treaty, law, "
                                  "resolution or report")
    points: list[str] = Field(description="1-3 phrases (2-8 words each) copied EXACTLY from the beat's text: what "
                                          "the document does or says, in the order spoken")


class Reaction(BaseModel):
    actor: str = Field(description="1-4 words copied EXACTLY from the beat's text: a country, city, leader or body")
    reaction: str = Field(description="1-4 words copied EXACTLY from the beat's text: how it responded "
                                      "(welcomed it, condemned, called for talks)")


class Reactions(BaseModel):
    kind: Literal["reactions"]
    topic: str = Field(description="0-5 words copied EXACTLY from the beat's text: what they react to; empty if "
                                   "the beat does not name it")
    reactions: list[Reaction] = Field(description="2-4 actors, in the order spoken")


class Change(BaseModel):
    kind: Literal["change"]
    label: str = Field(description="1-6 words copied EXACTLY from the beat's text: what changed (oil exports, "
                                   "its share of the vote)")
    before: str = Field(description="The earlier value with digits, copied EXACTLY from the beat's text (40%, 1.2 "
                                    "million)")
    after: str = Field(description="The later value with digits, copied EXACTLY from the beat's text")
    direction: Literal["up", "down"] = Field(description="up when the later value is bigger, down when smaller")


class ClaimCheck(BaseModel):
    kind: Literal["claim_check"]
    claimed_by: str = Field(description="0-4 words copied EXACTLY from the beat's text: who makes the claim; empty "
                                        "if not said")
    claim: str = Field(description="3-12 words copied EXACTLY from the beat's text: the claim")
    countered_by: str = Field(description="0-4 words copied EXACTLY from the beat's text: who or what contradicts "
                                          "it; empty if not said")
    counter: str = Field(description="3-12 words copied EXACTLY from the beat's text: what contradicts the claim")


class RankItem(BaseModel):
    name: str = Field(description="1-4 words copied EXACTLY from the beat's text")
    value: str = Field(description="Its number with digits, copied EXACTLY from the beat's text; empty if not said")


class Ranking(BaseModel):
    kind: Literal["ranking"]
    title: str = Field(description="1-6 words copied EXACTLY from the beat's text: what is ranked (the largest "
                                   "buyers of Russian gas)")
    items: list[RankItem] = Field(description="2-5 items, from first to last as the beat ranks them")


class MapRoute(BaseModel):
    origin: str = Field(description="Place name copied EXACTLY from the beat's text: where it starts")
    destination: str = Field(description="Place name copied EXACTLY from the beat's text: where it goes")
    style: Literal["arrow", "flow", "cut"] = Field(description="arrow: one movement drawn once (a trip, an export). "
                                                               "flow: something that keeps moving (water through a "
                                                               "strait, trade, migration, places converging on the "
                                                               "subject). cut: a tie between the two that is broken "
                                                               "(relations cut, a link severed): the line snaps")


class MapMeasure(BaseModel):
    start: str = Field(description="Place name copied EXACTLY from the beat's text, on one side of the gap")
    end: str = Field(description="Place name copied EXACTLY from the beat's text, on the other side")
    label: str = Field(description="The size copied EXACTLY from the beat's text, e.g. '13 kilometers' or "
                                   "'thirteen kilometers'; empty if the beat gives no size")


class MapBorder(BaseModel):
    a: str = Field(description="Country name copied EXACTLY from the narration, on one side of the border")
    b: str = Field(description="Country name copied EXACTLY from the narration, on the other side")


class MapTag(BaseModel):
    place: str = Field(description="Place name copied EXACTLY from the narration: where the stamp is pinned. The most precise place the narration "
                                   "names for it (the town, province or border), never its country when it says where")
    text: str = Field(description="1-5 words copied EXACTLY from the beat's text: a status or fact about that place, "
                                  "never a date (the date line at the top shows dates), e.g. 'border closed' or "
                                  "'non-self-governing territory'")


class MapActor(BaseModel):
    name: str = Field(description="A group that is not a place (a movement, an organization, a government body), "
                                  "copied EXACTLY from the beat's text")
    place: str = Field(description="The place where it is based or acts, copied EXACTLY from the narration")


class MapEvent(BaseModel):
    place: str = Field(description="Place name copied EXACTLY from the narration: where it happened. The most precise place the narration "
                                   "names for it (the town, province or border), never its country when it says where")
    date: str = Field(description="The year or date copied EXACTLY from the beat's text, e.g. 1912")
    label: str = Field(description="1-4 words copied EXACTLY from the beat's text: what happened there")


class MapStat(BaseModel):
    place: str = Field(description="Place name copied EXACTLY from the narration: what the number is about")
    value: str = Field(description="The number with digits, copied EXACTLY from the beat's text, e.g. 40% or 1,200")
    label: str = Field(description="1-3 words copied EXACTLY from the beat's text: what the number counts, e.g. "
                                   "'of the world's oil'")


class MapIcon(BaseModel):
    place: str = Field(description="Place name copied EXACTLY from the narration: where the icon is pinned. The most precise place the narration "
                                   "names for it (the town, province or border), never its country when it says where")
    thing: str = Field(description="1-3 words copied EXACTLY from the beat's text naming the thing the place has, "
                                   "makes or holds, e.g. 'phosphate', 'oil', 'natural gas', 'ports'")


class MapScene(BaseModel):
    kind: Literal["map"]
    places: list[str] = Field(description="1-6 place names copied EXACTLY from the beat's text, in the order they "
                                          "are spoken: countries, cities, seas, oceans, straits, continents, deserts, "
                                          "mountain ranges, regions, provinces or states inside a country (an oblast, a "
                                          "governorate, 'the Donetsk region'), a border between two countries ('the "
                                          "border between Sudan and Chad'), or 'world' / 'globe' for the whole Earth")
    routes: list[MapRoute] = Field(description="0-3 movements between two of the places; empty when nothing moves")
    trace: list[str] = Field(description="0-2 places (copied EXACTLY) whose outline is drawn as the narrator "
                                         "follows it ('trace the coast', 'along the border'); usually empty")
    measure: list[MapMeasure] = Field(description="0-1 measuring line across the gap between two places, when the "
                                                  "beat gives a distance or a width; usually empty")
    borders: list[MapBorder] = Field(description="0-1 land border between two countries that the beat talks about "
                                                 "(closed, crossed, disputed): it glows as it is said")
    tags: list[MapTag] = Field(description="0-2 stamps pinned to a place: a status or fact the beat states about it")
    actors: list[MapActor] = Field(description="0-3 groups that are not places but act in this beat, pinned where "
                                               "they are based or act")
    events: list[MapEvent] = Field(description="0-2 dated events: the beat says WHEN something happened at a place; a "
                                               "pin with its date and what happened. Usually empty")
    focus: list[str] = Field(description="0-2 places (copied EXACTLY) the beat points at, circled as they are said: "
                                         "a city or strait gets rings, a region (desert, basin, range, country) a soft "
                                         "outlined area. Usually empty")
    stats: list[MapStat] = Field(description="0-1 number with digits the beat states about a place: shown big beside "
                                             "it. Usually empty")
    icons: list[MapIcon] = Field(description="0-2 pictures pinned to a place: a concrete thing the beat says the "
                                             "place has, produces, trades or deploys (oil, phosphate, a port, a dam, "
                                             "troops, arms imports, refugees). Use one whenever the beat names such "
                                             "a thing")


Visual = Union[TextCard, Steps, Compare, BigNumber, CauseEffect, Timeline, Cycle, Definition, Quote, Document,
               Reactions, Change, ClaimCheck, Ranking, MapScene]


class Scene(BaseModel):
    beat_id: int
    heading: str = Field(description="1-3 words copied EXACTLY from the beat's text: the topic of this beat")
    when: str = Field(description="The year, date or era this beat is set in, copied EXACTLY from the beat's text "
                                  "(e.g. 1912, the fifteenth century); empty when the beat names no time")
    visual: Visual


class Storyboard(BaseModel):
    subject: str = Field(description="The one place the whole reel is about, copied EXACTLY from the narration "
                                     "(e.g. Morocco). It gets the accent color in every map scene. Empty if the "
                                     "reel is not about a place, or is about a relationship between places")
    parties: list[str] = Field(description="When the reel is about a relationship between places (a conflict, a "
                                           "rivalry, a comparison, partners): its 2-3 main sides, copied EXACTLY "
                                           "from the narration. Each gets its own color all reel long. Otherwise "
                                           "empty")
    disputed: list[str] = Field(description="Territories whose status is disputed or special, copied EXACTLY from "
                                            "the narration: drawn hatched, never in a party's color. Usually empty")
    actors: list[str] = Field(description="Groups that are not places but are main actors of the reel (a movement, "
                                          "an organization), copied EXACTLY from the narration. Shown as chips "
                                          "with the parties. Usually empty")
    scenes: list[Scene] = Field(description="Exactly one scene per beat, same order")
