"""Cards, for beats that name no place: one draw_ function per visual kind, listed in DRAW."""

import math
import re

import skia

from storysmith_agent import icons, maps
from storysmith_agent.agents.storyboard import norm
from storysmith_agent.render import look
from storysmith_agent.render.canvas import (
    FLAG_H,
    FLAG_W,
    appear,
    as_number,
    draw_flag,
    ease,
    fade,
    fit,
    mix,
    paint,
    pop,
    said,
    shown,
    spoken_at,
    wrap,
)
from storysmith_agent.render.look import W, font


# ---------- one drawing function per visual kind ----------
def draw_text_card(d, v, local, words):
    f = look.FONTS["big"]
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
            d.text((x, y + (1 - a) * 24), w, font=f, fill=fade(look.ACC if lit else look.TEXT, a))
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
    d.line([(rail_x, centers[0]), (rail_x, centers[-1])], fill=fade(look.DIM, enter), width=5)
    if current >= 0:
        k = ease(appear(local, times[current], 0.45))
        prev_y = centers[max(0, current - 1)]
        d.line([(rail_x, centers[0]), (rail_x, prev_y + (centers[current] - prev_y) * k)], fill=look.ACC, width=5)
    for k, (st, cy, h) in enumerate(zip(v.steps, centers, rows)):
        reached, a = local >= times[k], said(local, times[k])
        if k == current:   # the step being said: a panel slides in behind it
            pk = hard_stop(appear(local, times[k] - 0.05, 0.35)) * back
            d.rounded_rectangle([rail_x - r - 22, cy - h / 2, x1 + (1 - pk) * 60, cy + h / 2], radius=24,
                                fill=fade(look.PANEL, pk))
        dot = pop(appear(local, times[k], 0.35)) if reached else 0.0
        rr = r * (0.82 + 0.18 * dot) if reached else r * 0.82
        d.ellipse([rail_x - rr, cy - rr, rail_x + rr, cy + rr], fill=fade(look.ACC if reached else look.BG, enter))
        if not reached:
            d.c.drawCircle(rail_x, cy, rr, paint(fade(look.DIM, enter), stroke=4))
        d.text((rail_x, cy), str(k + 1), font=font(40, True), fill=fade(look.BG if reached else look.MUTED, enter), anchor="mm")
        color = look.TEXT if (k == current or back < 1) else mix(look.MUTED, look.TEXT, 1 - back) if reached else look.TEXT
        lines = wrap(st, f, x1 - text_x - 40)
        ty = cy - (len(lines) - 1) * line_h / 2
        for ln in lines:
            d.text((text_x + (1 - a) * 18, ty), ln, font=f, fill=fade(color, a), anchor="lm")
            ty += line_h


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
        color = (plan.parties.get(p.name) if plan and p else None) or look.PARTY_COLORS[k % len(look.PARTY_COLORS)]
        flag = None
        if look.FLAGS and p and p.type == "country" and not (plan and p.name in {q.name for q in plan.disputed}):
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
    (draw_compare_stance if look.COMPARE_LAYOUT == "stance" else draw_compare_split)(d, v, local, words)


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
    light = mix(look.TEXT, look.BG, 0.13)                      # the light half: the theme's text color, a touch softer
    looks = [  # (fill, name color, point color) for the dark half, then the light one
        (look.PANEL, look.MUTED, look.TEXT),
        (light, mix(look.BG, light, 0.42), mix(look.BG, light, 0.06)),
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
            name_color = mix(s["color"], look.BG, 0.35) if k else mix(s["color"], look.TEXT, 0.25)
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
            d.c.drawCircle(540, cy, 52 * (1 + ring), paint(fade(look.ACC, 0.45 * (1 - ring)), stroke=4))
        d.c.drawCircle(540, cy, r, paint(fade(look.ACC, al)))
        u, ink = r / 52, fade(look.BG, al)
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
        d.rounded_rectangle([x0 + dx, y, x1 + dx, y + h], radius=26, fill=fade(mix(look.PANEL, s["color"], 0.10), a0))
        d.rounded_rectangle([x0 + dx, y, x0 + 14 + dx, y + h], radius=7, fill=fade(s["color"], a0 * focus))
        a = said(local, s["t"]) * focus
        x, ty = x0 + 60 + dx, y + 56
        if s["flag"] is not None:
            x += big_flag(d, s["flag"], x, ty, a) + 20
        d.text((x, ty), s["title"], font=fit(s["title"], 46, x1 - x - 40), fill=fade(mix(s["color"], look.TEXT, 0.35), a),
               anchor="lm")
        py = y + 108
        if s["verb"]:
            va = said(local, s["tp"][0] - 0.25 if s["tp"] else s["t"]) * focus
            d.text((x0 + 60 + dx, py + 22), s["verb"], font=font(46, False, italic=True), fill=fade(look.ACC, va), anchor="lm")
            py += 80
        for j, (pt, t) in enumerate(zip(s["points"], s["tp"])):
            pa = said(local, t)
            for ln in wrap(pt, pf, x1 - x0 - 110):
                d.text((x0 + 60 + dx + (1 - pa) * 16, py), ln, font=pf, fill=fade(look.TEXT, pa * focus), anchor="la")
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


def draw_big_number(d, v, local, words):
    t0 = spoken_at(v.value, words, 0.2)
    f = fit(v.value, 280, W - 140)
    display, num = v.value, as_number(v.value)
    if num:   # counts up from 0 while it is being said
        value, decimals, commas = num
        current = value * ease(appear(local, t0, 0.9))
        display = f"{current:,.{decimals}f}" if commas else f"{current:.{decimals}f}"
    d.text((W / 2, 820), display, font=f, fill=fade(look.ACC, shown(local, t0, 0.3)), anchor="mm")
    if v.label:
        a = said(local, spoken_at(v.label, words, t0 + 0.4))
        centered_lines(d, v.label, font(64, True), 900, W / 2, 1030 + (1 - a) * 20, fade(look.TEXT, a), 80)


def draw_cause_effect(d, v, local, words):
    """Two solid panels: the cause dark, the effect light (it is the result, so it reads first once it is there). A
    line of accent grows out of the cause as the narrator moves on, and lands in an accent disc with an arrow just as
    the effect is said. Each panel arrives with its text, when it is said: never an empty panel."""
    t_cause = spoken_at(v.cause, words, 0.2)
    t_effect = max(spoken_at(v.effect, words, t_cause + 1.2), t_cause + 0.4)
    x0, x1, pad, gap = 50, 1030, 64, 230
    f = fitted_font([v.cause, v.effect], x1 - x0 - 2 * pad, 3, sizes=(84, 76, 68, 62, 56, 50, 44))
    line_h = f.ascent * -1.25
    light = mix(look.TEXT, look.BG, 0.13)
    blocks = []
    for text in (v.cause, v.effect):
        lines = wrap(text, f, x1 - x0 - 2 * pad)
        blocks.append((lines, len(lines) * line_h + 2 * pad))
    top = 900 - (blocks[0][1] + gap + blocks[1][1]) / 2
    ys = [top, top + blocks[0][1] + gap]
    looks = [(look.PANEL, look.TEXT), (light, mix(look.BG, light, 0.06))]
    for k, ((lines, h), y0, (fill, ink), t) in enumerate(zip(blocks, ys, looks, (t_cause, t_effect))):
        enter = hard_stop(appear(local, t - 0.1, 0.4))
        if enter <= 0:
            continue
        y0 += (1 - enter) * (-60 if k == 0 else 60)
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
        d.line([(W / 2, y_from), (W / 2, y_from + (mid - y_from) * grow)], fill=look.ACC, width=6)
    k = appear(local, t_effect - 0.25, 0.35)
    if k > 0:
        rr, al = 46 * (1.9 - 0.9 * pop(k)), min(1.0, k * 3)
        d.line([(W / 2, mid), (W / 2, mid + (y_to - mid) * ease(k))], fill=fade(look.ACC, al), width=6)
        d.c.drawCircle(W / 2, mid, rr, paint(fade(look.ACC, al)))
        u, ink = rr / 46, fade(look.BG, al)
        d.line([(W / 2, mid - 16 * u), (W / 2, mid + 8 * u)], fill=ink, width=5 * u)
        d.polygon([(W / 2 - 13 * u, mid + 4 * u), (W / 2 + 13 * u, mid + 4 * u), (W / 2, mid + 20 * u)], fill=ink)


def draw_timeline(d, v, local, words):
    n = len(v.events)
    ys = [520 + k * (1320 - 520) / (n - 1) for k in range(n)]
    times = [spoken_at(e.date, words, 0.3 + k * 0.9) for k, e in enumerate(v.events)]
    x = 250
    d.line([(x, ys[0]), (x, ys[-1])], fill=look.DIM, width=6)
    reached = max([k for k, t in enumerate(times) if local >= t], default=-1)
    if reached > 0:   # the line grows down to the latest date said
        part = ease(appear(local, times[reached], 0.5))
        d.line([(x, ys[0]), (x, ys[reached - 1] + (ys[reached] - ys[reached - 1]) * part)], fill=look.ACC, width=6)
    for k, e in enumerate(v.events):
        a = shown(local, times[k])
        d.ellipse([x - 24, ys[k] - 24, x + 24, ys[k] + 24], fill=fade(look.ACC if k <= reached else look.DIM, max(a, 0.5)))
        txt = said(local, times[k])        # no ghost text: the entry appears when it is said
        d.text((x + 60 + (1 - txt) * 20, ys[k] - 8), e.date, font=fit(e.date, 72, W - x - 140), fill=fade(look.ACC, txt), anchor="ls")
        d.text((x + 60 + (1 - a) * 20, ys[k] + 52), e.label, font=fit(e.label, 44, W - x - 140, bold=False),
               fill=fade(look.TEXT, txt), anchor="ls")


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
              fill=fade(look.ACC if k == current else look.DIM, a), width=8)
    f = font(40, True)
    for k, s in enumerate(v.stages):
        a = shown(local, times[k])
        x, y = cx + r * math.cos(math.radians(angles[k])), cy + r * math.sin(math.radians(angles[k]))
        active = k == current
        d.rounded_rectangle([x - 170, y - 62, x + 170, y + 62], radius=24, fill=fade(look.ACTIVE if active else look.PANEL, a),
                            outline=fade(look.ACC if active else look.DIM, a), width=4)
        centered_lines(d, s, f, 300, x, y, fade(look.TEXT, a), 48)


