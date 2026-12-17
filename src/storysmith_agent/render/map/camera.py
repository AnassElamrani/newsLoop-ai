"""Where the map looks: what each map scene shows (MapPlan, plan_maps), how the camera moves (camera_at), and lines
projected through it."""

import math
import re
from dataclasses import dataclass, field
from functools import cache

import numpy as np
import skia

from storysmith_agent import maps
from storysmith_agent.models import Scene
from storysmith_agent.production import Voice
from storysmith_agent.render import look
from storysmith_agent.render.canvas import (
    ORDINALS,
    ease,
    path_of,
    smooth,
    spoken_at,
    spoken_number,
)
from storysmith_agent.render.look import H, W

# ---------- maps: a full-frame 3D globe, with a camera that flies between map scenes ----------
MAP_TOP, MAP_BOTTOM = 380, 1500   # the map area: between the chapter title and the captions (3 lines at most)
MAP_CY = (MAP_TOP + MAP_BOTTOM) // 2
WATER_TYPES = {"ocean", "sea", "strait", "gulf", "bay", "channel", "sound", "lake"}
LABEL_TOP, LABEL_BOTTOM = 400, 1480
CITY_CLOSE_DEG = 1.0  # a city close-up: about 1 degree each side, so its surroundings still show


_pins: dict = {}


def pin_place(name: str, v) -> maps.Place | None:
    """Where a pin (an icon, an event, a stat, a stamp, an actor) goes: the place it names; but when that is a country
    and the beat names one precise place inside it (a town, a province, a border), the pin goes there: what happened
    in a town is pinned on the town, never in the middle of its country."""
    named = tuple(n for n, _ in map_places(v))
    if (name, named) not in _pins:
        p = maps.find(name)
        if p and p.type in ("country", "group"):
            inner = [q for _, q in map_places(v) if q.type in maps.PRECISE and maps.within(q, p)]
            p = inner[0] if len(inner) == 1 else p
        _pins[(name, named)] = p
    return _pins[(name, named)]


def pin_names(v) -> list[str]:
    return [*[t.place for t in v.tags], *[a.place for a in v.actors], *[e.place for e in v.events],
            *[s.place for s in v.stats], *[i.place for i in v.icons]]


def map_places(v) -> list[tuple[str, maps.Place]]:
    """(spoken name, place) for every place, route end, measure end and focus of a map scene, without repeats."""
    seen, out = set(), []
    names = v.places + [n for r in v.routes for n in (r.origin, r.destination)] + \
        [n for m in v.measure for n in (m.start, m.end)] + v.trace + v.focus
    for name in names:
        p = maps.find(name)
        if p and p.name not in seen:
            seen.add(p.name)
            out.append((name, p))
    return out


@dataclass
class MapPlan:
    """Decided once per reel, so every map scene agrees: the subject, the names on screen, the cameras."""
    subject: maps.Place | None
    labels: dict                  # place name -> the name shown on screen (the first one the narrator used)
    cameras: list                 # per scene: (start camera, target camera, seconds to travel, "opening"/"fly") or None
    gaps: list                    # per scene: (point a, point b, label, spoken word) for a measuring line, or None
    straits: list                 # every strait named in the reel (flows between seas pass through them)
    parties: dict                 # place name -> its color, for a reel about a relationship between places
    disputed: list                # disputed territories (Places): hatched, belonging to no side
    introduced: dict              # place name -> second of the reel when the narrator first says it
    starts: list                  # second of the reel when each scene starts
    named: dict = field(default_factory=dict)    # other named country -> its muted color
    actors: list = field(default_factory=list)   # (name, second first said) for groups that are not places
    note: str = ""                               # map convention line, when the map follows one side's view
    question: tuple | None = None                # the closing question: (second in the last beat, its words)
    eras: list = field(default_factory=list)     # every date said, in order: (shown text, year or None, second)
    events: list = field(default_factory=list)   # (place, date, label, second said) for every dated event on a map
    years: list = field(default_factory=list)    # (year, second first said), sorted by year: the reel's time axis
    layers: set = field(default_factory=lambda: set(LAYER_WORDS))   # background details the reel needs


