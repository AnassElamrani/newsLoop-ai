"""Storyboard agent: Script -> one visual per beat.

The LLM picks the visual and its labels. Then plain Python checks every label is copied from the beat's text
and drops the ones that aren't, so the screen never shows words the narrator doesn't say.
"""

import re

from storysmith_agent import maps, style
from storysmith_agent.llm import llm
from storysmith_agent.models import Scene, Script, Storyboard, TextCard

SYSTEM_PROMPT = """You are the storyboard artist for a short vertical explainer reel.
For each narration beat, choose ONE visual and fill it.

MAPS FIRST: use map whenever the beat names ANY place: a country, city, capital, sea, ocean, strait, gulf,
continent, desert, mountain range or region, or talks about the world / the globe. On a map the camera flies to
the places as they are spoken, and between consecutive map beats it keeps flying.
EVERY SCENE SHOWS SOMETHING NEW: a map scene that only shows the same places as the previous one is a still
image. Each map scene must add something the beat says: a new place, a border, a route, a stamp, an actor, a
trace, a measure, a focus, a stat or an icon. If the beat only repeats places already shown, pick the visual its words call
for instead: dates -> timeline, two positions or proposals -> compare, a number -> big_number, a consequence -> cause_effect.
WHO THE MAP IS ABOUT (stays lit in every map scene):
- subject: the reel is about one place (how a country works, where it is): that place.
- parties: the reel is about a relationship between places (a conflict, a rivalry, a comparison, partners): its 2-3
  main sides, and no subject. Never make one side of a conflict the subject.
- disputed: territories whose status is disputed or special (they are drawn hatched, belonging to no side).
- actors: groups that are main actors of the reel but are not places (a movement, an organization): they are shown
  as chips, so they are never invisible. Every group the narration keeps naming must be an actor.
Map tools, use them whenever the narration supports them:
- routes with style "arrow": one movement between two named places (a trip, an export, support sent).
- routes with style "flow": something that keeps moving: water through a strait, trade, migration, or places that
  meet or connect at the subject (a crossroads): make them flow toward the subject.
- routes with style "cut": a tie between two places that is broken (relations cut, a link severed): it snaps.
- borders: the beat talks about the land border between two countries (closed, crossed, disputed): that border
  glows. The two countries may be named elsewhere in the narration.
- tags: a status or fact the beat states about a place ("border closed", "non-self-governing"): a stamp pinned to
  the place, with the words copied from the beat. Never a date: dates are shown once, at the top.
- actors (in a map scene): a group the beat names, pinned at the place where the narration says it is based or
  acts. If the narration does not say where, leave it out of the scene: the reel-level chip already shows it.
- events: the beat says WHEN something happened at a place ("in 1912, Fez ..."): a pin on that place with
  1-4 words of what happened, copied from the beat (its date is shown at the top, as it is said).
- focus: the beat points at one place to look at ("here, in the ...", "this basin", "right at the strait"): it is
  circled as it is said (rings on a city or strait, a soft outlined area on a desert, basin, range or country).
- stats: the beat states a number with digits about a place ("40% of the world's oil", "1,200 km"): the number shown
  big beside that place, with 1-3 words of what it counts, copied from the beat. Use it instead of a big_number card
  whenever the beat also names the place.
- icons: whenever the beat names a concrete THING that a place has, produces, buys, sells or deploys, pin its
  picture to the place, with the thing's 1-3 words copied from the beat. Things include:
  resources (oil, gas, phosphate, water, wheat), products and trade (exports, arms imports, cars), infrastructure
  (a port, a dam, a pipeline, a railway), forces (troops, forces, warships, fighter jets, drones), people (refugees,
  migrants, voters). Pin it to the place the thing belongs to. Use icons generously: a beat with a number about a
  thing gets both the stat and the icon. Not for abstract ideas (power, influence, history, tensions).
- trace: the narration follows a coast or border ("trace the coast", "along the border"): trace that place.
- measure: the beat gives a distance or width between two places (a strait, a gap): measure between them, with the
  size as label. The camera then shows a close-up of the gap.
Prefer specific places (a strait, a city, a country) over a whole ocean or continent when the beat names both.
A PLACE NAME IS NOT ALWAYS A PLACE IN THE STORY: a place that only names an agreement, a meeting, a plan or a source
("the Oslo agreement", "a U.S. framework", "the Camp David talks", "a Geneva report") is not where the story
happens. Never fly the map there: show the places the agreement or source is ABOUT (named in the beat or already on
the map), or use another visual (document, when the beat says what the agreement does).
NAMED REGIONS: the map knows these groups of countries and lights all their countries together: {groups}. Use
them exactly as the beat says them. A region the map does not know is dropped: then show the countries the beat
names in it instead, or the continent it belongs to.
WHEN: for every scene, copy the year, date or era the beat is set in (its main date when it names several);
leave it empty when the beat names no time.

Other visuals, for beats that name no place:
- big_number: the beat states a number written with digits (500, 1,200, 3.5). Not for numbers written as words.
- cause_effect: the beat says one thing leads to another ("X, so Y", "because X, Y", "X causes Y").
- timeline: the beat names 2 or more dates, years or periods.
- cycle: the beat describes a process that repeats and loops back to the start.
- definition: the beat introduces a term and says what it means ("... called X", "X is ...").
- steps: 2-4 things that happen one after another in time. Never for directions or a list of facts.
- compare: two sides, ONLY when the beat names both sides AND says something different about each; the points
  must not just repeat the titles.
- quote: the beat reports what a named person or body said or wrote ("Xi vowed 'firm support'", "the UN said
  ..."). The speaker and their words, copied from the beat.
- document: the beat names an agreement, treaty, law, resolution or report AND says what it does or says
  ("the Oslo accords created ..."). Its name and 1-3 points from the beat.
- reactions: 2-4 actors respond differently to the same thing ("Paris welcomed it, Algiers condemned it").
  Each actor with its reaction. When they react the same way, it is one statement: text_card.
- change: a number before and after, both said with digits ("from 40% to 12%", "rose from 2 to 5 bases").
  If only the direction is said ("prices soared"), it is not a change: text_card.
- claim_check: the beat states a claim AND what contradicts it ("X says ..., but ..."), both in its own words.
  Only when the beat itself gives both: never judge a claim yourself.
- ranking: the beat ranks 2-5 items ("the top 3 buyers", "the largest, then ..."). In the order said; values
  only if spoken.
- text_card: one key statement. For the hook, the outro, or when nothing above fits.
Pick by what the beat DOES. When several fit, prefer the more specific visual: change over big_number,
reactions over compare, document or quote over text_card.

THE MOST IMPORTANT RULE: every piece of text you write (heading, numbers, dates, labels, place names) must be
copied word for word from that beat's own text (place names in borders, tags and actors may come from anywhere in
the narration). Never rephrase, never summarize in new words, never add a point
the beat does not say. The viewer must read only words they also hear.
Apart from maps, do not use the same visual more than twice in a row."""

