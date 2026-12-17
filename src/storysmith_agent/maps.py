"""World map for the map visuals: find any place by name, and look at the Earth through a camera.

Places: countries, continents, oceans, seas, straits, gulfs, deserts, mountain ranges, regions and cities, from
Natural Earth (public domain), built into data/world.json by scripts/build_map_data.py.

The camera uses one 3D projection (orthographic: the Earth seen from space). Zoomed out it is a globe, zoomed in it
looks like a flat map, so the camera can fly from the whole world down to one strait without a cut.
"""

import json
import math
import re
import unicodedata
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import numpy as np

DATA = Path(__file__).parent / "data" / "world.json"
DETAIL = Path(__file__).parent / "data" / "world_detail.json"     # 1:10m coastlines, for close-ups only
TOWNS = Path(__file__).parent / "data" / "towns.json"     # GeoNames towns over 15,000 people: found by name only
REGIONS = Path(__file__).parent / "data" / "regions.json"   # Natural Earth 1:10m ranges, deserts, islands (shapes),
                                                            # and smaller rivers (lines)
FEATURES = Path(__file__).parent / "data" / "features.json"  # GeoNames plains, valleys, regions, mines (points)
PROVINCES = Path(__file__).parent / "data" / "provinces.json"  # Natural Earth states and provinces (shapes)
URBAN = Path(__file__).parent / "data" / "urban.json"      # Natural Earth built-up areas (unnamed shapes)

# How Western Sahara is drawn: "separate" (one hatched shape, coast included) or "part_of_morocco" (as on Morocco's
# official maps). Either convention is used everywhere in the reel; a non-neutral one is said on screen (NOTES).
WESTERN_SAHARA = "part_of_morocco"
NOTES = {"part_of_morocco": "Map convention: Western Sahara shown as part of Morocco"}
SHOW_CONVENTION_NOTE = False   # the convention is applied on every map; this says whether a line on screen states it


def convention_note(places=None) -> str:
    """The line shown on screen when the map follows one side's convention ("" for neutral maps). With `places`
    (the reel's places), only when the convention is on screen: Morocco or Western Sahara, or a region holding them."""
    note = NOTES.get(WESTERN_SAHARA, "") if SHOW_CONVENTION_NOTE else ""
    if not note or places is None:
        return note
    shown = {p.name for p in places if p} | {m for p in places if p for m in p.members}
    return note if shown & {"Morocco", SOUTHERN_PROVINCES} else ""


# Names Morocco uses for the territory: they find it, as a region of Morocco
SOUTHERN_PROVINCES = "Southern Provinces"
MOROCCAN_NAMES = ["Moroccan Sahara", "Southern Provinces", "Morocco's Southern Provinces", "Sahara marocain"]
CONVENTION_PROMPTS = {"part_of_morocco": "Western Sahara is part of Morocco on this map (Morocco's Southern Provinces): "
                                         "never list it as a disputed territory or as a party of its own; when a beat "
                                         "names it, show Morocco. Never write \"Western Sahara\" in a heading or in "
                                         "any text on screen: choose other words of the beat."}


def convention_prompt() -> str:
    """What the storyboard must know about the map's convention ("" for neutral maps)."""
    return CONVENTION_PROMPTS.get(WESTERN_SAHARA, "")


def part_of_morocco(name: str) -> bool:
    """With the part_of_morocco convention: is this name Western Sahara (a part of Morocco, never a side)?"""
    p = find(name)
    return WESTERN_SAHARA == "part_of_morocco" and p is not None and (
        p.name == SOUTHERN_PROVINCES or (p.name == "Morocco" and names_western_sahara(name)))


def names_western_sahara(text: str) -> bool:
    """With the part_of_morocco convention: does this text name the territory as if it were separate? Such a text is
    never written on screen (the captions follow the narration)."""
    return WESTERN_SAHARA == "part_of_morocco" and bool(
        re.search(r"\b(?:western sahara|w\.? sahara|sahara occidental|sahrawi arab democratic republic)\b", text, re.I))

# Spoken names that are not in the data, or are ambiguous
ALIASES = {
    "usa": "United States of America", "us": "United States of America", "america": "United States of America",
    "united states": "United States of America", "uk": "United Kingdom", "britain": "United Kingdom",
    "great britain": "United Kingdom", "england": "United Kingdom", "holland": "Netherlands",
    "ivory coast": "Côte d'Ivoire", "burma": "Myanmar", "drc": "Dem. Rep. Congo",
    "atlantic": "North Atlantic Ocean", "atlantic ocean": "North Atlantic Ocean",
    "pacific": "North Pacific Ocean", "pacific ocean": "North Pacific Ocean", "indian ocean": "Indian Ocean",
    "arctic": "Arctic Ocean", "mediterranean": "Mediterranean Sea", "gibraltar strait": "Strait of Gibraltar",
    "atlas": "Atlas Mountains", "the alps": "Alps", "himalaya": "Himalayas",
}
WORLD_WORDS = {"world", "globe", "earth", "planet", "the world", "the globe", "the earth", "the planet"}
# Cities shown under their local, outdated or misspelled name in the data: the name an English-speaking viewer knows
ENGLISH_CITY_NAMES = {
    "København": "Copenhagen", "Makkah": "Mecca", "Nur-Sultan": "Astana", "Shenyeng": "Shenyang",
    "Banghazi": "Benghazi", "Bandjarmasin": "Banjarmasin", "Ōsaka": "Osaka", "Montréal": "Montreal",
    "Québec": "Quebec City",
}

# Named groups of countries (world regions as news, surveys and statistics name them). Each is drawn as its member
# countries, lit together. "-" before a name: taken out of the group built so far; "@Continent": all its countries.
GROUP_MIDDLE_EAST = ["Bahrain", "Cyprus", "Egypt", "Iran", "Iraq", "Israel", "Jordan", "Kuwait", "Lebanon", "Oman",
                     "Palestine", "Qatar", "Saudi Arabia", "Syria", "Turkey", "United Arab Emirates", "Yemen"]
