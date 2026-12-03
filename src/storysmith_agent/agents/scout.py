from calendar import timegm
from datetime import UTC, datetime, timedelta

import feedparser
from pydantic import BaseModel, Field

from storysmith_agent import maps
from storysmith_agent.llm import llm
from storysmith_agent.models import NewsItem, Proposal, Subject

FEEDS = {"bbc": "https://feeds.bbci.co.uk/news/world/rss.xml"}


class Scout(BaseModel):
    subjects: list[Subject] = Field(description="one entry per news item, scored")


def fetch_items(hours: int = 48) -> list[NewsItem]:
    """News from the last `hours`, newest first, without duplicate links."""
    since = datetime.now(UTC) - timedelta(hours=hours)
    items, seen = [], set()
    for source, url in FEEDS.items():
        for entry in feedparser.parse(url).entries:
            link = entry.get("link", "")
            parsed = entry.get("published_parsed")
            if not parsed or link in seen:
                continue
            published = datetime.fromtimestamp(timegm(parsed), UTC)
            if published < since:
                continue
            seen.add(link)
            items.append(NewsItem(
                id=f"{source}-{len(items)}",
                source=source,
                title=entry.get("title", ""),
                summary=entry.get("summary", ""),
                link=link,
                published=published,
            ))
    return sorted(items, key=lambda i: i.published, reverse=True)


SYSTEM_PROMPT = """You are the scout for a channel of short news explainer reels told on an animated map.
The theme is geopolitics first (states, borders, wars, alliances, elections, sanctions, resources), then technology when it moves power between countries.
A reel starts from the latest event, explains the subject behind it, then returns to what it changes.

Score every news item you are given. Copy its id exactly.

theme_fit:
5 = a clash or deal between states, a border, a war, an alliance, sanctions
4 = an election or a change of power with effects abroad, or technology that shifts power between countries
3 = national politics or economy with some effect abroad
2 = mostly domestic, crime, disaster without a political side
1 = sport, culture, celebrity, human interest

importance:
5 = changes things for several countries or the world
3 = matters a lot for one country
1 = minor, local, or a one-day story

has_background:
5 = a long history or a conflict behind it that the viewer needs to understand it
3 = some context worth a few sentences
1 = nothing to explain beyond the headline

places: only real places a map can show. Leave it empty if there are none."""

scout_llm = llm.with_structured_output(Scout)

WEIGHTS = {"theme_fit": 0.5, "importance": 0.3, "has_background": 0.2}


def rank(subject: Subject) -> float:
    """Overall score from 1 to 5, computed in code so the weights can be tuned."""
    return sum(getattr(subject, k) * w for k, w in WEIGHTS.items())


def execute_scout(top: int = 10) -> list[Proposal]:
    items = fetch_items()
    by_id = {i.id: i for i in items}
    news = "\n".join(f"{i.id} | {i.title} | {i.summary}" for i in items)
    messages = [("system", SYSTEM_PROMPT), ("user", news)]
    result = scout_llm.invoke(messages)

    ranked = []
    for s in result.subjects:
        if s.id not in by_id:
            continue  # an id the model made up
        s.places = [p for p in s.places if maps.find(p)]
        if not s.places:
            continue  # nothing to show on the map
        ranked.append(Proposal(score=rank(s), subject=s, item=by_id[s.id]))
    ranked.sort(key=lambda p: p.score, reverse=True)
    print(ranked[:top])
    return ranked[:top]


if __name__ == "__main__":
    # for score, s, item in
        execute_scout()
        # print(f"{score:.1f}  [{s.theme_fit}/{s.importance}/{s.has_background}]  {s.title}")
        # print(f"      {', '.join(s.places)} | {s.reason}")
        # print(f"      {item.link}")
