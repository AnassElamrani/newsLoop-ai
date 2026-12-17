"""What goes over any scene: captions, the chapter tag, dates, the closing question, clocks, counts, paper grain."""

import math
import re
from functools import cache

import numpy as np
import skia

from storysmith_agent.render import look
from storysmith_agent.render.canvas import (
    appear,
    draw_hatch,
    ease,
    fit,
    mix,
    paint,
    pop,
    smooth,
    spoken_number,
    stroke,
)
from storysmith_agent.render.look import H, W, font
from storysmith_agent.render.map.camera import MAP_BOTTOM, MapPlan

# ---------- layout (style_guide.md: vertical phone video, platform bars at the top and bottom) ----------
PROGRESS_Y = 230   # the time axis (a style's time tool)
TAG_X, TAG_Y, TAG_H = 56, 236, 62   # the chapter tag, top left, under the platform's top bar
CAPTION_BOTTOM = 1810   # captions sit at the bottom, growing upward, above the platform's description and buttons


def draw_caption(d, phrases, local):
    """The phrase being spoken: every word white, the current word in the accent color."""
    cur = None
    for p in phrases:
        if p and p[0][1] <= local:
            cur = p
    if cur is None:
        return
    f = look.FONTS["cap"]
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
    if look.CAPTION_LINES:                 # only the line being said: a short caption that turns over line by line
        current = [k for k, (ln, _) in enumerate(lines) if ln[0][1] <= local]
        lines = lines[current[-1]:][:int(look.CAPTION_LINES)] if current else lines[:int(look.CAPTION_LINES)]
    bw = max(wd for _, wd in lines) + 72
    step = round(look.CAPTION_SIZE * 1.32)                  # line height
    top = CAPTION_BOTTOM - 6 - len(lines) * step        # the box's bottom edge stays put; more lines grow upward
    if look.CAPTION_BOX:
        d.rounded_rectangle([(W - bw) / 2, top - 22, (W + bw) / 2, CAPTION_BOTTOM], radius=22, fill=look.INK + (225,))
    shadow = skia.Paint(AntiAlias=True, Color=skia.Color(*look.INK, 235),
                        MaskFilter=skia.MaskFilter.MakeBlur(skia.BlurStyle.kNormal_BlurStyle, 7))
    y = top
    for ln, wd in lines:
        x = (W - wd) / 2
        for text, s, e in ln:
            if not look.CAPTION_BOX:       # no box: a soft dark shadow keeps the words readable over the map
                d.c.drawString(text, x + 2, y - f.ascent + 4, f.of(text), shadow)     # Pen.text's baseline for "la"
            d.text((x, y), text, font=f, fill=(look.CAPTION_WORD or look.ACC) if s <= local < e else (look.CAPTION_TEXT or look.TEXT))
            x += f.getlength(text) + (0 if text.endswith(("—", "–")) else sp)
        y += step


CAST_Y = CAPTION_BOTTOM + 60    # under the captions: the legend (off by default) and the map convention note


def draw_cast(d, plan: MapPlan, t: float):
    """Chips for the reel's sides, disputed territories and actors, each appearing when first said."""
    chips = []
    if plan.subject and plan.subject.name in plan.introduced:
        chips.append((plan.labels.get(plan.subject.name, plan.subject.name), "subject", look.ACC, plan.introduced[plan.subject.name]))
    for name, color in plan.parties.items():
        if name in plan.introduced:
            chips.append((plan.labels.get(name, name), "party", color, plan.introduced[name]))
    for p in plan.disputed:
        if p.name in plan.introduced:
            chips.append((plan.labels.get(p.name, p.name), "disputed", look.DISPUTED, plan.introduced[p.name]))
    chips += [(name, "actor", look.OUTLINE, at) for name, at in plan.actors]
    chips = [c for c in sorted(chips, key=lambda c: c[3]) if t >= c[3]] if look.LEGEND else []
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
            d.c.drawRoundRect(rect, 30, 30, paint(look.INK + (225,)))
            d.c.drawRoundRect(rect, 30, 30, stroke(color + (200,), 2.5))
            sx = -w / 2 + 36
            if kind == "disputed":
                sw = skia.Rect.MakeLTRB(sx - 13, -13, sx + 13, 13)
                draw_hatch(d.c, sw, look.DISPUTED + (200,))
                d.c.drawRect(sw, stroke(look.DISPUTED, 2.5, effect=skia.DashPathEffect.Make([6, 4], 0)))
            elif kind == "actor":
                d.c.drawCircle(sx, 0, 12, stroke(color, 3))
            else:
                d.c.drawCircle(sx, 0, 13, paint(color, glow=3))
            d.text((sx + 26, 0), text, font=f, fill=look.TEXT, anchor="lm")
            d.c.restore()
            x += w + 16
    if plan.note:
        d.text((W / 2, CAST_Y + len(rows[:2]) * 76 - 10 if rows else CAST_Y), plan.note, font=font(26), fill=look.MUTED, anchor="mm")