def label_name(spoken: str, p) -> str:
    """The name on screen: as the narrator said it ("Africa’s" -> "Africa"), but a people names its place by the
    place's own name ("the Palestinians" -> "Palestine"), and Western Sahara is Morocco (maps.WESTERN_SAHARA)."""
    return p.name if maps.is_demonym(spoken) or maps.names_western_sahara(spoken) else re.sub(r"[’']s$", "", spoken)


# Background details are drawn only when the story needs them (style_guide.md): what the narrator says, or a place of
# that kind the storyboard names, switches each one on for the whole reel.
LAYER_WORDS = {
    "rivers": r"rivers?|lakes?|dams?|deltas?|floods?|flooding|irrigation|tributar\w*|freshwater|drinking water|"
              r"water (?:supply|supplies|shortage|crisis|rights|sharing)",
    "relief": r"mountains?|mountainous|mountain range|highlands?|plateaus?|terrain|valleys?|ridges?|peaks?|altitude",
    "seas": r"seas?|oceans?|navy|navies|naval|ships?|shipping|vessels?|tankers?|fleets?|ports?|maritime|marines?|"
            r"coasts?|coastal|coastline|straits?|gulf|bay|canal|blockade|sail\w*|submarines?|offshore|waters|"
            r"undersea|seabed|pirac\w*|pirates?",
}
LAYER_PLACES = {"rivers": {"river", "lake"}, "relief": {"range/mtn", "plateau"},
                "seas": {"ocean", "sea", "gulf", "bay", "strait", "channel"}}


def background_layers(scenes: list[Scene], voice: Voice | None) -> set:
    """Which background details this reel needs: rivers and lakes, mountain relief, sea names."""
    if not voice:
        return set(LAYER_WORDS)
    said = " ".join(w[0] for sc in scenes for ph in voice[sc.beat_id][2] for w in ph).lower()
    kinds = {p.type for sc in scenes if sc.visual.kind == "map" for _, p in map_places(sc.visual)}
    return {layer for layer, words in LAYER_WORDS.items()
            if re.search(rf"\b(?:{words})\b", said) or kinds & LAYER_PLACES[layer]}


def reel_places(scenes, subject_place) -> list:
    """Every place the reel's map scenes show, and its subject."""
    return [p for sc in scenes if sc.visual.kind == "map" for _, p in map_places(sc.visual)] + [subject_place]


