"""Builds src/storysmith_agent/data/features.json from GeoNames country files (CC BY 4.0: credit "Place data:
GeoNames"): the named landscape and resources of a country that no world dataset has (plains, valleys, today's
administrative regions, mines, oil and gas fields, smaller rivers), as points, so the narration can name them and the map circle them.

Download one file per country the reels need, e.g. https://download.geonames.org/export/dump/MA.zip (Morocco) and
EH.zip (Western Sahara), unzip them into one folder, then:

    uv run python scripts/build_features.py <folder holding MA.txt, EH.txt, ...>

Only these kinds are kept: the files also list every village, hill, well and shrine, which would make ordinary words
match wrong places.
"""

import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).parents[1] / "src" / "storysmith_agent" / "data" / "features.json"
KINDS = {"MTS": "range/mtn", "PLN": "plain", "VAL": "valley", "PLAT": "plateau", "DPR": "basin", "BSND": "basin",
         "RGN": "region", "ADM1": "region", "ERG": "desert", "PEN": "peninsula",
         "MN": "mine", "MNAU": "mine", "MNC": "mine", "MNCU": "mine", "MNFE": "mine", "MNN": "mine", "MNQ": "mine",
         "OILF": "oilfield", "GASF": "gasfield", "STM": "river"}   # a river as one point (GeoNames: often its mouth)
EXTENT = {"region": 1.5, "plain": 0.8, "plateau": 0.8, "range/mtn": 0.8, "desert": 1.0, "basin": 0.6, "valley": 0.4,
          "peninsula": 0.4, "mine": 0.15, "oilfield": 0.4, "gasfield": 0.4, "river": 0.6}
# a generic word in front of the name: "Plaine du Haouz" is also "Haouz", "Mines de l'Imini" also "Imini"
GENERIC = re.compile(r"^(plaines|plaine|vallée|vallee|plateau|mines|mine|djebel|jebel|jbel|er|el|al|oued|assif|"
                     r"région|region)\b( (de la|des|du|de|d’|d'|l’|l'))?[\s’']*", re.I)   # longest word first
MAX_ALT = 8


def spelling_ok(n: str) -> bool:
    """A usable other name: Latin letters, a real word (not a code), at least 3 letters."""
    return len(n) >= 3 and re.fullmatch(r"[A-Za-zÀ-ÿ’' .\-]+", n) is not None and any(c.islower() for c in n)


def main(src: Path):
    features = []
    for path in sorted(src.glob("*.txt")):
        for line in path.read_text(encoding="utf-8").splitlines():
            c = line.split("\t")
            if len(c) < 15 or c[7] not in KINDS:
                continue
            kind = KINDS[c[7]]
            alternates = [a for a in (c[3].split(",") if c[3] else []) if spelling_ok(a)][:MAX_ALT]
            names = {c[1], c[2], *alternates}
            names |= {re.sub(r"^(l|d)[’']\s*", "", GENERIC.sub("", n), flags=re.I) for n in names}
            features.append({"name": c[1], "type": kind, "country": c[8], "extent": EXTENT[kind],
                             "names": sorted(n for n in names if len(n) >= 3),
                             "point": [round(float(c[5]), 3), round(float(c[4]), 3)]})
    OUT.write_text(json.dumps(features, separators=(",", ":"), ensure_ascii=False))
    print(f"{OUT}: {OUT.stat().st_size // 1024} KB, {len(features)} features")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
