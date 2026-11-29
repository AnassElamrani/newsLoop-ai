"""Builds src/storysmith_agent/data/flags/ from flag-icons (MIT, https://github.com/lipis/flag-icons): one 4:3 SVG
per country of the map, plus flags.json = {map country name: flag file}.

Download the npm package and unpack it into a folder, then:

    curl -sSfL -o flag-icons.tgz https://registry.npmjs.org/flag-icons/-/flag-icons-7.2.3.tgz && tar xzf flag-icons.tgz
    uv run python scripts/build_flags.py <folder holding package/>

No flag for territories whose status is disputed (Western Sahara): a flag would take a side. The renderer also
never draws a flag on a territory the storyboard marks as disputed.
"""

import json
import shutil
import sys
from pathlib import Path

from storysmith_agent import maps

OUT = Path(__file__).parents[1] / "src" / "storysmith_agent" / "data" / "flags"
NO_FLAG = {"eh"}
ALIASES = {"tr": "Turkey", "ps": "Palestine", "va": "Vatican", "xk": "Kosovo"}   # flag-icons name -> map name


def main(src: Path):
    pkg = src / "package"
    OUT.mkdir(parents=True, exist_ok=True)
    found = {}
    for c in json.loads((pkg / "country.json").read_text()):
        if c["code"] in NO_FLAG or not (c["iso"] or c["code"] in ALIASES):
            continue
        p = maps.find(ALIASES.get(c["code"], c["name"]))
        if p is None or p.type != "country" or p.name in found:
            continue
        shutil.copy(pkg / c["flag_4x3"], OUT / f"{c['code']}.svg")
        found[p.name] = f"{c['code']}.svg"
    (OUT / "flags.json").write_text(json.dumps(found, indent=0, ensure_ascii=False, sort_keys=True))
    shutil.copy(pkg / "LICENSE", OUT / "LICENSE")
    missing = [c["name"] for c in maps.world()["countries"] if maps.find(c["name"]).name not in found]
    print(f"{OUT}: {len(found)} flags. No flag: {', '.join(missing)}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