storyboard_llm = llm.with_structured_output(Storyboard)


def execute_storyboard(script: Script, style_name: str = style.DEFAULT, log_path=None) -> Storyboard:
    """`log_path`: where to also save the check's log (what was dropped and why), and the LLM's answer before it.
    When places were not on the map or a map scene came out empty, the LLM gets one retry with what went wrong."""
    groups = ", ".join(maps.GROUPS) + " (also: " + ", ".join(maps.GROUP_ALIASES) + ")"
    system = SYSTEM_PROMPT.replace("{groups}", groups) + style.prompt_section("storyboard", style_name)
    if maps.convention_prompt():
        system += "\n\nMAP CONVENTION: " + maps.convention_prompt()
    messages = [("system", system), ("user", f"Narration beats:\n{script.model_dump_json(indent=2)}")]
    raw = storyboard_llm.invoke(messages)
    raw_json = raw.model_dump_json(indent=2)      # before validate(), which removes what it drops
    storyboard, log = validate(script, raw)
    problems = map_problems(log)
    if problems:
        print("STORYBOARD retry:\n" + "\n".join(problems))
        retry_raw = storyboard_llm.invoke(messages + [("assistant", raw_json), ("user", (
            "These parts of your storyboard could not be drawn:\n" + "\n".join(problems) + "\nRedo the whole "
            "storyboard. Only use places the map knows (countries, cities, provinces and states, borders between two countries, seas, continents, and "
            "the named regions listed). For a beat whose region is not known, show the countries the beat names, or its continent, "
            "copied from the narration."))])
        retry_json = retry_raw.model_dump_json(indent=2)
        retry, retry_log = validate(script, retry_raw)
        if len(map_problems(retry_log)) < len(problems):
            raw_json, storyboard, log = retry_json, retry, ["(after one retry)"] + retry_log
    if log_path:
        log_path.with_name("storyboard_raw.json").write_text(raw_json)
    if log_path:
        log_path.write_text("\n".join(log) or "all labels found in the narration")

    print("STORYBOARD :\n")
    print("\n".join(log) or "all labels found in the narration")
    print("subject:", storyboard.subject or "-", "| parties:", ", ".join(storyboard.parties) or "-",
          "| disputed:", ", ".join(storyboard.disputed) or "-", "| actors:", ", ".join(storyboard.actors) or "-")
    print("visuals:", ", ".join(s.visual.kind for s in storyboard.scenes))
    print("when:", ", ".join(s.when or "-" for s in storyboard.scenes))
    return storyboard


