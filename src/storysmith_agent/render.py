"""Render: storyboard + voice -> final.mp4. Plain Python, no AI calls.

Every frame is drawn with Skia (the drawing engine inside Chrome), 1080x1920, 30 per second: the beat's heading as
a tag in the top left, its visual (one draw_ function per storyboard kind, maps in draw_map) and the captions. Labels
appear at the moment the narrator says them, using Whisper's word timings. ffmpeg encodes the frames, then the
narration is added.
"""

import math
import re
import subprocess
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import skia

from storysmith_agent import icons, maps, style
from storysmith_agent.agents.storyboard import norm
from storysmith_agent.models import MapScene, Scene, Storyboard
from storysmith_agent.production import Voice

W, H, FPS = 1080, 1920, 30
FONT_FAMILY = "Helvetica Neue"   # any installed family, or a font file in data/fonts (e.g. "Outfit.ttf")
FALLBACK_FAMILY = "Helvetica Neue"   # for the letters a font file lacks (it has Latin only): Cyrillic, Greek...
FONT_FILES = Path(__file__).parent / "data" / "fonts"

BG, PANEL, DIM, TEXT, MUTED, ACC = (14, 17, 23), (27, 32, 41), (58, 66, 80), (238, 240, 244), (140, 148, 158), (255, 176, 64)


# ---------- drawing tools: a small Pillow-like layer over Skia ----------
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


def paint(color, stroke: float = 0, glow: float = 0, effect=None) -> skia.Paint:
    p = skia.Paint(AntiAlias=True, Color=skia.Color(*color))
    if effect is not None:
        p.setPathEffect(effect)
    if stroke:
        p.setStyle(skia.Paint.kStroke_Style)
        p.setStrokeWidth(stroke)
        p.setStrokeCap(skia.Paint.kRound_Cap)
        p.setStrokeJoin(skia.Paint.kRound_Join)
    glow *= GLOW                       # the style's glow: 1 = neon, lower = a soft ink bleed
    if glow >= 0.5:
        p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.BlurStyle.kNormal_BlurStyle, glow))
    return p


class Pen:
    """The drawing calls the draw_ functions use, done by Skia (smooth edges, glow)."""

    def __init__(self, canvas: skia.Canvas):
        self.c = canvas

    def text(self, xy, s, font, fill, anchor="la"):
        x, y = xy
        if anchor[0] == "m":
            x -= font.getlength(s) / 2
        elif anchor[0] == "r":
            x -= font.getlength(s)
        if anchor[1] == "m":
            y -= (font.ascent + font.descent) / 2
        elif anchor[1] == "a":
            y -= font.ascent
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


FONTS = {"big": font(92, True), "cap": font(46, weight=500), "point": font(40), "small": font(30), "num": font(34, True)}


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


# ---------- one drawing function per visual kind ----------
def draw_text_card(d, v, local, words):
    f = FONTS["big"]
    lines = wrap(v.text, f, 900)
    y = 900 - len(lines) * 110 / 2
    highlight = {norm(h) for h in v.highlight}
    t0 = spoken_at(v.text, words, 0.2)
    i = 0
    for line in lines:
        ws = line.split()
        sp = f.getlength(" ")
        x = (W - (sum(f.getlength(w) for w in ws) + sp * (len(ws) - 1))) / 2
        for w in ws:
            # the key line comes in as the beat starts (never an empty screen while it waits to be said); its
            # highlighted words turn to the accent when the narrator says them
            a = said(local, 0.1 + i * 0.06, 0.3)
            lit = norm(w) in highlight and local >= (spoken_at(w, words, t0) or t0)
            d.text((x, y + (1 - a) * 24), w, font=f, fill=fade(ACC if lit else TEXT, a))
            x += f.getlength(w) + sp
            i += 1
        y += 110


def fitted_font(texts, width, max_lines, sizes=(72, 66, 60, 54, 48, 44), weight=500):
    """The biggest regular-weight font in which every text wraps to at most `max_lines` lines."""
    for size in sizes:
        f = font(size, weight=weight)
        if all(len(wrap(t, f, width)) <= max_lines for t in texts):
            return f
    return font(sizes[-1], weight=weight)


def draw_steps(d, v, local, words):
    """A progress track: a rail through numbered discs. As each step is said its disc fills with the accent, the rail
    fills down to it, and its words appear on a panel; earlier steps step back to grey (done), and all are full again
    once the last one is said. No boxes around every step: the panel marks only the step being said."""
    n = len(v.steps)
    rail_x, text_x, x1, r = 150, 260, 1020, 46
    f = fitted_font(v.steps, x1 - text_x - 40, 2, sizes=(88, 80, 72, 64, 58, 52, 46))
    line_h = f.ascent * -1.22
    rows = [len(wrap(st, f, x1 - text_x - 40)) * line_h + 96 for st in v.steps]
    gap = 40
    top = 900 - (sum(rows) + gap * (n - 1)) / 2
    centers, y = [], top
    for h in rows:
        centers.append(y + h / 2)
        y += h + gap
    times = [spoken_at(st, words, 0.3 + k * 0.8) for k, st in enumerate(v.steps)]
    current = max([k for k, t in enumerate(times) if local >= t], default=-1)
    back = 1 - ease(appear(local, times[-1] + 1.0, 0.5))          # all said: every step full again
    enter = hard_stop(appear(local, 0.05, 0.4))
    # the rail, then its filled part growing down to the step being said
    d.line([(rail_x, centers[0]), (rail_x, centers[-1])], fill=fade(DIM, enter), width=5)
    if current >= 0:
        k = ease(appear(local, times[current], 0.45))
        prev_y = centers[max(0, current - 1)]
        d.line([(rail_x, centers[0]), (rail_x, prev_y + (centers[current] - prev_y) * k)], fill=ACC, width=5)
    for k, (st, cy, h) in enumerate(zip(v.steps, centers, rows)):
        reached, a = local >= times[k], said(local, times[k])
        if k == current:   # the step being said: a panel slides in behind it
            pk = hard_stop(appear(local, times[k] - 0.05, 0.35)) * back
            d.rounded_rectangle([rail_x - r - 22, cy - h / 2, x1 + (1 - pk) * 60, cy + h / 2], radius=24,
                                fill=fade(PANEL, pk))
        dot = pop(appear(local, times[k], 0.35)) if reached else 0.0
        rr = r * (0.82 + 0.18 * dot) if reached else r * 0.82
        d.ellipse([rail_x - rr, cy - rr, rail_x + rr, cy + rr], fill=fade(ACC if reached else BG, enter))
        if not reached:
            d.c.drawCircle(rail_x, cy, rr, paint(fade(DIM, enter), stroke=4))
        d.text((rail_x, cy), str(k + 1), font=font(40, True), fill=fade(BG if reached else MUTED, enter), anchor="mm")
        color = TEXT if (k == current or back < 1) else mix(MUTED, TEXT, 1 - back) if reached else TEXT
        lines = wrap(st, f, x1 - text_x - 40)
        ty = cy - (len(lines) - 1) * line_h / 2
        for ln in lines:
            d.text((text_x + (1 - a) * 18, ty), ln, font=f, fill=fade(color, a), anchor="lm")
            ty += line_h


COMPARE_LAYOUT = "split"   # compare cards: "split" (two halves meet on a seam) or "stance" (one card per side, verb tag)
CARD_PLAN = None           # the reel's MapPlan while a frame is drawn (draw_frame sets it): parties' colors and flags


def hard_stop(k):
    """0 -> 1 fast, then a hard stop with no bounce: halves and cards slam into place."""
    k = max(0.0, min(1.0, k))
    return 1 - (1 - k) ** 5


def compare_sides(v, words) -> list[dict]:
    """Both sides of a compare: title, points, color, flag, and when each is said. A side that is a party of the reel
    keeps its map color (the same side, the same color, in every scene); other sides take the party palette."""
    sides, prev = [], 0.0
    for k, (title, points) in enumerate([(v.left_title, v.left), (v.right_title, v.right)]):
        p = maps.find(title)
        plan = CARD_PLAN
        color = (plan.parties.get(p.name) if plan and p else None) or PARTY_COLORS[k % len(PARTY_COLORS)]
        flag = None
        if FLAGS and p and p.type == "country" and not (plan and p.name in {q.name for q in plan.disputed}):
            flag = icons.flag(p.name, FLAG_W * 2, FLAG_H * 2)
        t_title = max(spoken_at(title, words, prev + 0.3), prev)
        times, last = [], t_title
        for pt in points:
            last = max(spoken_at(pt, words, last + 0.6), last)
            times.append(last)
        sides.append({"title": title, "points": points, "color": color, "flag": flag, "t": t_title, "tp": times,
                      "verb": verb_between(title, points[0] if points else "", words)})
        prev = last
    return sides


def verb_between(title: str, point: str, words) -> str:
    """The 1-2 words the narrator says between a side's name and its point ("Morocco WANTS autonomy"): the stance
    card's verb tag. Copied from the narration, so it never adds a word; empty when there is no such short gap."""
    # token by token, like spoken_at ("self-rule" and "Morocco's" are two tokens), each knowing its spoken word
    heard = [(tok, n) for n, w in enumerate(words) for tok in norm(w[0]).split()]
    t, p = norm(title).split(), norm(point).split()
    if not t or not p:
        return ""
    toks = [h for h, _ in heard]
    for i in range(len(toks) - len(t) + 1):
        if toks[i:i + len(t)] == t:
            for j in range(i + len(t), min(i + len(t) + 4, len(toks) - len(p) + 1)):
                if toks[j:j + len(p)] == p:
                    gap = [re.sub(r"[^\w'’-]", "", words[n][0]) for n in range(heard[i + len(t) - 1][1] + 1, heard[j][1])]
                    return " ".join(g for g in gap if g) if 0 < len(gap) <= 2 else ""
            break
    return ""


def side_focus(sides, k, local) -> float:
    """1 for the side being talked about, about half for the other one; both back to full once everything is said."""
    other = sides[1 - k]
    if other["t"] <= sides[k]["t"]:          # the other side was first: this side is never dimmed for it
        return 1.0
    done = max([s["t"] for s in sides] + [t for s in sides for t in s["tp"]]) + 1.0
    dim = ease(appear(local, other["t"], 0.3)) * (1 - ease(appear(local, done, 0.5)))
    return 1 - 0.5 * dim


def point_font(sides, width, bold=True, weight=0):
    """One size for every point of the card: as big as the longest side allows (at most 3 lines per side)."""
    for size in (80, 72, 64, 56, 50):
        f = font(size, bold, weight=weight)
        if all(sum(len(wrap(pt, f, width)) for pt in s["points"]) <= 3 for s in sides):
            return f
    return font(50, bold, weight=weight)


def big_flag(d, img, x, y, alpha, scale=1.6):
    """A side's flag on a compare card, bigger than on the map (the card is drawn smaller than the frame)."""
    d.c.save()
    d.c.translate(x, y)
    d.c.scale(scale, scale)
    draw_flag(d, img, 0, 0, alpha)
    d.c.restore()
    return FLAG_W * scale


def draw_compare(d, v, local, words):
    (draw_compare_stance if COMPARE_LAYOUT == "stance" else draw_compare_split)(d, v, local, words)


def draw_compare_split(d, v, local, words):
    """Two halves, one per side, stacked (the frame is tall) and inverted: the first dark (the panel), the second light,
    so the two sides read as opposites at a glance. The first slams down from the top, the second up from the bottom;
    they meet on a slanted seam where an accent badge stamps in. Each side: its name small and muted (its flag, and
    its party color when it is a side of the reel), then its position big, both appearing as they are said. The side
    being talked about stays bright, the other dims a little; everything is full again at the end."""
    sides = compare_sides(v, words)
    x0, x1, top, bottom, cy, slope, gap = 30, 1050, 200, 1600, 900, 50, 26
    tx, width = x0 + 72, x1 - x0 - 144
    pf = point_font(sides, width, bold=False, weight=500)
    nf = font(46, weight=500)
    line_h = pf.ascent * -1.22
    light = mix(TEXT, BG, 0.13)                      # the light half: the theme's text color, a touch softer
    looks = [  # (fill, name color, point color) for the dark half, then the light one
        (PANEL, MUTED, TEXT),
        (light, mix(BG, light, 0.42), mix(BG, light, 0.06)),
    ]
    party = {q for q in (CARD_PLAN.parties if CARD_PLAN else {})}
    done = max([q["t"] for q in sides] + [u for q in sides for u in q["tp"]]) + 1.0   # all said: all full again
    back = 1 - ease(appear(local, done, 0.5))

    def block(s):           # height of a side's name and points: centered in its half
        return 64 + sum(len(wrap(pt, pf, width)) for pt in s["points"]) * line_h + 20 * (len(s["points"]) - 1)
    halves = [  # (outline, middle of the half's free space, entry direction)
        ([(x0, top), (x1, top), (x1, cy - slope - gap), (x0, cy + slope - gap)], (top + cy - gap) / 2, -1),
        ([(x0, cy + slope + gap), (x1, cy - slope + gap), (x1, bottom), (x0, bottom)], (cy + gap + bottom) / 2, 1),
    ]
    for k, (s, (outline, mid, direction)) in enumerate(zip(sides, halves)):
        fill, name_color, point_color = looks[k]
        p = maps.find(s["title"])
        if p and p.name in party:                    # a side of the reel: its name in its map color
            name_color = mix(s["color"], BG, 0.35) if k else mix(s["color"], TEXT, 0.25)
        enter = hard_stop(appear(local, 0.05 + 0.15 * k, 0.38))
        dy = direction * (1 - enter) * 780
        focus = side_focus(sides, k, local)
        clip = skia.Path()
        clip.addPoly([skia.Point(x, y + dy) for x, y in outline], True)
        d.c.save()
        d.c.clipPath(clip, skia.ClipOp.kIntersect, True)
        d.rounded_rectangle([x0, top + dy, x1, bottom + dy], radius=30, fill=fade(fill, enter))
        d.c.restore()
        text_top = mid - block(s) / 2 + dy
        a = said(local, s["t"]) * focus
        x, y = tx, text_top + 22 + (1 - said(local, s["t"])) * 12
        if s["flag"] is not None:
            x += big_flag(d, s["flag"], x, y, a, scale=1.3) + 16
        d.text((x, y), s["title"], font=nf, fill=fade(name_color, a), anchor="lm")
        y = text_top + 64
        for j, (pt, t) in enumerate(zip(s["points"], s["tp"])):
            pa = said(local, t)
            older = 1 - 0.4 * ease(appear(local, s["tp"][j + 1], 0.3)) * back if j + 1 < len(s["tp"]) else 1.0
            for ln in wrap(pt, pf, width):
                d.text((tx, y + (1 - pa) * 16), ln, font=pf, fill=fade(point_color, pa * focus * older), anchor="la")
                y += line_h
            y += 20
    # the badge on the seam: a solid accent disc with a two-way arrow, stamping down from big as the second half lands
    k = appear(local, 0.42, 0.36)
    if k > 0:
        r, al = 52 * (2.2 - 1.2 * pop(k)), min(1.0, k * 3)
        ring = appear(local, 0.5, 0.6)
        if ring < 1:
            d.c.drawCircle(540, cy, 52 * (1 + ring), paint(fade(ACC, 0.45 * (1 - ring)), stroke=4))
        d.c.drawCircle(540, cy, r, paint(fade(ACC, al)))
        u, ink = r / 52, fade(BG, al)
        d.line([(540 - 17 * u, cy), (540 + 17 * u, cy)], fill=ink, width=5 * u)
        for sgn in (-1, 1):
            tip = 540 + sgn * 25 * u
            d.polygon([(tip, cy), (tip - sgn * 13 * u, cy - 11 * u), (tip - sgn * 13 * u, cy + 11 * u)], fill=ink)


def draw_compare_stance(d, v, local, words):
    """One card per side, stacked: a bar in the side's color, its name (and flag), the verb the narrator uses for it
    ("wants", "rejects") in the accent, then its position. The quietest compare: no "versus", only who says what."""
    sides = compare_sides(v, words)
    x0, x1, gap = 70, 1010, 70
    pf = point_font(sides, x1 - x0 - 110)
    line_h = pf.ascent * -1.25
    heights = []
    for s in sides:
        lines = sum(len(wrap(pt, pf, x1 - x0 - 110)) for pt in s["points"])
        heights.append(78 + (80 if s["verb"] else 0) + lines * line_h + 18 * (len(s["points"]) - 1) + 60)
    y = 900 - (sum(heights) + gap) / 2
    for k, (s, h) in enumerate(zip(sides, heights)):
        enter = hard_stop(appear(local, 0.05 + 0.15 * k, 0.38))   # both cards land at once: the frame is never empty
        dx = -(1 - enter) * 120
        a0 = enter
        focus = side_focus(sides, k, local)
        d.rounded_rectangle([x0 + dx, y, x1 + dx, y + h], radius=26, fill=fade(mix(PANEL, s["color"], 0.10), a0))
        d.rounded_rectangle([x0 + dx, y, x0 + 14 + dx, y + h], radius=7, fill=fade(s["color"], a0 * focus))
        a = said(local, s["t"]) * focus
        x, ty = x0 + 60 + dx, y + 56
        if s["flag"] is not None:
            x += big_flag(d, s["flag"], x, ty, a) + 20
        d.text((x, ty), s["title"], font=fit(s["title"], 46, x1 - x - 40), fill=fade(mix(s["color"], TEXT, 0.35), a),
               anchor="lm")
        py = y + 108
        if s["verb"]:
            va = said(local, s["tp"][0] - 0.25 if s["tp"] else s["t"]) * focus
            d.text((x0 + 60 + dx, py + 22), s["verb"], font=font(46, False, italic=True), fill=fade(ACC, va), anchor="lm")
            py += 80
        for j, (pt, t) in enumerate(zip(s["points"], s["tp"])):
            pa = said(local, t)
            for ln in wrap(pt, pf, x1 - x0 - 110):
                d.text((x0 + 60 + dx + (1 - pa) * 16, py), ln, font=pf, fill=fade(TEXT, pa * focus), anchor="la")
                py += line_h
            py += 18
        y += h + gap


def centered_lines(d, text, f, width, cx, cy, fill, line_h):
    """Wrapped text, every line centered on cx, the block centered on cy."""
    lines = wrap(text, f, width)
    y = cy - (len(lines) - 1) * line_h / 2
    for ln in lines:
        d.text((cx, y), ln, font=f, fill=fill, anchor="mm")
        y += line_h


def as_number(value: str):
    """(number, decimals, uses_commas) when the value is a plain number like 500, 1,200 or 3.5; else None."""
    if not re.fullmatch(r"\d[\d,]*(\.\d+)?", value.strip()):
        return None
    clean = value.strip().replace(",", "")
    return float(clean), len(clean.split(".")[1]) if "." in clean else 0, "," in value


