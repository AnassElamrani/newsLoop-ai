"""Pictures drawn on the map: country flags (flag-icons, MIT) and the icon library (data/icons/).

The icon library grows by itself: the Icons agent (agents/icons.py) draws an icon the first time a reel needs one,
checks it here, and saves it, so every later reel reuses the same picture. Generated icons start with
"reviewed": false in manifest.json; look at them with scripts/icon_sheet.py and set it to true (or delete the
icon to have it drawn again).

Every icon follows one spec (SPEC below) so the whole set looks alike, and takes the style's colors: it is drawn
in a single color, "currentColor", replaced when it is drawn.
"""

import json
import re
import xml.etree.ElementTree as ET
from functools import cache, lru_cache
from pathlib import Path

import numpy as np
import skia

DATA = Path(__file__).parent / "data"
FLAGS = DATA / "flags"
ICONS = DATA / "icons"
MANIFEST = ICONS / "manifest.json"

SPEC = """- One <svg> element with xmlns="http://www.w3.org/2000/svg" and viewBox="0 0 64 64", no width or height.
- Only these elements: g, path, circle, ellipse, rect, line, polyline, polygon.
- One color: every fill and stroke is "currentColor" or "none". No gradients, filters, opacity tricks, text,
  images, styles, scripts or links.
- Flat pictogram, bold and simple, readable at 48 pixels: 2-12 shapes, strokes 3-5 wide with round caps and joins.
- The drawing fills most of the box (about 6 to 58 on both axes), centered, front or side view, no perspective.
- No letters or numbers inside the drawing."""

ALLOWED = {"svg", "g", "path", "circle", "ellipse", "rect", "line", "polyline", "polygon"}
ATTRIBUTES = {"xmlns", "viewBox", "version", "d", "cx", "cy", "r", "rx", "ry", "x", "y", "width", "height", "x1",
              "y1", "x2", "y2", "points", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin",
              "stroke-miterlimit", "fill-rule", "clip-rule", "transform"}
MAX_CHARS, MAX_ELEMENTS = 6000, 40


# ---------- finding an icon ----------
def key(text: str) -> str:
    """"Phosphate mines," -> "phosphate mine": lowercase, no punctuation, last word singular."""
    words = re.sub(r"[^\w ]", " ", text.lower().replace("’", "'").replace("'", "")).split()
    if words and len(words[-1]) > 4 and words[-1].endswith("s") and not words[-1].endswith("ss"):
        words[-1] = words[-1][:-3] + "y" if words[-1].endswith("ies") else words[-1][:-1]
    return " ".join(words)


def manifest() -> list[dict]:
    return json.loads(MANIFEST.read_text()) if MANIFEST.exists() else []


def find(thing: str) -> Path | None:
    """The library's icon for `thing` ("phosphate", "oil fields"...), or None. Tries the whole phrase, then without
    its first words ("crude oil" -> "oil")."""
    tags = {}
    for entry in manifest():
        for t in [entry["name"], *entry["tags"]]:
            tags.setdefault(key(t), entry["file"])
    words = key(thing).split()
    for i in range(len(words)):
        if " ".join(words[i:]) in tags:
            return ICONS / tags[" ".join(words[i:])]
    return None


def add(svg: str, name: str, tags: list[str], idea: str, source: str) -> Path:
    """Saves a checked icon and lists it in manifest.json."""
    ICONS.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "icon"
    path, n = ICONS / f"{stem}.svg", 2
    while path.exists():
        path, n = ICONS / f"{stem}-{n}.svg", n + 1
    path.write_text(svg)
    entries = manifest()
    entries.append({"file": path.name, "name": name, "tags": sorted({key(t) for t in tags if key(t)}),
                    "idea": idea, "source": source, "reviewed": False})
    MANIFEST.write_text(json.dumps(entries, indent=1, ensure_ascii=False))
    return path


# ---------- checking a drawn icon ----------
def problems(svg: str) -> list[str]:
    """What breaks the spec, in words the drawing model can act on. Empty: the icon is fine."""
    if len(svg) > MAX_CHARS:
        return [f"the SVG is {len(svg)} characters; keep it under {MAX_CHARS} with fewer, simpler shapes"]
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as e:
        return [f"the SVG is not valid XML ({e})"]
    found = []
    elements = list(root.iter())
    if root.tag.split("}")[-1] != "svg":
        found.append("the root element must be <svg>")
    if re.sub(r"\s+", " ", root.get("viewBox", "")).strip() != "0 0 64 64":
        found.append('the root needs viewBox="0 0 64 64"')
    if len(elements) > MAX_ELEMENTS:
        found.append(f"{len(elements)} elements; use at most {MAX_ELEMENTS}")
    for el in elements:
        tag = el.tag.split("}")[-1]
        if tag not in ALLOWED:
            found.append(f"<{tag}> is not allowed")
        for name, value in el.attrib.items():
            name = name.split("}")[-1]
            if name not in ATTRIBUTES:
                found.append(f'attribute "{name}" on <{tag}> is not allowed')
            elif name in ("fill", "stroke") and value not in ("currentColor", "none"):
                found.append(f'{name}="{value}" on <{tag}>: use "currentColor" or "none"')
    if found:
        return sorted(set(found))
    alpha = drawn(svg, 128)[..., 3]
    ink = (alpha > 40).mean()
    if ink < 0.04:
        found.append(f"the drawing covers only {ink:.0%} of the box: draw bigger, bolder shapes")
    elif ink > 0.75:
        found.append(f"the drawing covers {ink:.0%} of the box: it reads as a solid block, leave open space")
    return found


def drawn(svg: str, size: int, color=(0, 0, 0)) -> np.ndarray:
    """The icon as an RGBA array, `size` pixels square, in `color`."""
    surface = skia.Surface(size, size)
    surface.getCanvas().clear(skia.ColorTRANSPARENT)
    dom = skia.SVGDOM.MakeFromStream(skia.MemoryStream(colored(svg, color).encode(), True))
    dom.setContainerSize(skia.Size(size, size))
    dom.render(surface.getCanvas())
    return surface.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)


def colored(svg: str, color) -> str:
    return svg.replace("currentColor", "rgb({},{},{})".format(*color[:3]))


# ---------- pictures for the renderer ----------
@cache
def flag_files() -> dict[str, str]:
    path = FLAGS / "flags.json"
    return json.loads(path.read_text()) if path.exists() else {}


@lru_cache(maxsize=64)
def flag(country: str, width: int, height: int) -> skia.Image | None:
    """The flag of a map country (maps.Place.name), as an image of that size, or None."""
    file = flag_files().get(country)
    if not file:
        return None
    dom = skia.SVGDOM.MakeFromStream(skia.Stream.MakeFromFile(str(FLAGS / file)))
    dom.setContainerSize(skia.Size(width, height))
    surface = skia.Surface(width, height)
    dom.render(surface.getCanvas())
    return surface.makeImageSnapshot()


@lru_cache(maxsize=64)
def icon(path: Path, size: int, color: tuple) -> skia.Image:
    return skia.Image.fromarray(drawn(path.read_text(), size, color), colorType=skia.kRGBA_8888_ColorType)
