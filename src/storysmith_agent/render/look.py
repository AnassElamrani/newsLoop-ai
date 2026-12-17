"""The look of a reel: frame size, colors, fonts, and the options a style or a theme can change.

`use_style` overwrites the values below for the next frames. So the other files always read them through the module
(`look.ACC`), never `from look import ACC`: that would keep the color of the theme loaded first. Only W, H and font(),
which no theme replaces, are imported by name.
"""

from functools import cache
from pathlib import Path

import skia

from storysmith_agent import style

W, H = 1080, 1920   # the frame, in pixels
FONT_FAMILY = "Helvetica Neue"   # any installed family, or a font file in data/fonts (e.g. "Outfit.ttf")
FALLBACK_FAMILY = "Helvetica Neue"   # for the letters a font file lacks (it has Latin only): Cyrillic, Greek...
FONT_FILES = Path(__file__).parents[1] / "data" / "fonts"

BG, PANEL, DIM, TEXT, MUTED, ACC = (14, 17, 23), (27, 32, 41), (58, 66, 80), (238, 240, 244), (140, 148, 158), (255, 176, 64)

COMPARE_LAYOUT = "split"   # compare cards: "split" (two halves meet on a seam) or "stance" (one card per side, verb tag)

# Colors follow style_guide.md: the accent means the subject only; other countries are muted; water is blue.
SPACE, OCEAN, LAND, BORDER, GRID = (7, 8, 20), (17, 20, 46), (44, 42, 82), (86, 80, 140), (34, 36, 74)
SLATE, OUTLINE, CONTINENT = (98, 108, 142), (235, 238, 248), (200, 210, 255)
# Parties of a relationship (style_guide.md): distinct hues of equal strength, none of them the accent
PARTY_COLORS = [(56, 178, 160), (150, 112, 226), (214, 98, 140)]
DISPUTED = (205, 210, 225)
# Other named countries: muted and distinct from each other and from the disputed hatching (two areas must never
# look alike), each keeping its color all reel long
NAMED_COLORS = [(158, 128, 84), (96, 140, 124), (146, 104, 120), (112, 122, 156)]
WARN = (240, 86, 86)             # one meaning: a border or tie the narration says is closed, cut or contested
WATER, SAND, ROCK, CITY = (110, 180, 255), (240, 190, 100), (205, 175, 150), (255, 255, 255)
ATMOS = (70, 90, 200)            # the halo around the globe
INK = (10, 11, 26)               # the box behind light text (labels, captions, stamps)
ACTIVE = (52, 42, 22)            # the panel of the step or stage being said
SUBJECT_FILL, CONTINENT_FILL = (232, 140, 40), (70, 76, 120)
GLOW, PAPER = 1.0, 0.0           # glow strength; paper grain + vignette over the map (0 = none)
# time tools (a time axis, a year counter, a trail of dated events, an atlas frame), switched on by a style: 0 = off
TIME_AXIS, EVENT_TRAIL, ATLAS_FRAME = 0, 0, 0
LEGEND = 0                       # the who-is-who chips under the captions (off: the map says it)
CONTEXT = 1.0                    # background detail (rivers, lakes, relief, quiet names): 0 off, 1 full
CAPTION_BOX = 0                  # 0: captions without a box, on a soft dark shadow
CAPTION_LINES = 0                # 0: the whole phrase; 1: only the line being said
CAPTION_SIZE, CAPTION_WEIGHT = 46, 500   # captions: medium, not bold: the map stays the main thing on screen
CAPTION_TEXT = None              # caption words and the word being said (None: the style's TEXT and ACC)
CAPTION_WORD = None
CONTEXT_NAMES = 1                # 0: background detail without names (rivers, lakes, relief only)
FLAGS = 1                        # today's flag beside a country's name and on the side chips (0 for the past: an
                                 # old map with modern flags is wrong). Never on a disputed territory


# ---------- fonts ----------
@cache
def typeface(family: str, weight: int, italic: bool) -> skia.Typeface:
    """An installed family, or a font file in data/fonts; a variable file (one file for every weight) at `weight`."""
    if not family.endswith((".ttf", ".otf")):
        slant = skia.FontStyle.kItalic_Slant if italic else skia.FontStyle.kUpright_Slant
        return skia.Typeface(family, skia.FontStyle(weight, skia.FontStyle.kNormal_Width, slant))
    face = skia.Typeface.MakeFromFile(str(FONT_FILES / family))
    if face is None:
        raise FileNotFoundError(f"font file {FONT_FILES / family}")
    if face.getVariationDesignParameters():
        at = skia.FontArguments.VariationPosition
        coordinates = at.Coordinates([at.Coordinate(int.from_bytes(b"wght", "big"), weight)])  # kept: Skia only points to it
        position = at(coordinates)
        args = skia.FontArguments()
        args.setVariationDesignPosition(position)
        face = face.makeClone(args)
    return face