def draw_big_number(d, v, local, words):
    t0 = spoken_at(v.value, words, 0.2)
    f = fit(v.value, 280, W - 140)
    display, num = v.value, as_number(v.value)
    if num:   # counts up from 0 while it is being said
        value, decimals, commas = num
        current = value * ease(appear(local, t0, 0.9))
        display = f"{current:,.{decimals}f}" if commas else f"{current:.{decimals}f}"
    d.text((W / 2, 820), display, font=f, fill=fade(ACC, shown(local, t0, 0.3)), anchor="mm")
    if v.label:
        a = said(local, spoken_at(v.label, words, t0 + 0.4))
        centered_lines(d, v.label, font(64, True), 900, W / 2, 1030 + (1 - a) * 20, fade(TEXT, a), 80)


def draw_cause_effect(d, v, local, words):
    """Two solid panels: the cause dark, the effect light (it is the result, so it reads first once it is there). A
    line of accent grows out of the cause as the narrator moves on, and lands in an accent disc with an arrow just as
    the effect is said; the effect's panel lifts into place. Each text appears when it is said."""
    t_cause = spoken_at(v.cause, words, 0.2)
    t_effect = max(spoken_at(v.effect, words, t_cause + 1.2), t_cause + 0.4)
    x0, x1, pad, gap = 50, 1030, 64, 230
    f = fitted_font([v.cause, v.effect], x1 - x0 - 2 * pad, 3, sizes=(84, 76, 68, 62, 56, 50, 44))
    line_h = f.ascent * -1.25
    light = mix(TEXT, BG, 0.13)
    blocks = []
    for text in (v.cause, v.effect):
        lines = wrap(text, f, x1 - x0 - 2 * pad)
        blocks.append((lines, len(lines) * line_h + 2 * pad))
    top = 900 - (blocks[0][1] + gap + blocks[1][1]) / 2
    ys = [top, top + blocks[0][1] + gap]
    looks = [(PANEL, TEXT), (light, mix(BG, light, 0.06))]
    for k, ((lines, h), y0, (fill, ink), t) in enumerate(zip(blocks, ys, looks, (t_cause, t_effect))):
        enter = hard_stop(appear(local, 0.05 + 0.12 * k, 0.4))          # both panels there from the start
        lift = (1 - hard_stop(appear(local, t - 0.15, 0.45))) * 26 if k == 1 else 0   # the effect lifts in as said
        y0 += (1 - enter) * (-60 if k == 0 else 60) + lift
        d.rounded_rectangle([x0, y0, x1, y0 + h], radius=30, fill=fade(fill, enter))
        a = said(local, t)
        ty = y0 + pad - line_h * 0.12
        for ln in lines:
            d.text((x0 + pad + (1 - a) * 16, ty), ln, font=f, fill=fade(ink, a), anchor="la")
            ty += line_h
    # the link: a line growing from the cause toward the effect, landing in an accent disc with a down arrow
    y_from, y_to = ys[0] + blocks[0][1] + 10, ys[1] - 10
    mid = (y_from + y_to) / 2
    grow = ease(appear(local, t_cause + 0.3, max(0.35, t_effect - t_cause - 0.5)))
    if grow > 0:
        d.line([(W / 2, y_from), (W / 2, y_from + (mid - y_from) * grow)], fill=ACC, width=6)
    k = appear(local, t_effect - 0.25, 0.35)
    if k > 0:
        rr, al = 46 * (1.9 - 0.9 * pop(k)), min(1.0, k * 3)
        d.line([(W / 2, mid), (W / 2, mid + (y_to - mid) * ease(k))], fill=fade(ACC, al), width=6)
        d.c.drawCircle(W / 2, mid, rr, paint(fade(ACC, al)))
        u, ink = rr / 46, fade(BG, al)
        d.line([(W / 2, mid - 16 * u), (W / 2, mid + 8 * u)], fill=ink, width=5 * u)
        d.polygon([(W / 2 - 13 * u, mid + 4 * u), (W / 2 + 13 * u, mid + 4 * u), (W / 2, mid + 20 * u)], fill=ink)


def draw_timeline(d, v, local, words):
    n = len(v.events)
    ys = [520 + k * (1320 - 520) / (n - 1) for k in range(n)]
    times = [spoken_at(e.date, words, 0.3 + k * 0.9) for k, e in enumerate(v.events)]
    x = 250
    d.line([(x, ys[0]), (x, ys[-1])], fill=DIM, width=6)
    reached = max([k for k, t in enumerate(times) if local >= t], default=-1)
    if reached > 0:   # the line grows down to the latest date said
        part = ease(appear(local, times[reached], 0.5))
        d.line([(x, ys[0]), (x, ys[reached - 1] + (ys[reached] - ys[reached - 1]) * part)], fill=ACC, width=6)
    for k, e in enumerate(v.events):
        a = shown(local, times[k])
        d.ellipse([x - 24, ys[k] - 24, x + 24, ys[k] + 24], fill=fade(ACC if k <= reached else DIM, max(a, 0.5)))
        txt = said(local, times[k])        # no ghost text: the entry appears when it is said
        d.text((x + 60 + (1 - txt) * 20, ys[k] - 8), e.date, font=fit(e.date, 72, W - x - 140), fill=fade(ACC, txt), anchor="ls")
        d.text((x + 60 + (1 - a) * 20, ys[k] + 52), e.label, font=fit(e.label, 44, W - x - 140, bold=False),
               fill=fade(TEXT, txt), anchor="ls")


def draw_cycle(d, v, local, words):
    n, cx, cy, r = len(v.stages), W / 2, 900, 300
    angles = [-90 + k * 360 / n for k in range(n)]
    times = [spoken_at(s, words, 0.3 + k * 0.8) for k, s in enumerate(v.stages)]
    current = max([k for k, t in enumerate(times) if local >= t], default=-1)
    if current == n - 1 and local > times[-1] + 1.0:   # once all are said, keep going round to show the loop
        current = int((local - times[-1] - 1.0) / 0.8) % n
    for k in range(n):   # arcs between the stages, the one leaving the current stage lit
        a = shown(local, times[k])
        d.arc([cx - r, cy - r, cx + r, cy + r], angles[k] + 22, angles[k] + 360 / n - 22,
              fill=fade(ACC if k == current else DIM, a), width=8)
    f = font(40, True)
    for k, s in enumerate(v.stages):
        a = shown(local, times[k])
        x, y = cx + r * math.cos(math.radians(angles[k])), cy + r * math.sin(math.radians(angles[k]))
        active = k == current
        d.rounded_rectangle([x - 170, y - 62, x + 170, y + 62], radius=24, fill=fade(ACTIVE if active else PANEL, a),
                            outline=fade(ACC if active else DIM, a), width=4)
        centered_lines(d, s, f, 300, x, y, fade(TEXT, a), 48)


def draw_definition(d, v, local, words):
    t_term = spoken_at(v.term, words, 0.2)
    f = fit(v.term, 130, W - 160)
    a = shown(local, t_term)
    d.text((W / 2, 760 + (1 - a) * 20), v.term, font=f, fill=fade(ACC, a), anchor="mm")
    half = f.getlength(v.term) / 2 * ease(appear(local, t_term + 0.2, 0.6))
    if half > 0:
        d.line([(W / 2 - half, 850), (W / 2 + half, 850)], fill=ACC, width=6)
    b = said(local, spoken_at(v.meaning, words, t_term + 0.8))
    centered_lines(d, v.meaning, font(56), 880, W / 2, 1010, fade(TEXT, b), 72)


def word_times(text: str, words: list, fallback: float) -> list[float]:
    """When each word of `text` is spoken (its first token, "Morocco-Algeria" being two); evenly from `fallback`
    when the text is not found in the narration."""
    start = spoken_at(text, words, None)
    heard = [w[1] for w in words for _ in norm(w[0]).split()]
    tokens = [len(norm(w).split()) or 1 for w in text.split()]
    if start is None or start not in heard:
        return [fallback + 0.22 * k for k in range(len(tokens))]
    i, out = heard.index(start), []
    for n in tokens:
        out.append(heard[min(i, len(heard) - 1)])
        i += n
    return out


def number_in(text: str) -> float | None:
    """The first number in a value: "40%" -> 40, "1,200 troops" -> 1200."""
    m = re.search(r"\d[\d,]*(\.\d+)?", text)
    return float(m.group().replace(",", "")) if m else None


def draw_quote(d, v, local, words):
    """A big quotation mark, then the words appearing one by one as the narrator says them, then who said it."""
    f, line_h = font(64, italic=True, weight=600), 84
    lines = wrap(v.quote, f, 860)
    times = word_times(v.quote, words, 0.2)
    top = 900 - (len(lines) * line_h + 110) / 2
    d.text((150, top - 40), "“", font=font(240, True), fill=fade(ACC, shown(local, times[0])), anchor="lm")
    k, y = 0, top + 70
    for line in lines:
        ws, sp = line.split(), f.getlength(" ")
        x = (W - (sum(f.getlength(w) for w in ws) + sp * (len(ws) - 1))) / 2
        for w in ws:
            a = said(local, times[min(k, len(times) - 1)], 0.25)
            d.text((x, y + (1 - a) * 14), w, font=f, fill=fade(TEXT, a), anchor="lm")
            x += f.getlength(w) + sp
            k += 1
        y += line_h
    t_speaker = spoken_at(v.speaker, words, times[-1] + 0.3)
    a = said(local, min(t_speaker, times[-1] + 0.3))
    sf = fit(v.speaker, 50, 860)
    d.line([(W / 2 - 40, y + 30), (W / 2 + 40, y + 30)], fill=fade(ACC, a), width=5)
    d.text((W / 2, y + 90 + (1 - a) * 14), v.speaker, font=sf, fill=fade(ACC, a), anchor="mm")


def draw_document(d, v, local, words):
    """A sheet with a folded corner: the document's name as its title, then the points it makes, each appearing when
    it is said. Used instead of flying the map to where a document was signed."""
    tf, pf, pl = font(58, True), font(46), 60
    title_lines = wrap(v.name, tf, 640)
    point_lines = [wrap(p, pf, 600) for p in v.points]
    h = 90 + 70 * len(title_lines) + 50 + sum(pl * len(ls) + 36 for ls in point_lines) + 40
    x0, x1, top = 160, W - 160, 900 - h / 2
    t_name = spoken_at(v.name, words, 0.2)
    a = shown(local, t_name)
    rise = (1 - ease(appear(local, t_name - 0.3, 0.5))) * 40
    top += rise
    fold = 70
    d.polygon([(x0, top), (x1 - fold, top), (x1, top + fold), (x1, top + h), (x0, top + h)],
              fill=fade(PANEL, a), outline=fade(DIM, a), width=3)
    d.polygon([(x1 - fold, top), (x1 - fold, top + fold), (x1, top + fold)], fill=fade(DIM, a))
    y = top + 90
    ta = said(local, t_name)
    for ln in title_lines:
        d.text((x0 + 60, y), ln, font=tf, fill=fade(ACC, ta), anchor="lm")
        y += 70
    d.line([(x0 + 60, y - 10), (x0 + 60 + 160 * ease(appear(local, t_name + 0.2, 0.5)), y - 10)], fill=ACC, width=5)
    y += 50
    for k, (p, lines) in enumerate(zip(v.points, point_lines)):
        pa = said(local, spoken_at(p, words, t_name + 0.8 + 0.8 * k))
        d.rounded_rectangle([x0 + 60, y - 12, x0 + 80, y + 8], radius=4, fill=fade(ACC, pa))
        for j, ln in enumerate(lines):
            d.text((x0 + 110 + (1 - pa) * 16, y + j * pl), ln, font=pf, fill=fade(TEXT, pa), anchor="lm")
        y += pl * len(lines) + 36


def draw_reactions(d, v, local, words):
    """One row per actor: its name in a chip, an arrow, and how it reacted, each appearing as it is said."""
    n, rh, gap = len(v.reactions), 150, 44
    block = n * rh + (n - 1) * gap + (130 if v.topic else 0)
    y = 900 - block / 2
    if v.topic:
        a = said(local, spoken_at(v.topic, words, 0.2))
        tf = fit(v.topic, 56, 900)
        d.text((W / 2, y + 40 + (1 - a) * 14), v.topic, font=tf, fill=fade(TEXT, a), anchor="mm")
        half = tf.getlength(v.topic) / 2 * ease(appear(local, spoken_at(v.topic, words, 0.2) + 0.2, 0.5))
        d.line([(W / 2 - half, y + 92), (W / 2 + half, y + 92)], fill=ACC, width=5)
        y += 130
    for k, r in enumerate(v.reactions):
        t_actor = spoken_at(r.actor, words, 0.4 + 1.0 * k)
        t_react = max(spoken_at(r.reaction, words, t_actor + 0.5), t_actor)
        a, ra = shown(local, t_actor), said(local, t_react)
        cy = y + rh / 2
        d.rounded_rectangle([90, y, 470, y + rh], radius=26, fill=fade(PANEL, a), outline=fade(DIM, a), width=4)
        centered_lines(d, r.actor, fit(r.actor, 46, 330), 340, 280, cy, fade(TEXT, said(local, t_actor)), 52)
        grow = ease(appear(local, t_react - 0.2, 0.4))
        if grow > 0:
            d.line([(495, cy), (495 + 70 * grow, cy)], fill=ACC, width=6)
            d.polygon([(495 + 70 * grow, cy - 18), (495 + 70 * grow, cy + 18), (525 + 70 * grow, cy)], fill=ACC)
        lines = wrap(r.reaction, font(52, True), W - 90 - 600)
        for j, ln in enumerate(lines[:2]):
            d.text((600 + (1 - ra) * 16, cy + (j - (len(lines[:2]) - 1) / 2) * 62), ln, font=font(52, True),
                   fill=fade(ACC, ra), anchor="lm")
        y += rh + gap


def draw_change(d, v, local, words):
    """Two bars, before and after: the later one grows (or shrinks) from the earlier one's height as it is said,
    with an arrow up or down between them."""
    t_label = spoken_at(v.label, words, 0.2)
    t_before = spoken_at(v.before, words, t_label + 0.4)
    t_after = max(spoken_at(v.after, words, t_before + 0.8), t_before + 0.3)
    a = said(local, t_label)
    centered_lines(d, v.label, font(54, True), 900, W / 2, 500 + (1 - a) * 14, fade(TEXT, a), 66)
    b, af = number_in(v.before), number_in(v.after)
    if b is not None and af is not None and max(b, af) > 0:
        hb, ha = (max(40, 520 * x / max(b, af)) for x in (b, af))
    else:
        hb, ha = (260, 520) if v.direction == "up" else (520, 260)
    base, bw = 1300, 230
    d.line([(150, base), (W - 150, base)], fill=DIM, width=4)
    grow_b = ease(appear(local, t_before, 0.6))
    h_before = hb * grow_b
    d.rounded_rectangle([330 - bw / 2, base - h_before, 330 + bw / 2, base], radius=14, fill=fade(MUTED, shown(local, t_before)))
    d.text((330, base - h_before - 50), v.before, font=fit(v.before, 76, 300), fill=fade(TEXT, said(local, t_before)), anchor="mm")
    k = ease(appear(local, t_after, 0.8))
    h_after = hb * grow_b + (ha - hb * grow_b) * k if local >= t_after else 0
    if h_after > 0:
        d.rounded_rectangle([750 - bw / 2, base - h_after, 750 + bw / 2, base], radius=14, fill=ACC)
        d.text((750, base - h_after - 56), v.after, font=fit(v.after, 92, 320), fill=fade(ACC, said(local, t_after)),
               anchor="mm")
    if k > 0:   # the arrow between the bars, pointing the way it went
        y_mid = base - max(hb, ha) / 2 - 40
        dy = -1 if v.direction == "up" else 1
        x_end = 470 + 140 * k
        d.line([(470, y_mid - dy * 40), (x_end, y_mid + dy * 40 * (2 * k - 1))], fill=ACC, width=8)
        tip = (x_end + 10, y_mid + dy * 40 * (2 * k - 1) + dy * 6)
        d.polygon([(tip[0] - 34, tip[1] - dy * 4), (tip[0] - 6, tip[1] - dy * 34), tip], fill=ACC)


def draw_claim_check(d, v, local, words):
    """The claim on top, then what contradicts it below, linked by a line. Both are shown with the same weight: the
    reel reports what the beat says, it never stamps a claim true or false."""
    f, line_h = font(54, True), 68
    boxes = []
    for who, text, outline in [(v.claimed_by, v.claim, DIM), (v.countered_by, v.counter, ACC)]:
        lines = wrap(text, f, 760)
        h = 60 + (60 if who else 0) + line_h * len(lines) + 30
        boxes.append((who, text, lines, h, outline))
    gap = 130
    y = 900 - (boxes[0][3] + gap + boxes[1][3]) / 2
    t_claim = spoken_at(v.claim, words, 0.2)
    t_counter = max(spoken_at(v.counter, words, t_claim + 1.5), t_claim + 0.4)
    for k, (who, text, lines, h, outline) in enumerate(boxes):
        t = t_claim if k == 0 else t_counter
        a, ta = shown(local, t), said(local, t)
        d.rounded_rectangle([110, y, W - 110, y + h], radius=26, fill=fade(PANEL, a), outline=fade(outline, a), width=4)
        ty = y + 60
        if who:
            wa = said(local, min(spoken_at(who, words, t), t))
            d.text((W / 2, ty), who.upper(), font=fit(who.upper(), 36, 760), fill=fade(ACC if k else MUTED, wa), anchor="mm")
            ty += 60
        for ln in lines:
            d.text((W / 2, ty + (1 - ta) * 12), ln, font=f, fill=fade(TEXT, ta), anchor="mm")
            ty += line_h
        if k == 0:   # the link down to the counter, drawn as it is said
            grow = ease(appear(local, t_counter - 0.5, 0.5))
            if grow > 0:
                d.line([(W / 2, y + h + 10), (W / 2, y + h + 10 + (gap - 20) * grow)], fill=ACC, width=6)
                cy = y + h + gap / 2
                d.polygon([(W / 2, cy - 18), (W / 2 + 18, cy), (W / 2, cy + 18), (W / 2 - 18, cy)], fill=fade(ACC, grow))
        y += h + gap


