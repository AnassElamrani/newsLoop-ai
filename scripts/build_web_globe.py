"""Builds the dots of the web home page's globe from the agent's own map (same countries, same borders as the reels).

    uv run python scripts/build_web_globe.py        (from agent/; run again to change the lit countries)

Writes web/components/landing/globe-dots.json: one string per row of latitude, from north to south, its characters
spread evenly from 180° W to 180° E. " " is water, "." is land, a digit is a lit country (its index in LIT).
"""

import json
import math
from pathlib import Path

import numpy as np

from storysmith_agent import maps

OUT = Path(__file__).resolve().parents[2] / "web" / "components" / "landing" / "globe-dots.json"
STEP = 1.25     # degrees between two dots
# The countries of each story in web/components/landing/news-globe.tsx, in the same order
LIT = [["Spain"], ["India", "Bangladesh"], ["United States of America"], ["Israel"]]


def inside(lons: np.ndarray, lat: float, rings: list) -> np.ndarray:
    """Which of these points on one latitude are inside the rings (even-odd rule)."""
    hit = np.zeros(len(lons), bool)
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            if (y1 > lat) != (y2 > lat):
                hit ^= lons < x1 + (lat - y1) * (x2 - x1) / (y2 - y1)
    return hit


def main() -> None:
    countries = maps.world()["countries"]
    missing = {n for names in LIT for n in names} - {c["name"] for c in countries}
    assert not missing, f"not in the map: {missing}"
    rows = []
    for i in range(int(180 / STEP)):
        lat = 90 - (i + 0.5) * STEP
        count = max(1, round(360 * math.cos(math.radians(lat)) / STEP))    # fewer dots near the poles: even spacing
        lons = -180 + (np.arange(count) + 0.5) * 360 / count
        row = np.full(count, " ")
        for c in countries:
            lit = next((str(n) for n, names in enumerate(LIT) if c["name"] in names), ".")
            row[inside(lons, lat, c["fine"])] = lit
        rows.append("".join(row))
    OUT.write_text(json.dumps(rows, indent=0) + "\n")
    print(f"{sum(len(r) - r.count(' ') for r in rows)} dots, {OUT.stat().st_size // 1024} KB -> {OUT}")


if __name__ == "__main__":
    main()