class Font:
    def __init__(self, size: float, bold: bool, italic: bool = False, weight: int = 0):
        # an exact weight, e.g. 500 (medium), between normal and bold, is always upright
        weight, italic = (int(weight), False) if weight else (700 if bold else 400, italic)

        def make(family: str) -> skia.Font:
            f = skia.Font(typeface(family, weight, italic), size)
            if italic and family.endswith((".ttf", ".otf")):
                f.setSkewX(-0.2)       # a font file without an italic: slanted
            f.setSubpixel(True)
            f.setEdging(skia.Font.Edging.kAntiAlias)
            return f

        self.sk = make(FONT_FAMILY)
        self.fallback = make(FALLBACK_FAMILY) if FONT_FAMILY.endswith((".ttf", ".otf")) else None
        m = self.sk.getMetrics()
        self.ascent, self.descent = m.fAscent, m.fDescent      # ascent is negative (above the baseline)

    def of(self, text: str) -> skia.Font:
        """The font that has every letter of `text`: a font file missing one gives way to the fallback family."""
        if self.fallback is not None and 0 in self.sk.textToGlyphs(text):
            return self.fallback
        return self.sk

    def getlength(self, text: str) -> float:
        return self.of(text).measureText(text)


@cache
def font(size: int, bold: bool = False, italic: bool = False, weight: int = 0) -> Font:
    return Font(size, bold, italic, weight)


FONTS = {"big": font(92, True), "cap": font(46, weight=500), "point": font(40), "small": font(30), "num": font(34, True)}


# ---------- style presets (styles/<name>.md) and themes (themes/<name>.md) ----------
# setting name in the preset -> the constant above it replaces. Settings not listed keep the default look (map).
THEME = {"bg": "BG", "panel": "PANEL", "dim": "DIM", "text": "TEXT", "muted": "MUTED", "accent": "ACC",
         "space": "SPACE", "ocean": "OCEAN", "atmos": "ATMOS", "land": "LAND", "border": "BORDER", "grid": "GRID",
         "slate": "SLATE", "outline": "OUTLINE", "continent": "CONTINENT", "disputed": "DISPUTED", "warn": "WARN",
         "water": "WATER", "sand": "SAND", "rock": "ROCK", "city": "CITY", "parties": "PARTY_COLORS",
         "named": "NAMED_COLORS", "ink": "INK", "active": "ACTIVE", "subject_fill": "SUBJECT_FILL",
         "continent_fill": "CONTINENT_FILL", "time_axis": "TIME_AXIS",
         "event_trail": "EVENT_TRAIL", "atlas_frame": "ATLAS_FRAME", "legend": "LEGEND", "context": "CONTEXT",
         "caption_box": "CAPTION_BOX", "caption_lines": "CAPTION_LINES",
         "caption_text": "CAPTION_TEXT", "caption_size": "CAPTION_SIZE", "caption_weight": "CAPTION_WEIGHT", "caption_word": "CAPTION_WORD",
         "context_names": "CONTEXT_NAMES", "flags": "FLAGS",
         "font": "FONT_FAMILY", "glow": "GLOW", "paper": "PAPER",
         "compare": "COMPARE_LAYOUT"}
DEFAULT_LOOK = {const: globals()[const] for const in THEME.values()}
THEME_NAME = style.DEFAULT_THEME   # the theme the frames are drawn with (set by use_style)


def theme_value(text: str):
    """"24 19 14" -> (24, 19, 14); "1 2 3 | 4 5 6" -> [(1, 2, 3), (4, 5, 6)]; "0.3" -> 0.3; else the text."""
    if "|" in text:
        return [theme_value(part) for part in text.split("|")]
    parts = text.replace(",", " ").split()
    if len(parts) == 3 and all(x.isdigit() for x in parts):
        return tuple(int(x) for x in parts)
    try:
        return float(text)
    except ValueError:
        return text


def use_style(name: str, theme: str | None = None):
    """Sets the look of the next frames: the default look, the style's settings, then the theme's colors on top (the
    run's `theme`, else the style's own). Called once per reel (Studio keeps the module loaded, so a reset first: one
    reel's look never leaks into the next)."""
    global FONTS, THEME_NAME
    look = dict(DEFAULT_LOOK)
    THEME_NAME = style.theme_of(name, theme)
    for key, value in [*style.settings(name).items(), *style.theme_settings(THEME_NAME).items()]:
        if key in THEME:
            look[THEME[key]] = theme_value(value)
    globals().update(look)
    font.cache_clear()           # fonts are cached per size: rebuild them in the style's family
    FONTS = {"big": font(92, True), "cap": font(int(CAPTION_SIZE), weight=int(CAPTION_WEIGHT)), "point": font(40), "small": font(30), "num": font(34, True)}