def draw_ranking(d, v, local, words):
    """Horizontal bars in the order the beat ranks them, each growing as its name is said; sized by the values when
    all are spoken, otherwise by rank."""
    n, row = len(v.items), 150
    top = 900 - (n * row + (110 if v.title else 0)) / 2
    if v.title:
        a = said(local, spoken_at(v.title, words, 0.2))
        centered_lines(d, v.title, font(52, True), 900, W / 2, top + 30 + (1 - a) * 14, fade(TEXT, a), 64)
        top += 110
    values = [number_in(it.value) if it.value else None for it in v.items]
    biggest = max((x for x in values if x), default=0)
    sizes = ([max(0.08, x / biggest) for x in values] if biggest and all(x is not None for x in values)
             else [1 - 0.16 * k for k in range(n)])
    x0, full = 230, W - 230 - 290       # room after the longest bar for its value
    for k, it in enumerate(v.items):
        t = spoken_at(it.name, words, 0.5 + 0.8 * k)
        y = top + k * row
        a, ta = shown(local, t), said(local, t)
        d.ellipse([110, y + 36, 186, y + 112], fill=fade(ACC if k == 0 else DIM, a))
        d.text((148, y + 74), str(k + 1), font=FONTS["num"], fill=fade(BG if k == 0 else TEXT, a), anchor="mm")
        d.text((x0, y + 40), it.name, font=fit(it.name, 44, full), fill=fade(TEXT, ta), anchor="lm")
        length = full * sizes[k] * ease(appear(local, t, 0.7))
        d.rounded_rectangle([x0, y + 72, x0 + max(length, 1), y + 116], radius=10, fill=fade(ACC if k == 0 else MUTED, a))
        if it.value:
            va = said(local, spoken_at(it.value, words, t))
            d.text((x0 + length + 18, y + 94), it.value, font=font(40, True), fill=fade(ACC, va), anchor="lm")


# ---------- maps: a full-frame 3D globe, with a camera that flies between map scenes ----------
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
MAP_TOP, MAP_BOTTOM = 380, 1500   # the map area: between the chapter title and the captions (3 lines at most)
MAP_CY = (MAP_TOP + MAP_BOTTOM) // 2
WATER_TYPES = {"ocean", "sea", "strait", "gulf", "bay", "channel", "sound", "lake"}
LABEL_TOP, LABEL_BOTTOM = 400, 1480


def place_color(p):
    if p.type in WATER_TYPES:
        return WATER
    if p.type in ("desert", "plateau", "plain", "basin"):
        return SAND
    if p.type in ("range/mtn", "foothills", "valley", "gorge"):
        return ROCK
    return OUTLINE


_pins: dict = {}


def pin_place(name: str, v) -> maps.Place | None:
    """Where a pin (an icon, an event, a stat, a stamp, an actor) goes: the place it names; but when that is a country
    and the beat names one precise place inside it (a town, a province, a border), the pin goes there: what happened
    in a town is pinned on the town, never in the middle of its country."""
    named = tuple(n for n, _ in map_places(v))
    if (name, named) not in _pins:
        p = maps.find(name)
        if p and p.type in ("country", "group"):
            inner = [q for _, q in map_places(v) if q.type in maps.PRECISE and maps.within(q, p)]
            p = inner[0] if len(inner) == 1 else p
        _pins[(name, named)] = p
    return _pins[(name, named)]


def pin_names(v) -> list[str]:
    return [*[t.place for t in v.tags], *[a.place for a in v.actors], *[e.place for e in v.events],
            *[s.place for s in v.stats], *[i.place for i in v.icons]]


def map_places(v) -> list[tuple[str, maps.Place]]:
    """(spoken name, place) for every place, route end, measure end and focus of a map scene, without repeats."""
    seen, out = set(), []
    names = v.places + [n for r in v.routes for n in (r.origin, r.destination)] + \
        [n for m in v.measure for n in (m.start, m.end)] + v.trace + v.focus
    for name in names:
        p = maps.find(name)
        if p and p.name not in seen:
            seen.add(p.name)
            out.append((name, p))
    return out


def smooth(k):
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


def pop(k):
    """0 -> 1 with a small overshoot (to about 1.1) before settling: labels pop in."""
    k = max(0.0, min(1.0, k))
    return 1 + 2.7 * (k - 1) ** 3 + 1.7 * (k - 1) ** 2


@dataclass
class MapPlan:
    """Decided once per reel, so every map scene agrees: the subject, the names on screen, the cameras."""
    subject: maps.Place | None
    labels: dict                  # place name -> the name shown on screen (the first one the narrator used)
    cameras: list                 # per scene: (start camera, target camera, seconds to travel, "opening"/"fly") or None
    gaps: list                    # per scene: (point a, point b, label, spoken word) for a measuring line, or None
    straits: list                 # every strait named in the reel (flows between seas pass through them)
    parties: dict                 # place name -> its color, for a reel about a relationship between places
    disputed: list                # disputed territories (Places): hatched, belonging to no side
    introduced: dict              # place name -> second of the reel when the narrator first says it
    starts: list                  # second of the reel when each scene starts
    named: dict = field(default_factory=dict)    # other named country -> its muted color
    actors: list = field(default_factory=list)   # (name, second first said) for groups that are not places
    note: str = ""                               # map convention line, when the map follows one side's view
    question: tuple | None = None                # the closing question: (second in the last beat, its words)
    eras: list = field(default_factory=list)     # every date said, in order: (shown text, year or None, second)
    events: list = field(default_factory=list)   # (place, date, label, second said) for every dated event on a map
    years: list = field(default_factory=list)    # (year, second first said), sorted by year: the reel's time axis
    layers: set = field(default_factory=lambda: set(LAYER_WORDS))   # background details the reel needs


def label_name(spoken: str, p) -> str:
    """The name on screen: as the narrator said it ("Africa’s" -> "Africa"), but a people names its place by the
    place's own name ("the Palestinians" -> "Palestine")."""
    return p.name if maps.is_demonym(spoken) else re.sub(r"[’']s$", "", spoken)


# Background details are drawn only when the story needs them (style_guide.md): what the narrator says, or a place of
# that kind the storyboard names, switches each one on for the whole reel.
LAYER_WORDS = {
    "rivers": r"rivers?|lakes?|dams?|deltas?|floods?|flooding|irrigation|tributar\w*|freshwater|drinking water|"
              r"water (?:supply|supplies|shortage|crisis|rights|sharing)",
    "relief": r"mountains?|mountainous|mountain range|highlands?|plateaus?|terrain|valleys?|ridges?|peaks?|altitude",
    "seas": r"seas?|oceans?|navy|navies|naval|ships?|shipping|vessels?|tankers?|fleets?|ports?|maritime|marines?|"
            r"coasts?|coastal|coastline|straits?|gulf|bay|canal|blockade|sail\w*|submarines?|offshore|waters|"
            r"undersea|seabed|pirac\w*|pirates?",
}
LAYER_PLACES = {"rivers": {"river", "lake"}, "relief": {"range/mtn", "plateau"},
                "seas": {"ocean", "sea", "gulf", "bay", "strait", "channel"}}


def background_layers(scenes: list[Scene], voice: Voice | None) -> set:
    """Which background details this reel needs: rivers and lakes, mountain relief, sea names."""
    if not voice:
        return set(LAYER_WORDS)
    said = " ".join(w[0] for sc in scenes for ph in voice[sc.beat_id][2] for w in ph).lower()
    kinds = {p.type for sc in scenes if sc.visual.kind == "map" for _, p in map_places(sc.visual)}
    return {layer for layer, words in LAYER_WORDS.items()
            if re.search(rf"\b(?:{words})\b", said) or kinds & LAYER_PLACES[layer]}


def reel_places(scenes, subject_place) -> list:
    """Every place the reel's map scenes show, and its subject."""
    return [p for sc in scenes if sc.visual.kind == "map" for _, p in map_places(sc.visual)] + [subject_place]


def plan_maps(scenes: list[Scene], starts: list[float], total: float, subject: str = "",
              parties: list[str] = (), disputed: list[str] = (), voice: Voice | None = None,
              actors: list[str] = ()) -> MapPlan:
    subject_place = maps.find(subject) if subject else None
    labels, cameras, gaps, previous = {}, [], [], None
    for name in [subject, *parties, *disputed]:
        if name and maps.find(name):
            labels.setdefault(maps.find(name).name, label_name(name, maps.find(name)))
    party_colors = {maps.find(n).name: PARTY_COLORS[k % len(PARTY_COLORS)] for k, n in enumerate(parties) if maps.find(n)}
    disputed_places = [maps.find(n) for n in disputed if maps.find(n)]
    named, last_places, opened, colors_used = {}, None, False, 0
    shown_before = set()   # every place shown in an earlier map scene
    keep = {subject_place.name if subject_place else None, *party_colors, *[p.name for p in disputed_places]}
    last_map = None   # where the camera was at the end of the last map scene
    for i, s in enumerate(scenes):
        closing_q = closing_question(voice[s.beat_id][2]) if voice and i == len(scenes) - 1 else None
        if s.visual.kind != "map" and closing_q and last_map is not None:
            # a reel that used maps always closes on its globe: pull back from the last shot as the closing begins
            cameras.append((last_map, last_map, 0.01, "closing", 0.3))
            gaps.append(None)
            continue
        if s.visual.kind != "map":
            cameras.append(None)
            gaps.append(None)
            previous, last_places = None, None
            continue
        places = map_places(s.visual)
        for _, p in places:
            if p.type in ("country", "group") and p.name not in keep and p.name not in named:
                named[p.name] = NAMED_COLORS[colors_used % len(NAMED_COLORS)]   # members don't use up colors
                colors_used += 1
            if p.type == "group":      # a group of countries: its members share its color (a country named on
                for m in p.members:    # its own keeps the color it got first)
                    if m not in keep:
                        named.setdefault(m, named.get(p.name, SLATE))
        for name, p in places:
            labels.setdefault(p.name, label_name(name, p))
        gap = None
        for m in s.visual.measure:
            a, b = maps.find(m.start), maps.find(m.end)
            if a and b:
                pa, pb = maps.closest_points(a, b)
                gap = (pa, pb, m.label, m.label or m.end)
        frame_of = lambda ps: maps.frame(ps, W, subject_place, gap[:2] if gap else None, MAP_BOTTOM - MAP_TOP)  # noqa
        pins = [q for q in (pin_place(n, s.visual) for n in pin_names(s.visual)) if q and q.type in maps.PRECISE]
        named_here = {p.name for _, p in places}
        target = frame_of([p for _, p in places] + [q for q in pins if q.name not in named_here])
        # a beat pointing at a city inside a place the reel already showed: move in on the city, not the whole country
        # again (the country stays partly in view around it)
        close = [maps.find(n) for n in s.visual.focus if maps.find(n) and maps.find(n).type in ("city", "strait", "border")]
        if close and not gap and shown_before and max(maps.angle(close[0].point, c.point) for c in close) < 1.5 and \
                any(q.name in shown_before and q.type not in ("city", "strait") and q.type not in maps.CONTEXT
                    and maps.angle(q.point, close[0].point) < max(q.extent, 1.0) * 1.5 for _, q in places):
            target = maps.fit(close, W, MAP_BOTTOM - MAP_TOP)
            target.radius = min(target.radius, maps.fit_radius(CITY_CLOSE_DEG, maps.FILL_W, W))
        shown_before |= {q.name for _, q in places}
        adds_place = any(p.name not in (last_places or set()) for _, p in places)
        if previous is not None and not adds_place and same_shot(previous, target):
            # never the same shot twice in a row: when the beat adds no place, move in on the first place it names
            first = places[0][1]
            target = maps.Camera(first.point[0], first.point[1], target.radius * 1.45)
        if not opened:
            # the reel's first map: the Earth spinning slowly, then one continuous zoom down into the region
            start = maps.Camera(target.lon - SPIN_DEG, target.lat * 0.4, maps.globe_radius(W))
            travel = SPIN_S + ZOOM_S
            opened, move = True, "opening"
        elif previous is None:
            start, travel, move = maps.world_view(target, W), 2.4, "fly"   # zoom in from space: where this is
        else:
            start, travel, move = previous, 1.8, "fly"           # keep flying from where the last scene ended
        last_places = {p.name for _, p in places}
        if closing_q:
            # the closing: arrive, then pull back out to the turning globe as the question comes (bookend)
            cameras.append((start, target, travel, "closing", max(travel, closing_q[0] - 2.0)))
        else:
            cameras.append((start, target, travel, move))
        gaps.append(gap)
        length = (starts[i + 1] if i + 1 < len(starts) else total) - starts[i]
        previous = last_map = drift(target, length - travel)
    straits = [maps.find(n) for n in labels.values() if maps.find(n) and maps.find(n).type == "strait"]
    introduced = {}   # the first time each subject / party / disputed territory is said, anywhere in the reel
    for name in [subject, *parties, *disputed]:
        place = maps.find(name) if name else None
        if not place or not voice:
            continue
        for i, sc in enumerate(scenes):
            words = [w for ph in voice[sc.beat_id][2] for w in ph]
            spoken = next((t for n in {name, labels.get(place.name, name)} if (t := spoken_at(n, words, None)) is not None), None)
            if spoken is not None:
                introduced[place.name] = starts[i] + spoken
                break
    actor_times = []
    for name in actors:
        for i, sc in enumerate(scenes):
            words = [w for ph in voice[sc.beat_id][2] for w in ph] if voice else []
            if (t := spoken_at(name, words, None)) is not None:
                actor_times.append((name, starts[i] + t))
                break
    question = closing_question(voice[scenes[-1].beat_id][2]) if voice else None
    eras, events = [], []    # the story's clock (every date said, in order) and the dated events on the maps
    for i, sc in enumerate(scenes):
        words = [w for ph in voice[sc.beat_id][2] for w in ph] if voice else []
        if sc.when:
            eras.append((*as_date(sc.when), starts[i] + spoken_at(sc.when, words, 0.3)))
        for e in (sc.visual.events if sc.visual.kind in ("map", "timeline") else []):   # the clock follows every
            eras.append((*as_date(e.date), starts[i] + spoken_at(e.date, words, 0.5)))      # date said on screen
        for e in (sc.visual.events if sc.visual.kind == "map" else []):
            if maps.find(e.place):
                events.append((maps.find(e.place), as_date(e.date)[0], e.label, starts[i] + spoken_at(e.date, words, 0.5)))
    first = {}
    eras.sort(key=lambda e: e[2])
    for y, at in [(e[1], e[2]) for e in eras]:
        if y is not None:
            first[y] = min(at, first.get(y, at))
    return MapPlan(subject_place, labels, cameras, gaps, straits, party_colors, disputed_places, introduced, starts,
                   named, actor_times, maps.convention_note(reel_places(scenes, subject_place)), question, eras, events, sorted(first.items()),
                   background_layers(scenes, voice))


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


def as_date(text: str) -> tuple[str, int | None]:
    """(what the screen shows, a year to place it on the time axis): numbers on screen, never spelled out.
    "789" -> ("789", 789); "twelve sixty-nine" -> ("1269", 1269); "the 1830s" -> ("the 1830s", 1830);
    "300 BC" -> ("300 BC", -300); "the early ninth century" -> ("early 9th century", 800)."""
    bc = bool(re.search(r"\bB\.?C", text))
    m = re.search(r"(?<!\d)(\d{3,4})(?!\d)", text)
    if m:
        return text, -int(m.group(1)) if bc else int(m.group(1))
    words = re.findall(r"[a-z]+(?:-[a-z]+)*", text.lower())
    c = re.search(r"(early |mid |late |mid-)?(?:the )?([a-z-]+) century", text.lower())
    if c and c.group(2) in ORDINALS:
        n = ORDINALS[c.group(2)]
        suffix = "th" if 10 < n % 100 < 14 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        when = (c.group(1) or "").replace("-", " ")
        offset = {"early ": 10, "mid ": 50, "late ": 85}.get(when, 0)
        return f"{when}{n}{suffix} century{' BC' if bc else ''}", (-(n * 100) + offset) if bc else (n - 1) * 100 + offset
    for size in range(len(words), 0, -1):                    # the longest run of number words
        for start in range(len(words) - size + 1):
            value = spoken_number(words[start:start + size])
            if value is not None and value >= 100:
                shown = ("c. " if re.search(r"\b(around|about|circa|roughly)\b", text.lower()) else "") + str(value)
                return (f"{shown} BC" if bc else shown), -value if bc else value
    return text, None


def closing_question(phrases) -> tuple | None:
    """The reel's last sentence when it is a question to the viewer: (second it starts, its words)."""
    words = [w for p in phrases for w in p]
    if not words or not words[-1][0].rstrip("”\"'").endswith("?"):
        return None
    k = len(words) - 1
    while k > 0 and not words[k - 1][0].rstrip("”\"'").endswith((".", "!", "?", ";")):
        k -= 1
    return words[k][1], words[k:]


def same_shot(a, b) -> bool:
    """Two cameras showing nearly the same thing."""
    return maps.angle((a.lon, a.lat), (b.lon, b.lat)) * math.radians(1) * b.radius < 0.12 * W and \
        0.75 < a.radius / b.radius < 1.33


def drift(cam, local):
    """A slow continuous push-in, so the map never stands still."""
    return maps.Camera(cam.lon, cam.lat, cam.radius * (1 + 0.06 * min(1.0, max(0.0, local) / 8)))


SPIN_S, ZOOM_S, SPIN_DEG = 1.8, 2.2, 45   # opening: globe turning, then zooming in while it slows to a stop


def opening(start, target, local):
    """The establishing shot: the globe turns (slowing down) toward the region, then the camera dives in."""
    turn = ease(min(1.0, local / (SPIN_S + ZOOM_S)))               # the spin slows smoothly into the zoom
    lon = start.lon + (target.lon - start.lon) * turn
    lat = start.lat + (target.lat - start.lat) * turn
    zoom = smooth((local - SPIN_S) / ZOOM_S) if local > SPIN_S else 0.0
    radius = math.exp(math.log(start.radius) * (1 - zoom) + math.log(target.radius) * zoom)
    return maps.Camera(lon, lat, radius)


PULL_S = 3.5    # closing: from the region back out to the globe


def camera_at(plan, local):
    start, target, travel, move, *extra = plan
    if move == "opening" and local < travel:
        return opening(start, target, local)
    if move == "closing" and local >= extra[0]:
        here = drift(target, extra[0] - travel)
        k = smooth((local - extra[0]) / PULL_S)
        globe = maps.Camera(here.lon, here.lat, maps.globe_radius(W))
        cam = maps.between(here, globe, k)
        cam.lon += 8 * max(0.0, local - extra[0]) / PULL_S    # the Earth starts turning again, slowly
        return cam
    if local < travel:
        return maps.between(start, target, smooth(local / travel))
    return drift(target, local - travel)


def path_of(xs, ys, close=True) -> skia.Path:
    path = skia.Path()
    path.moveTo(float(xs[0]), float(ys[0]))
    for x, y in zip(xs[1:].tolist(), ys[1:].tolist()):
        path.lineTo(x, y)
    if close:
        path.close()
    return path


def on_screen(xs, ys, margin=50):
    return xs.max() > -margin and xs.min() < W + margin and ys.max() > -margin and ys.min() < H + margin


def visible_runs(pts, cam):
    """The parts of an open line (lon/lat radians) on the visible side of the Earth, as screen paths."""
    xs, ys, vis = cam.project(pts, W / 2, MAP_CY)
    runs, start = [], None
    for i in range(len(xs) + 1):
        if i < len(xs) and vis[i]:
            start = i if start is None else start
        elif start is not None:
            if i - start > 1:
                runs.append(path_of(xs[start:i], ys[start:i], close=False))
            start = None
    return runs


