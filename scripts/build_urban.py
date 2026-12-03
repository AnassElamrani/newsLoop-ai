"""Builds src/storysmith_agent/data/urban.json from Natural Earth's urban areas (public domain): ~12,000 built-up
areas seen from space, so a city the reel is about can be outlined by its real shape instead of a dot. The shapes
have no names: maps.urban_area() matches a city to the area its point falls in.

Download ne_10m_urban_areas.geojson
(https://github.com/nvkelso/natural-earth-vector/tree/master/geojson) into a folder, then:

    uv run --with shapely python scripts/build_urban.py <folder>
"""

import json
import sys
from pathlib import Path

from shapely.geometry import MultiPolygon, Polygon, shape

OUT = Path(__file__).parents[1] / "src" / "storysmith_agent" / "data" / "urban.json"
TOL = 0.003            # simplification in degrees (~300 m): a city outline stays recognizable when zoomed in
MIN_KM2 = 8            # smaller built-up patches are villages: a town that small keeps its spotlight circle


def main(src: Path):
    areas = []
    for f in json.loads((src / "ne_10m_urban_areas.geojson").read_text())["features"]:
        if (f["properties"].get("area_sqkm") or 0) < MIN_KM2:
            continue
        g = shape(f["geometry"]).simplify(TOL, preserve_topology=True)
        for p in list(g.geoms) if isinstance(g, MultiPolygon) else [g] if isinstance(g, Polygon) else []:
            pts = [[round(x, 3), round(y, 3)] for x, y in p.exterior.coords[:-1]]
            if len(pts) >= 4:
                xs, ys = [q[0] for q in pts], [q[1] for q in pts]
                areas.append({"box": [min(xs), min(ys), max(xs), max(ys)], "ring": pts})
    OUT.write_text(json.dumps({"areas": areas}, separators=(",", ":")))
    print(f"{len(areas)} urban areas -> {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
