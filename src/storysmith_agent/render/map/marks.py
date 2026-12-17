"""What is placed on the map: names, stamps, badges, the city spotlight and the focus rings."""

import math
import re

import numpy as np
import skia

from storysmith_agent import icons, maps
from storysmith_agent.render import look
from storysmith_agent.render.canvas import (
    FLAG_H,
    FLAG_W,
    appear,
    as_number,
    draw_flag,
    ease,
    paint,
    path_of,
    pop,
    stroke,
)
from storysmith_agent.render.look import H, W, font
from storysmith_agent.render.map.camera import (
    LABEL_BOTTOM,
    LABEL_TOP,
    MAP_CY,
    continent_path,
    on_screen,
)


def label(d, text, anchor, kind, scale, taken, leader_from=None, flag=None):
    """One label style per kind of place (style_guide.md). Placed beside its anchor, moved until it overlaps no
    other label, popping in with `scale` (0 hidden -> ~1.1 -> 1). `flag`: the country's flag, left of the name."""
    if scale <= 0.01:
        return
    x, y = anchor
    if kind == "continent":
        f, text_color, boxed = font(38, True), look.CONTINENT, False
        spaced = " ".join(text.upper())        # letter-spaced capitals, no box ...
        text = spaced if f.getlength(spaced) < W * 0.6 else text.upper()   # ... unless too wide for the frame
    else:
        f, text_color, boxed = font(40, True), look.WATER if kind == "water" else look.TEXT, True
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
        d.c.drawLine(leader_from[0], leader_from[1], lx, y, paint(look.OUTLINE + (int(200 * alpha),), stroke=2.5))
        d.c.drawCircle(leader_from[0], leader_from[1], 7, paint(look.OUTLINE + (int(255 * alpha),)))
    d.c.save()
    d.c.translate(x, y)
    d.c.scale(scale, scale)
    if boxed:
        d.rounded_rectangle([-tw / 2 - 22, -34, tw / 2 + 22, 34], radius=16, fill=look.INK + (int(225 * alpha),))
    if kind == "actor":   # a group, not a place: outlined chip
        d.c.drawRoundRect(skia.Rect.MakeLTRB(-tw / 2 - 22, -34, tw / 2 + 22, 34), 16, 16,
                          stroke(look.OUTLINE + (int(220 * alpha),), 2.5))
    if kind == "event":   # a dated event: the accent edge says "this happened here, then"
        d.c.drawRoundRect(skia.Rect.MakeLTRB(-tw / 2 - 22, -34, tw / 2 + 22, 34), 16, 16, stroke(look.ACC + (int(230 * alpha),), 3))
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
        shade = skia.Paint(AntiAlias=True, Color=skia.Color(*look.BG, int(255 * SPOT_DIM * k)))
        shade.setMaskFilter(skia.MaskFilter.MakeBlur(skia.BlurStyle.kNormal_BlurStyle, 28))   # a soft edge
        d.c.drawPath(dim, shade)
    for path, a in outlines:
        a *= 1 - quiet
        d.c.drawPath(path, paint(look.ACC + (int(55 * a),)))
        d.c.drawPath(path, stroke(look.ACC + (int(235 * a),), 3, glow=6))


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
                d.c.drawPath(path, stroke(look.ACC + (int(120 * k),), 12, glow=10))
                d.c.drawPath(path, stroke(look.ACC + (int(255 * k),), 4))
        return
    if rings and p.type not in ("city", "strait"):
        for ring in rings:
            rx, ry, rv = cam.project(np.radians(np.array(ring)), cx, cy)
            if rv.any() and on_screen(rx, ry):
                path = path_of(rx, ry)
                d.c.drawPath(path, paint(look.ACC + (int(45 * k),), glow=14))
                d.c.drawPath(path, stroke(look.ACC + (int(230 * k),), 3))
        return
    x, y, visible = cam.xy(*p.point, cx, cy)
    if not visible:
        return
    for j in range(3):                 # three thin rings, slowly breathing outward
        r = (34 + 30 * j + 6 * math.sin(local * 2.2 - j)) * (0.6 + 0.4 * k)
        d.c.drawCircle(x, y, r, stroke(look.ACC + (int((230 - 60 * j) * k),), 3 - 0.6 * j))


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
    d.c.drawLine(x, y, ex, by, paint(look.ACC + (int(220 * alpha),), stroke=2.5))
    d.c.drawCircle(x, y, 8, paint(look.ACC + (int(255 * alpha),)))
    d.c.save()
    d.c.translate(bx, by)
    d.c.scale(scale, scale)
    d.rounded_rectangle([-bw / 2, -bh / 2, bw / 2, bh / 2], radius=14, fill=look.INK + (int(230 * alpha),))
    d.c.drawRoundRect(skia.Rect.MakeLTRB(-bw / 2, -bh / 2, bw / 2, bh / 2), 14, 14, stroke(look.ACC + (int(200 * alpha),), 2.5))
    top = -bh / 2 + 52
    d.text((0, top), shown_text, font=big, fill=look.ACC + (int(255 * alpha),), anchor="mm")
    if st.label:
        d.text((0, top + 58), st.label, font=small, fill=look.TEXT + (int(255 * alpha),), anchor="mm")
    d.c.restore()


def flag_of(p, plan) -> skia.Image | None:
    """Today's flag for a country of the story; none for disputed territories, other places, or styles of the past."""
    if not look.FLAGS or p.type != "country" or p.name in {q.name for q in plan.disputed}:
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
    d.c.drawCircle(0, 0, ICON_R, paint(look.INK + (int(235 * alpha),)))
    d.c.drawCircle(0, 0, ICON_R, stroke(look.ACC + (int(230 * alpha),), 3))
    img = icons.icon(path, 128, look.TEXT)
    side_px = ICON_R * 1.25
    d.c.drawImageRect(img, skia.Rect.MakeXYWH(-side_px / 2, -side_px / 2, side_px, side_px),
                      skia.SamplingOptions(skia.FilterMode.kLinear), paint((255, 255, 255, int(255 * alpha))))
    th = f.getlength(ic.thing) + 24
    d.rounded_rectangle([-th / 2, ICON_R + 6, th / 2, ICON_R + 44], radius=10, fill=look.INK + (int(225 * alpha),))
    d.text((0, ICON_R + 25), ic.thing, font=f, fill=look.TEXT + (int(255 * alpha),), anchor="mm")
    d.c.restore()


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
        d.c.drawLine(point[0], point[1], x, y - 30 if y > point[1] else y + 30, paint(look.OUTLINE + (int(200 * alpha),), stroke=2.5))
    d.c.save()
    d.c.translate(x, y)
    d.c.rotate(-5)
    d.c.scale(scale, scale)
    rect = skia.Rect.MakeLTRB(-tw / 2 - 20, -30, tw / 2 + 20, 30)
    d.c.drawRoundRect(rect, 8, 8, paint(look.INK + (int(235 * alpha),)))
    d.c.drawRoundRect(rect, 8, 8, stroke(look.TEXT + (int(255 * alpha),), 3.5))
    d.text((0, 0), text, font=f, fill=look.TEXT + (int(255 * alpha),), anchor="mm")
    d.c.restore()
