"""Drawing tools every other file uses: the pen, text fitting, fades, and the moment a word is said."""

import re

import skia

from storysmith_agent.agents.storyboard import norm
from storysmith_agent.render import look
from storysmith_agent.render.look import font


# ---------- drawing tools: a small Pillow-like layer over Skia ----------
def paint(color, stroke: float = 0, glow: float = 0, effect=None) -> skia.Paint:
    p = skia.Paint(AntiAlias=True, Color=skia.Color(*color))
    if effect is not None:
        p.setPathEffect(effect)
    if stroke:
        p.setStyle(skia.Paint.kStroke_Style)
        p.setStrokeWidth(stroke)
        p.setStrokeCap(skia.Paint.kRound_Cap)
        p.setStrokeJoin(skia.Paint.kRound_Join)
    glow *= look.GLOW                       # the style's glow: 1 = neon, lower = a soft ink bleed
    if glow >= 0.5:
        p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.BlurStyle.kNormal_BlurStyle, glow))
    return p


def stroke(color, width, glow=0, effect=None):
    p = paint(color, stroke=width, glow=glow)
    if effect is not None:
        p.setPathEffect(effect)
    return p


class Pen:
    """The drawing calls the draw_ functions use, done by Skia (smooth edges, glow)."""

    def __init__(self, canvas: skia.Canvas):
        self.c = canvas

    def text(self, xy, s, font, fill, anchor="la", halo=None):
        """`halo`: a color drawn around the letters, so they read on any background."""
        x, y = xy
        if anchor[0] == "m":
            x -= font.getlength(s) / 2
        elif anchor[0] == "r":
            x -= font.getlength(s)
        if anchor[1] == "m":
            y -= (font.ascent + font.descent) / 2
        elif anchor[1] == "a":
            y -= font.ascent
        if halo is not None:
            self.c.drawString(s, x, y, font.of(s), stroke(halo, 6))
        self.c.drawString(s, x, y, font.of(s), paint(fill))

    def rounded_rectangle(self, box, radius, fill=None, outline=None, width=1):
        r = skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(*box), radius, radius)
        if fill is not None:
            self.c.drawRRect(r, paint(fill))
        if outline is not None:
            self.c.drawRRect(r, paint(outline, stroke=width))

    def ellipse(self, box, fill):
        self.c.drawOval(skia.Rect.MakeLTRB(*box), paint(fill))

    def line(self, points, fill, width, glow=0):
        path = skia.Path()
        path.moveTo(*points[0])
        for pt in points[1:]:
            path.lineTo(*pt)
        if glow:
            self.c.drawPath(path, paint(fill, stroke=width * 2.5, glow=glow))
        self.c.drawPath(path, paint(fill, stroke=width))

    def polygon(self, points, fill=None, outline=None, width=1, glow=0):
        path = skia.Path()
        path.addPoly([skia.Point(*pt) for pt in points], True)
        if fill is not None:
            self.c.drawPath(path, paint(fill))
        if outline is not None:
            if glow:
                self.c.drawPath(path, paint(outline, stroke=width * 3, glow=glow))
            self.c.drawPath(path, paint(outline, stroke=width))

    def arc(self, box, start, end, fill, width):
        self.c.drawArc(skia.Rect.MakeLTRB(*box), start, end - start, False, paint(fill, stroke=width))


# ---------- helpers ----------
def spoken_at(label: str, words: list, fallback: float | None) -> float | None:
    """Second (inside the beat) when the label's first word is spoken; `fallback` if it is not said."""
    tokens = norm(label).split()
    heard = [(tok, w[1]) for w in words for tok in norm(w[0]).split()]   # "Morocco-Algeria" is two words
    for i in range(len(heard) - len(tokens) + 1):
        if [h for h, _ in heard[i:i + len(tokens)]] == tokens:
            return heard[i][1]
    return fallback


def mix(a, b, k):
    k = max(0.0, min(1.0, k))
    return tuple(int(x + (y - x) * k) for x, y in zip(a, b))


def appear(local, at, dur=0.35):
    return max(0.0, min(1.0, (local - at) / dur))


def ease(k):
    return 1 - (1 - k) ** 3


def shown(local, at, dur=0.35):
    """Opacity of an element: dimmed from the start (the frame is never empty), full when its words are said."""
    return 0.25 + 0.75 * ease(appear(local, at, dur))


def said(local, at, dur=0.35):
    """Opacity of TEXT: hidden until its words are said, then full (style_guide.md: no ghost text)."""
    return ease(appear(local, at, dur))


def fade(color, a):
    """The color at opacity a (0..1): fades over whatever is behind it (a map, the background)."""
    return tuple(color[:3]) + (int(255 * max(0.0, min(1.0, a))),)