def draw_question(d, question, local):
    """The closing question, big over the dimmed map, each word lit as it is said; it stays after the last word."""
    at, words = question
    k = ease(appear(local, at - 0.2, 0.6))
    if k <= 0:
        return
    d.c.drawRect(skia.Rect.MakeLTRB(0, 0, W, H), paint(look.SPACE + (int(200 * k),)))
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
            color = look.ACC if s0 <= local < e0 else look.TEXT
            alpha = int(255 * k)
            d.text((x, y0 + n * step), text, font=f, fill=color + (alpha,), anchor="ls")
            x += f.getlength(text) + sp
    d.c.drawLine(W / 2 - 60, y0 + len(lines) * step - 30, W / 2 + 60, y0 + len(lines) * step - 30,
                 stroke(look.ACC + (int(255 * k),), 5))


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
    d.c.drawLine(x0, y, x1, y, stroke(look.DIM, 4))
    now = era_now(plan, i, t)
    if now and now[1] is not None:
        d.c.drawLine(x0, y, at_x(now[1]), y, stroke(look.ACC, 4))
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
        d.c.drawCircle(x, y, 7 * k, paint(look.TEXT))
        text = f"{-yr} BC" if yr < 0 else str(yr)
        half = f.getlength(text) / 2 + 8
        lx = max(x0 + half, min(x1 - half, x))
        for row, taken in enumerate(rows):
            if all(lx + half < a or lx - half > b for a, b in taken):
                taken.append((lx - half, lx + half))
                ly = y + 34 + row * 34
                if row:
                    d.c.drawLine(x, y + 10, x, ly - 22, stroke(look.MUTED + (int(160 * k),), 2))
                color = look.ACC if yr == current else look.MUTED
                d.text((lx, ly), text, font=f, fill=color + (int(255 * k),), anchor="mm")
                break
    if current is not None:
        x = at_x(current)
        d.c.drawCircle(x, y, 12, paint(look.ACC, glow=3))
        d.c.drawCircle(x, y, 12, stroke(look.INK, 3))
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
    d.c.drawLine(x, y - 15, x, y + 15, stroke(look.ACC + (int(255 * k),), 3))
    d.text((x + 16, y + 1 + (1 - k) * 14), text, font=f, fill=look.TEXT + (int(235 * k),), anchor="lm")


