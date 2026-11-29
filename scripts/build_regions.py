"""Builds src/storysmith_agent/data/regions.json from Natural Earth's detailed regions (public domain): ~1,000
mountain ranges, deserts, plateaus, plains, islands... with their shapes, so smaller ones (the Rif, the Middle
Atlas) can be found and drawn as areas. world.json keeps the big ones (1:50m); these add to them.

Also the smaller rivers (rank 9-10, e.g. the Moulouya), as lines: world.json only draws ranks up to 8.

Download ne_10m_geography_regions_polys.geojson and ne_10m_rivers_lake_centerlines.geojson
(https://github.com/nvkelso/natural-earth-vector/tree/master/geojson) into a folder, then:

    uv run --with shapely python scripts/build_regions.py <folder>
"""

import json
import re
import sys
from pathlib import Path

from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon, shape

OUT = Path(__file__).parents[1] / "src" / "storysmith_agent" / "data" / "regions.json"
TOL = 0.03                     # simplification in degrees: enough for a soft highlighted area
ARTICLE = re.compile(r"^(er|el|al|ar|as|ash|an|ad|at|az|'|‘)[\s\-’']+", re.I)    # "Er Rif" is also "Rif"


def rings(geom) -> list:
    g = geom.simplify(TOL, preserve_topology=True)
    polys = list(g.geoms) if isinstance(g, MultiPolygon) else [g] if isinstance(g, Polygon) else []
    out = []
    for p in polys:
        pts = [[round(x, 3), round(y, 3)] for x, y in p.exterior.coords[:-1]]
        if len(pts) >= 3:
            out.append(pts)
    return out


def tidy(name: str) -> str:
    return name.title() if name.isupper() else name


def main(src: Path):
    regions = []
    for f in json.loads((src / "ne_10m_geography_regions_polys.geojson").read_text())["features"]:
        p, g = f["properties"], shape(f["geometry"]).buffer(0)
        found = {tidy(str(p[k]).strip()) for k in ("NAME", "NAMEALT", "NAME_EN", "NAME_FR") if p.get(k)}
        found |= {ARTICLE.sub("", n) for n in found}
        names = sorted(n for n in found if len(n) >= 3 and n.lower() != "none")
        shape_rings = rings(g)
        if not names or not shape_rings:
            continue
        pt = g.representative_point()
        regions.append({"name": tidy(p["NAME"]), "type": p["FEATURECLA"].lower(), "rank": p["SCALERANK"],
                        "names": names, "point": [round(pt.x, 3), round(pt.y, 3)], "rings": shape_rings})
    rivers = {}
    for f in json.loads((src / "ne_10m_rivers_lake_centerlines.geojson").read_text())["features"]:
        p, g = f["properties"], shape(f["geometry"])
        name = (p.get("name_en") or p.get("name") or "").strip()
        if p["featurecla"] != "River" or not name or not 9 <= p["scalerank"] <= 10:
            continue
        lines = list(g.geoms) if isinstance(g, MultiLineString) else [g] if isinstance(g, LineString) else []
        river = rivers.setdefault(name, {"name": name, "rank": p["scalerank"], "lines": []})
        for ln in lines:
            pts = [[round(x, 2), round(y, 2)] for x, y in ln.simplify(0.02).coords]
            if len(pts) >= 2:
                river["lines"].append(pts)
    data = {"regions": regions, "rivers": [r for r in rivers.values() if r["lines"]]}
    OUT.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False))
    print(f"{OUT}: {OUT.stat().st_size // 1024} KB, {len(regions)} regions, {len(data['rivers'])} smaller rivers")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