def draw_definition(d, v, local, words):
    t_term = spoken_at(v.term, words, 0.2)
    f = fit(v.term, 130, W - 160)
    a = shown(local, t_term)
    d.text((W / 2, 760 + (1 - a) * 20), v.term, font=f, fill=fade(look.ACC, a), anchor="mm")
    half = f.getlength(v.term) / 2 * ease(appear(local, t_term + 0.2, 0.6))
    if half > 0:
        d.line([(W / 2 - half, 850), (W / 2 + half, 850)], fill=look.ACC, width=6)
    b = said(local, spoken_at(v.meaning, words, t_term + 0.8))
    centered_lines(d, v.meaning, font(56), 880, W / 2, 1010, fade(look.TEXT, b), 72)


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
    d.text((150, top - 40), "“", font=font(240, True), fill=fade(look.ACC, shown(local, times[0])), anchor="lm")
    k, y = 0, top + 70
    for line in lines:
        ws, sp = line.split(), f.getlength(" ")
        x = (W - (sum(f.getlength(w) for w in ws) + sp * (len(ws) - 1))) / 2
        for w in ws:
            a = said(local, times[min(k, len(times) - 1)], 0.25)
            d.text((x, y + (1 - a) * 14), w, font=f, fill=fade(look.TEXT, a), anchor="lm")
            x += f.getlength(w) + sp
            k += 1
        y += line_h
    t_speaker = spoken_at(v.speaker, words, times[-1] + 0.3)
    a = said(local, min(t_speaker, times[-1] + 0.3))
    sf = fit(v.speaker, 50, 860)
    d.line([(W / 2 - 40, y + 30), (W / 2 + 40, y + 30)], fill=fade(look.ACC, a), width=5)
    d.text((W / 2, y + 90 + (1 - a) * 14), v.speaker, font=sf, fill=fade(look.ACC, a), anchor="mm")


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
              fill=fade(look.PANEL, a), outline=fade(look.DIM, a), width=3)
    d.polygon([(x1 - fold, top), (x1 - fold, top + fold), (x1, top + fold)], fill=fade(look.DIM, a))
    y = top + 90
    ta = said(local, t_name)
    for ln in title_lines:
        d.text((x0 + 60, y), ln, font=tf, fill=fade(look.ACC, ta), anchor="lm")
        y += 70
    d.line([(x0 + 60, y - 10), (x0 + 60 + 160 * ease(appear(local, t_name + 0.2, 0.5)), y - 10)], fill=look.ACC, width=5)
    y += 50
    for k, (p, lines) in enumerate(zip(v.points, point_lines)):
        pa = said(local, spoken_at(p, words, t_name + 0.8 + 0.8 * k))
        d.rounded_rectangle([x0 + 60, y - 12, x0 + 80, y + 8], radius=4, fill=fade(look.ACC, pa))
        for j, ln in enumerate(lines):
            d.text((x0 + 110 + (1 - pa) * 16, y + j * pl), ln, font=pf, fill=fade(look.TEXT, pa), anchor="lm")
        y += pl * len(lines) + 36


