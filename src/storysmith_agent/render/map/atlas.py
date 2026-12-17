"""The map's quiet background: relief, rivers, and the names a printed atlas shows around the story."""

import math
from functools import cache

import numpy as np
import skia

from storysmith_agent import maps
from storysmith_agent.render import look
from storysmith_agent.render.canvas import paint, path_of, stroke
from storysmith_agent.render.look import W, font
from storysmith_agent.render.map.camera import (
    LABEL_BOTTOM,
    LABEL_TOP,
    LAYER_WORDS,
    MAP_CY,
    on_screen,
)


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
                    shade = paint(look.ROCK + (int(45 * alpha),), effect=relief_effect())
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
                d.c.drawPath(path, paint(look.OCEAN + (int(255 * alpha),)))
                d.c.drawPath(path, stroke(look.WATER + (int(120 * alpha),), 1.2))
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
            d.c.drawPath(run, stroke(look.WATER + (int(170 * k_alpha),), width))


CLOSE_SPAN = 22       # degrees across the map: closer than this, a few cities outside the story's countries show
EXTRA_CITIES = 4      # ... at most this many, the biggest and capitals first, a little quieter than the story's


@cache
def city_country(country: str) -> str:
    """A city's country as the data names it -> the map's own name for it ("" when the map doesn't know it)."""
    c = maps.find(country) if country else None
    return c.name if c and c.type == "country" else ""


def quiet_name(d, text, xy, f, color, taken, letter_spaced=False, align="mm", halo=None) -> bool:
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
    d.text((x, y), text, font=f, fill=color, anchor=align, halo=halo)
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
    ink = lambda a: look.TEXT + (int(a * alpha),)                    # noqa: E731
    seas = maps.layer("ocean", "sea", "gulf", "bay", "strait", "channel") if "seas" in layers else []
    for p in sorted(seas, key=lambda p: -p.extent):
        if p.name in story or p.extent * 2 < span * (0.15 if p.type != "ocean" else 0.02) or p.extent > span * 4:
            continue
        if p.type != "ocean" and span > 50:      # the whole globe: oceans only
            continue
        x, y, visible = cam.xy(*p.point, cx, cy)
        if visible:
            quiet_name(d, p.name, (x, y), font(26 if p.type == "ocean" else 22, False, True),
                       look.WATER + (int(210 * alpha),), taken)
    top = shown_up_to(span, 8.0)        # ~30 degrees: capitals and the biggest cities; closer: more
    f = font(20)
    halo = look.LAND + (int(215 * alpha),)      # city names cross colored land and outlines: they carry their own background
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
            if quiet_name(d, p.name, (x + 12, y), f, ink(200), taken, align="lm", halo=halo):
                d.c.drawCircle(x, y, 3.5, paint(ink(170)))
                extra -= 1
            continue
        x, y, visible = cam.xy(*p.point, cx, cy)
        if not visible or not (40 < x < W - 40 and LABEL_TOP < y < LABEL_BOTTOM):
            continue
        end = x + 12 + f.getlength(p.name)
        if any(c != home and (path.contains(end, y) or path.contains((x + end) / 2, y)) for path, c in lit):
            continue
        if quiet_name(d, p.name, (x + 12, y), f, ink(220), taken, align="lm", halo=halo):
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
