"""Builds src/storysmith_agent/data/provinces.json from Natural Earth's states and provinces (public domain): ~4,600
first-level areas inside countries (an oblast, a state, a province, a governorate), with their shapes, so a news reel
can center on "the Donetsk region" or "Tigray" instead of the whole country. Also the areas Natural Earth groups
several of them into, when the group's name is in its members' names ("Darfur" = North, South, West, Central and
East Darfur).

Download ne_10m_admin_1_states_provinces.geojson
(https://github.com/nvkelso/natural-earth-vector/tree/master/geojson) into a folder, then:

    uv run --with shapely python scripts/build_provinces.py <folder>
"""

import json
import re
import sys
import unicodedata
from pathlib import Path

from shapely.geometry import MultiPolygon, Polygon, shape
from shapely.ops import unary_union

OUT = Path(__file__).parents[1] / "src" / "storysmith_agent" / "data" / "provinces.json"
TOL = 0.02                     # simplification in degrees: enough for a soft highlighted area


def plain(name: str) -> str:
    """Lowercase, no accents, letters only: to compare two spellings of one name."""
    name = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return re.sub(r"[^a-z]", "", name.lower())


def rings(geom) -> list:
    g = geom.simplify(TOL, preserve_topology=True)
    polys = list(g.geoms) if isinstance(g, MultiPolygon) else [g] if isinstance(g, Polygon) else []
    out = []
    for p in polys:
        pts = [[round(x, 3), round(y, 3)] for x, y in p.exterior.coords[:-1]]
        if len(pts) >= 3:
            out.append(pts)
    return out


DIRECTIONS = {"north", "south", "east", "west", "northern", "southern", "eastern", "western", "central", "upper",
              "lower", "new", "nord", "sud", "est", "ouest"}


# grouped-area names that are ordinary words, never a place a narrator means ("the highlands", "the river")
COMMON = {"end", "hill", "district", "river", "highlands", "cape", "islands", "coast", "valley", "region", "area"}


def shown_name(p: dict) -> str:
    """The English name, unless the data's English name is a different place by mistake (it says "West Soudan" for
    Western Darfur): its main word must be in one of the other spellings ("Kivu" in "Nord-Kivu")."""
    others = [plain(p.get(k) or "") for k in ("name", "woe_name", "gn_name")]
    en = (p.get("name_en") or "").strip()
    core = [plain(w) for w in re.split(r"[\s\-']+", en) if plain(w) and plain(w) not in DIRECTIONS]
    if en and all(any(w[:4] in o for o in others) for w in core):     # "Sinai" in "Shamal Sina'"
        return en
    return (p.get("woe_name") or p.get("name") or en).strip()


def main(src: Path):
    provinces, groups = [], {}
    for f in json.loads((src / "ne_10m_admin_1_states_provinces.geojson").read_text())["features"]:
        p = f["properties"]
        g = shape(f["geometry"]).buffer(0)
        name = shown_name(p)
        shape_rings = rings(g)
        if not name or not shape_rings:
            continue
        names = {name}
        for k in ("name", "name_en", "woe_name", "gn_name"):
            if p.get(k):
                names.add(p[k].strip())
        names |= {n.strip() for n in (p.get("name_alt") or "").split("|") if n.strip()}
        if name != (p.get("name_en") or name):      # a wrong English name never finds this place
            names.discard(p["name_en"].strip())
        pt = g.representative_point()
        provinces.append({"name": name, "country": p["admin"], "kind": (p.get("type_en") or "").lower(),
                          "names": sorted(n for n in names if len(n) >= 3),
                          "point": [round(pt.x, 3), round(pt.y, 3)], "rings": shape_rings})
        region = (p.get("region") or "").strip()
        if region and plain(region) in plain(name):   # "Darfur" for "North Darfur": a real area, not "North"
            groups.setdefault((region, p["admin"]), []).append(g)
    # an area split into a north and a south (North and South Sinai, North and South Kivu) is also the whole area
    split = {}
    for pr in provinces:
        words = pr["name"].split()
        if len(words) >= 2 and plain(words[0]) in DIRECTIONS:
            split.setdefault((" ".join(words[1:]), pr["country"]), []).append(pr["name"])
    by_name = {(pr["name"], pr["country"]): pr for pr in provinces}
    taken = {plain(pr["name"]) for pr in provinces}
    for (name, country), members in split.items():
        if len(members) >= 2 and plain(name) not in taken and (name, country) not in groups:
            groups[(name, country)] = [shape({"type": "MultiPolygon", "coordinates": [[r + r[:1]] for r in
                                              by_name[(m, country)]["rings"]]}).buffer(0) for m in members]
    # a name that is one province's own name never finds another one (the data lists "West Darfur" as another
    # name of Central Darfur)
    own = {}
    for pr in provinces:
        own.setdefault(plain(pr["name"]), set()).add(id(pr))
    for pr in provinces:
        pr["names"] = [n for n in pr["names"] if own.get(plain(n), {id(pr)}) == {id(pr)} or plain(n) == plain(pr["name"])]
    countries = {plain(pr["country"]) for pr in provinces}
    areas = []
    for (name, country), shapes in groups.items():
        if len(shapes) < 2 or plain(name) in COMMON or plain(name) in countries:
            continue
        g = unary_union(shapes)
        pt = g.representative_point()
        areas.append({"name": name, "country": country, "kind": "region", "names": [name],
                      "point": [round(pt.x, 3), round(pt.y, 3)], "rings": rings(g)})
    data = {"provinces": provinces, "areas": areas}
    OUT.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False))
    print(f"{OUT}: {OUT.stat().st_size // 1024} KB, {len(provinces)} provinces, {len(areas)} grouped areas "
          f"({', '.join(sorted(a['name'] for a in areas))})")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
