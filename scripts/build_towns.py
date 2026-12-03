"""Builds src/storysmith_agent/data/towns.json from GeoNames "cities15000" (every town over 15,000 people, ~34,000
worldwide; CC BY 4.0: credit "Place data: GeoNames"), so the narration's towns can be found on the map.

Download https://download.geonames.org/export/dump/cities15000.zip, unzip it, then:

    uv run python scripts/build_towns.py <folder holding cities15000.txt>

Only for finding places by name (maps.find): background city names keep using Natural Earth's cities in world.json.
"""

import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).parents[1] / "src" / "storysmith_agent" / "data" / "towns.json"
MAX_ALT = 8          # other spellings kept per town (Fès / Fez, Tanger / Tangier)


def spelling_ok(n: str) -> bool:
    """A usable other name: Latin letters, a real word (not a code like "CMN"), not too short."""
    return len(n) >= 3 and re.fullmatch(r"[A-Za-zÀ-ÿ' .\-]+", n) is not None and any(c.islower() for c in n)


def main(src: Path):
    towns = []
    for line in (src / "cities15000.txt").read_text(encoding="utf-8").splitlines():
        c = line.split("\t")
        name, ascii_name, alternates = c[1], c[2], c[3].split(",") if c[3] else []
        others = [a for a in alternates if spelling_ok(a) and a not in (name, ascii_name)][:MAX_ALT]
        towns.append({"name": name, "names": sorted({name, ascii_name, *others}), "country": c[8],
                      "pop": int(c[14] or 0), "point": [round(float(c[5]), 3), round(float(c[4]), 3)]})
    OUT.write_text(json.dumps(towns, separators=(",", ":"), ensure_ascii=False))
    print(f"{OUT}: {OUT.stat().st_size // 1024} KB, {len(towns)} towns")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