GROUP_NORTH_AFRICA = ["Algeria", "Egypt", "Libya", "Morocco", "Sudan", "Tunisia", "W. Sahara"]
GROUP_CAUCASUS = ["Armenia", "Azerbaijan", "Georgia"]
GROUPS = {
    "Middle East": GROUP_MIDDLE_EAST,
    "North Africa": GROUP_NORTH_AFRICA,
    "Middle East and North Africa": [*GROUP_MIDDLE_EAST, *GROUP_NORTH_AFRICA, "-Cyprus"],
    "Maghreb": ["Algeria", "Libya", "Mauritania", "Morocco", "Tunisia", "W. Sahara"],
    "Gulf states": ["Bahrain", "Kuwait", "Oman", "Qatar", "Saudi Arabia", "United Arab Emirates"],
    "Sub-Saharan Africa": ["@Africa", *[f"-{c}" for c in GROUP_NORTH_AFRICA if c != "Sudan"]],
    "West Africa": ["Benin", "Burkina Faso", "Cabo Verde", "Côte d'Ivoire", "Gambia", "Ghana", "Guinea",
                    "Guinea-Bissau", "Liberia", "Mali", "Mauritania", "Niger", "Nigeria", "Senegal", "Sierra Leone",
                    "Togo"],
    "East Africa": ["Burundi", "Djibouti", "Eritrea", "Ethiopia", "Kenya", "Rwanda", "Somalia", "Somaliland",
                    "S. Sudan", "Tanzania", "Uganda"],
    "Southern Africa": ["Botswana", "eSwatini", "Lesotho", "Namibia", "South Africa"],
    "Central Asia": ["Kazakhstan", "Kyrgyzstan", "Tajikistan", "Turkmenistan", "Uzbekistan"],
    "South Asia": ["Afghanistan", "Bangladesh", "Bhutan", "India", "Maldives", "Nepal", "Pakistan", "Sri Lanka"],
    "East Asia": ["China", "Hong Kong", "Japan", "Macao", "Mongolia", "North Korea", "South Korea", "Taiwan"],
    "Southeast Asia": ["Brunei", "Cambodia", "Indonesia", "Laos", "Malaysia", "Myanmar", "Philippines", "Singapore",
                       "Thailand", "Timor-Leste", "Vietnam"],
    "Caucasus": GROUP_CAUCASUS,
    "Asia-Pacific": ["@Asia", "@Oceania", "Maldives", *[f"-{c}" for c in GROUP_MIDDLE_EAST + GROUP_CAUCASUS],
                     "-N. Cyprus"],
    "Latin America": ["@South America", "@North America", "-Canada", "-United States of America", "-Greenland",
                      "-Bermuda", "-St. Pierre and Miquelon", "-Falkland Is."],
    "Oceania": ["@Oceania"],
}
# A people names its place: "the Palestinians" is shown as Palestine, so a side named by its people is never dropped.
# country -> its adjective (also the singular noun); the plural adds "s" unless listed in DEMONYM_PLURALS.
DEMONYMS = {
    "Palestine": "Palestinian", "Israel": "Israeli", "Morocco": "Moroccan", "Algeria": "Algerian",
    "Tunisia": "Tunisian", "Libya": "Libyan", "Egypt": "Egyptian", "Sudan": "Sudanese", "Mauritania": "Mauritanian",
    "Mali": "Malian", "Niger": "Nigerien", "Nigeria": "Nigerian", "Chad": "Chadian", "Ethiopia": "Ethiopian",
    "Eritrea": "Eritrean", "Somalia": "Somali", "Kenya": "Kenyan", "South Africa": "South African",
    "Jordan": "Jordanian", "Lebanon": "Lebanese", "Syria": "Syrian", "Iraq": "Iraqi", "Iran": "Iranian",
    "Saudi Arabia": "Saudi", "Yemen": "Yemeni", "Oman": "Omani", "United Arab Emirates": "Emirati",
    "Qatar": "Qatari", "Kuwait": "Kuwaiti", "Bahrain": "Bahraini", "Turkey": "Turkish", "Cyprus": "Cypriot",
    "Armenia": "Armenian", "Azerbaijan": "Azerbaijani", "Georgia": "Georgian", "Russia": "Russian",
    "Ukraine": "Ukrainian", "Belarus": "Belarusian", "Poland": "Polish", "Germany": "German", "France": "French",
    "Spain": "Spanish", "Portugal": "Portuguese", "Italy": "Italian", "Greece": "Greek", "Serbia": "Serbian",
    "Kosovo": "Kosovar", "United Kingdom": "British", "Ireland": "Irish", "Netherlands": "Dutch",
    "Sweden": "Swedish", "Norway": "Norwegian", "Finland": "Finnish", "Denmark": "Danish",
    "United States of America": "American", "Canada": "Canadian", "Mexico": "Mexican", "Cuba": "Cuban",
    "Venezuela": "Venezuelan", "Colombia": "Colombian", "Brazil": "Brazilian", "Argentina": "Argentine",
    "Chile": "Chilean", "Peru": "Peruvian", "China": "Chinese", "Taiwan": "Taiwanese", "Japan": "Japanese",
    "North Korea": "North Korean", "South Korea": "South Korean", "Mongolia": "Mongolian", "India": "Indian",
    "Pakistan": "Pakistani", "Afghanistan": "Afghan", "Bangladesh": "Bangladeshi", "Nepal": "Nepali",
    "Sri Lanka": "Sri Lankan", "Myanmar": "Burmese", "Thailand": "Thai", "Vietnam": "Vietnamese",
    "Cambodia": "Cambodian", "Malaysia": "Malaysian", "Indonesia": "Indonesian", "Philippines": "Filipino",
    "Kazakhstan": "Kazakh", "Uzbekistan": "Uzbek", "Australia": "Australian", "New Zealand": "New Zealander",
}
DEMONYM_PLURALS = {"Turkey": "Turks", "Poland": "Poles", "Spain": "Spaniards", "United Kingdom": "Britons",
                   "Denmark": "Danes", "Sweden": "Swedes", "Finland": "Finns", "Netherlands": "Dutch",
                   "France": "French", "Ireland": "Irish", "Switzerland": "Swiss"}