def plan_maps(scenes: list[Scene], starts: list[float], total: float, subject: str = "",
              parties: list[str] = (), disputed: list[str] = (), voice: Voice | None = None,
              actors: list[str] = ()) -> MapPlan:
    subject_place = maps.find(subject) if subject else None
    labels, cameras, gaps, previous = {}, [], [], None
    for name in [subject, *parties, *disputed]:
        if name and maps.find(name):
            labels.setdefault(maps.find(name).name, label_name(name, maps.find(name)))
    party_colors = {maps.find(n).name: look.PARTY_COLORS[k % len(look.PARTY_COLORS)] for k, n in enumerate(parties) if maps.find(n)}
    disputed_places = [maps.find(n) for n in disputed if maps.find(n)]
    named, last_places, opened, colors_used = {}, None, False, 0
    shown_before = set()   # every place shown in an earlier map scene
    keep = {subject_place.name if subject_place else None, *party_colors, *[p.name for p in disputed_places]}
    last_map = None   # where the camera was at the end of the last map scene
    for i, s in enumerate(scenes):
        closing_q = closing_question(voice[s.beat_id][2]) if voice and i == len(scenes) - 1 else None
        if s.visual.kind != "map" and closing_q and last_map is not None:
            # a reel that used maps always closes on its globe: pull back from the last shot as the closing begins
            cameras.append((last_map, last_map, 0.01, "closing", 0.3))
            gaps.append(None)
            continue
        if s.visual.kind != "map":
            cameras.append(None)
            gaps.append(None)
            previous, last_places = None, None
            continue
        places = map_places(s.visual)
        for _, p in places:
            if p.type in ("country", "group") and p.name not in keep and p.name not in named:
                named[p.name] = look.NAMED_COLORS[colors_used % len(look.NAMED_COLORS)]   # members don't use up colors
                colors_used += 1
            if p.type == "group":      # a group of countries: its members share its color (a country named on
                for m in p.members:    # its own keeps the color it got first)
                    if m not in keep:
                        named.setdefault(m, named.get(p.name, look.SLATE))
        for name, p in places:
            labels.setdefault(p.name, label_name(name, p))
        gap = None
        for m in s.visual.measure:
            a, b = maps.find(m.start), maps.find(m.end)
            if a and b:
                pa, pb = maps.closest_points(a, b)
                gap = (pa, pb, m.label, m.label or m.end)
        frame_of = lambda ps: maps.frame(ps, W, subject_place, gap[:2] if gap else None, MAP_BOTTOM - MAP_TOP)  # noqa
        pins = [q for q in (pin_place(n, s.visual) for n in pin_names(s.visual)) if q and q.type in maps.PRECISE]
        named_here = {p.name for _, p in places}
        target = frame_of([p for _, p in places] + [q for q in pins if q.name not in named_here])
        # a beat pointing at a city inside a place the reel already showed: move in on the city, not the whole country
        # again (the country stays partly in view around it)
        close = [maps.find(n) for n in s.visual.focus if maps.find(n) and maps.find(n).type in ("city", "strait", "border")]
        if close and not gap and shown_before and max(maps.angle(close[0].point, c.point) for c in close) < 1.5 and \
                any(q.name in shown_before and q.type not in ("city", "strait") and q.type not in maps.CONTEXT
                    and maps.angle(q.point, close[0].point) < max(q.extent, 1.0) * 1.5 for _, q in places):
            target = maps.fit(close, W, MAP_BOTTOM - MAP_TOP)
            target.radius = min(target.radius, maps.fit_radius(CITY_CLOSE_DEG, maps.FILL_W, W))
        shown_before |= {q.name for _, q in places}
        adds_place = any(p.name not in (last_places or set()) for _, p in places)
        if previous is not None and not adds_place and same_shot(previous, target):
            # never the same shot twice in a row: when the beat adds no place, move in on the first place it names
            first = places[0][1]
            target = maps.Camera(first.point[0], first.point[1], target.radius * 1.45)
        if not opened:
            # the reel's first map: the Earth spinning slowly, then one continuous zoom down into the region
            start = maps.Camera(target.lon - SPIN_DEG, target.lat * 0.4, maps.globe_radius(W))
            travel = SPIN_S + ZOOM_S
            opened, move = True, "opening"
        elif previous is None:
            start, travel, move = maps.world_view(target, W), 2.4, "fly"   # zoom in from space: where this is
        else:
            start, travel, move = previous, 1.8, "fly"           # keep flying from where the last scene ended
        last_places = {p.name for _, p in places}
        if closing_q:
            # the closing: arrive, then pull back out to the turning globe as the question comes (bookend)
            cameras.append((start, target, travel, "closing", max(travel, closing_q[0] - 2.0)))
        else:
            cameras.append((start, target, travel, move))
        gaps.append(gap)
        length = (starts[i + 1] if i + 1 < len(starts) else total) - starts[i]
        previous = last_map = drift(target, length - travel)
    straits = [maps.find(n) for n in labels.values() if maps.find(n) and maps.find(n).type == "strait"]
    introduced = {}   # the first time each subject / party / disputed territory is said, anywhere in the reel
    for name in [subject, *parties, *disputed]:
        place = maps.find(name) if name else None
        if not place or not voice:
            continue
        for i, sc in enumerate(scenes):
            words = [w for ph in voice[sc.beat_id][2] for w in ph]
            spoken = next((t for n in {name, labels.get(place.name, name)} if (t := spoken_at(n, words, None)) is not None), None)
            if spoken is not None:
                introduced[place.name] = starts[i] + spoken
                break
    actor_times = []
    for name in actors:
        for i, sc in enumerate(scenes):
            words = [w for ph in voice[sc.beat_id][2] for w in ph] if voice else []
            if (t := spoken_at(name, words, None)) is not None:
                actor_times.append((name, starts[i] + t))
                break
    question = closing_question(voice[scenes[-1].beat_id][2]) if voice else None
    eras, events = [], []    # the story's clock (every date said, in order) and the dated events on the maps
    for i, sc in enumerate(scenes):
        words = [w for ph in voice[sc.beat_id][2] for w in ph] if voice else []
        if sc.when:
            eras.append((*as_date(sc.when), starts[i] + spoken_at(sc.when, words, 0.3)))
        for e in (sc.visual.events if sc.visual.kind in ("map", "timeline") else []):   # the clock follows every
            eras.append((*as_date(e.date), starts[i] + spoken_at(e.date, words, 0.5)))      # date said on screen
        for e in (sc.visual.events if sc.visual.kind == "map" else []):
            if maps.find(e.place):
                events.append((maps.find(e.place), as_date(e.date)[0], e.label, starts[i] + spoken_at(e.date, words, 0.5)))
    first = {}
    eras.sort(key=lambda e: e[2])
    for y, at in [(e[1], e[2]) for e in eras]:
        if y is not None:
            first[y] = min(at, first.get(y, at))
    return MapPlan(subject_place, labels, cameras, gaps, straits, party_colors, disputed_places, introduced, starts,
                   named, actor_times, maps.convention_note(reel_places(scenes, subject_place)), question, eras, events, sorted(first.items()),
                   background_layers(scenes, voice))