def map_problems(log: list[str]) -> list[str]:
    """The log lines worth a retry: places the map does not know, and map scenes that came out empty."""
    return sorted({line for line in log if "is not on the map" in line or "map left empty" in line})


# ---------- the check: is each label really in the beat's text? ----------
def norm(text: str) -> str:
    """Lowercase, no punctuation, single spaces, so "Pressure drops," matches "pressure drops"."""
    text = text.lower().replace("’", " ").replace("'", " ")   # "Morocco’s" contains "Morocco"
    text = re.sub(r"[-–—]", " ", text)          # "Front—not" and "Morocco-Algeria" contain "Front" and "Algeria"
    text = re.sub(r"[^\w ]", "", text)          # any alphabet (Latin, Arabic...), no punctuation
    return re.sub(r"\s+", " ", text).strip()


def in_beat(label: str, beat_text: str) -> bool:
    return bool(norm(label)) and f" {norm(label)} " in f" {norm(beat_text)} "


def check_visual(v, ok, reel_ok=lambda name, where: False):
    """Returns the visual with bad labels removed, or None when too little is left to draw it."""
    if v.kind == "text_card":
        if not ok(v.text, "text"):
            return None
        v.highlight = [h for h in v.highlight if norm(h) in norm(v.text).split()]
    elif v.kind == "steps":
        v.steps = [s for s in v.steps if ok(s, "step")]
        if len(v.steps) < 2:
            return None
    elif v.kind == "compare":
        titles_ok = ok(v.left_title, "compare title") & ok(v.right_title, "compare title")
        titles = {norm(v.left_title), norm(v.right_title)}
        v.left = [x for x in v.left if ok(x, "compare item") and norm(x) not in titles]
        v.right = [x for x in v.right if ok(x, "compare item") and norm(x) not in titles]
        if not (titles_ok and v.left and v.right):
            return None
    elif v.kind == "big_number":
        if not re.search(r"\d", v.value) or not ok(v.value, "number"):
            return None
        if not ok(v.label, "number label"):
            v.label = ""
    elif v.kind == "cause_effect":
        if not (ok(v.cause, "cause") & ok(v.effect, "effect")):
            return None
    elif v.kind == "timeline":
        v.events = [e for e in v.events if ok(e.date, "date") & ok(e.label, "event")]
        if len(v.events) < 2:
            return None
    elif v.kind == "cycle":
        v.stages = [s for s in v.stages if ok(s, "stage")]
        if len(v.stages) < 3:
            return None
    elif v.kind == "definition":
        if not (ok(v.term, "term") & ok(v.meaning, "meaning")):
            return None
    elif v.kind == "quote":
        if not (ok(v.speaker, "speaker") & ok(v.quote, "quote")):
            return None
    elif v.kind == "document":
        v.points = [x for x in v.points if ok(x, "document point")][:3]
        if not (ok(v.name, "document") and v.points):
            return None
    elif v.kind == "reactions":
        if v.topic and not ok(v.topic, "reaction topic"):
            v.topic = ""
        v.reactions = [r for r in v.reactions if ok(r.actor, "reacting actor") & ok(r.reaction, "reaction")][:4]
        if len(v.reactions) < 2:
            return None
    elif v.kind == "change":
        if not (re.search(r"\d", v.before) and re.search(r"\d", v.after)):
            return None
        if not (ok(v.before, "value before") & ok(v.after, "value after") & ok(v.label, "change label")):
            return None
        b, a = first_number(v.before), first_number(v.after)
        if b is not None and a is not None and b != a:
            v.direction = "up" if a > b else "down"     # the numbers decide, not the model
    elif v.kind == "claim_check":
        if v.claimed_by and not ok(v.claimed_by, "claimed by"):
            v.claimed_by = ""
        if v.countered_by and not ok(v.countered_by, "countered by"):
            v.countered_by = ""
        if not (ok(v.claim, "claim") & ok(v.counter, "counter")):
            return None
    elif v.kind == "ranking":
        if not ok(v.title, "ranking title"):
            v.title = ""
        v.items = [it for it in v.items if ok(it.name, "ranked item")][:5]
        for it in v.items:
            if it.value and not (re.search(r"\d", it.value) and ok(it.value, "ranked value")):
                it.value = ""
        if len(v.items) < 2:
            return None
    elif v.kind == "map":
        v.places = [p for p in v.places if ok(p, "place") and on_map(p, ok)]
        v.routes = [r for r in v.routes if ok(r.origin, "route start") and on_map(r.origin, ok)
                    and ok(r.destination, "route end") and on_map(r.destination, ok)]
        v.trace = [p for p in v.trace if ok(p, "trace") and on_map(p, ok)]
        v.measure = [m for m in v.measure if ok(m.start, "measure start") and on_map(m.start, ok)
                     and ok(m.end, "measure end") and on_map(m.end, ok)][:1]
        for m in v.measure:
            if m.label and not ok(m.label, "measure label"):
                m.label = ""
        v.borders = [b for b in v.borders if reel_ok(b.a, "border side") and reel_ok(b.b, "border side")
                     and maps.find(b.a).type == "country" and maps.find(b.b).type == "country"][:1]
        v.tags = [t for t in v.tags if reel_ok(t.place, "tag place") and ok(t.text, "tag")][:2]
        v.actors = [a for a in v.actors if ok(a.name, "actor") and reel_ok(a.place, "actor place")][:3]
        v.events = [e for e in v.events if reel_ok(e.place, "event place") and ok(e.date, "event date")
                    and ok(e.label, "event")][:2]
        v.focus = [p for p in v.focus if ok(p, "focus") and on_map(p, ok)][:2]
        v.stats = [st for st in v.stats if re.search(r"\d", st.value) and reel_ok(st.place, "stat place")
                   and ok(st.value, "stat")][:1]
        for st in v.stats:
            if st.label and not ok(st.label, "stat label"):
                st.label = ""
        v.icons = [ic for ic in v.icons if reel_ok(ic.place, "icon place") and ok(ic.thing, "icon")][:2]
        said = {norm(e.label) for e in v.events} | {norm(e.date) for e in v.events} | {norm(st.value) for st in v.stats}
        v.tags = [t for t in v.tags if not any(norm(t.text) in s or s in norm(t.text) for s in said)]   # no repeats
        if not v.places and not v.routes:
            return None
    return v


