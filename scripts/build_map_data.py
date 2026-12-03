"""Builds src/storysmith_agent/data/world.json from Natural Earth (public domain) GeoJSON files.

Download into one folder (from https://github.com/nvkelso/natural-earth-vector/tree/master/geojson):
  ne_50m_admin_0_countries, ne_10m_admin_0_countries, ne_10m_geography_marine_polys,
  ne_50m_geography_regions_polys, ne_50m_populated_places_simple, ne_50m_lakes, ne_10m_rivers_lake_centerlines

Run:  uv run --with shapely python scripts/build_map_data.py <folder>
"""

import json
import sys
from pathlib import Path

from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon, box, shape
from shapely.ops import unary_union

SRC = Path(sys.argv[1])
OUT = Path(__file__).parents[1] / "src" / "storysmith_agent" / "data" / "world.json"

FINE, COARSE = 0.01, 0.25           # simplification, in degrees: zoomed-in detail, globe detail


def load(name):
    return json.loads((SRC / f"{name}.geojson").read_text())["features"]


def rings(geom, tol, min_area=0.0):
    """Outer rings of a (multi)polygon, simplified, as [[lon, lat], ...] lists (0.001 degree for fine detail)."""
    g = geom.simplify(tol, preserve_topology=True)
    polys = list(g.geoms) if isinstance(g, MultiPolygon) else [g] if isinstance(g, Polygon) else []
    out = []
    for p in polys:
        if p.is_empty or p.area < min_area:
            continue
        digits = 3 if tol < 0.05 else 2
        pts = [[round(x, digits), round(y, digits)] for x, y in p.exterior.coords[:-1]]
        if len(pts) >= 3:
            out.append(pts)
    return out


def names(props, *keys):
    found = {str(props[k]).strip() for k in keys if props.get(k)}
    return sorted(n for n in found if n and n.lower() != "none")


def point(geom):
    p = geom.representative_point()
    return [round(p.x, 2), round(p.y, 2)]


def without_overlaps(geoms: dict) -> dict:
    """No two country shapes overlap: a territory the data also lists on its own (a disputed or special
    territory) is cut out of any country shape that contains it, so it is drawn once, coast included."""
    out = dict(geoms)
    for small, gs in geoms.items():
        for big, gb in geoms.items():
            if big == small or gb.area <= gs.area or not gb.intersects(gs):
                continue
            if gb.intersection(gs).area > 0.5 * gs.area:
                out[big] = out[big].difference(gs.buffer(0))
                print(f"  {small} cut out of {big}")
    return out


# Natural Earth splits some disputed territories along today's line of control, giving the claimant part of them.
# A disputed territory must be one complete shape (style_guide.md), so it is rebuilt from its recognised
# boundary: territory -> (country holding part of it in the data, box of the territory's recognised extent).
RECOGNISED = {"W. Sahara": ("Morocco", box(-18.0, 20.0, -8.666, 27.667))}   # boundary: the 27°40' N parallel


def recognised(geoms: dict) -> dict:
    out = dict(geoms)
    for territory, (holder, extent) in RECOGNISED.items():
        if territory in out and holder in out:
            full = unary_union([out[territory], out[holder].intersection(extent)]).buffer(0)
            out[territory], out[holder] = full, out[holder].difference(full).buffer(0)
            print(f"  {territory}: rebuilt to its recognised extent")
    return out


world = {"countries": [], "places": []}

# countries
features = load("ne_50m_admin_0_countries")
geoms = recognised(without_overlaps({f["properties"]["NAME"]: shape(f["geometry"]).buffer(0) for f in features}))
for f in features:
    p = f["properties"]
    g = geoms[p["NAME"]]
    world["countries"].append({
        "name": p["NAME"], "continent": p["CONTINENT"],
        "names": names(p, "NAME", "NAME_LONG", "ADMIN", "NAME_EN", "FORMAL_EN", "SOVEREIGNT", "NAME_FR", "NAME_AR"),
        "label": [round(p["LABEL_X"], 2), round(p["LABEL_Y"], 2)],
        "fine": rings(g, FINE, 0.002), "coarse": rings(g, COARSE, 0.05),
    })

# Morocco drawn together with Western Sahara, for the WESTERN_SAHARA = "part_of_morocco" setting
merged = unary_union([geoms["Morocco"], geoms["W. Sahara"]])
world["morocco_with_western_sahara"] = {"fine": rings(merged, FINE, 0.002), "coarse": rings(merged, COARSE, 0.05)}