def as_date(text: str) -> tuple[str, int | None]:
    """(what the screen shows, a year to place it on the time axis): numbers on screen, never spelled out.
    "789" -> ("789", 789); "twelve sixty-nine" -> ("1269", 1269); "the 1830s" -> ("the 1830s", 1830);
    "300 BC" -> ("300 BC", -300); "the early ninth century" -> ("early 9th century", 800)."""
    bc = bool(re.search(r"\bB\.?C", text))
    m = re.search(r"(?<!\d)(\d{3,4})(?!\d)", text)
    if m:
        return text, -int(m.group(1)) if bc else int(m.group(1))
    words = re.findall(r"[a-z]+(?:-[a-z]+)*", text.lower())
    c = re.search(r"(early |mid |late |mid-)?(?:the )?([a-z-]+) century", text.lower())
    if c and c.group(2) in ORDINALS:
        n = ORDINALS[c.group(2)]
        suffix = "th" if 10 < n % 100 < 14 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        when = (c.group(1) or "").replace("-", " ")
        offset = {"early ": 10, "mid ": 50, "late ": 85}.get(when, 0)
        return f"{when}{n}{suffix} century{' BC' if bc else ''}", (-(n * 100) + offset) if bc else (n - 1) * 100 + offset
    for size in range(len(words), 0, -1):                    # the longest run of number words
        for start in range(len(words) - size + 1):
            value = spoken_number(words[start:start + size])
            if value is not None and value >= 100:
                shown = ("c. " if re.search(r"\b(around|about|circa|roughly)\b", text.lower()) else "") + str(value)
                return (f"{shown} BC" if bc else shown), -value if bc else value
    return text, None


def closing_question(phrases) -> tuple | None:
    """The reel's last sentence when it is a question to the viewer: (second it starts, its words)."""
    words = [w for p in phrases for w in p]
    if not words or not words[-1][0].rstrip("”\"'").endswith("?"):
        return None
    k = len(words) - 1
    while k > 0 and not words[k - 1][0].rstrip("”\"'").endswith((".", "!", "?", ";")):
        k -= 1
    return words[k][1], words[k:]


def same_shot(a, b) -> bool:
    """Two cameras showing nearly the same thing."""
    return maps.angle((a.lon, a.lat), (b.lon, b.lat)) * math.radians(1) * b.radius < 0.12 * W and \
        0.75 < a.radius / b.radius < 1.33