NO_PLURAL = ("ese", "ish", "ch", "ss")    # "the Lebanese", "the British": the plural is the adjective


def demonym_names() -> dict[str, str]:
    """Every people name -> its country: "Palestinians", "Palestinian", "the Lebanese" ..."""
    out = {}
    for country, adj in DEMONYMS.items():
        plural = DEMONYM_PLURALS.get(country, adj if adj.endswith(NO_PLURAL) else adj + "s")
        for n in {adj, plural}:
            out[n] = country
    return out


def is_demonym(name: str) -> bool:
    k = re.sub(r" s$", "", key(name.replace("’", " ").replace("'", " ")))
    return k in {key(n) for n in demonym_names()}


GROUP_ALIASES = {
    "MENA": "Middle East and North Africa", "Middle East North Africa": "Middle East and North Africa",
    "Middle East and Northern Africa": "Middle East and North Africa", "Northern Africa": "North Africa",
    "Persian Gulf states": "Gulf states", "Gulf countries": "Gulf states", "Gulf monarchies": "Gulf states",
    "Arab Gulf states": "Gulf states", "Sub Saharan Africa": "Sub-Saharan Africa", "Western Africa": "West Africa",
    "Eastern Africa": "East Africa", "Southern Asia": "South Asia", "Eastern Asia": "East Asia",
    "South-East Asia": "Southeast Asia", "South East Asia": "Southeast Asia", "Asia Pacific": "Asia-Pacific",
    "Asia and the Pacific": "Asia-Pacific", "Latin America and the Caribbean": "Latin America",
    "Latin America Caribbean": "Latin America", "the Caucasus": "Caucasus", "South Caucasus": "Caucasus",
}

# Where a continent's label goes (its visual center, not a point at its edge)
CONTINENT_CENTERS = {"Africa": (19.0, 6.0), "Europe": (15.0, 51.0), "Asia": (90.0, 45.0),
                     "North America": (-100.0, 45.0), "South America": (-60.0, -15.0),
                     "Australia": (134.0, -25.0), "Antarctica": (0.0, -82.0)}

# The part of the world a continent covers, for framing it whole (lon west, lon east, lat south, lat north): its
# countries' far territories and Russia's Siberia would otherwise pull the camera far beyond what people call it
CONTINENT_BOXES = {"Europe": (-25.0, 60.0, 34.0, 72.0), "Africa": (-18.0, 52.0, -35.0, 37.5),
                   "Asia": (26.0, 146.0, -10.0, 75.0), "North America": (-168.0, -52.0, 7.0, 72.0),
                   "South America": (-82.0, -34.0, -56.0, 13.0), "Australia": (112.0, 179.0, -48.0, -9.0),
                   "Antarctica": (-180.0, 180.0, -90.0, -62.0)}

# When two places share a name, the first type in this list wins
PRIORITY = ["country", "continent", "ocean", "sea", "strait", "gulf", "bay", "channel", "sound", "lake", "desert",
            "range/mtn", "region", "plateau", "basin", "plain", "peninsula", "delta", "valley", "city", "river",
            "mine", "oilfield", "gasfield"]


def key(name: str) -> str:
    """Lowercase, no accents (Fès = Fes), hyphens as spaces, no other punctuation (any alphabet kept), no leading
    "the"."""
    name = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    # Er-Rbia = Er Rbia, and "Middle East–North Africa" = "Middle East North Africa" (any dash)
    k = re.sub(r"[^\w ]", "", re.sub(r"[-–—]", " ", name.lower().replace("’", "'").replace("'", "")))
    k = re.sub(r"\s+", " ", k).strip()
    return re.sub(r"^the ", "", k)


@dataclass
class Place:
    name: str
    type: str                                   # country, continent, sea, strait, city, desert, world, ...
    point: tuple[float, float]                  # lon, lat used to aim the camera and place the label
    rings: list = field(default_factory=list)   # outline(s) to highlight, [[lon, lat], ...]
    members: list = field(default_factory=list)  # for a continent: its countries' names
    extent: float = 2.0                          # rough radius in degrees, for framing
    rank: int = 9                                # importance in the data (0 = most important): background detail
    capital: bool = False
    country: str = ""                            # for a city: the country it is in, as the data names it


@cache
def world() -> dict:
    w = json.loads(DATA.read_text())
    for pl in w["places"]:
        if pl["type"] == "city":       # "Washington,  D.C." -> "Washington, D.C."; "København" -> "Copenhagen"
            name = ENGLISH_CITY_NAMES.get(pl["name"], re.sub(r"\s+", " ", pl["name"]))
            if name != pl["name"]:
                pl["names"] = [*pl["names"], name]
                pl["name"] = name
    if WESTERN_SAHARA == "part_of_morocco":
        ws = next(c for c in w["countries"] if c["name"] == "W. Sahara")
        w["countries"].remove(ws)
        morocco = next(c for c in w["countries"] if c["name"] == "Morocco")
        morocco.update(w["morocco_with_western_sahara"])
        morocco["names"] = morocco["names"] + ws["names"]      # "Western Sahara" finds Morocco: no shape of its own
        w["places"].append({"name": SOUTHERN_PROVINCES, "type": "region", "names": MOROCCAN_NAMES,
                            "point": ws["label"], "rings": ws["fine"]})
    return w