def water_path(a: maps.Place, b: maps.Place, straits: list) -> np.ndarray:
    """The line for a route. Between two bodies of water it goes through a strait of the reel lying on the way
    (water from the Atlantic to the Mediterranean passes the Strait of Gibraltar), instead of over land."""
    direct = maps.great_circle(a.point, b.point)
    if a.type in WATER_TYPES and b.type in WATER_TYPES:
        for st in straits:
            along = np.degrees(direct)
            if min(maps.angle(st.point, tuple(q)) for q in along) < 8:
                return np.concatenate([maps.great_circle(a.point, st.point, 40), maps.great_circle(st.point, b.point, 40)])
    return direct


@cache
def graticule():
    lines = [np.radians([[lon, lat] for lat in range(-80, 81, 4)]) for lon in range(-180, 180, 20)]
    lines += [np.radians([[lon, lat] for lon in range(-180, 181, 4)]) for lat in range(-60, 61, 20)]
    return lines


def continent_path(name: str, cam, cx: float, cy: float) -> skia.Path:
    """The area a continent covers (maps.CONTINENT_BOXES), on screen: its edges followed point by point, so the
    box curves with the globe."""
    w, e, so, no = maps.CONTINENT_BOXES[name]
    edge = ([(lon, so) for lon in np.linspace(w, e, 40)] + [(e, lat) for lat in np.linspace(so, no, 30)] +
            [(lon, no) for lon in np.linspace(e, w, 40)] + [(w, lat) for lat in np.linspace(no, so, 30)])
    x, y, _ = cam.project(np.radians(np.array(edge)), cx, cy)
    return path_of(x, y)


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


def stroke(color, width, glow=0, effect=None):
    p = paint(color, stroke=width, glow=glow)
    if effect is not None:
        p.setPathEffect(effect)
    return p


FLAG_W, FLAG_H = 42, 32


def draw_flag(d, img, x, y, alpha):
    """A small flag with its left edge at x, centered on y, with a thin dark edge (white flags stay visible)."""
    rect = skia.Rect.MakeXYWH(x, y - FLAG_H / 2, FLAG_W, FLAG_H)
    d.c.drawImageRect(img, rect, skia.SamplingOptions(skia.FilterMode.kLinear), paint((255, 255, 255, int(255 * alpha))))
    d.c.drawRect(rect, stroke((0, 0, 0, int(90 * alpha)), 1.5))


def label(d, text, anchor, kind, scale, taken, leader_from=None, flag=None):
    """One label style per kind of place (style_guide.md). Placed beside its anchor, moved until it overlaps no
    other label, popping in with `scale` (0 hidden -> ~1.1 -> 1). `flag`: the country's flag, left of the name."""
    if scale <= 0.01:
        return
    x, y = anchor
    if kind == "continent":
        f, text_color, boxed = font(38, True), CONTINENT, False
        spaced = " ".join(text.upper())        # letter-spaced capitals, no box ...
        text = spaced if f.getlength(spaced) < W * 0.6 else text.upper()   # ... unless too wide for the frame
    else:
        f, text_color, boxed = font(40, True), WATER if kind == "water" else TEXT, True
    if kind in ("actor", "event"):
        f = font(36, True)
    flag = flag if boxed else None
    shift = (FLAG_W + 12) / 2 if flag else 0          # the name moves right to make room for the flag
    tw = f.getlength(text) + 2 * shift
    xs = [x]
    if leader_from is not None:                 # beside its subject, on the side with more room first
        side = 1 if x < W / 2 else -1
        xs = [x + side * (tw / 2 + 70), x - side * (tw / 2 + 70)]
        y -= 46
    y = max(LABEL_TOP, min(LABEL_BOTTOM, y))

    def overlap(b):
        return sum(max(0, min(b[2], o[2]) - max(b[0], o[0])) * max(0, min(b[3], o[3]) - max(b[1], o[1])) for o in taken)

    # the first free spot: near first, then the other side; if none is free, the one overlapping least
    spots = [(max(tw / 2 + 50, min(W - tw / 2 - 50, cx)), y + shift) for shift in (0, 76, -76, 152, -152, 228, -228)
             for cx in xs]
    boxes = [(sx - tw / 2 - 26, sy - 38, sx + tw / 2 + 26, sy + 38) for sx, sy in spots]
    pick = next((k for k, b in enumerate(boxes) if overlap(b) == 0), None)
    if pick is None:
        pick = min(range(len(boxes)), key=lambda k: overlap(boxes[k]))
    (x, y), box = spots[pick], boxes[pick]
    taken.append(box)
    alpha = min(1.0, scale)
    if leader_from is not None:
        lx = x - (tw / 2 + 22) if leader_from[0] < x else x + (tw / 2 + 22)
        d.c.drawLine(leader_from[0], leader_from[1], lx, y, paint(OUTLINE + (int(200 * alpha),), stroke=2.5))
        d.c.drawCircle(leader_from[0], leader_from[1], 7, paint(OUTLINE + (int(255 * alpha),)))
    d.c.save()
    d.c.translate(x, y)
    d.c.scale(scale, scale)
    if boxed:
        d.rounded_rectangle([-tw / 2 - 22, -34, tw / 2 + 22, 34], radius=16, fill=INK + (int(225 * alpha),))
    if kind == "actor":   # a group, not a place: outlined chip
        d.c.drawRoundRect(skia.Rect.MakeLTRB(-tw / 2 - 22, -34, tw / 2 + 22, 34), 16, 16,
                          stroke(OUTLINE + (int(220 * alpha),), 2.5))
    if kind == "event":   # a dated event: the accent edge says "this happened here, then"
        d.c.drawRoundRect(skia.Rect.MakeLTRB(-tw / 2 - 22, -34, tw / 2 + 22, 34), 16, 16, stroke(ACC + (int(230 * alpha),), 3))
    if flag:
        draw_flag(d, flag, -tw / 2, 0, alpha)
    d.text((shift, 0), text, font=f, fill=text_color + (int(255 * alpha),), anchor="mm")
    d.c.restore()


def overlap_area(box, taken) -> float:
    return sum(max(0, min(box[2], o[2]) - max(box[0], o[0])) * max(0, min(box[3], o[3]) - max(box[1], o[1]))
               for o in taken)


SPOT_DIM = 0.55        # how dark the map gets around a city the beat is about
SPOT_R = 120           # spotlight radius (px) around a town with no known built-up area
SPOT_MAX = 3           # more cities than this in one scene: no spotlight (it would dim the story, not focus it)
SPOT_ZOOM = 1.5        # the camera must be at least this close (globe radius / frame width): on a globe, no dimming


def draw_city_spotlight(d, cam, cities, lit, quiet):
    """The cities a beat names stand out: the map around them dims to a soft-edged hole, and each city's built-up
    area (maps.urban_area) is outlined, like a region. A town with no known area gets a round hole only."""
    cx, cy = W / 2, MAP_CY
    holes, outlines = [], []
    for p in cities:
        x, y, visible = cam.xy(*p.point, cx, cy)
        if not visible:
            continue
        r = SPOT_R
        for ring in maps.urban_area(p.name):
            rx, ry, rv = cam.project(np.radians(np.array(ring)), cx, cy)
            if rv.all():
                size = float(np.max(np.hypot(rx - x, ry - y)))
                if size >= 12:           # big enough on screen to read as a shape, not a smudge under the dot
                    outlines.append((path_of(rx, ry), lit[p.name]))
                r = max(SPOT_R, min(0.42 * W, size + 45))
        holes.append((x, y, r, lit[p.name]))
    k = max((h[3] for h in holes), default=0.0) * (1 - quiet)
    if holes and len(holes) <= SPOT_MAX and cam.radius >= SPOT_ZOOM * W and k > 0:
        dim = skia.Path()
        dim.setFillType(skia.PathFillType.kEvenOdd)
        dim.addRect(skia.Rect.MakeLTRB(-200, -200, W + 200, H + 200))   # past the frame: the soft edge stays outside
        for x, y, r, _ in holes:
            dim.addCircle(x, y, r)
        shade = skia.Paint(AntiAlias=True, Color=skia.Color(*BG, int(255 * SPOT_DIM * k)))
        shade.setMaskFilter(skia.MaskFilter.MakeBlur(skia.BlurStyle.kNormal_BlurStyle, 28))   # a soft edge
        d.c.drawPath(dim, shade)
    for path, a in outlines:
        a *= 1 - quiet
        d.c.drawPath(path, paint(ACC + (int(55 * a),)))
        d.c.drawPath(path, stroke(ACC + (int(235 * a),), 3, glow=6))


def draw_focus(d, cam, p, k, local):
    """Rings around a point (a city, a strait), or a soft accent area with a thin outline on a place with a shape."""
    cx, cy = W / 2, MAP_CY
    if p.type == "world":             # the whole world has no point to circle: rings there would mark a random spot
        return
    rings = maps.outline(p.name, "coarse") if p.type == "country" else p.rings
    if p.type in ("group", "continent"):   # many countries: the soft area over all of them, never a point
        rings = [r for m in p.members for r in maps.outline(m, "coarse")]
        if p.type == "continent" and p.name in maps.CONTINENT_BOXES:   # only over the area the continent covers
            d.c.save()
            d.c.clipPath(continent_path(p.name, cam, cx, cy), skia.ClipOp.kIntersect, True)
            draw_focus(d, cam, maps.Place(p.name, "group", p.point, members=p.members), k, local)
            d.c.restore()
            return
    if rings and p.type == "river":   # a river: its whole line glows in the accent
        for line in rings:
            rx, ry, rv = cam.project(np.radians(np.array(line)), cx, cy)
            if rv.any() and on_screen(rx, ry):
                path = path_of(rx, ry, close=False)
                d.c.drawPath(path, stroke(ACC + (int(120 * k),), 12, glow=10))
                d.c.drawPath(path, stroke(ACC + (int(255 * k),), 4))
        return
    if rings and p.type not in ("city", "strait"):
        for ring in rings:
            rx, ry, rv = cam.project(np.radians(np.array(ring)), cx, cy)
            if rv.any() and on_screen(rx, ry):
                path = path_of(rx, ry)
                d.c.drawPath(path, paint(ACC + (int(45 * k),), glow=14))
                d.c.drawPath(path, stroke(ACC + (int(230 * k),), 3))
        return
    x, y, visible = cam.xy(*p.point, cx, cy)
    if not visible:
        return
    for j in range(3):                 # three thin rings, slowly breathing outward
        r = (34 + 30 * j + 6 * math.sin(local * 2.2 - j)) * (0.6 + 0.4 * k)
        d.c.drawCircle(x, y, r, stroke(ACC + (int((230 - 60 * j) * k),), 3 - 0.6 * j))


def stat_badge(d, st, anchor, local, at, keep, taken):
    """A number the narration states about a place: big, in the accent, counting up as it is said, its words under it,
    beside the place with a short line to it."""
    scale = pop(appear(local, at, 0.45)) * keep
    if scale <= 0.01:
        return
    shown_text = st.value
    num = re.match(r"\d[\d,.]*", st.value)
    if num and as_number(num.group()):
        value, decimals, commas = as_number(num.group())
        current = value * ease(appear(local, at, 0.9))
        shown_text = (f"{current:,.{decimals}f}" if commas else f"{current:.{decimals}f}") + st.value[num.end():]
    big, small = font(72, True), font(30, True)
    bw = max(big.getlength(st.value), small.getlength(st.label)) + 48
    bh = 96 + (40 if st.label else 0)
    x, y = anchor
    side = 1 if x < W / 2 else -1
    spots = [(max(bw / 2 + 40, min(W - bw / 2 - 40, x + s * (bw / 2 + 60))), max(LABEL_TOP, min(LABEL_BOTTOM, y + dy)))
             for dy in (0, -110, 110, -220, 220) for s in (side, -side)]
    boxes = [(sx - bw / 2, sy - bh / 2, sx + bw / 2, sy + bh / 2) for sx, sy in spots]
    pick = next((i for i, b in enumerate(boxes) if overlap_area(b, taken) == 0), None)
    if pick is None:
        pick = min(range(len(boxes)), key=lambda i: overlap_area(boxes[i], taken))
    (bx, by), box = spots[pick], boxes[pick]
    taken.append(box)
    alpha = min(1.0, scale)
    ex = box[0] if x < bx else box[2]
    d.c.drawLine(x, y, ex, by, paint(ACC + (int(220 * alpha),), stroke=2.5))
    d.c.drawCircle(x, y, 8, paint(ACC + (int(255 * alpha),)))
    d.c.save()
    d.c.translate(bx, by)
    d.c.scale(scale, scale)
    d.rounded_rectangle([-bw / 2, -bh / 2, bw / 2, bh / 2], radius=14, fill=INK + (int(230 * alpha),))
    d.c.drawRoundRect(skia.Rect.MakeLTRB(-bw / 2, -bh / 2, bw / 2, bh / 2), 14, 14, stroke(ACC + (int(200 * alpha),), 2.5))
    top = -bh / 2 + 52
    d.text((0, top), shown_text, font=big, fill=ACC + (int(255 * alpha),), anchor="mm")
    if st.label:
        d.text((0, top + 58), st.label, font=small, fill=TEXT + (int(255 * alpha),), anchor="mm")
    d.c.restore()


def flag_of(p, plan) -> skia.Image | None:
    """Today's flag for a country of the story; none for disputed territories, other places, or styles of the past."""
    if not FLAGS or p.type != "country" or p.name in {q.name for q in plan.disputed}:
        return None
    return icons.flag(p.name, FLAG_W * 2, FLAG_H * 2)     # drawn at half size: sharp when the label pops in


ICON_R = 50


def icon_badge(d, ic, anchor, scale, taken):
    """A thing the place has (oil, phosphate, a port): its picture in a round badge with an accent ring, the
    narrator's words under it. No line to the place: it sits on the place when that spot is free, else as close to it
    as the other labels allow, so its position says where it belongs."""
    if scale <= 0.01:
        return
    path = icons.find(ic.thing)
    f = font(28, True)
    tw = f.getlength(ic.thing)
    bw, bh = max(2 * ICON_R, tw + 28), 2 * ICON_R + 46
    x, y = anchor
    side = 1 if x < W / 2 else -1
    # on the place; then right above or below it (same x: it still reads as that place's); then beside it
    near = [(0, 0), (0, -bh / 2 - 16), (0, bh / 2 + 16)] + [
        (s * (bw / 2 + gap), dy) for gap, dys in ((20, (0, -90, 90)), (50, (0, -160, 160, -240, 240)))
        for dy in dys for s in (side, -side)]
    spots = [(max(bw / 2 + 40, min(W - bw / 2 - 40, x + ox)), max(LABEL_TOP, min(LABEL_BOTTOM, y + oy)))
             for ox, oy in near]
    boxes = [(sx - bw / 2, sy - bh / 2, sx + bw / 2, sy + bh / 2) for sx, sy in spots]
    pick = next((i for i, b in enumerate(boxes) if overlap_area(b, taken) == 0), None)
    if pick is None:
        pick = min(range(len(boxes)), key=lambda i: overlap_area(boxes[i], taken))
    (bx, _), box = spots[pick], boxes[pick]
    taken.append(box)
    alpha = min(1.0, scale)
    cy = box[1] + ICON_R                                   # the circle's center, the words under it
    d.c.save()
    d.c.translate(bx, cy)
    d.c.scale(scale, scale)
    d.c.drawCircle(0, 0, ICON_R, paint(INK + (int(235 * alpha),)))
    d.c.drawCircle(0, 0, ICON_R, stroke(ACC + (int(230 * alpha),), 3))
    img = icons.icon(path, 128, TEXT)
    side_px = ICON_R * 1.25
    d.c.drawImageRect(img, skia.Rect.MakeXYWH(-side_px / 2, -side_px / 2, side_px, side_px),
                      skia.SamplingOptions(skia.FilterMode.kLinear), paint((255, 255, 255, int(255 * alpha))))
    th = f.getlength(ic.thing) + 24
    d.rounded_rectangle([-th / 2, ICON_R + 6, th / 2, ICON_R + 44], radius=10, fill=INK + (int(225 * alpha),))
    d.text((0, ICON_R + 25), ic.thing, font=f, fill=TEXT + (int(255 * alpha),), anchor="mm")
    d.c.restore()


CUT_WORDS = {"cut", "cuts", "broke", "broken", "severed", "ended", "ends", "closed", "suspended", "snapped"}
WARN_WORDS = CUT_WORDS | {"close", "closes", "closing", "closure", "shut", "sealed", "blocked", "blockade",
                          "contested", "disputed", "dispute", "disputes", "war", "fighting", "clashes", "frozen",
                          "militarized", "fenced", "wall"}


def stamp(d, text, anchor, scale, taken, point=None):
    """A tilted stamp (status, date, fact) under a place, kept clear of the labels; if it had to move away from its
    place (`point`), a thin line keeps it attached."""
    if scale <= 0.01:
        return
    f = font(32, True)
    text = text.upper()
    tw = f.getlength(text)
    x = max(tw / 2 + 50, min(W - tw / 2 - 50, anchor[0]))
    y = max(LABEL_TOP, min(LABEL_BOTTOM, anchor[1]))
    tilt = 32 + tw * 0.05 + 8          # the 5 degree tilt raises one end and lowers the other
    for shift in (0, 70, -70, 140, -140, 210):
        box = (x - tw / 2 - 24, y + shift - tilt, x + tw / 2 + 24, y + shift + tilt)
        if not any(box[0] < o[2] and o[0] < box[2] and box[1] < o[3] and o[1] < box[3] for o in taken):
            break
    y += shift
    taken.append(box)
    alpha = min(1.0, scale)
    if point is not None and abs(y - anchor[1]) + abs(x - anchor[0]) > 40:
        d.c.drawLine(point[0], point[1], x, y - 30 if y > point[1] else y + 30, paint(OUTLINE + (int(200 * alpha),), stroke=2.5))
    d.c.save()
    d.c.translate(x, y)
    d.c.rotate(-5)
    d.c.scale(scale, scale)
    rect = skia.Rect.MakeLTRB(-tw / 2 - 20, -30, tw / 2 + 20, 30)
    d.c.drawRoundRect(rect, 8, 8, paint(INK + (int(235 * alpha),)))
    d.c.drawRoundRect(rect, 8, 8, stroke(TEXT + (int(255 * alpha),), 3.5))
    d.text((0, 0), text, font=f, fill=TEXT + (int(255 * alpha),), anchor="mm")
    d.c.restore()


# ---------- background detail: what a printed atlas shows around the story (style_guide.md: quiet, never on top) ----------
def span_of(cam) -> float:
    """Roughly how many degrees of the Earth the screen is wide: the more zoomed in, the more detail is shown."""
    return math.degrees(min(math.pi, W / cam.radius))