def drift(cam, local):
    """A slow continuous push-in, so the map never stands still."""
    return maps.Camera(cam.lon, cam.lat, cam.radius * (1 + 0.06 * min(1.0, max(0.0, local) / 8)))


SPIN_S, ZOOM_S, SPIN_DEG = 1.8, 2.2, 45   # opening: globe turning, then zooming in while it slows to a stop


def opening(start, target, local):
    """The establishing shot: the globe turns (slowing down) toward the region, then the camera dives in."""
    turn = ease(min(1.0, local / (SPIN_S + ZOOM_S)))               # the spin slows smoothly into the zoom
    lon = start.lon + (target.lon - start.lon) * turn
    lat = start.lat + (target.lat - start.lat) * turn
    zoom = smooth((local - SPIN_S) / ZOOM_S) if local > SPIN_S else 0.0
    radius = math.exp(math.log(start.radius) * (1 - zoom) + math.log(target.radius) * zoom)
    return maps.Camera(lon, lat, radius)


PULL_S = 3.5    # closing: from the region back out to the globe


def camera_at(plan, local):
    start, target, travel, move, *extra = plan
    if move == "opening" and local < travel:
        return opening(start, target, local)
    if move == "closing" and local >= extra[0]:
        here = drift(target, extra[0] - travel)
        k = smooth((local - extra[0]) / PULL_S)
        globe = maps.Camera(here.lon, here.lat, maps.globe_radius(W))
        cam = maps.between(here, globe, k)
        cam.lon += 8 * max(0.0, local - extra[0]) / PULL_S    # the Earth starts turning again, slowly
        return cam
    if local < travel:
        return maps.between(start, target, smooth(local / travel))
    return drift(target, local - travel)


def on_screen(xs, ys, margin=50):
    return xs.max() > -margin and xs.min() < W + margin and ys.max() > -margin and ys.min() < H + margin


def visible_runs(pts, cam):
    """The parts of an open line (lon/lat radians) on the visible side of the Earth, as screen paths."""
    xs, ys, vis = cam.project(pts, W / 2, MAP_CY)
    runs, start = [], None
    for i in range(len(xs) + 1):
        if i < len(xs) and vis[i]:
            start = i if start is None else start
        elif start is not None:
            if i - start > 1:
                runs.append(path_of(xs[start:i], ys[start:i], close=False))
            start = None
    return runs


def water_path(a: maps.Place, b: maps.Place, straits: list) -> np.ndarray:
    """The line for a route. Between two bodies of water it goes through a strait of the reel lying on the way
    (water from the Atlantic to the Mediterranean passes the Strait of Gibraltar), instead of over land."""
    direct = maps.great_circle(a.point, b.point)
    if a.type in WATER_TYPES and b.type in WATER_TYPES:
        for st in straits:
            along = np.degrees(direct)
            if min(maps.angle(st.point, tuple(q)) for q in along) < 8:
                return np.concatenate([maps.great_circle(a.point, st.point, 40), maps.great_circle(st.point, b.point, 40)])
    return direct


@cache
def graticule():
    lines = [np.radians([[lon, lat] for lat in range(-80, 81, 4)]) for lon in range(-180, 180, 20)]
    lines += [np.radians([[lon, lat] for lon in range(-180, 181, 4)]) for lat in range(-60, 61, 20)]
    return lines


def continent_path(name: str, cam, cx: float, cy: float) -> skia.Path:
    """The area a continent covers (maps.CONTINENT_BOXES), on screen: its edges followed point by point, so the
    box curves with the globe."""
    w, e, so, no = maps.CONTINENT_BOXES[name]
    edge = ([(lon, so) for lon in np.linspace(w, e, 40)] + [(e, lat) for lat in np.linspace(so, no, 30)] +
            [(lon, no) for lon in np.linspace(e, w, 40)] + [(w, lat) for lat in np.linspace(no, so, 30)])
    x, y, _ = cam.project(np.radians(np.array(edge)), cx, cy)
    return path_of(x, y)