def draw_reactions(d, v, local, words):
    """One row per actor: its name in a chip, an arrow, and how it reacted, each appearing as it is said."""
    n, rh, gap = len(v.reactions), 150, 44
    block = n * rh + (n - 1) * gap + (130 if v.topic else 0)
    y = 900 - block / 2
    if v.topic:
        a = said(local, spoken_at(v.topic, words, 0.2))
        tf = fit(v.topic, 56, 900)
        d.text((W / 2, y + 40 + (1 - a) * 14), v.topic, font=tf, fill=fade(look.TEXT, a), anchor="mm")
        half = tf.getlength(v.topic) / 2 * ease(appear(local, spoken_at(v.topic, words, 0.2) + 0.2, 0.5))
        d.line([(W / 2 - half, y + 92), (W / 2 + half, y + 92)], fill=look.ACC, width=5)
        y += 130
    for k, r in enumerate(v.reactions):
        t_actor = spoken_at(r.actor, words, 0.4 + 1.0 * k)
        t_react = max(spoken_at(r.reaction, words, t_actor + 0.5), t_actor)
        a, ra = shown(local, t_actor), said(local, t_react)
        cy = y + rh / 2
        d.rounded_rectangle([90, y, 470, y + rh], radius=26, fill=fade(look.PANEL, a), outline=fade(look.DIM, a), width=4)
        centered_lines(d, r.actor, fit(r.actor, 46, 330), 340, 280, cy, fade(look.TEXT, said(local, t_actor)), 52)
        grow = ease(appear(local, t_react - 0.2, 0.4))
        if grow > 0:
            d.line([(495, cy), (495 + 70 * grow, cy)], fill=look.ACC, width=6)
            d.polygon([(495 + 70 * grow, cy - 18), (495 + 70 * grow, cy + 18), (525 + 70 * grow, cy)], fill=look.ACC)
        lines = wrap(r.reaction, font(52, True), W - 90 - 600)
        for j, ln in enumerate(lines[:2]):
            d.text((600 + (1 - ra) * 16, cy + (j - (len(lines[:2]) - 1) / 2) * 62), ln, font=font(52, True),
                   fill=fade(look.ACC, ra), anchor="lm")
        y += rh + gap


