"""One frame of the map (draw_map): the land, what the beat lights up, then its marks on top."""

import math
import re

import numpy as np
import skia

from storysmith_agent import icons, maps
from storysmith_agent.agents.storyboard import norm
from storysmith_agent.render import look
from storysmith_agent.render.canvas import (
    appear,
    as_number,
    draw_hatch,
    ease,
    mix,
    paint,
    path_of,
    pop,
    spoken_at,
    stroke,
)
from storysmith_agent.render.look import H, W, font
from storysmith_agent.render.map.atlas import draw_context_names, draw_relief_and_water
from storysmith_agent.render.map.camera import (
    LABEL_BOTTOM,
    LABEL_TOP,
    MAP_BOTTOM,
    MAP_CY,
    MAP_TOP,
    WATER_TYPES,
    MapPlan,
    continent_path,
    graticule,
    map_places,
    on_screen,
    pin_place,
    visible_runs,
    water_path,
)
from storysmith_agent.render.map.marks import (
    draw_city_spotlight,
    draw_focus,
    flag_of,
    icon_badge,
    label,
    stamp,
    stat_badge,
)

CUT_WORDS = {"cut", "cuts", "broke", "broken", "severed", "ended", "ends", "closed", "suspended", "snapped"}
WARN_WORDS = CUT_WORDS | {"close", "closes", "closing", "closure", "shut", "sealed", "blocked", "blockade",
                          "contested", "disputed", "dispute", "disputes", "war", "fighting", "clashes", "frozen",
                          "militarized", "fenced", "wall"}


def place_color(p):
    if p.type in WATER_TYPES:
        return look.WATER
    if p.type in ("desert", "plateau", "plain", "basin"):
        return look.SAND
    if p.type in ("range/mtn", "foothills", "valley", "gorge"):
        return look.ROCK
    return look.OUTLINE