def draw_atlas_frame(d):
    """An old atlas plate's border: two thin ink rules with an alternating scale bar between them."""
    outer, inner = 22, 36
    line = look.OUTLINE + (120,)
    d.c.drawRect(skia.Rect.MakeLTRB(outer, outer, W - outer, H - outer), stroke(line, 2))
    d.c.drawRect(skia.Rect.MakeLTRB(inner, inner, W - inner, H - inner), stroke(line, 1.5))
    mid, seg = (outer + inner) / 2, 64
    bar = paint(look.OUTLINE + (70,), stroke=inner - outer - 4)
    for n, x in enumerate(range(inner, W - inner, seg)):
        if n % 2 == 0:
            d.c.drawLine(x, mid, min(x + seg, W - inner), mid, bar)
            d.c.drawLine(x, H - mid, min(x + seg, W - inner), H - mid, bar)
    for n, y in enumerate(range(inner, H - inner, seg)):
        if n % 2 == 0:
            d.c.drawLine(mid, y, mid, min(y + seg, H - inner), bar)
            d.c.drawLine(W - mid, y, W - mid, min(y + seg, H - inner), bar)
    for cx_, cy_ in [(mid, mid), (W - mid, mid), (mid, H - mid), (W - mid, H - mid)]:
        d.c.drawRect(skia.Rect.MakeLTRB(cx_ - 9, cy_ - 9, cx_ + 9, cy_ + 9), paint(look.OUTLINE + (150,)))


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
    d.rounded_rectangle([x0, y - TAG_H / 2, x1, y + TAG_H / 2], radius=TAG_H / 2, fill=look.INK + (215,))
    cx = x0 + 20 + r
    turns = min(6.0, max(0.75, 1.2 * math.log10(seconds / 60 + 1)))   # 17 minutes ~1.5 turns, a year 6
    spin = ease(min(1.0, max(0.0, (local - at) / 1.5)))
    sign = -1 if back else 1
    minute = sign * turns * 360 * spin                  # degrees from 12 o'clock, clockwise
    hour = 300 + minute / 12                            # the short hand starts at 10 o'clock
    color = look.ACC if back else look.TEXT
    d.c.drawCircle(cx, y, r, stroke(look.TEXT, 3))
    for q in range(4):                                  # the 12, 3, 6 and 9 o'clock ticks
        a = math.radians(q * 90)
        d.c.drawLine(cx + math.sin(a) * (r - 6), y - math.cos(a) * (r - 6), cx + math.sin(a) * (r - 2),
                     y - math.cos(a) * (r - 2), stroke(look.TEXT, 2))
    if 0 < spin < 1:                                    # the long hand's trail while it spins
        rect = skia.Rect.MakeLTRB(cx - r + 5, y - r + 5, cx + r - 5, y + r - 5)
        d.c.drawArc(rect, minute - 90 - sign * 70, sign * 70, False, stroke(color + (110,), 4))
    for deg, length, width_px in ((hour, r * 0.5, 3.5), (minute, r * 0.8, 2.5)):
        a = math.radians(deg)
        d.c.drawLine(cx, y, cx + math.sin(a) * length, y - math.cos(a) * length, stroke(color, width_px))
    d.c.drawCircle(cx, y, 3, paint(look.ACC))
    if text:
        d.text((cx + r + 18, y + 1), text, font=f, fill=look.TEXT, anchor="lm")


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
        return [{"in favor": look.ACC, "against": look.PARTY_COLORS[0]}.get(side, look.MUTED) for side in sides]
    return [look.ACC, *look.PARTY_COLORS[:2]]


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
    d.rounded_rectangle([x0, y0, x0 + pw, y0 + ph], radius=28, fill=look.INK + (225,))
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
            d.text((x + cw / 2, ty + 32), name.upper(), font=f_side, fill=look.MUTED, anchor="mm")
            x += cw + 50
    else:
        for (txt, color), wd in zip(parts, widths):
            d.text((x, ty), txt, font=f, fill=color, anchor="lm")
            x += wd + gap
        d.text((x - gap + 20, ty + 3), tail, font=fs, fill=look.MUTED, anchor="lm")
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
        d.c.drawLine(cx, cy - R * 0.36, cx, cy - R * 1.03, stroke(look.MUTED + (110,), 2, effect=skia.DashPathEffect.Make([6, 6], 0)))
    else:
        cols = max(1, math.ceil(math.sqrt(shown_total * area_w / area_h)))
        rows = math.ceil(shown_total / cols)
        step = min(area_w / cols, area_h / rows)
        gx0 = W / 2 - step * cols / 2 + step / 2
        xy = [(gx0 + (n % cols) * step, area_top + step / 2 + (n // cols) * step) for n in range(shown_total)]
        dot = step * 0.36
    base = mix(look.INK, look.TEXT, 0.22)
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


# ---------- the chapter tag ----------
def draw_heading(d, heading, local, first_scene):
    """The chapter tag, top left: a live accent dot and the heading on a dark pill. One strong move: it slides in
    from the left edge (6 frames, no fade), so a paused frame never shows half of it."""
    k = 1.0 if first_scene else ease(appear(local, 0.0, 0.2))
    text = heading.upper()
    f = fit(text, 32, W - 2 * TAG_X - 90)
    width = f.getlength(text) + 92
    x0 = TAG_X - (1 - k) * (width + TAG_X)
    d.rounded_rectangle([x0, TAG_Y - TAG_H / 2, x0 + width, TAG_Y + TAG_H / 2], radius=TAG_H / 2, fill=look.INK + (215,))
    dot = (x0 + 34, TAG_Y)
    r = (local % 1.6) / 1.6                       # a soft ring keeps leaving the dot, like a live marker
    d.c.drawCircle(*dot, 9 + 14 * r, stroke(look.ACC + (int(170 * (1 - r)),), 2.5))
    d.c.drawCircle(*dot, 9, paint(look.ACC))
    d.text((x0 + 58, TAG_Y + 1), text, font=f, fill=look.TEXT, anchor="lm")
    return x0 + width


# ---------- paper ----------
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