def draw_change(d, v, local, words):
    """Two bars, before and after: the later one grows (or shrinks) from the earlier one's height as it is said,
    with an arrow up or down between them."""
    t_label = spoken_at(v.label, words, 0.2)
    t_before = spoken_at(v.before, words, t_label + 0.4)
    t_after = max(spoken_at(v.after, words, t_before + 0.8), t_before + 0.3)
    a = said(local, t_label)
    centered_lines(d, v.label, font(54, True), 900, W / 2, 500 + (1 - a) * 14, fade(look.TEXT, a), 66)
    b, af = number_in(v.before), number_in(v.after)
    if b is not None and af is not None and max(b, af) > 0:
        hb, ha = (max(40, 520 * x / max(b, af)) for x in (b, af))
    else:
        hb, ha = (260, 520) if v.direction == "up" else (520, 260)
    base, bw = 1300, 230
    d.line([(150, base), (W - 150, base)], fill=look.DIM, width=4)
    grow_b = ease(appear(local, t_before, 0.6))
    h_before = hb * grow_b
    d.rounded_rectangle([330 - bw / 2, base - h_before, 330 + bw / 2, base], radius=14, fill=fade(look.MUTED, shown(local, t_before)))
    d.text((330, base - h_before - 50), v.before, font=fit(v.before, 76, 300), fill=fade(look.TEXT, said(local, t_before)), anchor="mm")
    k = ease(appear(local, t_after, 0.8))
    h_after = hb * grow_b + (ha - hb * grow_b) * k if local >= t_after else 0
    if h_after > 0:
        d.rounded_rectangle([750 - bw / 2, base - h_after, 750 + bw / 2, base], radius=14, fill=look.ACC)
        d.text((750, base - h_after - 56), v.after, font=fit(v.after, 92, 320), fill=fade(look.ACC, said(local, t_after)),
               anchor="mm")
    if k > 0:   # the arrow between the bars, pointing the way it went
        y_mid = base - max(hb, ha) / 2 - 40
        dy = -1 if v.direction == "up" else 1
        x_end = 470 + 140 * k
        d.line([(470, y_mid - dy * 40), (x_end, y_mid + dy * 40 * (2 * k - 1))], fill=look.ACC, width=8)
        tip = (x_end + 10, y_mid + dy * 40 * (2 * k - 1) + dy * 6)
        d.polygon([(tip[0] - 34, tip[1] - dy * 4), (tip[0] - 6, tip[1] - dy * 34), tip], fill=look.ACC)