def shown_up_to(span: float, at_4_deg: float) -> float:
    """The highest rank shown at this zoom (continuous, so detail fades in while zooming instead of popping)."""
    return at_4_deg - 2.2 * math.log2(max(span, 0.5) / 4)


def runs_of(xs, ys, vis):
    """Screen paths of the visible stretches of one open line."""
    idx = np.flatnonzero(vis)
    if len(idx) < 2:
        return []
    breaks = np.flatnonzero(np.diff(idx) > 1) + 1
    return [path_of(xs[r], ys[r], close=False) for r in np.split(idx, breaks) if len(r) > 1]


@cache
def relief_effect() -> skia.PathEffect:
    m = skia.Matrix()
    m.setScale(7, 7)
    m.postRotate(-60)
    return skia.Line2DPathEffect.Make(1.2, m)          # fine hachure strokes, like engraved relief


def draw_relief_and_water(d, cam, alpha: float, relief: bool = True, rivers: bool = True):
    """Mountain ranges as fine hachures, lakes in the sea's color, rivers as thin water lines (bigger ones first)."""
    span, cx, cy = span_of(cam), W / 2, MAP_CY
    if relief and span < 60:
        for p in maps.layer("range/mtn"):
            if p.extent * 2 < span * 0.04:
                continue
            for ring in p.rings:
                rx, ry, rv = cam.project(np.radians(np.array(ring)), cx, cy)
                if rv.all() and on_screen(rx, ry):
                    shade = paint(ROCK + (int(45 * alpha),), effect=relief_effect())
                    shade.setMaskFilter(skia.MaskFilter.MakeBlur(skia.BlurStyle.kNormal_BlurStyle, 5))   # soft edges
                    d.c.drawPath(path_of(rx, ry), shade)
    if not rivers:
        return
    lake_rank = shown_up_to(span, 9.0)
    for p in maps.layer("lake"):
        if p.rank > lake_rank:
            continue
        for ring in p.rings:
            rx, ry, rv = cam.project(np.radians(np.array(ring)), cx, cy)
            if rv.all() and on_screen(rx, ry):
                path = path_of(rx, ry)
                d.c.drawPath(path, paint(OCEAN + (int(255 * alpha),)))
                d.c.drawPath(path, stroke(WATER + (int(120 * alpha),), 1.2))
    top = shown_up_to(span, 10.5)       # ~30 degrees: the main rivers; closer: their tributaries
    if top < 0:
        return
    pts, offsets, ranks = maps.rivers(8)
    xs, ys, vis = cam.project(pts, cx, cy)
    for k, rank in enumerate(ranks):
        k_alpha = max(0.0, min(1.0, top - rank + 1)) * alpha
        if k_alpha <= 0.02:
            continue
        a, b = offsets[k], offsets[k + 1]
        if not vis[a:b].any() or not on_screen(xs[a:b], ys[a:b]):
            continue
        width = 2.4 if rank <= 2 else 1.8 if rank <= 5 else 1.2
        for run in runs_of(xs[a:b], ys[a:b], vis[a:b]):
            d.c.drawPath(run, stroke(WATER + (int(170 * k_alpha),), width))


CLOSE_SPAN = 22       # degrees across the map: closer than this, a few cities outside the story's countries show
EXTRA_CITIES = 4      # ... at most this many, the biggest and capitals first, a little quieter than the story's


@cache
def city_country(country: str) -> str:
    """A city's country as the data names it -> the map's own name for it ("" when the map doesn't know it)."""
    c = maps.find(country) if country else None
    return c.name if c and c.type == "country" else ""


def quiet_name(d, text, xy, f, color, taken, letter_spaced=False, align="mm") -> bool:
    """A background name: drawn only where it covers no other label (it never moves another one)."""
    if letter_spaced:
        text = " ".join(text.upper())
    tw = f.getlength(text)
    x, y = xy
    x0 = x - tw / 2 if align == "mm" else x
    box = (x0 - 6, y - 18, x0 + tw + 6, y + 18)
    if box[0] < 30 or box[2] > W - 30 or y < LABEL_TOP or y > LABEL_BOTTOM:
        return False
    if any(box[0] < o[2] and o[0] < box[2] and box[1] < o[3] and o[1] < box[3] for o in taken):
        return False
    taken.append(box)
    d.text((x, y), text, font=f, fill=color, anchor=align)
    return True


def draw_context_names(d, cam, shapes, story: set, taken: list, alpha: float, layers: set = frozenset(LAYER_WORDS),
                       homes: set = frozenset()):
    """Quiet names around the story, as on a printed atlas: seas and oceans (italic, water color), countries the story
    does not name (small letter-spaced capitals, only when they are big enough on screen), mountain ranges (italic),
    and cities as small dots, capitals first, more of them the closer the camera gets: only the cities of the story's
    countries (`homes`), and never with their name over another story country's shape."""
    if alpha <= 0.02:
        return
    span, cx, cy = span_of(cam), W / 2, MAP_CY
    ink = lambda a: TEXT + (int(a * alpha),)                    # noqa: E731
    seas = maps.layer("ocean", "sea", "gulf", "bay", "strait", "channel") if "seas" in layers else []
    for p in sorted(seas, key=lambda p: -p.extent):
        if p.name in story or p.extent * 2 < span * (0.15 if p.type != "ocean" else 0.02) or p.extent > span * 4:
            continue
        if p.type != "ocean" and span > 50:      # the whole globe: oceans only
            continue
        x, y, visible = cam.xy(*p.point, cx, cy)
        if visible:
            quiet_name(d, p.name, (x, y), font(26 if p.type == "ocean" else 22, False, True),
                       WATER + (int(210 * alpha),), taken)
    top = shown_up_to(span, 8.0)        # ~30 degrees: capitals and the biggest cities; closer: more
    f = font(20)
    lit = [(path, country) for path, country in shapes if country in homes]
    extra = EXTRA_CITIES if span < CLOSE_SPAN else 0    # zoomed in: a few cities around, the biggest first
    for p in sorted(maps.layer("city"), key=lambda p: (not p.capital, p.rank)):
        if p.name in story or p.rank > top + (2.0 if p.capital else 0):
            continue
        home = city_country(p.country)
        if home not in homes:
            if extra <= 0:
                continue
            x, y, visible = cam.xy(*p.point, cx, cy)
            if not visible or not (40 < x < W - 40 and LABEL_TOP < y < LABEL_BOTTOM):
                continue
            end = x + 12 + f.getlength(p.name)
            if any(c != home and (path.contains(end, y) or path.contains((x + end) / 2, y)) for path, c in lit):
                continue
            if quiet_name(d, p.name, (x + 12, y), f, ink(150), taken, align="lm"):
                d.c.drawCircle(x, y, 3.5, paint(ink(170)))
                extra -= 1
            continue
        x, y, visible = cam.xy(*p.point, cx, cy)
        if not visible or not (40 < x < W - 40 and LABEL_TOP < y < LABEL_BOTTOM):
            continue
        end = x + 12 + f.getlength(p.name)
        if any(c != home and (path.contains(end, y) or path.contains((x + end) / 2, y)) for path, c in lit):
            continue
        if quiet_name(d, p.name, (x + 12, y), f, ink(170), taken, align="lm"):
            d.c.drawCircle(x, y, 4.5 if p.capital else 3.5, paint(ink(190)))
            if p.capital:
                d.c.drawCircle(x, y, 8, stroke(ink(150), 1.5))
    if span < 70:
        bounds = {}
        for path, country in shapes:
            r = path.getBounds()
            w0 = bounds.get(country, (0, 0))
            bounds[country] = (max(w0[0], r.width()), max(w0[1], r.height()))
        f = font(20, True)
        for country, (bw, bh) in sorted(bounds.items(), key=lambda kv: -kv[1][0] * kv[1][1]):
            if country in story:
                continue
            text = " ".join(country.upper())
            if bw < f.getlength(text) * 1.25 or bh < 60:
                continue
            x, y, visible = cam.xy(*maps.labels()[country], cx, cy)
            if visible:
                quiet_name(d, country, (x, y), f, ink(125), taken, letter_spaced=True)
    if span < 45 and "relief" in layers:
        for p in maps.layer("range/mtn"):
            if p.name in story or p.extent * 2 < span * 0.08:
                continue
            x, y, visible = cam.xy(*p.point, cx, cy)
            if visible:
                quiet_name(d, p.name, (x, y), font(19, False, True), ink(120), taken, letter_spaced=True)