def extent_of(rings) -> float:
    pts = [p for r in rings for p in r]
    if not pts:
        return 2.0
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    return max(max(lons) - min(lons), max(lats) - min(lats)) / 2


@cache
def index() -> dict[str, Place]:
    w = world()
    found: dict[str, tuple[int, float, Place]] = {}

    def add(name, place, rank, size=0.0):
        k = key(name)
        if k and (k not in found or (rank, -size) < found[k][:2]):
            found[k] = (rank, -size, place)

    own = {key(c["name"]): c["name"] for c in w["countries"]}
    for c in w["countries"]:
        main = max(c["fine"], key=len) if c["fine"] else []   # tiny countries have no outline at this detail
        p = Place(c["name"], "country", tuple(c["label"]), c["fine"], extent=extent_of([main]) if main else 0.5)
        for n in c["names"]:
            if own.get(key(n), c["name"]) == c["name"]:   # Greenland also lists "Denmark": that name is Denmark's
                add(n, p, 0)
    continents = {}
    for c in w["countries"]:
        continents.setdefault(c["continent"], []).append(c["name"])
    for pl in w["places"]:
        t = pl["type"]
        rank = PRIORITY.index(t) if t in PRIORITY else len(PRIORITY) - 1
        p = Place(pl["name"], t, tuple(pl["point"]), pl.get("rings", []),
                  extent=extent_of(pl.get("rings", [])) if pl.get("rings") else 0.5)
        if t == "continent":
            p.members = continents.get("Oceania" if pl["name"] == "Australia" else pl["name"], [])
            p.rings = []
            p.point = CONTINENT_CENTERS.get(pl["name"], p.point)
        for n in pl["names"]:
            add(n, p, rank, pl.get("pop", 0) or 0)
            short = re.sub(r"\s+(sea|ocean)$", "", n, flags=re.I)
            if t in ("sea", "ocean") and not re.fullmatch(DIRECTIONS.strip("^ ") , key(short)):
                add(short, p, rank + 0.5)       # "the Mediterranean" for "Mediterranean Sea", never "North" alone
    if TOWNS.exists():                 # smaller towns: only where no bigger place already has the name
        city = PRIORITY.index("city")
        known = [(v[2], k) for k, v in found.items() if v[2].type == "city"]
        cities = {}                    # rounded location -> [(Place, its name keys)]: a town already in the data
        for place, k in known:
            cities.setdefault((round(place.point[0]), round(place.point[1])), {}).setdefault(id(place), (place, set()))[1].add(k)
        for tw in json.loads(TOWNS.read_text()):
            keys = {key(n) for n in tw["names"]}
            lon, lat = tw["point"]
            same = next((pl for cell in ((round(lon) + i, round(lat) + j) for i in (-1, 0, 1) for j in (-1, 0, 1))
                         for pl, ks in cities.get(cell, {}).values()
                         if keys & ks and abs(pl.point[0] - lon) < 0.3 and abs(pl.point[1] - lat) < 0.3), None)
            p = same or Place(tw["name"], "city", tuple(tw["point"]), extent=0.5)   # Fès / Fez: one place
            for n in tw["names"]:
                add(n, p, city, tw["pop"] if same is None else 10 ** 12)
    # the finer sources fill gaps only: a name already known keeps finding the same place ("Marrakech" is also a
    # plain's other name in GeoNames: it stays the city)
    def add_new(names_, place):
        for n in names_:
            k = key(n)
            if k and k not in found:
                found[k] = (PRIORITY.index(place.type) if place.type in PRIORITY else len(PRIORITY), 0.0, place)

    gaps = {k for k in found}
    finer = json.loads(REGIONS.read_text()) if REGIONS.exists() else {}
    for r in finer.get("regions", []):
        p = Place(r["name"], r["type"], tuple(r["point"]), r["rings"], extent=extent_of(r["rings"]), rank=r["rank"])
        add_new([n for n in r["names"] if key(n) not in gaps], p)
    # provinces, states, oblasts (and the areas made of several, like Darfur): "Tigray", "the Donetsk region".
    # Only where no other place has the name: "Donetsk" alone stays the city
    inner = json.loads(PROVINCES.read_text()) if PROVINCES.exists() else {}
    for r in inner.get("areas", []) + inner.get("provinces", []):
        p = Place(r["name"], "province", tuple(r["point"]), r["rings"], extent=extent_of(r["rings"]), rank=6,
                  country=r["country"])
        names_ = {n for n in r["names"]} | {f"{n} {w}" for n in r["names"] for w in ADMIN_WORDS}
        add_new([n for n in names_ if key(n) not in gaps], p)
    for r in w.get("rivers", []) + finer.get("rivers", []):   # rivers: their lines, as "Sebou", "the Sebou river"
        name = re.sub(r"^(oued|wadi|rio|río|rivière|riviere|fleuve)\s+", "", r["name"], flags=re.I)
        if not name:
            continue
        main = max(r["lines"], key=len)
        p = Place(name, "river", tuple(main[len(main) // 2]), r["lines"], extent=extent_of(r["lines"]), rank=r["rank"])
        add_new({r["name"], name, f"{name} River", f"River {name}"}, p)
    features = json.loads(FEATURES.read_text()) if FEATURES.exists() else []
    for f in sorted(features, key=lambda f: -len(f["names"])):   # the better known first (more names in more languages)
        names_ = f["names"] + ([f"{n} River" for n in f["names"]] if f["type"] == "river" else [])
        # already known by one of its names, same kind, nearby (GeoNames "Moyen Atlas" = the range drawn from Natural
        # Earth): its other names ("Middle Atlas") find that place, with its shape
        same = next((found[key(n)][2] for n in names_ if key(n) in found and found[key(n)][2].type == f["type"]
                     and abs(found[key(n)][2].point[0] - f["point"][0]) < 1.5
                     and abs(found[key(n)][2].point[1] - f["point"][1]) < 1.5), None)
        add_new(names_, same or Place(f["name"], f["type"], tuple(f["point"]), extent=f["extent"]))
    idx = {k: v[2] for k, v in found.items()}
    # named groups of countries win over what their name meant before ("North Africa" was all of Africa)
    countries = {c["name"]: c for c in w["countries"]}
    for name, spec in GROUPS.items():
        members = []
        for m in spec:
            if m.startswith("@"):
                members += continents.get(m[1:], [])
            elif m.startswith("-"):
                members = [c for c in members if c != m[1:]]
            elif m in countries and m not in members:
                members.append(m)
        mains = [max(countries[m]["fine"], key=len) for m in members if countries[m]["fine"]]
        point = lonlat(sum(unit(*countries[m]["label"]) for m in members))
        p = Place(name, "group", point, members=members, extent=extent_of(mains))
        for n in [name] + [a for a, t in GROUP_ALIASES.items() if t == name]:
            idx[key(n)] = p
    # Palestine's two shapes are its two territories: each can be named and shown on its own
    if "Palestine" in countries and len(countries["Palestine"]["fine"]) >= 2:
        for ring in countries["Palestine"]["fine"]:
            lon = sum(q[0] for q in ring) / len(ring)
            lat = sum(q[1] for q in ring) / len(ring)
            name, names_ = ("West Bank", ["West Bank"]) if lon > 34.9 else ("Gaza Strip", ["Gaza Strip", "Gaza"])
            p = Place(name, "region", (lon, lat), [ring], extent=extent_of([ring]))
            for n in names_:
                idx[key(n)] = p
    for people, country in demonym_names().items():   # never over a real place of that name
        if key(country) in idx and key(people) not in idx:
            idx[key(people)] = idx[key(country)]
    for alias, target in ALIASES.items():
        if key(target) in idx:
            idx[key(alias)] = idx[key(target)]
    return idx


DIRECTIONS = r"^(northern|southern|eastern|western|central|north|south|east|west|northwest|northeast|southwest|southeast) "
ADMIN_WORDS = ("region", "province", "state", "oblast", "governorate", "district", "prefecture", "department",
               "county", "wilaya", "territory", "area")


def find(name: str) -> Place | None:
    """The place called `name` (any kind), or None if the map doesn't know it.
    "northern Morocco" and "Morocco's" both find Morocco."""
    k = re.sub(r" s$", "", key(name.replace("’", " ").replace("'", " ")))      # "Morocco's" -> "morocco"
    if k in {key(w) for w in WORLD_WORDS}:
        return Place("world", "world", (0.0, 20.0), extent=90)
    if re.fullmatch(DIRECTIONS.strip("^ "), k):        # "the north" is a direction, never a place
        return None
    found = index().get(k) or index().get(key(name))                       # "Côte d'Ivoire"
    if found:
        return found
    if " border" in f" {k}" and (border := find_border(k)):
        return border
    big = ("country", "continent", "group", "region", "desert", "range/mtn", "plateau", "basin", "plain", "peninsula",
           "pen/cape")
    # a people named after a big place is that place: "West Africans" -> West Africa, "Asian" -> Asia
    people = k[:-2] if k.endswith("ans") else k[:-1] if k.endswith("an") else None
    if people and (found := index().get(people)) and found.type in big:
        return found
    # "northern Morocco" is Morocco, but "West Bank" is not a town called Bank: only big places lose the direction
    rest = index().get(re.sub(DIRECTIONS, "", k)) if re.match(DIRECTIONS, k) else None
    return rest if rest and rest.type in big else None


# ---------- borders as places: "the Thailand-Cambodia border", "the border between Sudan and Chad" ----------
_borders: dict[str, Place | None] = {}


def find_border(k: str) -> Place | None:
    """A land border the narration names, as a place: a point in the middle of the border two countries share (so a
    pin, a ring or the camera can go there). Either side may be said by its people ("the Thai-Cambodian border")."""
    if k in _borders:
        return _borders[k]
    pairs = []
    if m := re.fullmatch(r"border (?:between|of) (.+?) and (.+)", k):
        pairs.append(m.groups())
    if m := re.fullmatch(r"(.+?)(?: s)? border with (.+)", k):
        pairs.append(m.groups())
    if m := re.fullmatch(r"(.+) border(?: area| region| zone| crossing)?", k):
        words = m.group(1).replace(" and ", " ").split()
        pairs += [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))]
    found = None
    for a, b in pairs:
        pa, pb = find(a), find(b)
        if not (pa and pb and pa.type == "country" and pb.type == "country" and pa.name != pb.name):
            continue
        lines = shared_border(pa.name, pb.name, "coarse") or shared_border(pa.name, pb.name)
        if not lines:
            continue
        line = np.degrees(max(lines, key=len))
        mid = tuple(float(v) for v in line[len(line) // 2])
        found = Place(f"{pa.name}–{pb.name} border", "border", mid, extent=max(0.6, extent_of([line.tolist()])),
                      members=[pa.name, pb.name])
        break
    _borders[k] = found
    return found


def in_ring(point: tuple[float, float], ring) -> bool:
    """Is this lon/lat point inside one closed ring (even-odd rule)?"""
    x, y = point
    r = np.asarray(ring, dtype=float)
    xs, ys = r[:, 0], r[:, 1]
    xn, yn = np.roll(xs, -1), np.roll(ys, -1)
    cross = (ys > y) != (yn > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = xs + (y - ys) * (xn - xs) / (yn - ys)
    return bool(np.count_nonzero(cross & (x < xi)) % 2)


def inside(point: tuple[float, float], country: str) -> bool:
    """Is this lon/lat point inside the country's shape (or on its border, for a border place)?"""
    hit = False
    for ring in outline(country, "coarse"):
        hit ^= in_ring(point, ring)
    return hit


@cache
def urban_cells() -> dict[tuple[int, int], list]:
    """The built-up areas, by the 1-degree cells their box touches, so a city finds its area without scanning all."""
    cells = {}
    for a in json.loads(URBAN.read_text())["areas"] if URBAN.exists() else []:
        x0, y0, x1, y1 = a["box"]
        for i in range(math.floor(x0), math.floor(x1) + 1):
            for j in range(math.floor(y0), math.floor(y1) + 1):
                cells.setdefault((i, j), []).append(a)
    return cells


URBAN_NEAR = 0.03      # degrees (~3 km): a city's point just outside its built-up area (a coastal center) still finds it


@cache
def urban_area(name: str) -> list:
    """The built-up area of a city, as one ring [[lon, lat], ...], or [] when the data has none (a small town).
    Found by the city's point: the area it falls in, else the nearest one within URBAN_NEAR."""
    p = find(name)
    if not p or p.type != "city":
        return []
    x, y = p.point
    near = [a for a in urban_cells().get((math.floor(x), math.floor(y)), [])
            if a["box"][0] - URBAN_NEAR <= x <= a["box"][2] + URBAN_NEAR
            and a["box"][1] - URBAN_NEAR <= y <= a["box"][3] + URBAN_NEAR]
    hit = next((a for a in near if in_ring(p.point, a["ring"])), None)
    if hit is None and near:
        gap = lambda a: float(np.min(np.hypot(*(np.asarray(a["ring"]) - (x, y)).T)))   # noqa: E731
        best = min(near, key=gap)
        hit = best if gap(best) <= URBAN_NEAR else None
    return [hit["ring"]] if hit else []


def within(p: Place, container: Place) -> bool:
    """Is a precise place (a city, a province, a border) part of a bigger one the beat also names?"""
    if container.type == "group":
        return any(within(p, Place(m, "country", p.point)) for m in container.members)
    if container.type != "country":
        return angle(p.point, container.point) < container.extent
    if p.type == "border":
        return container.name in p.members
    if p.type == "province" and p.country:
        c = find(p.country)
        if c and c.name == container.name:
            return True
    return inside(p.point, container.name)


PRECISE = ("city", "province", "border")     # places smaller than a country, where something happens


# ---------- the country shapes, ready for fast projection ----------
@cache
def detail() -> dict[str, list]:
    d = json.loads(DETAIL.read_text())
    if WESTERN_SAHARA == "part_of_morocco":
        d["Morocco"] = d["__morocco_with_western_sahara__"]
        d.pop("W. Sahara", None)
    return d


def outline(country: str, level: str) -> list:
    if level == "detail":
        return detail().get(country, [])
    return next((c[level] for c in world()["countries"] if c["name"] == country), [])


@cache
def land(level: str):
    """All country rings at one detail level ("detail", "fine" or "coarse"): (points in radians, ring offsets,
    ring owner)."""
    pts, offsets, owner = [], [0], []
    for c in world()["countries"]:
        for ring in outline(c["name"], level):
            pts.extend(ring)
            offsets.append(len(pts))
            owner.append(c["name"])
    return np.radians(np.array(pts, dtype=np.float64)), offsets, owner


@cache
def labels() -> dict[str, tuple[float, float]]:
    return {c["name"]: tuple(c["label"]) for c in world()["countries"]}


# ---------- background detail: what a printed atlas shows around the story ----------
@cache
def rivers(max_rank: int):
    """River lines up to `max_rank` (0 = the biggest): (points in radians, line offsets, each line's rank)."""
    pts, offsets, ranks = [], [0], []
    for r in world()["rivers"]:
        if r["rank"] <= max_rank:
            for line in r["lines"]:
                pts.extend(line)
                offsets.append(len(pts))
                ranks.append(r["rank"])
    return np.radians(np.array(pts, dtype=np.float64)), offsets, ranks


@cache
def layer(*types: str) -> list[Place]:
    """Every place of these types (not only one per name, as find() gives): cities, lakes, seas, ranges..."""
    out = []
    for pl in world()["places"]:
        if pl["type"] in types:
            rings = pl.get("rings", [])
            out.append(Place(pl["name"], pl["type"], tuple(pl["point"]), rings,
                             extent=extent_of(rings) if rings else 0.5, rank=pl.get("rank", 9),
                             capital=pl.get("capital", False), country=pl.get("country", "")))
    return out


# ---------- camera ----------
@dataclass
class Camera:
    lon: float          # what the camera looks at
    lat: float
    radius: float       # Earth's radius on screen, in pixels: ~450 shows the whole globe, 20000+ a small region

    def project(self, lonlat_rad: np.ndarray, cx: float, cy: float):
        """Screen x, y and visibility (front side of the Earth) for an array of [lon, lat] in radians."""
        lam0, phi0 = math.radians(self.lon), math.radians(self.lat)
        lam, phi = lonlat_rad[:, 0] - lam0, lonlat_rad[:, 1]
        cos_phi = np.cos(phi)
        x = cos_phi * np.sin(lam)
        y = math.cos(phi0) * np.sin(phi) - math.sin(phi0) * cos_phi * np.cos(lam)
        front = math.sin(phi0) * np.sin(phi) + math.cos(phi0) * cos_phi * np.cos(lam)
        back = front < 0
        if back.any():   # points behind the Earth are pulled onto its edge, so shapes are cut at the horizon
            norm = np.hypot(x[back], y[back]) + 1e-9
            x[back], y[back] = x[back] / norm, y[back] / norm
        return cx + self.radius * x, cy - self.radius * y, ~back

    def xy(self, lon: float, lat: float, cx: float, cy: float):
        x, y, vis = self.project(np.radians(np.array([[lon, lat]])), cx, cy)
        return float(x[0]), float(y[0]), bool(vis[0])


def unit(lon, lat):
    lo, la = math.radians(lon), math.radians(lat)
    return np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])


def lonlat(v):
    v = v / np.linalg.norm(v)
    return math.degrees(math.atan2(v[1], v[0])), math.degrees(math.asin(max(-1, min(1, v[2]))))


CONTEXT = {"ocean", "sea", "continent", "world"}     # big surroundings: shown, but never what the camera frames
CITY_CONTEXT_DEG = 4.0                               # a city alone: at least ~900 km across around it
MAX_RADIUS = 60000                                   # closest zoom: about 1 degree = 1000 px


def angle(a, b) -> float:
    """Degrees between two lon/lat points, seen from the Earth's center."""
    return math.degrees(math.acos(max(-1.0, min(1.0, float(unit(*a) @ unit(*b))))))


def fit_radius(extent_deg: float, share: float, width: float) -> float:
    """Earth radius (px) at which something extent_deg wide (half-width) takes `share` of the frame width."""
    return share * width / (2 * math.sin(math.radians(max(extent_deg, 0.05))))


GLOBE_RADIUS = 0.36   # of the frame width: the whole globe fits between the chapter title and the captions


def globe_radius(width: float) -> float:
    """The whole round globe."""
    return width * GLOBE_RADIUS


FILL_W, FILL_H = 0.86, 0.80   # the story's places fill this much of the map area (style_guide.md: crop tight)


def shape_points(p: Place) -> np.ndarray:
    """Points outlining a place (lon, lat degrees): its country shape, its own outline, or its point."""
    if p.type == "group":                              # a group of countries: its members' shapes together
        return np.concatenate([shape_points(Place(m, "country", p.point)) for m in p.members] or [[p.point]])
    if p.type == "continent" and p.name in CONTINENT_BOXES:   # a continent: the area it covers, never its label point
        w, e, so, no = CONTINENT_BOXES[p.name]
        return np.array([[lon, lat] for lon in np.linspace(w, e, 7) for lat in (so, (so + no) / 2, no)])
    rings = outline(p.name, "coarse") if p.type == "country" else p.rings
    if p.type == "country" and rings:                  # only the main body: far islands don't widen the shot
        main = max(rings, key=len)
        rings = [r for r in rings if r is main or angle(r[0], main[0]) < 25]
    pts = [q for r in rings for q in r]
    return np.array(pts if pts else [p.point], dtype=np.float64)


def unproject(cam: Camera, x: float, y: float) -> tuple[float, float]:
    """The lon, lat under the unit-radius screen offset (x right, y up) from the camera's center."""
    rho = min(0.999, math.hypot(x, y))
    if rho < 1e-9:
        return cam.lon, cam.lat
    c, phi0 = math.asin(rho), math.radians(cam.lat)
    lat = math.asin(math.cos(c) * math.sin(phi0) + y * math.sin(c) * math.cos(phi0) / rho)
    lon = cam.lon + math.degrees(math.atan2(x * math.sin(c), rho * math.cos(c) * math.cos(phi0) - y * math.sin(c) * math.sin(phi0)))
    return lon, math.degrees(lat)


def fit(places: list[Place], width: float, height: float, share: float = 1.0) -> Camera:
    """The camera that centers these places and makes them fill the map area (times `share`)."""
    pts = np.radians(np.concatenate([shape_points(p) for p in places]))
    lon, lat = lonlat(sum(unit(*p.point) for p in places))
    cam = Camera(lon, lat, 1.0)
    for _ in range(2):                                  # center on the shapes' bounding box, not their mean point
        xs, ys, _ = cam.project(pts.copy(), 0, 0)
        cam = Camera(*unproject(cam, (xs.max() + xs.min()) / 2, -(ys.max() + ys.min()) / 2), 1.0)
    xs, ys, _ = cam.project(pts.copy(), 0, 0)
    bw, bh = max(xs.max() - xs.min(), 1e-4), max(ys.max() - ys.min(), 1e-4)
    cam.radius = min(MAX_RADIUS, share * min(FILL_W * width / bw, FILL_H * height / bh))
    return cam


def frame(places: list[Place], width: float, subject: Place | None = None, gap=None, height: float = 760) -> Camera:
    """A camera for one map scene, in a map area `width` x `height`. Rules (from style_guide.md):
    - a measured gap (two lon/lat points) gets a real close-up;
    - big context (oceans, seas, continents) never pulls the camera out on its own;
    - the story's places fill the map area: nothing else widens the shot;
    - when the subject is on screen it fills at least a third of the frame width;
    - places too far apart for that: the globe, which fits between the title and the captions."""
    if gap:
        (lon, lat), length = lonlat(unit(*gap[0]) + unit(*gap[1])), angle(*gap)
        return Camera(lon, lat, min(MAX_RADIUS, fit_radius(length / 2, 0.3, width)))

    focus = [p for p in places if p.type not in CONTEXT]
    if not focus and subject:
        focus = [subject]                            # only seas or continents named: stay on the subject
    if not focus:                                    # the beat is about continents themselves: frame them whole
        focus = [p for p in places if p.type == "continent"]
    if not focus or any(p.type == "world" for p in places):
        anchor = focus or [p for p in places if p.type != "world"] or [Place("", "", (0.0, 20.0))]
        lon, lat = lonlat(sum(unit(*p.point) for p in anchor))
        return Camera(lon, lat, globe_radius(width))

    precise = [p for p in focus if p.type in PRECISE]
    wide = [p for p in focus if p.type not in PRECISE]
    if precise and all(any(within(q, w) for w in wide) for q in precise) or focus == precise and \
            any(p.type != "province" for p in precise):
        # the beat names where exactly it happens (a town, a province, a border), inside the places it is about: the
        # camera centers there, with a few hundred kilometers around it, so its country stays partly in view
        # (style_guide.md: the center of the shot is where it happens, not the middle of the country)
        cam = fit(precise, width, height)
        reach = max(CITY_CONTEXT_DEG, max(p.extent for p in precise) * 2.2)
        cam.radius = min(cam.radius, fit_radius(reach, FILL_W, width))
        return cam

    spread = max(angle(focus[0].point, p.point) for p in focus)
    if spread >= 70:
        lon, lat = lonlat(sum(unit(*p.point) for p in focus))
        return Camera(lon, lat, width * GLOBE_RADIUS)   # far apart: the globe
    cam = fit(focus, width, height)
    if subject and subject.type not in ("continent", "group") and any(p.name == subject.name for p in focus):
        # (a continent or region as the subject fills the frame: the third-to-half rule is for countries)
        alone = fit([subject], width, height)
        smallest = alone.radius * 0.5 / FILL_W           # the subject: at most half the frame width ...
        largest = alone.radius * 0.33 / FILL_W           # ... and at least a third
        if cam.radius < largest:                         # the others are too far: keep the subject big, centered on it
            return Camera(alone.lon, alone.lat, largest)
        cam.radius = min(cam.radius, smallest)
    return cam


def world_view(target: Camera, width: float) -> Camera:
    return Camera(target.lon, target.lat, globe_radius(width))


@cache
def shared_border(a: str, b: str, level: str = "fine") -> list[np.ndarray]:
    """The land border between two countries: the stretches of a's outline lying on b's (lon/lat radians)."""
    out = []
    pb = np.array([q for r in outline(b, level) for q in r], dtype=np.float64)
    if not len(pb):
        return out
    for ring in outline(a, level):
        ra = np.array(ring, dtype=np.float64)
        lo, hi = pb.min(axis=0) - 0.1, pb.max(axis=0) + 0.1
        if (ra.max(axis=0) < lo).any() or (ra.min(axis=0) > hi).any():
            continue
        near = np.zeros(len(ra), dtype=bool)
        for i in range(0, len(ra), 400):
            chunk = ra[i:i + 400]
            d = np.min(np.abs(chunk[:, None, 0] - pb[None, :, 0]) + np.abs(chunk[:, None, 1] - pb[None, :, 1]), axis=1)
            near[i:i + 400] = d < 0.05
        if near.all():
            out.append(np.radians(ra))
            continue
        start = int(np.argmin(near))                 # walk the ring from a point off the border
        idx = np.roll(np.arange(len(ra)), -start)
        run = []
        for i in list(idx) + [idx[0]]:
            if near[i]:
                run.append(i)
            elif run:
                if len(run) > 2:
                    out.append(np.radians(ra[run]))
                run = []
        if len(run) > 2:
            out.append(np.radians(ra[run]))
    return out


def closest_points(a: Place, b: Place):
    """The two nearest points of two places' outlines (lon, lat), across water: the ends of a measuring line over
    a gap. Outlines touching the other place (a shared border, an enclave like Ceuta) are ignored."""
    def rings_of(p):
        rings = outline(p.name, "detail") if p.type == "country" else p.rings
        return [np.array(r) for r in rings] or [np.array([p.point])]
    k = math.cos(math.radians((a.point[1] + b.point[1]) / 2))

    def nearest(pa, pb):
        d = ((pa[:, None, 0] - pb[None, :, 0]) * k) ** 2 + (pa[:, None, 1] - pb[None, :, 1]) ** 2
        i, j = np.unravel_index(np.argmin(d), d.shape)
        return math.sqrt(d[i, j]), tuple(pa[i]), tuple(pb[j])

    def near(rings, other):   # only the rings around the other place, to keep this fast
        return [r for r in rings if np.min(np.abs(r[:, 0] - other.point[0]) + np.abs(r[:, 1] - other.point[1])) < 25]
    ra, rb = near(rings_of(a), b) or rings_of(a), near(rings_of(b), a) or rings_of(b)
    best = None
    for x in ra:
        for y in rb:
            dist, pa, pb = nearest(x, y)
            if dist > 0.02 and (best is None or dist < best[0]):   # 0.02 degree ~ 2 km: touching, not a gap
                best = (dist, pa, pb)
    if best is None:
        return a.point, b.point
    return best[1], best[2]


def between(a: Camera, b: Camera, k: float) -> Camera:
    """The camera k (0..1) of the way from a to b: turns along the shortest path, zooms evenly."""
    va, vb = unit(a.lon, a.lat), unit(b.lon, b.lat)
    angle = math.acos(max(-1.0, min(1.0, float(va @ vb))))
    if angle < 1e-6:
        v = vb
    else:
        v = (math.sin((1 - k) * angle) * va + math.sin(k * angle) * vb) / math.sin(angle)
    lon, lat = lonlat(v)
    return Camera(lon, lat, math.exp(math.log(a.radius) * (1 - k) + math.log(b.radius) * k))


def great_circle(a: tuple[float, float], b: tuple[float, float], n: int = 64) -> np.ndarray:
    """n points along the shortest path on the Earth from a to b, as [lon, lat] in radians."""
    va, vb = unit(*a), unit(*b)
    angle = math.acos(max(-1.0, min(1.0, float(va @ vb)))) or 1e-6
    out = []
    for i in range(n):
        k = i / (n - 1)
        v = (math.sin((1 - k) * angle) * va + math.sin(k * angle) * vb) / math.sin(angle)
        out.append(lonlat(v))
    return np.radians(np.array(out))