def draw_claim_check(d, v, local, words):
    """The claim on top, then what contradicts it below, linked by a line. Both are shown with the same weight: the
    reel reports what the beat says, it never stamps a claim true or false."""
    f, line_h = font(54, True), 68
    boxes = []
    for who, text, outline in [(v.claimed_by, v.claim, look.DIM), (v.countered_by, v.counter, look.ACC)]:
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
        d.rounded_rectangle([110, y, W - 110, y + h], radius=26, fill=fade(look.PANEL, a), outline=fade(outline, a), width=4)
        ty = y + 60
        if who:
            wa = said(local, min(spoken_at(who, words, t), t))
            d.text((W / 2, ty), who.upper(), font=fit(who.upper(), 36, 760), fill=fade(look.ACC if k else look.MUTED, wa), anchor="mm")
            ty += 60
        for ln in lines:
            d.text((W / 2, ty + (1 - ta) * 12), ln, font=f, fill=fade(look.TEXT, ta), anchor="mm")
            ty += line_h
        if k == 0:   # the link down to the counter, drawn as it is said
            grow = ease(appear(local, t_counter - 0.5, 0.5))
            if grow > 0:
                d.line([(W / 2, y + h + 10), (W / 2, y + h + 10 + (gap - 20) * grow)], fill=look.ACC, width=6)
                cy = y + h + gap / 2
                d.polygon([(W / 2, cy - 18), (W / 2 + 18, cy), (W / 2, cy + 18), (W / 2 - 18, cy)], fill=fade(look.ACC, grow))
        y += h + gap


def draw_ranking(d, v, local, words):
    """Horizontal bars in the order the beat ranks them, each growing as its name is said; sized by the values when
    all are spoken, otherwise by rank."""
    n, row = len(v.items), 150
    top = 900 - (n * row + (110 if v.title else 0)) / 2
    if v.title:
        a = said(local, spoken_at(v.title, words, 0.2))
        centered_lines(d, v.title, font(52, True), 900, W / 2, top + 30 + (1 - a) * 14, fade(look.TEXT, a), 64)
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
        d.ellipse([110, y + 36, 186, y + 112], fill=fade(look.ACC if k == 0 else look.DIM, a))
        d.text((148, y + 74), str(k + 1), font=look.FONTS["num"], fill=fade(look.BG if k == 0 else look.TEXT, a), anchor="mm")
        d.text((x0, y + 40), it.name, font=fit(it.name, 44, full), fill=fade(look.TEXT, ta), anchor="lm")
        length = full * sizes[k] * ease(appear(local, t, 0.7))
        d.rounded_rectangle([x0, y + 72, x0 + max(length, 1), y + 116], radius=10, fill=fade(look.ACC if k == 0 else look.MUTED, a))
        if it.value:
            va = said(local, spoken_at(it.value, words, t))
            d.text((x0 + length + 18, y + 94), it.value, font=font(40, True), fill=fade(look.ACC, va), anchor="lm")


DRAW = {"text_card": draw_text_card, "steps": draw_steps, "compare": draw_compare, "big_number": draw_big_number,
        "cause_effect": draw_cause_effect, "timeline": draw_timeline, "cycle": draw_cycle, "definition": draw_definition,
        "quote": draw_quote, "document": draw_document, "reactions": draw_reactions, "change": draw_change,
        "claim_check": draw_claim_check, "ranking": draw_ranking}