def draw_map(d, v, cam, local, words, plan: MapPlan, gap=None, first_scene=False, reel_time=0.0, quiet=0.0):
    """`quiet` (0..1) fades the labels out: the closing question then has the screen to itself."""
    R, cx, cy = cam.radius, W / 2, MAP_CY
    places = map_places(v)
    said = {p.name: spoken_at(name, words, 0.4 + k * 0.7) for k, (name, p) in enumerate(places)}
    lit = {name: ease(appear(local, t, 0.6)) for name, t in said.items()}
    subject = plan.subject.name if plan.subject else None
    def introduced(name):
        """0 before the narrator first says it, rising to 1 as it is said, then 1 for the rest of the reel."""
        if name not in plan.introduced:
            return lit.get(name, 0.0)          # never found in the narration: lit only while named in a scene
        return ease(appear(reel_time, plan.introduced[name], 0.6))
    for name in [subject, *plan.parties, *[p.name for p in plan.disputed]]:
        if name:
            lit[name] = max(lit.get(name, 0.0), introduced(name))

    # space or ocean: the globe look fades out as the camera gets close, so its edge never cuts the frame
    g = max(0.0, min(1.0, (2.2 * W - R) / (1.2 * W)))
    d.c.clear(skia.Color(*mix(OCEAN, SPACE, g)))
    if g > 0:
        d.c.drawCircle(cx, cy, R * 1.02, paint(ATMOS + (int(255 * g),), glow=max(1.0, R * 0.06)))
        d.c.drawCircle(cx, cy, R, paint(OCEAN))
    if R < 8 * W:
        for run in [r for line in graticule() for r in visible_runs(line, cam)]:
            d.c.drawPath(run, stroke(GRID, 1.5))

    # water named in the scene: lit near the middle of the frame (where the story is), fading further out
    water_glow = skia.GradientShader.MakeRadial(skia.Point(cx, cy), W * 0.6,
                                                [skia.Color(*WATER, 120), skia.Color(*WATER, 0)])
    for name, p in places:
        if p.type in WATER_TYPES and p.rings and lit.get(p.name, 0) > 0:
            for ring in p.rings:
                rx, ry, rv = cam.project(np.radians(np.array(ring)), cx, cy)
                if rv.any() and on_screen(rx, ry):
                    fill = skia.Paint(AntiAlias=True, Shader=water_glow, Alphaf=lit[p.name])
                    d.c.drawPath(path_of(rx, ry), fill)

    # land: subject bright, other named countries muted, continents a light tint
    level = "coarse" if R < 0.9 * W else "fine" if R < 12000 else "detail"
    pts, offsets, owner = maps.land(level)
    xs, ys, vis = cam.project(pts, cx, cy)
    role = {}
    # the beat names continents and nothing smaller: the continents are what it is about (not background context)
    about_continents = any(p.type == "continent" for _, p in places) and not any(
        p.type not in ("continent", "world", "ocean", "sea") for _, p in places)
    for name, p in places:
        if p.type == "country":
            role[p.name] = ("named", lit.get(p.name, 0))
        for m in p.members:   # a group of countries, or a continent the beat is about, is filled like named
            whole = p.type == "group" or about_continents  # countries; a continent named as context only tinted
            role.setdefault(m, ("named" if whole else "continent", lit.get(p.name, 0)))
    for name, color in plan.parties.items():
        role[name] = ("party", lit[name])
    disputed_names = {p.name for p in plan.disputed}
    for name in disputed_names:
        role[name] = ("disputed", lit[name])
    # focus follows the narration: a scene about a city or region that does not name the subject itself keeps the
    # subject as a quiet tint with a thin outline, so the place being talked about is what stands out
    named_here = {p.name for _, p in places}
    focus_elsewhere = bool(subject) and subject not in named_here and any(
        p.type not in ("country", "continent", "world", *WATER_TYPES) for _, p in places)
    # a continent or region as the subject, and the beat names countries inside it: those countries stand out, the
    # rest of the continent steps back to a quiet tint
    inside = {p.name for _, p in places if p.type == "country" and plan.subject and p.name in plan.subject.members}
    focus_elsewhere = focus_elsewhere or bool(inside)
    if subject:
        role[subject] = ("subject", lit[subject])
        for m in plan.subject.members:            # a continent or region as the subject: lit as a whole
            if m not in inside:                   # (the countries the beat names keep their own color)
                role[m] = ("subject", lit[subject])
    side_color = dict(plan.parties)              # a side that is a continent or region: its countries take its color
    for name in plan.parties:
        whole = maps.find(name)
        for m in (whole.members if whole else []):
            role[m] = ("party", lit[name])
            side_color[m] = plan.parties[name]
    # a continent lit as a whole is lit only over the area it covers: European Russia, not Siberia; France, not its
    # territories overseas (CONTINENT_BOXES). Its countries keep their plain land outside that area
    continent_area = {}
    lit_continents = [q for q in [plan.subject, *[maps.find(n) for n in plan.parties]] if q and q.type == "continent"]
    if about_continents:
        lit_continents += [q for _, q in places if q.type == "continent"]
    for q in lit_continents:
        if q.name in maps.CONTINENT_BOXES:
            area = continent_path(q.name, cam, cx, cy)
            for m in q.members:
                continent_area[m] = area
    members_lit = {m for m, (kind, _) in role.items() if kind in ("subject", "party")
                   and m not in plan.parties and m != subject}   # one country of a lit continent or region
    # frame 0 already shows the story's shapes, outlined; their colors arrive with the words
    ready = {p.name for _, p in places if p.type == "country"} if first_scene else set()
    shapes, size_on_screen, area = [], {}, {}
    for k, country in enumerate(owner):
        a, b = offsets[k], offsets[k + 1]
        if not vis[a:b].any() or not on_screen(xs[a:b], ys[a:b]):
            continue
        w0, h0 = size_on_screen.get(country, (0, 0))
        size_on_screen[country] = (max(w0, xs[a:b].max() - xs[a:b].min()), max(h0, ys[a:b].max() - ys[a:b].min()))
        rx, ry = np.clip(xs[a:b], -W, 2 * W), np.clip(ys[a:b], -H, 2 * H)
        area[country] = area.get(country, 0) + abs(float(np.dot(rx, np.roll(ry, 1)) - np.dot(ry, np.roll(rx, 1)))) / 2
        shapes.append((path_of(xs[a:b], ys[a:b]), country))
    # parties have equal weight: a party much bigger on screen gets a lighter fill (its outline stays strong)
    party_areas = [area[c] for c in plan.parties if area.get(c)]
    def weight(country):
        if len(party_areas) < 2 or not area.get(country):
            return 1.0
        return max(0.3, min(1.0, math.sqrt(min(party_areas) / area[country])))
    outlines = []
    for path, country in shapes:
        kind, amount = role.get(country, (None, 0))
        clip = continent_area.get(country) if kind in ("subject", "party", "named") else None
        if clip is not None:
            d.c.drawPath(path, paint(LAND))                       # its land outside the continent stays plain
            d.c.save()                                            # its color only inside the continent's area
            d.c.clipPath(clip, skia.ClipOp.kIntersect, True)
        base = LAND
        fill = {"subject": mix(base, SUBJECT_FILL, amount * (0.25 if focus_elsewhere else 1)),
                "named": mix(base, plan.named.get(country, SLATE), 0.75 * amount),
                "party": mix(base, side_color.get(country, SLATE), 0.8 * amount * weight(country)),
                "continent": mix(base, CONTINENT_FILL, amount)}.get(kind, base)
        d.c.drawPath(path, paint(fill))
        if clip is not None:
            d.c.restore()
        if kind == "disputed" and amount > 0:    # hatched: the territory belongs to no side
            draw_hatch(d.c, path, DISPUTED + (int(230 * amount),))
        d.c.drawPath(path, stroke(BORDER, 1.6))                  # every border stays visible
        if (kind in ("subject", "named", "party", "disputed") and amount > 0) or country in ready:
            outlines.append((path, kind, amount, country))
    if CONTEXT:
        draw_relief_and_water(d, cam, (1 - 0.6 * quiet) * CONTEXT, relief="relief" in plan.layers,
                              rivers="rivers" in plan.layers)
    for path, kind, amount, country in outlines:   # drawn last, so they sit on top of the neighbours
        clip = continent_area.get(country) if kind in ("subject", "party", "named") else None
        if clip is not None:                       # a continent's country: its outline only inside the continent
            d.c.save()
            d.c.clipPath(clip, skia.ClipOp.kIntersect, True)
        if country in ready and amount < 1:
            d.c.drawPath(path, stroke(OUTLINE + (int(170 * (1 - amount)),), 2.5, glow=4))
        if amount <= 0:
            pass
        elif kind == "subject" and focus_elsewhere:
            d.c.drawPath(path, stroke(ACC + (int(150 * amount),), 2.5))
        elif country in members_lit:     # inside a lit continent or region: a thin line, so the whole reads as one
            color = ACC if kind == "subject" else side_color[country]
            d.c.drawPath(path, stroke(mix(color, OUTLINE, 0.3) + (int(170 * amount),), 1.8))
        elif kind == "subject":
            d.c.drawPath(path, stroke(ACC + (int(255 * amount),), 7, glow=10))
            d.c.drawPath(path, stroke(ACC + (int(255 * amount),), 2.5))
        elif kind == "party":
            color = side_color[country]
            d.c.drawPath(path, stroke(color + (int(255 * amount),), 6, glow=8))
            d.c.drawPath(path, stroke(mix(color, OUTLINE, 0.5) + (int(255 * amount),), 2.5))
        elif kind == "disputed":
            d.c.drawPath(path, stroke(DISPUTED + (int(255 * amount),), 3, effect=skia.DashPathEffect.Make([14, 10], 0)))
        else:
            d.c.drawPath(path, stroke(OUTLINE + (int(230 * amount),), 2.5))
        if clip is not None:
            d.c.restore()

    for p in plan.disputed:
        if p.type != "country" and lit.get(p.name, 0) > 0:
            for ring in p.rings:
                rx, ry, rv = cam.project(np.radians(np.array(ring)), cx, cy)
                if rv.any() and on_screen(rx, ry):
                    path = path_of(rx, ry)
                    draw_hatch(d.c, path, DISPUTED + (230,))
                    d.c.drawPath(path, stroke(DISPUTED, 3, effect=skia.DashPathEffect.Make([14, 10], 0)))

    # deserts, mountain ranges, regions: a tinted outline
    for name, p in places:
        if p.type in WATER_TYPES | {"country", "continent", "world", "city"} or not p.rings or lit[p.name] <= 0 \
                or p.name in {q.name for q in plan.disputed}:
            continue
        for ring in p.rings:
            rx, ry, rv = cam.project(np.radians(np.array(ring)), cx, cy)
            if rv.any() and on_screen(rx, ry):
                if p.type == "river":     # a river named in the scene: its line lit in the water color
                    path = path_of(rx, ry, close=False)
                    d.c.drawPath(path, stroke(WATER + (int(140 * lit[p.name]),), 9, glow=8))
                    d.c.drawPath(path, stroke(WATER + (int(255 * lit[p.name]),), 3.5))
                    continue
                path = path_of(rx, ry)
                d.c.drawPath(path, paint(place_color(p) + (int(60 * lit[p.name]),)))
                d.c.drawPath(path, stroke(place_color(p) + (int(220 * lit[p.name]),), 3, glow=6))

    # trace: the outline is drawn while the narrator follows it
    for name in v.trace:
        p = maps.find(name)
        rings = maps.outline(p.name, level) if p and p.type == "country" else (p.rings if p else [])
        if rings:
            k = ease(appear(local, spoken_at(name, words, 0.5), 2.5))
            ring = max(rings, key=len)
            rx, ry, rv = cam.project(np.radians(np.array(ring)), cx, cy)
            if k > 0 and rv.any():
                path = path_of(rx, ry, close=p.type != "river")      # a river is followed from end to end
                d.c.drawPath(path, stroke(CITY, 9, glow=8, effect=skia.TrimPathEffect.Make(0, k)))
                d.c.drawPath(path, stroke(CITY, 3.5, effect=skia.TrimPathEffect.Make(0, k)))

    # a border the beat talks about: the shared border glows, dashed, drawn in as it is said
    for bd in v.borders:
        pa, pb = maps.find(bd.a), maps.find(bd.b)
        if not pa or not pb:
            continue
        t0 = spoken_at("border", words, None)
        t0 = t0 if t0 is not None else spoken_at(bd.a, words, 0.5)
        k = ease(appear(local, t0, 1.2))
        if k <= 0:
            continue
        reveal = skia.TrimPathEffect.Make(0, k) if k < 0.999 else None    # fully drawn: no trim (Skia gives None)
        dash = skia.DashPathEffect.Make([22, 14], -local * 30)
        moving = skia.PathEffect.MakeCompose(dash, reveal) if reveal else dash
        # the warning color has one meaning: only a border the beat says is closed, cut or contested is red
        heard = {tok for w in words for tok in norm(w[0]).split()}
        color = WARN if heard & WARN_WORDS else OUTLINE
        for run in [r for line in maps.shared_border(pa.name, pb.name) for r in visible_runs(line, cam)]:
            d.c.drawPath(run, stroke(color + (110,), 16, glow=10, effect=reveal))
            d.c.drawPath(run, stroke(color, 6, effect=moving))

    # routes: "arrow" grows once with a dot at its head; "flow" keeps moving (dashes running to the destination);
    # "cut" is a tie that snaps in the middle when the narrator says it is broken
    for r in v.routes:
        a_place, b_place = maps.find(r.origin), maps.find(r.destination)
        if not a_place or not b_place:
            continue
        line = water_path(a_place, b_place, plan.straits)
        t0 = spoken_at(r.origin, words, 0.5)
        if r.style == "cut":
            grow = ease(appear(local, t0, 0.8))
            heard = [(tok, w[1]) for w in words for tok in norm(w[0]).split()]
            snap_at = next((t for w, t in heard if t > t0 and w in CUT_WORDS), spoken_at(r.destination, words, t0) + 1.0)
            k = ease(appear(local, snap_at, 0.5))
            n, color = len(line), mix(OUTLINE, WARN, k)
            if k == 0:                       # drawing in, from the origin
                parts = [line[:max(2, int(n * grow))]] if grow > 0.02 else []
            else:                            # snapped: the two halves pull apart
                parts = [line[:max(2, int(n * (0.5 - 0.18 * k)))], line[min(n - 2, int(n * (0.5 + 0.18 * k))):]]
            for part in parts:
                for run in visible_runs(part, cam):
                    d.c.drawPath(run, stroke(color + (110,), 12, glow=6))
                    d.c.drawPath(run, stroke(color, 4))
            if 0 < k < 1:                                         # a spark where it breaks
                mx, my, mv = cam.xy(*np.degrees(line[n // 2]), cx, cy)
                if mv:
                    d.c.drawCircle(mx, my, 14 + 50 * k, stroke(WARN + (int(255 * (1 - k)),), 4, glow=6))
        elif r.style == "flow":
            a = ease(appear(local, t0, 0.6))
            dash = skia.DashPathEffect.Make([26, 34], -local * 110)
            for run in visible_runs(line, cam):
                d.c.drawPath(run, stroke(WATER + (int(70 * a),), 14, glow=6))
                d.c.drawPath(run, stroke(CITY + (int(255 * a),), 5, effect=dash))
        else:
            grow = ease(appear(local, t0 + 0.3, max(1.0, spoken_at(r.destination, words, t0 + 1.5) - t0)))
            n = max(2, int(len(line) * grow))
            if grow > 0.02:
                for run in visible_runs(line[:n], cam):
                    d.c.drawPath(run, stroke(ACC + (110,), 12, glow=6))
                    d.c.drawPath(run, stroke(ACC, 4))
                hx, hy, hv = cam.xy(*np.degrees(line[n - 1]), cx, cy)
                if hv:
                    d.c.drawCircle(hx, hy, 12, paint(CITY, glow=6))

    # cities: a spotlight (the map dims around them), their built-up area outlined, then the dot below
    draw_city_spotlight(d, cam, [p for _, p in places if p.type == "city" and lit[p.name] > 0], lit, quiet)

    # cities and straits: a dot with a pulsing ring
    for name, p in places:
        if p.type in ("city", "strait", "border") and lit[p.name] > 0:
            x, y, visible = cam.xy(*p.point, cx, cy)
            if visible:
                pulse = (local * 0.8) % 1
                big = 1.6 if focus_elsewhere else 1.0      # the place the beat is about
                d.c.drawCircle(x, y, (10 + 40 * pulse) * big, stroke(place_color(p) + (int(180 * (1 - pulse) * lit[p.name]),), 3 * big))
                d.c.drawCircle(x, y, 10 * big, paint(WATER if p.type == "strait" else CITY, glow=4))

    # focus: what the beat points at, circled as it is said: rings around a point, a soft outlined area on a region
    for name in v.focus:
        p = maps.find(name)
        k = ease(appear(local, spoken_at(name, words, 0.5), 0.6)) * (1 - quiet) if p else 0
        if k > 0:
            draw_focus(d, cam, p, k, local)

    # measuring line across a gap, growing from its middle when the size is said, with the size counting up
    taken = []
    if gap:
        (alon, alat), (blon, blat), text, word = gap
        ax, ay, _ = cam.xy(alon, alat, cx, cy)
        bx, by, _ = cam.xy(blon, blat, cx, cy)
        k = ease(appear(local, spoken_at(word, words, 1.0) - 0.4, 0.8))
        if k > 0:
            mx, my = (ax + bx) / 2, (ay + by) / 2
            p0, p1 = (mx + (ax - mx) * k, my + (ay - my) * k), (mx + (bx - mx) * k, my + (by - my) * k)
            d.c.drawLine(*p0, *p1, stroke(CITY, 10, glow=8))
            d.c.drawLine(*p0, *p1, stroke(CITY, 4))
            length = math.hypot(bx - ax, by - ay) or 1
            nx, ny = -(by - ay) / length * 22, (bx - ax) / length * 22
            for px, py in (p0, p1):                              # end ticks
                d.c.drawLine(px - nx, py - ny, px + nx, py + ny, stroke(CITY, 4))
            if text:
                shown_text = text
                num = re.match(r"\d[\d,.]*", text)
                if num and as_number(num.group()):
                    value, decimals, commas = as_number(num.group())
                    current = value * ease(appear(local, spoken_at(word, words, 1.0), 0.9))
                    shown_text = (f"{current:,.{decimals}f}" if commas else f"{current:.{decimals}f}") + text[num.end():]
                label(d, shown_text, (mx + 160, my), "place", pop(appear(local, spoken_at(word, words, 1.0), 0.45)), taken)

    # labels: the same name for a place all reel long, one style per kind, beside what they name
    always = ([plan.subject] if plan.subject else []) + [maps.find(n) for n in plan.parties] + plan.disputed
    in_scene = {q.name for _, q in places}
    extra = [(plan.labels.get(p.name, p.name), p) for p in always if p and p.name not in in_scene]
    # a side or disputed place the narration names in this beat is named here, even if the storyboard left it out:
    # it is labelled like the scene's own places (and lit as it is said)
    spoken_here = [(n, q) for n, q in extra if spoken_at(n, words, None) is not None
                   or spoken_at(q.name, words, None) is not None]
    extra = [e for e in extra if e not in spoken_here]
    places_labelled = places + spoken_here
    for n, q in spoken_here:
        said.setdefault(q.name, spoken_at(n, words, None) or spoken_at(q.name, words, 0.3))
    labelled = set()                  # places with a label on screen: a pin goes under the label, not on it
    anchors = []                      # where the labels drawn so far point
    extra_names = {q.name for _, q in extra}
    for name, p in places_labelled + extra:
        if p.type == "world" or lit.get(p.name, 0) <= 0:
            continue
        if focus_elsewhere and p.name == subject:     # the scene is about a place inside it: its name steps back too
            continue
        x, y, visible = cam.xy(*p.point, cx, cy)
        if not visible or not (0 <= x <= W and MAP_TOP - 120 <= y <= MAP_BOTTOM + 120):
            continue                  # not in the frame: no label pushed against the screen edge
        # a side or disputed place the beat does not name keeps its color, and its name only where there is room:
        # never in a cluster of labels, never past MAX_LABELS (the places the beat names always come first)
        if p.name in extra_names and (len(anchors) >= MAX_LABELS or not (60 <= x <= W - 60 and MAP_TOP <= y <= MAP_BOTTOM) or
                                      any(math.hypot(x - ax, y - ay) < LABEL_ROOM for ax, ay in anchors)):
            continue
        anchors.append((x, y))
        text = plan.labels.get(p.name, name)
        kind = "water" if p.type in WATER_TYPES else "continent" if p.type in ("continent", "group") else "place"
        if p.name in plan.introduced:                            # pops in when first said, then stays
            scale = pop(appear(reel_time, plan.introduced[p.name], 0.45))
        else:
            scale = pop(appear(local, said.get(p.name, 0.3), 0.45))
        sw, sh = size_on_screen.get(p.name, (0, 0)) if p.type == "country" else (0, 0)
        fits_inside = sw > font(40, True).getlength(text) * 1.6 and sh > 110
        leader = (x, y) if kind == "place" and not fits_inside else None
        label(d, text, (x, y), kind, scale * (1 - quiet), taken, leader_from=leader, flag=flag_of(p, plan))
        labelled.add(p.name)

    # notes pinned to places (stamps, actors, dated events): ONE note per place at a time. When the narration says
    # something new about a place, the previous note there fades out (it has been read); a succession ("X made it
    # their capital ... then Y took power there") is shown as one replacing the other, never side by side
    notes = []                        # (place, second said, kind, item)
    for tg in v.tags:
        notes.append((pin_place(tg.place, v), spoken_at(tg.text, words, 1.0), "tag", tg))
    for ac in v.actors:
        notes.append((pin_place(ac.place, v), spoken_at(ac.name, words, 0.8), "actor", ac))
    for e in v.events:
        notes.append((pin_place(e.place, v), spoken_at(e.date, words, 0.5), "event", e))
    for st in v.stats:
        notes.append((pin_place(st.place, v), spoken_at(st.value, words, 0.5), "stat", st))
    for ic in v.icons:
        if icons.find(ic.thing):      # an icon the Icons agent could not draw is left out
            notes.append((pin_place(ic.place, v), spoken_at(ic.thing, words, 0.5), "icon", ic))
    notes = [n for n in notes if n[0]]

    def still_shown(note):
        later = [n[1] for n in notes if n[0].name == note[0].name and n[1] > note[1]]
        return 1 - ease(appear(local, min(later), 0.4)) if later else 1.0

    for p, at, kind, item in sorted(notes, key=lambda n: -n[1]):   # the newest first: it gets the best spot
        x, y, visible = cam.xy(*p.point, cx, cy)
        keep = still_shown((p, at, kind, item)) * (1 - quiet)
        if not visible or keep <= 0.01:
            continue
        if kind == "tag":
            stamp(d, item.text, (x, y + 96), pop(appear(local, at, 0.45)) * keep, taken, point=(x, y))
        elif kind == "actor":
            label(d, item.name, (x, y), "actor", pop(appear(local, at, 0.45)) * keep, taken, leader_from=(x, y))
        elif kind == "stat":
            stat_badge(d, item, (x, y), local, at, keep, taken)
        elif kind == "icon":
            icon_badge(d, item, (x, y), pop(appear(local, at, 0.45)) * keep, taken)
        else:                         # a dated event: a pin dropping on its place as the date is said
            y += 66 if p.name in labelled and p.type not in ("city", "strait", "border") else 0   # a city's pin is its dot
            k = ease(appear(local, at - 0.3, 0.4)) * keep
            if k <= 0:
                continue
            ring = (local - at) % 1.6 / 1.6 if local >= at else 0
            d.c.drawCircle(x, y, 12 + 46 * ring, stroke(ACC + (int(200 * (1 - ring) * k),), 3))
            d.c.drawCircle(x, y - 40 * (1 - k), 13, paint(ACC + (int(255 * k),), glow=4))
            d.c.drawCircle(x, y - 40 * (1 - k), 13, stroke(INK + (int(255 * k),), 3))
            # the date only when nothing else on screen shows the year: no date written on the map otherwise
            text = item.label      # never the date: the date line next to the chapter tag shows it
            label(d, text, (x, y), "event", pop(appear(local, at, 0.45)) * keep, taken, leader_from=(x, y))

    # what already happened: earlier events stay as small dots (their dates are on the time axis), one per place,
    # never under a note being shown now
    if EVENT_TRAIL:
        busy = {n[0].name for n in notes}
        drawn = set()
        for p, date, _, at in plan.events:
            if at >= reel_time or p.name in busy or p.name in drawn:
                continue
            x, y, visible = cam.xy(*p.point, cx, cy)
            y += 66 if p.name in labelled and p.type not in ("city", "strait", "border") else 0
            if visible and 0 < x < W and LABEL_TOP < y < LABEL_BOTTOM:
                drawn.add(p.name)
                fade = 0.75 * (1 - quiet)
                d.c.drawCircle(x, y, 8, paint(ACC + (int(255 * fade),)))
                d.c.drawCircle(x, y, 8, stroke(INK + (int(255 * fade),), 2))
                taken.append((x - 12, y - 12, x + 12, y + 12))

    if CONTEXT:   # quiet background names last: only where nothing else is
        story = {p.name for _, p in places} | set(role) | {n[0].name for n in notes}
        if CONTEXT_NAMES:
            homes = story | set(plan.parties) | set(plan.named) | {q.name for q in plan.disputed} | \
                ({plan.subject.name} if plan.subject else set())
            draw_context_names(d, cam, shapes, story, taken, (1 - quiet) * CONTEXT, plan.layers, homes)

    # dark fades at the top and the bottom of the reel: the chapter tag and the captions read on them, and the map
    # melts into the platform's bars (straight and soft: no arcs across the captions)
    for y0, y1, colors in [(0, FADE_TOP, [skia.Color(*SPACE, 240), skia.Color(*SPACE, 0)]),
                           (H - FADE_BOTTOM, H, [skia.Color(*SPACE, 0), skia.Color(*SPACE, 240)])]:
        shade = skia.Paint(Shader=skia.GradientShader.MakeLinear([skia.Point(0, y0), skia.Point(0, y1)], colors))
        d.c.drawRect(skia.Rect.MakeLTRB(0, y0, W, y1), shade)


DRAW = {"text_card": draw_text_card, "steps": draw_steps, "compare": draw_compare, "big_number": draw_big_number,
        "cause_effect": draw_cause_effect, "timeline": draw_timeline, "cycle": draw_cycle, "definition": draw_definition,
        "quote": draw_quote, "document": draw_document, "reactions": draw_reactions, "change": draw_change,
        "claim_check": draw_claim_check, "ranking": draw_ranking}


# ---------- layout (style_guide.md: vertical phone video, platform bars at the top and bottom) ----------
PROGRESS_Y = 230   # the time axis (a style's time tool)
TAG_X, TAG_Y, TAG_H = 56, 236, 62   # the chapter tag, top left, under the platform's top bar
FADE_TOP, FADE_BOTTOM = 560, 820    # px: how far the dark fades reach into the picture
CAPTION_BOTTOM = 1810   # captions sit at the bottom, growing upward, above the platform's description and buttons


def draw_caption(d, phrases, local):
    """The phrase being spoken: every word white, the current word in the accent color."""
    cur = None
    for p in phrases:
        if p and p[0][1] <= local:
            cur = p
    if cur is None:
        return
    f = FONTS["cap"]
    sp = f.getlength(" ")

    def wrap(limit):
        lines, line, width = [], [], 0
        for w in cur:
            lw = f.getlength(w[0])
            if line and width + sp + lw > limit:
                lines.append((line, width))
                line, width = [], 0
            width += (sp if line else 0) + lw
            line.append(w)
        lines.append((line, width))
        return lines

    lines = wrap(W - 200)
    limit = W - 200                   # balanced: the narrowest width that keeps the same number of lines, so a
    while len(lines) > 1 and len(wrap(limit - 20)) == len(lines):   # word is never left alone on its line
        limit -= 20
    lines = wrap(limit)
    if CAPTION_LINES:                 # only the line being said: a short caption that turns over line by line
        current = [k for k, (ln, _) in enumerate(lines) if ln[0][1] <= local]
        lines = lines[current[-1]:][:int(CAPTION_LINES)] if current else lines[:int(CAPTION_LINES)]
    bw = max(wd for _, wd in lines) + 72
    step = round(CAPTION_SIZE * 1.32)                  # line height
    top = CAPTION_BOTTOM - 6 - len(lines) * step        # the box's bottom edge stays put; more lines grow upward
    if CAPTION_BOX:
        d.rounded_rectangle([(W - bw) / 2, top - 22, (W + bw) / 2, CAPTION_BOTTOM], radius=22, fill=INK + (225,))
    shadow = skia.Paint(AntiAlias=True, Color=skia.Color(*INK, 235),
                        MaskFilter=skia.MaskFilter.MakeBlur(skia.BlurStyle.kNormal_BlurStyle, 7))
    y = top
    for ln, wd in lines:
        x = (W - wd) / 2
        for text, s, e in ln:
            if not CAPTION_BOX:       # no box: a soft dark shadow keeps the words readable over the map
                d.c.drawString(text, x + 2, y - f.ascent + 4, f.of(text), shadow)     # Pen.text's baseline for "la"
            d.text((x, y), text, font=f, fill=(CAPTION_WORD or ACC) if s <= local < e else (CAPTION_TEXT or TEXT))
            x += f.getlength(text) + (0 if text.endswith(("—", "–")) else sp)
        y += step


CAST_Y = CAPTION_BOTTOM + 60    # under the captions: the legend (off by default) and the map convention note


def draw_cast(d, plan: MapPlan, t: float):
    """Chips for the reel's sides, disputed territories and actors, each appearing when first said."""
    chips = []
    if plan.subject and plan.subject.name in plan.introduced:
        chips.append((plan.labels.get(plan.subject.name, plan.subject.name), "subject", ACC, plan.introduced[plan.subject.name]))
    for name, color in plan.parties.items():
        if name in plan.introduced:
            chips.append((plan.labels.get(name, name), "party", color, plan.introduced[name]))
    for p in plan.disputed:
        if p.name in plan.introduced:
            chips.append((plan.labels.get(p.name, p.name), "disputed", DISPUTED, plan.introduced[p.name]))
    chips += [(name, "actor", OUTLINE, at) for name, at in plan.actors]
    chips = [c for c in sorted(chips, key=lambda c: c[3]) if t >= c[3]] if LEGEND else []
    if len(chips) < 2 and not plan.note:   # a single chip says nothing the map doesn't
        return
    f = font(30, True)
    widths = [f.getlength(c[0]) + 92 for c in chips]
    rows, row, used = [], [], 0
    for c, w in zip(chips, widths):
        if row and used + w > W - 100:
            rows.append(row)
            row, used = [], 0
        row.append((c, w))
        used += w + 16
    if row:
        rows.append(row)
    for r, row in enumerate(rows[:2]):
        x = (W - (sum(w for _, w in row) + 16 * (len(row) - 1))) / 2
        y = CAST_Y + r * 76
        for (text, kind, color, at), w in row:
            k = pop(appear(t, at, 0.45))
            d.c.save()
            d.c.translate(x + w / 2, y)
            d.c.scale(k, k)
            rect = skia.Rect.MakeLTRB(-w / 2, -30, w / 2, 30)
            d.c.drawRoundRect(rect, 30, 30, paint(INK + (225,)))
            d.c.drawRoundRect(rect, 30, 30, stroke(color + (200,), 2.5))
            sx = -w / 2 + 36
            if kind == "disputed":
                sw = skia.Rect.MakeLTRB(sx - 13, -13, sx + 13, 13)
                draw_hatch(d.c, sw, DISPUTED + (200,))
                d.c.drawRect(sw, stroke(DISPUTED, 2.5, effect=skia.DashPathEffect.Make([6, 4], 0)))
            elif kind == "actor":
                d.c.drawCircle(sx, 0, 12, stroke(color, 3))
            else:
                d.c.drawCircle(sx, 0, 13, paint(color, glow=3))
            d.text((sx + 26, 0), text, font=f, fill=TEXT, anchor="lm")
            d.c.restore()
            x += w + 16
    if plan.note:
        d.text((W / 2, CAST_Y + len(rows[:2]) * 76 - 10 if rows else CAST_Y), plan.note, font=font(26), fill=MUTED, anchor="mm")


def draw_question(d, question, local):
    """The closing question, big over the dimmed map, each word lit as it is said; it stays after the last word."""
    at, words = question
    k = ease(appear(local, at - 0.2, 0.6))
    if k <= 0:
        return
    d.c.drawRect(skia.Rect.MakeLTRB(0, 0, W, H), paint(SPACE + (int(200 * k),)))
    for size in range(76, 50, -4):                  # the biggest size that keeps it to three lines
        f, lines, line = font(size, True), [], []
        for w in words:
            if line and f.getlength(" ".join(x[0] for x in line + [w])) > W - 160:
                lines.append(line)
                line = []
            line.append(w)
        lines.append(line)
        if len(lines) <= 3:
            break
    step = size * 1.25
    y0 = 860 - (len(lines) - 1) * step / 2
    sp = f.getlength(" ")
    for n, ln in enumerate(lines):
        width = sum(f.getlength(w[0]) for w in ln) + sp * (len(ln) - 1)
        x = (W - width) / 2
        for text, s0, e0 in ln:
            # the whole question is readable from its entrance; the word being said is lit in the accent
            color = ACC if s0 <= local < e0 else TEXT
            alpha = int(255 * k)
            d.text((x, y0 + n * step), text, font=f, fill=color + (alpha,), anchor="ls")
            x += f.getlength(text) + sp
    d.c.drawLine(W / 2 - 60, y0 + len(lines) * step - 30, W / 2 + 60, y0 + len(lines) * step - 30,
                 stroke(ACC + (int(255 * k),), 5))


def era_now(plan: MapPlan, i: int, t: float, since: float = float("-inf")):
    """(text shown, year as a float or None, 0..1 shown) at second t: the latest date said (after `since`); a new
    year counts there from the previous one. The clock follows the narration, even inside a beat."""
    said = [e for e in plan.eras if since <= e[2] - 0.2 <= t]
    if not said:
        return None
    text, year, at = said[-1]
    before = next((e for e in reversed(said[:-1]) if e[1] is not None and e[1] != year), None)
    k = ease(appear(t, at - 0.2, 1.0))
    if year is None:
        return text, None, k
    if before and k < 1:
        start = before[1]
        return str(round(start + (year - start) * k)), start + (year - start) * k, 1.0
    return text, year, k                # the first year (or no count): the narration's own words


def draw_time_axis(d, plan: MapPlan, i: int, t: float) -> bool:
    """The progress bar becomes a time axis: every year of the reel as a tick (appearing when first said) and a
    cursor at the year the story is in. False when the reel has fewer than two years (the bar is drawn instead)."""
    years = plan.years
    if len(years) < 2:
        return False
    lo, hi, x0, x1, y = years[0][0], years[-1][0], 80, W - 80, PROGRESS_Y + 4
    at_x = lambda yr: x0 + (x1 - x0) * (yr - lo) / ((hi - lo) or 1)   # noqa: E731
    d.c.drawLine(x0, y, x1, y, stroke(DIM, 4))
    now = era_now(plan, i, t)
    if now and now[1] is not None:
        d.c.drawLine(x0, y, at_x(now[1]), y, stroke(ACC, 4))
    # year labels readable on a phone, on one row (a second would hit the chapter heading): the current year claims
    # its spot first and is labelled in the accent; a year with no room left keeps only its tick
    f = font(30, True)
    rows = [[]]                                       # x extents taken on the row
    current = now[1] if now and now[1] is not None else None
    ordered = sorted(years, key=lambda e: e[0] != current)   # the current year claims its spot first
    for yr, first in ordered:
        k = ease(appear(t, first - 0.2, 0.4))
        if k <= 0:
            continue
        x = at_x(yr)
        d.c.drawCircle(x, y, 7 * k, paint(TEXT))
        text = f"{-yr} BC" if yr < 0 else str(yr)
        half = f.getlength(text) / 2 + 8
        lx = max(x0 + half, min(x1 - half, x))
        for row, taken in enumerate(rows):
            if all(lx + half < a or lx - half > b for a, b in taken):
                taken.append((lx - half, lx + half))
                ly = y + 34 + row * 34
                if row:
                    d.c.drawLine(x, y + 10, x, ly - 22, stroke(MUTED + (int(160 * k),), 2))
                color = ACC if yr == current else MUTED
                d.text((lx, ly), text, font=f, fill=color + (int(255 * k),), anchor="mm")
                break
    if current is not None:
        x = at_x(current)
        d.c.drawCircle(x, y, 12, paint(ACC, glow=3))
        d.c.drawCircle(x, y, 12, stroke(INK, 3))
    return True


def draw_date(d, plan: MapPlan, i: int, t: float, after: float):
    """The one place a date is shown: the date the story is at (the latest one the narrator said), right after the
    chapter tag on the same row, or under it when the row is full. A new date rises in as it is said; a year counts
    from the previous one."""
    now = era_now(plan, i, t, since=plan.starts[i] - 0.3)   # a scene shows its own dates only: an earlier
    if not now or now[2] <= 0:                              # date never sits over a later event
        return
    text, _, k = now
    f = font(30, True)
    x, y = after + 22, TAG_Y
    if x + f.getlength(text) > W - TAG_X:     # no room beside the tag: under it
        x, y = TAG_X + 8, TAG_Y + TAG_H / 2 + 30
    d.c.drawLine(x, y - 15, x, y + 15, stroke(ACC + (int(255 * k),), 3))
    d.text((x + 16, y + 1 + (1 - k) * 14), text, font=f, fill=TEXT + (int(235 * k),), anchor="lm")


def draw_atlas_frame(d):
    """An old atlas plate's border: two thin ink rules with an alternating scale bar between them."""
    outer, inner = 22, 36
    line = OUTLINE + (120,)
    d.c.drawRect(skia.Rect.MakeLTRB(outer, outer, W - outer, H - outer), stroke(line, 2))
    d.c.drawRect(skia.Rect.MakeLTRB(inner, inner, W - inner, H - inner), stroke(line, 1.5))
    mid, seg = (outer + inner) / 2, 64
    bar = paint(OUTLINE + (70,), stroke=inner - outer - 4)
    for n, x in enumerate(range(inner, W - inner, seg)):
        if n % 2 == 0:
            d.c.drawLine(x, mid, min(x + seg, W - inner), mid, bar)
            d.c.drawLine(x, H - mid, min(x + seg, W - inner), H - mid, bar)
    for n, y in enumerate(range(inner, H - inner, seg)):
        if n % 2 == 0:
            d.c.drawLine(mid, y, mid, min(y + seg, H - inner), bar)
            d.c.drawLine(W - mid, y, W - mid, min(y + seg, H - inner), bar)
    for cx_, cy_ in [(mid, mid), (W - mid, mid), (mid, H - mid), (W - mid, H - mid)]:
        d.c.drawRect(skia.Rect.MakeLTRB(cx_ - 9, cy_ - 9, cx_ + 9, cy_ + 9), paint(OUTLINE + (150,)))


# ---------- time: a clock whenever the narration says how long, how long ago, or goes back in time ----------
TIME_UNITS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 604800, "month": 2.63e6, "year": 3.16e7,
              "decade": 3.16e8, "century": 3.16e9}
FUZZY_AMOUNTS = {"a": "a", "an": "an", "one": "1", "few": "a few", "several": "several", "many": "many"}
AMOUNT_CONTEXT = {"for", "in", "after", "within", "over", "nearly", "almost", "about", "around", "just", "than", "only",
                  "past", "last", "lasted", "took", "spent", "ago", "later", "earlier", "long"}
QUALIFIERS = {"nearly", "almost", "about", "around", "over", "under", "just", "only", "roughly"}
GO_BACK = {"go", "goes", "going", "went", "travel", "step", "rewind", "flash"}
CLOCK_S = 2.6           # seconds a clock stays on screen once its words are said
CLOCK_Y = TAG_Y + 96    # top right, under the chapter row: time sits at the top, with the dates


def time_unit(token: str) -> str | None:
    t = "century" if token == "centuries" else token[:-1] if token.endswith("s") else token
    return t if t in TIME_UNITS else None


@cache
def time_marks(words: tuple) -> list:
    """Every duration or jump in time the beat says, in order: (second, text shown, backward?, seconds of time).
    "for 2 hours" -> "2 HOURS"; "more than 12 hours" -> "MORE THAN 12 HOURS"; "three months ago" -> "3 MONTHS
    AGO"; "the next day" -> "THE NEXT DAY"; "let's go back in time" / "back in 1994" -> a rewinding clock, no text
    (the year is in the date beside the chapter tag). A century said as an ordinal ("the 16th century") is a date."""
    toks = [re.sub(r"[^\w-]", "", re.sub(r"['’]s$", "", w[0].lower().rstrip(".,;:!?…—–\"”"))).replace("_", "")
            for w in words]                             # "day’s" -> "day"
    marks = []
    for j, tok in enumerate(toks):
        unit = time_unit(tok)
        if unit and j > 0:
            amount, first = None, None
            for size in (3, 2, 1):                          # "two hundred years", "twenty-four hours", "12 hours"
                if j - size < 0:
                    continue
                run = toks[j - size:j]
                if size == 1 and re.fullmatch(r"\d+(?:\.\d+)?", run[0]):
                    amount, first = run[0], j - 1
                    break
                value = spoken_number(run)
                if value == 1 and run == ["one"]:           # "one day, ..." tells a story; "for one day" a time
                    continue
                if value is not None and value > 0:
                    amount, first = str(value), j - size
                    break
            after = toks[j + 1] if j + 1 < len(toks) else ""
            if amount is None and toks[j - 1] in FUZZY_AMOUNTS:   # "a year later", "for a few days": only in a
                before = toks[j - 2] if j >= 2 else ""              # time phrase, not "once a year"
                if before == "a" and toks[j - 1] == "few":
                    amount, first = "a few", j - 2
                elif before in AMOUNT_CONTEXT or after in ("ago", "later", "earlier", "long"):
                    amount, first = FUZZY_AMOUNTS[toks[j - 1]], j - 1
            if amount is None:
                if toks[j - 1] in ("next", "following") and unit in ("day", "week", "month", "year"):
                    start = j - 2 if j >= 2 and toks[j - 2] == "the" else j - 1
                    marks.append((words[start][1], " ".join(toks[start:j + 1]).upper(), False, TIME_UNITS[unit]))
                continue
            lead = first                                    # the spoken words before the amount, kept as said
            if lead >= 2 and toks[lead - 1] == "than" and toks[lead - 2] in ("more", "less", "fewer"):
                lead -= 2
            elif lead >= 1 and toks[lead - 1] in QUALIFIERS:
                lead -= 1
            one = amount in ("1", "a", "an")
            units = unit if one else "centuries" if unit == "century" else unit + "s"
            text = " ".join([*toks[lead:first], amount, units]
                            + ([after] if after in ("ago", "later", "earlier") else [])).upper()
            size = TIME_UNITS[unit] * (float(amount) if amount.replace(".", "").isdigit() else 1 if one else 3)
            marks.append((words[lead][1], text, after in ("ago", "earlier"), size))
        elif tok == "back" and j + 1 < len(toks):
            nxt = toks[j + 1: j + 4]                       # "back in time", "back in 1994", "back to the 1990s"
            to_past = len(nxt) > 1 and nxt[0] in ("in", "to") and (
                nxt[1] == "time" or re.fullmatch(r"\d{3,4}s?", nxt[1]) or (nxt[1] == "the" and len(nxt) > 2 and (
                    re.fullmatch(r"\d{3,4}s|\d+(st|nd|rd|th)", nxt[2]) or nxt[2] in ("past", "beginning", "start"))))
            went = j > 0 and toks[j - 1] in GO_BACK
            if to_past or (went and toks[j - 1] in ("rewind", "flash")):
                marks.append((words[j - 1 if went else j][1], "", True, TIME_UNITS["decade"]))
        elif tok in ("rewind", "flashback"):
            marks.append((words[j][1], "", True, TIME_UNITS["decade"]))
    kept = []
    for m in marks:                                     # one clock at a time: a second one waits its turn
        if not kept or m[0] >= kept[-1][0] + 1.2:
            kept.append(m)
    return kept


def draw_clock(d, words: list, local: float):
    """A small clock, top right, when the narrator says a duration or a jump in time: its hands spin (more turns for
    a longer time, backward for "ago" or going back), the words beside it. It slides in from the right edge."""
    mark = next((m for m in reversed(time_marks(tuple(words))) if m[0] - 0.1 <= local < m[0] + CLOCK_S), None)
    if mark is None:
        return
    at, text, back, seconds = mark
    k = ease(appear(local, at - 0.1, 0.2)) * (1 - smooth((local - (at + CLOCK_S - 0.35)) / 0.35))
    if k <= 0:
        return
    f = font(30, True)
    r = 22
    width = 2 * r + 40 + (f.getlength(text) + 20 if text else 0)
    x1 = W - TAG_X + (1 - k) * (width + TAG_X)          # slides in from the right edge
    x0, y = x1 - width, CLOCK_Y
    d.rounded_rectangle([x0, y - TAG_H / 2, x1, y + TAG_H / 2], radius=TAG_H / 2, fill=INK + (215,))
    cx = x0 + 20 + r
    turns = min(6.0, max(0.75, 1.2 * math.log10(seconds / 60 + 1)))   # 17 minutes ~1.5 turns, a year 6
    spin = ease(min(1.0, max(0.0, (local - at) / 1.5)))
    sign = -1 if back else 1
    minute = sign * turns * 360 * spin                  # degrees from 12 o'clock, clockwise
    hour = 300 + minute / 12                            # the short hand starts at 10 o'clock
    color = ACC if back else TEXT
    d.c.drawCircle(cx, y, r, stroke(TEXT, 3))
    for q in range(4):                                  # the 12, 3, 6 and 9 o'clock ticks
        a = math.radians(q * 90)
        d.c.drawLine(cx + math.sin(a) * (r - 6), y - math.cos(a) * (r - 6), cx + math.sin(a) * (r - 2),
                     y - math.cos(a) * (r - 2), stroke(TEXT, 2))
    if 0 < spin < 1:                                    # the long hand's trail while it spins
        rect = skia.Rect.MakeLTRB(cx - r + 5, y - r + 5, cx + r - 5, y + r - 5)
        d.c.drawArc(rect, minute - 90 - sign * 70, sign * 70, False, stroke(color + (110,), 4))
    for deg, length, width_px in ((hour, r * 0.5, 3.5), (minute, r * 0.8, 2.5)):
        a = math.radians(deg)
        d.c.drawLine(cx, y, cx + math.sin(a) * length, y - math.cos(a) * length, stroke(color, width_px))
    d.c.drawCircle(cx, y, 3, paint(ACC))
    if text:
        d.text((cx + r + 18, y + 1), text, font=f, fill=TEXT, anchor="lm")


# ---------- counts out of a whole: seats, votes, members ----------
SEAT_NOUNS = {"seats", "seat", "mps", "deputies", "senators", "lawmakers", "delegates", "members"}
COUNT_NOUNS = SEAT_NOUNS | {"votes", "vote", "countries", "states", "nations", "judges", "electors", "ballots"}
MONTHS = "(?:january|february|march|april|may|june|july|august|september|october|november|december)"
COUNT_S = 4.2          # seconds the chart stays once its numbers are said
COUNT_CY = MAP_BOTTOM - 215   # its panel: the bottom of the map area, above the captions
VOTE_SIDES = ("in favor", "against", "abstained")


def count_colors(sides) -> list:
    """The colors of a count's groups, read from the theme when the chart is drawn (never stored with the marks, which
    are cached): votes for, against, abstained; or the groups of a seat count in order."""
    if sides:
        return [{"in favor": ACC, "against": PARTY_COLORS[0]}.get(side, MUTED) for side in sides]
    return [ACC, *PARTY_COLORS[:2]]


def counted_tokens(words: tuple) -> list:
    """The beat's words as (token, second, ends a sentence?), each number collapsed into one "#n" token: "two
    hundred" -> "#200", "1,200" -> "#1200", "120-seat" -> "#120", "-seat"."""
    raw = []
    for w in words:
        low = w[0].lower()
        end = bool(re.search(r"[.?!;:]['\"”’)]*$", low))
        tok = re.sub(r"['’]s$", "", re.sub(r"[^\w'’-]", "", low.replace(",", "")))
        m = re.fullmatch(r"(\d+)-(seat|member|strong|nation)s?", tok)
        if m:
            raw += [("#" + m.group(1), w[1], False), ("-" + m.group(2), w[1], end)]
        else:
            raw.append(("#" + tok if tok.isdigit() else tok, w[1], end))
    out, j = [], 0
    while j < len(raw):
        for size in (4, 3, 2, 1):                         # the longest run of number words
            run = [t for t, _, _ in raw[j:j + size]]
            value = spoken_number(run) if len(run) == size and not any(t.startswith("#") for t in run) else None
            if value is not None and (value > 1 or size > 1):
                out.append(("#%d" % value, raw[j][1], raw[j + size - 1][2]))
                j += size
                break
        else:
            out.append(raw[j])
            j += 1
    return out


@cache
def count_marks(words: tuple) -> list:
    """Every "how many out of how many" the beat says: (second, "seats" or "grid", total, [group sizes], noun).
    "won 3 of the 200 seats"; "3 seats out of 200"; "53 seats and 48 in the 120-seat Knesset" (two groups);
    "143 of 193 countries"; "143 votes to 5"; "143 in favor, 5 against and 12 abstentions"."""
    toks = counted_tokens(words)
    text = ""
    starts = []                                          # character offset of each token in `text`
    for t, _, end in toks:
        starts.append(len(text))
        text += t + (" . " if end else " ")
    at = lambda offset: toks[max(k for k, s0 in enumerate(starts) if s0 <= offset)][1]
    nouns = "|".join(sorted(COUNT_NOUNS, key=len, reverse=True))
    marks = []
    v = r"(?:votes? |members? |lawmakers? |countries )?"   # "141 votes in favor", "5 members against"
    for m in re.finditer(rf"#(\d+) {v}(?:in favou?r|for|yes)[ ,]+(?:and )?(?:with )?#(\d+) {v}(?:against|no)"
                         rf"(?:[ ,]+(?:and )?(?:with )?#(\d+) {v}(?:abstentions?|abstained|abstaining))?", text):
        groups = [int(g) for g in m.groups() if g]
        marks.append((at(m.start()), "grid", sum(groups), groups, "votes", VOTE_SIDES[:len(groups)]))
    for m in re.finditer(r"#(\d+) votes? to #(\d+)\b", text):
        groups = [int(m.group(1)), int(m.group(2))]
        marks.append((at(m.start()), "grid", sum(groups), groups, "votes", ()))
    patterns = [r"#(\d+) (?:out )?of (?:the |its |all )?#(\d+) (?:[a-z]+ )?(%s)\b" % nouns,       # 3 of the 200 seats
                r"#(\d+) (?:[a-z]+ )?(%s) (?:out )?of (?:the |its |all )?#(\d+)\b" % nouns,       # 3 seats out of 200
                r"#(\d+) (?:out )?of (?:the |its |all )?#(\d+)\b()"]                           # 3 out of 200 (seats said before)
    for k, pattern in enumerate(patterns):
        for m in re.finditer(pattern, text):
            a, b, c = m.groups()
            part, total, noun = (int(a), int(b), c) if k != 1 else (int(a), int(c), b)
            if k == 2:
                before = text[max(0, m.start() - 60):m.start()]
                found = re.findall(r"\b(%s)\b" % nouns, before + text[m.end():m.end() + 30])
                if not found:
                    continue
                noun = found[-1]
            if 0 < part <= total:
                marks.append((at(m.start()), "", total, [part], noun, ()))
    for m in re.finditer(r"#(\d+) -(seat|member|strong|nation)\b", text):          # "in the 120-seat Knesset"
        total = int(m.group(1))
        sentence_start = text.rfind(" . ", 0, m.start()) + 1
        before = text[sentence_start:m.start()]
        nums = [(int(n.group(1)), sentence_start + n.start()) for n in re.finditer(r"#(\d+)", before)
                if not re.search(r"\b%s $" % MONTHS, before[:n.start()])]
        groups = [(n, o) for n, o in nums if 0 < n < total][-3:]          # a day after a month is a date
        while groups and sum(n for n, _ in groups) > total:
            groups = groups[1:]
        if groups:
            noun = {"seat": "seats", "member": "members", "nation": "nations"}.get(m.group(2), "members")
            marks.append((at(groups[0][1]), "", total, [n for n, _ in groups], noun, ()))
    kept = []
    for when, kind, total, groups, noun, sides in sorted(marks):
        kind = kind or ("seats" if noun in SEAT_NOUNS else "grid")
        if not kept or when >= kept[-1][0] + 1.5:          # one chart at a time
            kept.append((when, kind, total, groups, noun, sides))
    return kept


def hemicycle(total: int) -> tuple[list, float]:
    """Seat positions of a parliament chart: half rings, filled left to right, as (x, y) on a unit half disc, and
    the distance between two neighbouring seats (the same along a ring and between rings)."""
    rows = max(1, min(14, round(math.sqrt(total / 4.0))))
    radii = [0.42 + 0.58 * (r + 0.5) / rows for r in range(rows)]
    counts = [max(1, round(total * r / sum(radii))) for r in radii]
    counts[-1] += total - sum(counts)
    seats = []
    for r, n in zip(radii, counts):
        for k in range(n):
            a = math.pi * (1 - (k + 0.5) / n) if n > 1 else math.pi / 2
            seats.append((a, r))
    seats.sort(key=lambda s: -s[0])                      # filled from the left, across the rings
    spacing = min(math.pi * sum(radii) / total, 0.58 / rows)
    return [(r * math.cos(a), r * math.sin(a)) for a, r in seats], spacing


def draw_counts(d, words: list, local: float):
    """How many out of how many: a parliament half circle for seats, a grid of dots for votes, countries or members.
    All the dots come in quickly, then the counted ones light up, one color per group, the numbers above."""
    mark = next((m for m in reversed(count_marks(tuple(words))) if m[0] - 0.1 <= local < m[0] + COUNT_S), None)
    if mark is None:
        return
    at, kind, total, groups, noun, sides = mark
    colors = count_colors(sides)
    t = local - at
    k = ease(appear(t, -0.1, 0.25)) * (1 - smooth((t - (COUNT_S - 0.35)) / 0.35))
    if k <= 0:
        return
    shown_total, groups_shown = total, groups
    if total > 2000:                                     # too many to draw one by one: per hundred
        groups_shown = [round(100 * g / total) for g in groups]
        shown_total = 100
        kind = "grid"
    pw, ph = 900, 400
    x0, y0 = W / 2 - pw / 2, COUNT_CY - ph / 2 + (1 - k) * 40
    d.c.saveLayer(None, skia.Paint(Alphaf=k))
    d.rounded_rectangle([x0, y0, x0 + pw, y0 + ph], radius=28, fill=INK + (225,))
    # the numbers: each group in its color, then "of 200 seats"
    f, fs = font(44, True), font(30, True)
    parts = [(f"{g:,}", colors[n % len(colors)]) for n, g in enumerate(groups)]
    tail = ("OF %s %s" % (f"{total:,}", noun.upper())) if len(groups) == 1 or kind == "seats" else noun.upper()
    widths = [f.getlength(p) for p, _ in parts]
    gap = 26
    line = sum(widths) + gap * (len(parts) - 1) + 20 + fs.getlength(tail)
    x, ty = W / 2 - line / 2, y0 + 58
    if sides:                                            # named sides: each number above its word
        f_side = font(24, True)
        cols = [max(f.getlength(txt), f_side.getlength(name.upper())) for (txt, _), name in zip(parts, sides)]
        x = W / 2 - (sum(cols) + 50 * (len(cols) - 1)) / 2
        for (txt, color), name, cw in zip(parts, sides, cols):
            d.text((x + cw / 2, ty - 8), txt, font=f, fill=color, anchor="mm")
            d.text((x + cw / 2, ty + 32), name.upper(), font=f_side, fill=MUTED, anchor="mm")
            x += cw + 50
    else:
        for (txt, color), wd in zip(parts, widths):
            d.text((x, ty), txt, font=f, fill=color, anchor="lm")
            x += wd + gap
        d.text((x - gap + 20, ty + 3), tail, font=fs, fill=MUTED, anchor="lm")
    # the dots
    lit = []
    for n, g in enumerate(groups_shown):
        lit += [colors[n % len(colors)]] * g
    area_top = y0 + (125 if sides else 105)
    area_h, area_w = y0 + ph - 30 - area_top, pw - 120
    if kind == "seats":
        pts, spacing = hemicycle(shown_total)
        R = min(area_w / 2, area_h)
        cx, cy = W / 2, area_top + area_h - 4
        dot = 0.4 * spacing * R                          # a clear gap between seats
        xy = [(cx + px * R, cy - py * R) for px, py in pts]
        d.c.drawLine(cx, cy - R * 0.36, cx, cy - R * 1.03, stroke(MUTED + (110,), 2, effect=skia.DashPathEffect.Make([6, 6], 0)))
    else:
        cols = max(1, math.ceil(math.sqrt(shown_total * area_w / area_h)))
        rows = math.ceil(shown_total / cols)
        step = min(area_w / cols, area_h / rows)
        gx0 = W / 2 - step * cols / 2 + step / 2
        xy = [(gx0 + (n % cols) * step, area_top + step / 2 + (n // cols) * step) for n in range(shown_total)]
        dot = step * 0.36
    base = mix(INK, TEXT, 0.22)
    for n, (px, py) in enumerate(xy):
        come = smooth((t - 0.05 - 0.55 * n / len(xy)) / 0.2)          # all the dots sweep in
        if come <= 0:
            continue
        color, r = base, dot * come
        if n < len(lit):
            on = smooth((t - 0.8 - 0.6 * n / max(1, len(lit))) / 0.18)  # then the counted ones light up
            if on > 0:
                color = mix(base, lit[n], on)
                r = dot * (1 + 0.35 * math.sin(math.pi * on)) if on < 1 else dot
        d.c.drawCircle(px, py, r, paint(color))
    d.c.restore()


def draw_heading(d, heading, local, first_scene):
    """The chapter tag, top left: a live accent dot and the heading on a dark pill. One strong move: it slides in
    from the left edge (6 frames, no fade), so a paused frame never shows half of it."""
    k = 1.0 if first_scene else ease(appear(local, 0.0, 0.2))
    text = heading.upper()
    f = fit(text, 32, W - 2 * TAG_X - 90)
    width = f.getlength(text) + 92
    x0 = TAG_X - (1 - k) * (width + TAG_X)
    d.rounded_rectangle([x0, TAG_Y - TAG_H / 2, x0 + width, TAG_Y + TAG_H / 2], radius=TAG_H / 2, fill=INK + (215,))
    dot = (x0 + 34, TAG_Y)
    r = (local % 1.6) / 1.6                       # a soft ring keeps leaving the dot, like a live marker
    d.c.drawCircle(*dot, 9 + 14 * r, stroke(ACC + (int(170 * (1 - r)),), 2.5))
    d.c.drawCircle(*dot, 9, paint(ACC))
    d.text((x0 + 58, TAG_Y + 1), text, font=f, fill=TEXT, anchor="lm")
    return x0 + width


CLOSING_MAP = MapScene(kind="map", places=[], routes=[], trace=[], measure=[], borders=[], tags=[], actors=[], events=[],
                       focus=[], stats=[], icons=[])


MAX_LABELS = 5        # place names on one map shot, at most (the places the beat names are always labelled)
LABEL_ROOM = 150      # px: a side's name the beat does not say is left out this close to another label
CITY_CLOSE_DEG = 1.0  # a city close-up: about 1 degree each side, so its surroundings still show
CARD_CY = 900         # cards are centered here: midway between the chapter heading and the caption box
CARD_DIM = 0.78       # how much the map behind a card is dimmed: the card reads first, the reel's look stays


def card_backdrop(plan: MapPlan, scenes, starts, i: int, local: float):
    """The camera behind a card scene: where the last map scene ended, still drifting (or, before any map, where the
    first one starts). None when the reel has no maps."""
    maps_before = [j for j in range(i) if plan.cameras[j] and scenes[j].visual.kind == "map"]
    if maps_before:
        j = maps_before[-1]
        length = starts[j + 1] - starts[j]
        return camera_at(plan.cameras[j], length + local)
    after = [j for j in range(i + 1, len(scenes)) if plan.cameras[j] and scenes[j].visual.kind == "map"]
    return camera_at(plan.cameras[after[0]], 0.0) if after else None


def draw_frame(t: float, scenes: list[Scene], starts: list[float], voice: Voice, title: str,
               plan: MapPlan | None = None, subject: str = "") -> np.ndarray:
    """One frame as an RGBA pixel array (H x W x 4). `plan` comes from plan_maps (computed if missing)."""
    i = max(j for j, s in enumerate(starts) if t >= s)
    scene, local = scenes[i], t - starts[i]
    phrases = voice[scene.beat_id][2]
    words = [w for p in phrases for w in p]
    if plan is None:
        plan = plan_maps(scenes, starts, starts[-1] + voice[scenes[-1].beat_id][1], subject, voice=voice)
    global CARD_PLAN
    CARD_PLAN = plan                 # cards that show sides of the story (compare) take the parties' colors and flags

    surface = skia.Surface(W, H)
    d = Pen(surface.getCanvas())
    d.c.clear(skia.Color(*BG))
    if scene.visual.kind == "map" or plan.cameras[i]:   # the map is the background of the whole frame
        v = scene.visual if scene.visual.kind == "map" else CLOSING_MAP
        quiet = ease(appear(local, plan.question[0] - 0.8, 0.6)) if plan.question and i == len(scenes) - 1 else 0.0
        card_on_map = scene.visual.kind != "map"     # a closing card: the map behind it keeps no labels
        draw_map(d, v, camera_at(plan.cameras[i], local), local, words, plan, plan.gaps[i], i == 0, t,
                 1.0 if card_on_map else quiet)
        if card_on_map and quiet < 1:   # a closing card: over the dimmed map, until the question
            d.c.saveLayer(skia.Rect.MakeWH(W, H), skia.Paint(Alphaf=1 - quiet))
            d.c.drawRect(skia.Rect.MakeWH(W, H), paint(BG + (int(255 * CARD_DIM),)))
            d.c.save()
            sc = 0.76 * (1 + 0.04 * min(1.0, local / 8))
            d.c.translate(W / 2, CARD_CY)
            d.c.scale(sc, sc)
            d.c.translate(-W / 2, -900)
            DRAW[scene.visual.kind](d, scene.visual, local, words)
            d.c.restore()
            d.c.restore()
    else:                            # other visuals: fitted between title and captions, slowly pushing in
        backdrop = card_backdrop(plan, scenes, starts, i, local)
        if backdrop:                 # a reel with maps keeps its look: the nearest map shot, drifting, dimmed
            draw_map(d, CLOSING_MAP, backdrop, local, [], plan, None, False, t, quiet=1.0)
            d.c.drawRect(skia.Rect.MakeWH(W, H), paint(BG + (int(255 * CARD_DIM),)))
        d.c.save()
        s = 0.76 * (1 + 0.04 * min(1.0, local / 8))
        d.c.translate(W / 2, CARD_CY)
        d.c.scale(s, s)
        d.c.translate(-W / 2, -900)
        DRAW[scene.visual.kind](d, scene.visual, local, words)
        d.c.restore()
    if PAPER:                        # over the picture, under the titles and captions (they stay crisp)
        d.c.drawImage(paper(PAPER), 0, 0)
    if ATLAS_FRAME:
        draw_atlas_frame(d)

    if TIME_AXIS:                    # no progress bar: the chapter tag says where we are
        draw_time_axis(d, plan, i, t)
    tag_end = draw_heading(d, scene.heading, local, i == 0) if scene.heading else TAG_X - 22
    draw_date(d, plan, i, t, tag_end)
    draw_clock(d, words, local)
    draw_counts(d, words, local)
    closing = plan.question if i == len(scenes) - 1 else None
    if closing and local >= closing[0] - 0.2:
        draw_question(d, closing, local)    # the question replaces the captions: it is the last thing on screen
    else:
        draw_caption(d, phrases, local)
    draw_cast(d, plan, t)
    return surface.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)


# ---------- style presets (styles/<name>.md) ----------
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


@cache
def paper(strength: float) -> skia.Image:
    """Old-print overlay: fine grain everywhere and a dark vignette towards the edges."""
    rng = np.random.default_rng(7)
    grain = np.abs(np.kron(rng.normal(0, 1, (H // 2, W // 2)), np.ones((2, 2))))
    yy, xx = np.mgrid[0:H, 0:W]
    r = np.hypot((xx - W / 2) / (W / 2), (yy - H / 2) / (H / 2)) / math.sqrt(2)
    vignette = np.clip((r - 0.35) / 0.65, 0, 1) ** 1.6
    alpha = np.clip((vignette * 190 + grain * 16) * strength, 0, 255).astype(np.uint8)
    img = np.zeros((H, W, 4), np.uint8)
    img[..., :3] = (18, 11, 5)
    img[..., 3] = alpha
    return skia.Image.fromarray(img, colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kUnpremul_AlphaType)


# ---------- video ----------
def render_reel(storyboard: Storyboard, voice: Voice, title: str, narration: Path, out_dir: Path,
                style_name: str = style.DEFAULT, theme: str | None = None) -> Path:
    """Draws every frame, encodes the silent video, then adds the narration. Returns final.mp4."""
    use_style(style_name, theme)
    scenes = storyboard.scenes
    starts, t = [], 0.0
    for s in scenes:            # each scene lasts as long as its beat's audio (+ pause)
        starts.append(t)
        t += voice[s.beat_id][1]

    silent = out_dir / "video_silent.mp4"
    writer = imageio_ffmpeg.write_frames(str(silent), (W, H), fps=FPS, codec="libx264", pix_fmt_in="rgba",
                                         pix_fmt_out="yuv420p", macro_block_size=8, quality=8)
    writer.send(None)
    total = round(t * FPS)
    plan = plan_maps(scenes, starts, t, storyboard.subject, storyboard.parties, storyboard.disputed, voice,
                     storyboard.actors)
    for n in range(total):
        writer.send(draw_frame(n / FPS, scenes, starts, voice, title, plan).tobytes())
        if n % 300 == 0:
            print(f"  frame {n}/{total}", flush=True)
    writer.close()

    final = out_dir / "final.mp4"
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(silent), "-i", str(narration),
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", str(final)], check=True)
    print(f"RENDER : {final}")
    return final