def dedupe_notes(v, heading: str, log: list, beat_id: int):
    """A note says something once: the same words pinned to two places, or repeating the chapter heading (already
    the biggest text on screen), are left out."""
    seen = {norm(heading)} if heading else set()
    def first(text: str, what: str) -> bool:
        if norm(text) in seen:
            log.append(f"beat {beat_id}: {what} {text!r} repeats the heading or another note, dropped")
            return False
        seen.add(norm(text))
        return True
    v.tags = [t for t in v.tags if first(t.text, "tag")]
    v.events = [e for e in v.events if first(f"{e.date} {e.label}", "event")]


def first_number(text: str) -> float | None:
    """The first number in a value: "40%" -> 40, "1,200 troops" -> 1200, "1.2 million" -> 1.2."""
    m = re.search(r"\d[\d,]*(\.\d+)?", text)
    return float(m.group().replace(",", "")) if m else None


def on_map(name: str, ok) -> bool:
    if maps.find(name):
        return True
    ok("", f"place {name!r} is not on the map:")   # logs it; an empty label never passes
    return False


# text written on screen as it is (a place's name is not here: the map chooses the name it shows)
WRITTEN = {"heading", "tag", "event", "stat label", "measure label"}


def validate(script: Script, raw: Storyboard) -> tuple[Storyboard, list[str]]:
    """Keeps only labels copied from the beat. A visual left empty becomes a text card of the beat's first words."""
    log, scenes = [], []
    by_beat = {s.beat_id: s for s in raw.scenes}

    for beat in script.beats:
        fallback = TextCard(kind="text_card", text=" ".join(beat.text.split()[:6]), highlight=[])
        scene = by_beat.get(beat.id)
        if scene is None:
            log.append(f"beat {beat.id}: no scene -> text card")
            scenes.append(Scene(beat_id=beat.id, heading="", when="", visual=fallback))
            continue

        def ok(label: str, where: str) -> bool:
            if where in WRITTEN and maps.names_western_sahara(label):
                log.append(f"beat {beat.id}: {where} {label!r} names a part of Morocco as separate, dropped")
                return False
            if in_beat(label, beat.text):
                return True
            log.append(f"beat {beat.id}: {where} {label!r} not in narration, dropped" if label else f"beat {beat.id}: {where} dropped")
            return False

        def reel_ok(name: str, where: str) -> bool:
            """A place named anywhere in the narration (a border's two sides need not both be in this beat)."""
            if any(in_beat(name, b.text) for b in script.beats) and maps.find(name):
                return True
            log.append(f"beat {beat.id}: {where} {name!r} not in the narration or not on the map, dropped")
            return False

        heading = scene.heading if ok(scene.heading, "heading") else ""
        when = scene.when if scene.when and ok(scene.when, "when") else ""
        visual = check_visual(scene.visual, ok, reel_ok)
        if visual is not None and visual.kind == "map":
            dedupe_notes(visual, heading, log, beat.id)
        if visual is None:
            log.append(f"beat {beat.id}: {scene.visual.kind} left empty -> text card")
            visual = fallback
        scenes.append(Scene(beat_id=beat.id, heading=heading, when=when, visual=visual))

    previous = None
    for sc in scenes:   # a map scene with nothing new is a still image (style_guide.md): reported
        v = sc.visual
        if v.kind == "map":
            shown_now = {maps.find(p).name for p in v.places if maps.find(p)}
            tools = v.routes or v.trace or v.measure or v.borders or v.tags or v.actors or v.events or v.focus or v.stats or v.icons
            if previous is not None and shown_now <= previous and not tools:
                log.append(f"beat {sc.beat_id}: map shows nothing new since the last scene (same places, no tool)")
            previous = shown_now
        else:
            previous = None

    def in_reel(name: str, what: str) -> bool:
        if any(in_beat(name, b.text) for b in script.beats) and maps.find(name):
            return True
        log.append(f"{what} {name!r} not in the narration or not on the map, dropped")
        return False

    def not_morocco(name: str, what: str) -> bool:
        """The map shows Western Sahara as part of Morocco (maps.WESTERN_SAHARA): never a side or a hatched area."""
        if maps.part_of_morocco(name):
            log.append(f"{what} {name!r} is part of Morocco on this map, dropped")
            return False
        return True

    parties = [p for p in raw.parties if in_reel(p, "party") and not_morocco(p, "party")][:3]
    disputed = [p for p in raw.disputed if in_reel(p, "disputed territory") and not_morocco(p, "disputed territory")]
    subject = raw.subject if raw.subject and in_reel(raw.subject, "subject") else ""
    if subject and maps.find(subject).name in {maps.find(p).name for p in parties}:
        log.append(f"subject {subject!r} is one of the parties: a relationship has no single subject, dropped")
        subject = ""
    actors = [a for a in raw.actors if any(in_beat(a, b.text) for b in script.beats) or
              log.append(f"actor {a!r} not in the narration, dropped")][:4]
    return Storyboard(subject=subject, parties=parties, disputed=disputed, actors=actors, scenes=scenes), log


if __name__ == "__main__":
    from pathlib import Path

    script = Script.model_validate_json(Path("output/reels/how-do-volcanoes-erupt/script.json").read_text())
    print(execute_storyboard(script).model_dump_json(indent=2))