def fit(text, size, width, bold=True, minimum=30):
    """Shrinks the font until the text fits the width."""
    while size > minimum and font(size, bold).getlength(text) > width:
        size -= 2
    return font(size, bold)


def wrap(text, f, width):
    lines, line = [], ""
    for w in text.split():
        t = f"{line} {w}".strip()
        if line and f.getlength(t) > width:
            lines.append(line)
            line = w
        else:
            line = t
    return lines + ([line] if line else [])


def smooth(k):
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


def pop(k):
    """0 -> 1 with a small overshoot (to about 1.1) before settling: labels pop in."""
    k = max(0.0, min(1.0, k))
    return 1 + 2.7 * (k - 1) ** 3 + 1.7 * (k - 1) ** 2


def path_of(xs, ys, close=True) -> skia.Path:
    path = skia.Path()
    path.moveTo(float(xs[0]), float(ys[0]))
    for x, y in zip(xs[1:].tolist(), ys[1:].tolist()):
        path.lineTo(x, y)
    if close:
        path.close()
    return path


# ---------- numbers, as the narration says them ----------
NUMBER_WORDS = {w: n for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())} | {w: 10 * n for n, w in enumerate(
    "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
ORDINALS = {w: n + 1 for n, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh "
                                          "twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth "
                                          "nineteenth twentieth twenty-first".split())}


def spoken_number(words: list[str]) -> int | None:
    """Spelled-out years: "seven hundred eighty-nine" -> 789, "twelve sixty-nine" -> 1269, "ten sixty" -> 1060,
    "two thousand twenty-one" -> 2021, "nineteen hundred" -> 1900."""
    parts = [x for w in words for x in w.split("-") if x != "and"]
    if not parts or any(x not in NUMBER_WORDS and x not in ("hundred", "thousand") for x in parts):
        return None
    total, group, groups = 0, 0, []
    for x in parts:
        if x == "thousand":
            total, group = total + max(group, 1) * 1000, 0
        elif x == "hundred":
            group = max(group, 1) * 100
        elif NUMBER_WORDS[x] >= 20 or group % 100 == 0 or group >= 100:
            if group and group < 100 and group % 10 == 0 and NUMBER_WORDS[x] < 10:
                group += NUMBER_WORDS[x]                     # "sixty nine"
            elif group and group < 100 and NUMBER_WORDS[x] >= 10:
                groups.append(group)                          # "twelve | sixty", "ten | sixty"
                group = NUMBER_WORDS[x]
            else:
                group += NUMBER_WORDS[x]
        else:
            group = group * 10 + NUMBER_WORDS[x] if group and group < 10 else group + NUMBER_WORDS[x]
    if groups:                                               # a year said in pairs: "fourteen seventy-two"
        return groups[0] * 100 + group if len(groups) == 1 and groups[0] < 100 and group < 100 else None
    return total + group


def as_number(value: str):
    """(number, decimals, uses_commas) when the value is a plain number like 500, 1,200 or 3.5; else None."""
    if not re.fullmatch(r"\d[\d,]*(\.\d+)?", value.strip()):
        return None
    clean = value.strip().replace(",", "")
    return float(clean), len(clean.split(".")[1]) if "." in clean else 0, "," in value


# ---------- flags and hatching ----------
HATCH_GAP, HATCH_WIDTH = 15, 3.5    # px between the diagonal lines, and their width: reads as lines on a phone


def draw_hatch(c: skia.Canvas, shape, color):
    """Diagonal lines over a shape (a path or a rect), clipped to it. Drawn line by line: Skia's Line2DPathEffect
    filled the shape solid, so disputed land looked like one more colored area."""
    path = shape if isinstance(shape, skia.Path) else skia.Path().addRect(shape)
    b = path.computeTightBounds()
    c.save()
    c.clipPath(path, skia.ClipOp.kIntersect, True)
    line = stroke(color, HATCH_WIDTH)
    span = b.width() + b.height()
    k = 0.0
    while k <= span:                     # lines at 45 degrees, from the top-left corner across the shape
        c.drawLine(b.left() + k, b.top(), b.left() + k - b.height(), b.bottom(), line)
        k += HATCH_GAP
    c.restore()


FLAG_W, FLAG_H = 42, 32


def draw_flag(d, img, x, y, alpha):
    """A small flag with its left edge at x, centered on y, with a thin dark edge (white flags stay visible)."""
    rect = skia.Rect.MakeXYWH(x, y - FLAG_H / 2, FLAG_W, FLAG_H)
    d.c.drawImageRect(img, rect, skia.SamplingOptions(skia.FilterMode.kLinear), paint((255, 255, 255, int(255 * alpha))))
    d.c.drawRect(rect, stroke((0, 0, 0, int(90 * alpha)), 1.5))