# ---------- one map frame ----------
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
    d.c.clear(skia.Color(*mix(look.OCEAN, look.SPACE, g)))
    if g > 0:
        d.c.drawCircle(cx, cy, R * 1.02, paint(look.ATMOS + (int(255 * g),), glow=max(1.0, R * 0.06)))
        d.c.drawCircle(cx, cy, R, paint(look.OCEAN))
    if R < 8 * W:
        for run in [r for line in graticule() for r in visible_runs(line, cam)]:
            d.c.drawPath(run, stroke(look.GRID, 1.5))

    # water named in the scene: lit near the middle of the frame (where the story is), fading further out
    water_glow = skia.GradientShader.MakeRadial(skia.Point(cx, cy), W * 0.6,
                                                [skia.Color(*look.WATER, 120), skia.Color(*look.WATER, 0)])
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
            d.c.drawPath(path, paint(look.LAND))                       # its land outside the continent stays plain
            d.c.save()                                            # its color only inside the continent's area
            d.c.clipPath(clip, skia.ClipOp.kIntersect, True)
        base = look.LAND
        fill = {"subject": mix(base, look.SUBJECT_FILL, amount * (0.25 if focus_elsewhere else 1)),
                "named": mix(base, plan.named.get(country, look.SLATE), 0.75 * amount),
                "party": mix(base, side_color.get(country, look.SLATE), 0.8 * amount * weight(country)),
                "continent": mix(base, look.CONTINENT_FILL, amount)}.get(kind, base)
        d.c.drawPath(path, paint(fill))
        if clip is not None:
            d.c.restore()
        if kind == "disputed" and amount > 0:    # hatched: the territory belongs to no side
            draw_hatch(d.c, path, look.DISPUTED + (int(230 * amount),))
        d.c.drawPath(path, stroke(look.BORDER, 1.6))                  # every border stays visible
        if (kind in ("subject", "named", "party", "disputed") and amount > 0) or country in ready:
            outlines.append((path, kind, amount, country))
    if look.CONTEXT:
        draw_relief_and_water(d, cam, (1 - 0.6 * quiet) * look.CONTEXT, relief="relief" in plan.layers,
                              rivers="rivers" in plan.layers)
    for path, kind, amount, country in outlines:   # drawn last, so they sit on top of the neighbours
        clip = continent_area.get(country) if kind in ("subject", "party", "named") else None
        if clip is not None:                       # a continent's country: its outline only inside the continent
            d.c.save()
            d.c.clipPath(clip, skia.ClipOp.kIntersect, True)
        if country in ready and amount < 1:
            d.c.drawPath(path, stroke(look.OUTLINE + (int(170 * (1 - amount)),), 2.5, glow=4))
        if amount <= 0:
            pass
        elif kind == "subject" and focus_elsewhere:
            d.c.drawPath(path, stroke(look.ACC + (int(150 * amount),), 2.5))
        elif country in members_lit:     # inside a lit continent or region: a thin line, so the whole reads as one
            color = look.ACC if kind == "subject" else side_color[country]
            d.c.drawPath(path, stroke(mix(color, look.OUTLINE, 0.3) + (int(170 * amount),), 1.8))
        elif kind == "subject":
            d.c.drawPath(path, stroke(look.ACC + (int(255 * amount),), 7, glow=10))
            d.c.drawPath(path, stroke(look.ACC + (int(255 * amount),), 2.5))
        elif kind == "party":
            color = side_color[country]
            d.c.drawPath(path, stroke(color + (int(255 * amount),), 6, glow=8))
            d.c.drawPath(path, stroke(mix(color, look.OUTLINE, 0.5) + (int(255 * amount),), 2.5))
        elif kind == "disputed":
            d.c.drawPath(path, stroke(look.DISPUTED + (int(255 * amount),), 3, effect=skia.DashPathEffect.Make([14, 10], 0)))
        else:
            d.c.drawPath(path, stroke(look.OUTLINE + (int(230 * amount),), 2.5))
        if clip is not None:
            d.c.restore()

    for p in plan.disputed:
        if p.type != "country" and lit.get(p.name, 0) > 0:
            for ring in p.rings:
                rx, ry, rv = cam.project(np.radians(np.array(ring)), cx, cy)
                if rv.any() and on_screen(rx, ry):
                    path = path_of(rx, ry)
                    draw_hatch(d.c, path, look.DISPUTED + (230,))
                    d.c.drawPath(path, stroke(look.DISPUTED, 3, effect=skia.DashPathEffect.Make([14, 10], 0)))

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
                    d.c.drawPath(path, stroke(look.WATER + (int(140 * lit[p.name]),), 9, glow=8))
                    d.c.drawPath(path, stroke(look.WATER + (int(255 * lit[p.name]),), 3.5))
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
                d.c.drawPath(path, stroke(look.CITY, 9, glow=8, effect=skia.TrimPathEffect.Make(0, k)))
                d.c.drawPath(path, stroke(look.CITY, 3.5, effect=skia.TrimPathEffect.Make(0, k)))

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
        color = look.WARN if heard & WARN_WORDS else look.OUTLINE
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
            n, color = len(line), mix(look.OUTLINE, look.WARN, k)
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
                    d.c.drawCircle(mx, my, 14 + 50 * k, stroke(look.WARN + (int(255 * (1 - k)),), 4, glow=6))
        elif r.style == "flow":
            a = ease(appear(local, t0, 0.6))
            dash = skia.DashPathEffect.Make([26, 34], -local * 110)
            for run in visible_runs(line, cam):
                d.c.drawPath(run, stroke(look.WATER + (int(70 * a),), 14, glow=6))
                d.c.drawPath(run, stroke(look.CITY + (int(255 * a),), 5, effect=dash))
        else:
            grow = ease(appear(local, t0 + 0.3, max(1.0, spoken_at(r.destination, words, t0 + 1.5) - t0)))
            n = max(2, int(len(line) * grow))
            if grow > 0.02:
                for run in visible_runs(line[:n], cam):
                    d.c.drawPath(run, stroke(look.ACC + (110,), 12, glow=6))
                    d.c.drawPath(run, stroke(look.ACC, 4))
                hx, hy, hv = cam.xy(*np.degrees(line[n - 1]), cx, cy)
                if hv:
                    d.c.drawCircle(hx, hy, 12, paint(look.CITY, glow=6))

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
                d.c.drawCircle(x, y, 10 * big, paint(look.WATER if p.type == "strait" else look.CITY, glow=4))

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
            d.c.drawLine(*p0, *p1, stroke(look.CITY, 10, glow=8))
            d.c.drawLine(*p0, *p1, stroke(look.CITY, 4))
            length = math.hypot(bx - ax, by - ay) or 1
            nx, ny = -(by - ay) / length * 22, (bx - ax) / length * 22
            for px, py in (p0, p1):                              # end ticks
                d.c.drawLine(px - nx, py - ny, px + nx, py + ny, stroke(look.CITY, 4))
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
            d.c.drawCircle(x, y, 12 + 46 * ring, stroke(look.ACC + (int(200 * (1 - ring) * k),), 3))
            d.c.drawCircle(x, y - 40 * (1 - k), 13, paint(look.ACC + (int(255 * k),), glow=4))
            d.c.drawCircle(x, y - 40 * (1 - k), 13, stroke(look.INK + (int(255 * k),), 3))
            # the date only when nothing else on screen shows the year: no date written on the map otherwise
            text = item.label      # never the date: the date line next to the chapter tag shows it
            label(d, text, (x, y), "event", pop(appear(local, at, 0.45)) * keep, taken, leader_from=(x, y))

    # what already happened: earlier events stay as small dots (their dates are on the time axis), one per place,
    # never under a note being shown now
    if look.EVENT_TRAIL:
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
                d.c.drawCircle(x, y, 8, paint(look.ACC + (int(255 * fade),)))
                d.c.drawCircle(x, y, 8, stroke(look.INK + (int(255 * fade),), 2))
                taken.append((x - 12, y - 12, x + 12, y + 12))

    if look.CONTEXT:   # quiet background names last: only where nothing else is
        story = {p.name for _, p in places} | set(role) | {n[0].name for n in notes}
        if look.CONTEXT_NAMES:
            homes = story | set(plan.parties) | set(plan.named) | {q.name for q in plan.disputed} | \
                ({plan.subject.name} if plan.subject else set())
            draw_context_names(d, cam, shapes, story, taken, (1 - quiet) * look.CONTEXT, plan.layers, homes)

    # dark fades at the top and the bottom of the reel: the chapter tag and the captions read on them, and the map
    # melts into the platform's bars (straight and soft: no arcs across the captions)
    for y0, y1, colors in [(0, FADE_TOP, [skia.Color(*look.SPACE, 240), skia.Color(*look.SPACE, 0)]),
                           (H - FADE_BOTTOM, H, [skia.Color(*look.SPACE, 0), skia.Color(*look.SPACE, 240)])]:
        shade = skia.Paint(Shader=skia.GradientShader.MakeLinear([skia.Point(0, y0), skia.Point(0, y1)], colors))
        d.c.drawRect(skia.Rect.MakeLTRB(0, y0, W, y1), shade)


FADE_TOP, FADE_BOTTOM = 560, 820    # px: how far the dark fades reach into the picture

MAX_LABELS = 5        # place names on one map shot, at most (the places the beat names are always labelled)
LABEL_ROOM = 150      # px: a side's name the beat does not say is left out this close to another label