# seas, oceans, straits, gulfs, bays, channels
for f in load("ne_10m_geography_marine_polys"):
    p, g = f["properties"], shape(f["geometry"])
    if p["featurecla"] in ("sea", "ocean", "strait", "gulf", "bay", "channel", "sound") and p.get("name"):
        world["places"].append({"name": p["name"].title() if p["name"].isupper() else p["name"], "type": p["featurecla"],
                                "names": names(p, "name", "namealt", "name_en", "name_fr", "name_ar"),
                                "point": point(g), "rings": rings(g, COARSE, 0.01)})

# deserts, mountain ranges, plateaus, peninsulas, basins, continents...
for f in load("ne_50m_geography_regions_polys"):
    p, g = f["properties"], shape(f["geometry"])
    cla = p["FEATURECLA"]
    if cla in ("Island", "Island group", "Coast", "Pen/cape") and p["SCALERANK"] > 2:
        continue
    world["places"].append({"name": p["NAME"].title() if p["NAME"].isupper() else p["NAME"], "type": cla.lower(),
                            "names": names(p, "NAME", "NAMEALT", "NAME_EN", "NAME_FR", "NAME_AR"),
                            "point": point(g), "rings": rings(g, COARSE, 0.01)})

# cities
for f in load("ne_50m_populated_places_simple"):
    p = f["properties"]
    if p["featurecla"] == "Scientific station":
        continue
    world["places"].append({"name": p["name"], "type": "city", "country": p["adm0name"], "pop": p["pop_max"],
                            "capital": p["adm0cap"] == 1, "rank": p["scalerank"],   # 0 = most important
                            "names": names(p, "name", "namealt", "nameascii"),
                            "point": [round(p["longitude"], 2), round(p["latitude"], 2)]})

# lakes: places like the seas (they can be named), with their outline
for f in load("ne_50m_lakes"):
    p, g = f["properties"], shape(f["geometry"]).buffer(0)
    if p.get("name") and p["scalerank"] <= 6:
        world["places"].append({"name": p["name"], "type": "lake", "rank": p["scalerank"],
                                "names": names(p, "name", "name_en", "name_alt", "name_fr", "name_ar"),
                                "point": point(g), "rings": rings(g, 0.02, 0.001)})

# rivers: background detail (thin water lines), the major ones first; drawn more as the camera gets closer
RIVER_TOL, RIVER_MAX_RANK = 0.02, 8
rivers = {}
for f in load("ne_10m_rivers_lake_centerlines"):
    p, g = f["properties"], shape(f["geometry"])
    if p["featurecla"] not in ("River", "Lake Centerline") or p["scalerank"] > RIVER_MAX_RANK:
        continue
    lines = list(g.geoms) if isinstance(g, MultiLineString) else [g] if isinstance(g, LineString) else []
    name = (p.get("name_en") or p.get("name") or "").strip()
    river = rivers.setdefault(p.get("rivernum") or name or id(f), {"name": name, "rank": p["scalerank"], "lines": []})
    river["rank"] = min(river["rank"], p["scalerank"])
    for ln in lines:
        pts = [[round(x, 2), round(y, 2)] for x, y in ln.simplify(RIVER_TOL).coords]
        if len(pts) >= 2:
            river["lines"].append(pts)
world["rivers"] = sorted((r for r in rivers.values() if r["lines"]), key=lambda r: r["rank"])

OUT.write_text(json.dumps(world, separators=(",", ":"), ensure_ascii=False))
print(f"{OUT}: {OUT.stat().st_size // 1024} KB, {len(world['countries'])} countries, {len(world['places'])} places")

# close-up detail (1:10m), loaded only when the camera is very close: real coastlines for straits and coasts
DETAIL, DETAIL_OUT = 0.003, OUT.with_name("world_detail.json")
detail, geoms10 = {}, {}
names50 = {c["name"] for c in world["countries"]}
for f in load("ne_10m_admin_0_countries"):
    p, g = f["properties"], shape(f["geometry"])
    name = p["NAME"] if p["NAME"] in names50 else p["ADMIN"] if p["ADMIN"] in names50 else None
    if name:
        geoms10[name] = unary_union([geoms10[name], g.buffer(0)]) if name in geoms10 else g.buffer(0)
geoms10 = recognised(without_overlaps(geoms10))
for name, g in geoms10.items():
    detail[name] = rings(g, DETAIL, 0.0001)
detail["__morocco_with_western_sahara__"] = rings(unary_union([geoms10["Morocco"], geoms10["W. Sahara"]]), DETAIL, 0.0001)
DETAIL_OUT.write_text(json.dumps(detail, separators=(",", ":")))
print(f"{DETAIL_OUT}: {DETAIL_OUT.stat().st_size // 1024} KB, {len(detail)} countries")
