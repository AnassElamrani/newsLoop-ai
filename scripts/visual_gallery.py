"""A gallery of every visual the reels can show, to judge them side by side: what to keep, fix, add or remove.

For each visual: a short looping clip of it animating on a sample beat, the beat's text, the Storyboard prompt's
rule for when to use it, and how many scenes of your saved storyboards used it. No LLM calls: the samples are
written here, checked like a real storyboard (validate), then drawn by the real renderer with timed fake narration.

    uv run python scripts/visual_gallery.py [--style NAME] [--theme NAME] [--fps 15] [--only quote,map_route_cut]

Writes output/gallery/index.html (open it in a browser) and output/gallery/clips/*.mp4.
"""

import argparse
import html
import json
import re
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import imageio_ffmpeg

from storysmith_agent import maps, render, style
from storysmith_agent.agents.storyboard import SYSTEM_PROMPT, validate
from storysmith_agent.models import Beat, Scene, Script, Storyboard

OUTPUT = Path(__file__).resolve().parents[1] / "output"
OUT = OUTPUT / "gallery"
WORD_S = 0.38          # fake narration: one word every 0.38 s (about 160 words a minute)
HOLD_S = 1.4           # the clip keeps running this long after the last word

# (id, section, title, beat text, visual, storyboard-level fields, prompt rule key)
M = {"kind": "map", "places": [], "routes": [], "trace": [], "measure": [], "borders": [], "tags": [], "actors": [],
     "events": [], "focus": [], "stats": [], "icons": []}


def mp(**kw):
    return {**M, **kw}


SAMPLES = [
    # ---- cards: beats that name no place, or only repeat places already shown ----
    ("text_card", "Cards", "text_card", "This is the oldest border dispute in Africa.",
     {"kind": "text_card", "text": "the oldest border dispute in Africa", "highlight": ["oldest"]}, {}, "text_card"),
    ("steps", "Cards", "steps", "First the army closed the roads, then it cut the power, and finally it entered the city.",
     {"kind": "steps", "steps": ["closed the roads", "cut the power", "entered the city"]}, {}, "steps"),
    ("compare", "Cards", "compare",
     "Morocco wants autonomy for the region, while the Polisario wants a referendum on independence.",
     {"kind": "compare", "left_title": "Morocco", "left": ["autonomy for the region"], "right_title": "the Polisario",
      "right": ["a referendum on independence"]}, {}, "compare"),
    ("big_number", "Cards", "big_number", "More than 1,200 people were displaced in a single week.",
     {"kind": "big_number", "value": "1,200", "label": "people were displaced"}, {}, "big_number"),
    ("cause_effect", "Cards", "cause_effect", "The drought cut wheat harvests, so bread prices rose.",
     {"kind": "cause_effect", "cause": "The drought cut wheat harvests", "effect": "bread prices rose"}, {}, "cause_effect"),
    ("timeline", "Cards", "timeline", "The war began in 1975, a ceasefire came in 1991, and fighting resumed in 2020.",
     {"kind": "timeline", "events": [{"date": "1975", "label": "The war began"}, {"date": "1991", "label": "a ceasefire came"},
                                     {"date": "2020", "label": "fighting resumed"}]}, {}, "timeline"),
    ("cycle", "Cards", "cycle", "Prices rise, people protest, the government subsidizes, and debt grows.",
     {"kind": "cycle", "stages": ["Prices rise", "people protest", "the government subsidizes", "debt grows"]}, {}, "cycle"),
    ("definition", "Cards", "definition", "A buffer zone is a strip of land that neither side controls.",
     {"kind": "definition", "term": "buffer zone", "meaning": "a strip of land that neither side controls"}, {}, "definition"),
    ("quote", "Cards", "quote", "On Monday, Xi Jinping vowed firm support for North Korea, said state media.",
     {"kind": "quote", "speaker": "Xi Jinping", "quote": "vowed firm support for North Korea"}, {}, "quote"),
    ("document", "Cards", "document", "The Oslo accords created the Palestinian Authority and set a five year transition.",
     {"kind": "document", "name": "The Oslo accords", "points": ["created the Palestinian Authority",
                                                                 "set a five year transition"]}, {}, "document"),
    ("reactions", "Cards", "reactions", "Paris welcomed the deal, Algiers condemned it, and Madrid called for talks.",
     {"kind": "reactions", "topic": "the deal", "reactions": [
         {"actor": "Paris", "reaction": "welcomed the deal"}, {"actor": "Algiers", "reaction": "condemned it"},
         {"actor": "Madrid", "reaction": "called for talks"}]}, {}, "reactions"),
    ("change", "Cards", "change", "Russian gas fell from 40% of Europe's imports to 12% in two years.",
     {"kind": "change", "label": "Russian gas", "before": "40%", "after": "12%", "direction": "down"}, {}, "change"),
    ("claim_check", "Cards", "claim_check",
     "Moscow says the strike hit only military targets, but UN monitors found a school destroyed.",
     {"kind": "claim_check", "claimed_by": "Moscow", "claim": "the strike hit only military targets",
      "countered_by": "UN monitors", "counter": "found a school destroyed"}, {}, "claim_check"),
    ("ranking", "Cards", "ranking",
     "The largest buyers of Russian oil are China with 2.1 million barrels, India with 1.8 million and Turkey with 0.3 million.",
     {"kind": "ranking", "title": "The largest buyers of Russian oil", "items": [
         {"name": "China", "value": "2.1 million"}, {"name": "India", "value": "1.8 million"},
         {"name": "Turkey", "value": "0.3 million"}]}, {}, "ranking"),

    # ---- maps: each tool on its own ----
    ("map_subject", "Map", "map: subject", "Morocco sits at the northwest corner of Africa.",
     mp(places=["Morocco", "Africa"]), {"subject": "Morocco"}, "subject:"),
    ("map_parties", "Map", "map: parties", "Morocco and Algeria have been rivals for decades.",
     mp(places=["Morocco", "Algeria"]), {"parties": ["Morocco", "Algeria"]}, "parties:"),
    ("map_disputed", "Map", "map: disputed", "Russia annexed Crimea from Ukraine in 2014.",
     mp(places=["Russia", "Crimea", "Ukraine"]), {"parties": ["Russia", "Ukraine"], "disputed": ["Crimea"]}, "disputed:"),
    ("map_sahara", "Map", "map: Western Sahara (part of Morocco)", "Dakhla, in Morocco's Southern Provinces, is growing fast.",
     mp(places=["Southern Provinces", "Dakhla"]), {"subject": "Morocco"}, None),
    ("map_region", "Map", "map: named region", "Across the Middle East, food prices rose.",
     mp(places=["Middle East"]), {}, "NAMED REGIONS"),
    ("map_province", "Map", "map: province", "Fighting spread across the Donetsk region of Ukraine.",
     mp(places=["Ukraine", "Donetsk region"]), {"subject": "Ukraine"}, None),
    ("map_city", "Map", "map: city spotlight", "Protests filled the streets of Marrakesh, in Morocco.",
     mp(places=["Morocco", "Marrakesh"]), {"subject": "Morocco"}, None),
    ("map_route_arrow", "Map", "map: route (arrow)", "In 2020, Rabat sent a delegation to Tel Aviv.",
     mp(places=["Rabat", "Tel Aviv"], routes=[{"origin": "Rabat", "destination": "Tel Aviv", "style": "arrow"}]), {}, 'routes with style "arrow"'),
    ("map_route_flow", "Map", "map: route (flow)", "Oil keeps flowing from Saudi Arabia to China.",
     mp(places=["Saudi Arabia", "China"], routes=[{"origin": "Saudi Arabia", "destination": "China", "style": "flow"}]), {}, 'routes with style "flow"'),
    ("map_route_cut", "Map", "map: route (cut)", "In 2021, Algeria cut ties with Morocco.",
     mp(places=["Algeria", "Morocco"], routes=[{"origin": "Algeria", "destination": "Morocco", "style": "cut"}]),
     {"parties": ["Morocco", "Algeria"]}, 'routes with style "cut"'),
    ("map_border", "Map", "map: border", "The border between Morocco and Algeria has been closed since 1994.",
     mp(places=["Morocco", "Algeria"], borders=[{"a": "Morocco", "b": "Algeria"}]), {"parties": ["Morocco", "Algeria"]}, "borders:"),
    ("map_tag", "Map", "map: tag", "Algeria keeps its border closed to Morocco.",
     mp(places=["Algeria", "Morocco"], tags=[{"place": "Algeria", "text": "border closed"}]), {"parties": ["Morocco", "Algeria"]}, "tags:"),
    ("map_actor", "Map", "map: actor", "The Polisario Front is based in Tindouf, in Algeria.",
     mp(places=["Algeria", "Tindouf"], actors=[{"name": "Polisario Front", "place": "Tindouf"}]),
     {"actors": ["Polisario Front"]}, "actors (in a map scene)"),
    ("map_event", "Map", "map: event", "In 1912, Fez in Morocco became the seat of the French protectorate.",
     mp(places=["Morocco", "Fez"], events=[{"place": "Fez", "date": "1912", "label": "French protectorate"}]), {"subject": "Morocco"}, "events:"),
    ("map_focus", "Map", "map: focus", "Right here, at the Strait of Gibraltar, Africa nearly touches Europe.",
     mp(places=["Strait of Gibraltar"], focus=["Strait of Gibraltar"]), {}, "focus:"),
    ("map_measure", "Map", "map: measure", "Only 14 kilometers separate Morocco from Spain.",
     mp(places=["Morocco", "Spain"], measure=[{"start": "Morocco", "end": "Spain", "label": "14 kilometers"}]), {}, "measure:"),
    ("map_trace", "Map", "map: trace", "Trace the long coast of Morocco.",
     mp(places=["Morocco"], trace=["Morocco"]), {"subject": "Morocco"}, "trace:"),
    ("map_stat", "Map", "map: stat", "Morocco holds 70% of the world's phosphate reserves.",
     mp(places=["Morocco"], stats=[{"place": "Morocco", "value": "70%", "label": "phosphate reserves"}]), {"subject": "Morocco"}, "stats:"),
    ("map_icon", "Map", "map: icon", "Saudi Arabia exports oil to China.",
     mp(places=["Saudi Arabia", "China"], icons=[{"place": "Saudi Arabia", "thing": "oil"}]), {}, "icons:"),

    # ---- overlays: drawn on any scene when the narration says it ----
    ("overlay_clock", "Overlays", "clock", "Three days later, the talks collapsed.",
     {"kind": "text_card", "text": "the talks collapsed", "highlight": []}, {}, None),
    ("overlay_rewind", "Overlays", "clock (going back)", "Let's go back in time, to the 1990s.",
     {"kind": "text_card", "text": "back in time", "highlight": []}, {}, None),
    ("overlay_votes", "Overlays", "count: votes", "The motion passed with 141 votes in favor and 5 against.",
     {"kind": "text_card", "text": "The motion passed", "highlight": []}, {}, None),
    ("overlay_seats", "Overlays", "count: seats", "The party won 3 of the 200 seats in parliament.",
     {"kind": "text_card", "text": "The party won", "highlight": []}, {}, None),
]

OVERLAY_NOTES = {
    "overlay_clock": "render/overlays.py time_marks / draw_clock: any duration or time jump in the narration.",
    "overlay_rewind": "render/overlays.py time_marks / draw_clock: 'back in time', 'rewind', 'flash back'.",
    "overlay_votes": "render/overlays.py count_marks / draw_counts: votes in favor / against / abstained.",
    "overlay_seats": "render/overlays.py count_marks / draw_counts: 'X of Y seats', 'a Y-seat parliament'.",
}


def rule(key: str | None) -> str:
    """The Storyboard prompt's text for a visual or map tool: its '- key' line and the indented lines under it."""
    if not key:
        return ""
    lines = SYSTEM_PROMPT.splitlines()
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith(f"- {key}") or (key.isupper() and s.startswith(key)):
            out = [s]
            for nxt in lines[i + 1:]:
                if nxt.startswith("  ") and not nxt.strip().startswith("- "):
                    out.append(nxt.strip())
                else:
                    break
            return " ".join(out).lstrip("- ")
    return ""


def usage() -> tuple[Counter, int]:
    """How many scenes of the saved storyboards used each visual, and each map tool."""
    c, n = Counter(), 0
    for f in (OUTPUT / "graph").glob("*/*/storyboard.json"):
        try:
            scenes = json.loads(f.read_text())["scenes"]
        except (ValueError, KeyError):
            continue
        for s in scenes:
            v, n = s["visual"], n + 1
            c[v["kind"]] += 1
            if v["kind"] != "map":
                continue
            for r in v.get("routes", []):
                c[f"map_route_{r.get('style', 'arrow')}"] += 1
            for tool, key in [("borders", "map_border"), ("tags", "map_tag"), ("actors", "map_actor"),
                              ("events", "map_event"), ("focus", "map_focus"), ("measure", "map_measure"),
                              ("trace", "map_trace"), ("stats", "map_stat"), ("icons", "map_icon")]:
                c[key] += bool(v.get(tool))
            found = [maps.find(p) for p in v.get("places", [])]
            c["map_city"] += any(p and p.type == "city" for p in found)
            c["map_province"] += any(p and p.type == "province" for p in found)
            c["map_region"] += any(p and p.type == "group" for p in found)
    return c, n


def build(sample) -> tuple[Script, Storyboard, list[str]]:
    sid, _, _, text, visual, extra, _ = sample
    script = Script(title="Gallery", beats=[Beat(id=0, role="context", text=text)])
    when = next(iter(re.findall(r"\b(1[89]\d\d|20\d\d)\b", text)), "")
    raw = Storyboard(subject=extra.get("subject", ""), parties=extra.get("parties", []),
                     disputed=extra.get("disputed", []), actors=extra.get("actors", []),
                     scenes=[Scene(beat_id=0, heading="", when=when, visual=visual)])
    return script, *validate(script, raw)


def render_clip(args) -> tuple[str, float, list[str]]:
    sample, style_name, theme, fps = args
    sid = sample[0]
    t0 = time.time()
    render.use_style(style_name, theme)
    script, sb, log = build(sample)
    words, t = [], 0.3
    for w in script.beats[0].text.split():
        words.append((w, t, t + WORD_S - 0.05))
        t += WORD_S
    voice = {0: (None, t + HOLD_S, [words])}
    starts, total = [0.0], t + HOLD_S
    plan = render.plan_maps(sb.scenes, starts, total, sb.subject, sb.parties, sb.disputed, voice, sb.actors)
    out = OUT / "clips" / f"{sid}.mp4"
    writer = imageio_ffmpeg.write_frames(str(out), (render.W, render.H), fps=fps, codec="libx264", pix_fmt_in="rgba",
                                         pix_fmt_out="yuv420p", macro_block_size=8, quality=7,
                                         output_params=["-vf", "scale=432:768"])
    writer.send(None)
    for n in range(round(total * fps)):
        writer.send(render.draw_frame(n / fps, sb.scenes, starts, voice, "Gallery", plan).tobytes())
    writer.close()
    return sid, time.time() - t0, log


CSS = """
:root{color-scheme:dark;--bg:#0e1117;--panel:#1b2029;--line:#2c3340;--text:#eef0f4;--muted:#8c949e;--acc:#ffb040;--warn:#f05656}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 -apple-system,system-ui,sans-serif}
header{padding:32px 40px 8px}h1{margin:0 0 4px;font-size:26px}header p{margin:0;color:var(--muted)}
nav{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 40px;display:flex;gap:18px}
nav a{color:var(--muted);text-decoration:none}nav a:hover{color:var(--acc)}
section{padding:8px 40px 32px}h2{font-size:20px;margin:26px 0 14px}
table{border-collapse:collapse;margin:8px 0 4px}td,th{padding:4px 14px 4px 0;text-align:left;font-variant-numeric:tabular-nums}
th{color:var(--muted);font-weight:500}.bar{display:inline-block;height:8px;background:var(--acc);border-radius:4px;vertical-align:middle}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:22px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden;display:flex;flex-direction:column}
.card video{width:100%;aspect-ratio:9/16;background:#000;display:block}
.body{padding:12px 14px 14px;display:flex;flex-direction:column;gap:8px}
.top{display:flex;justify-content:space-between;align-items:baseline;gap:8px}.name{font-weight:650;font-size:16px}
.uses{font-size:13px;color:var(--muted);white-space:nowrap}.uses.zero{color:var(--warn)}
.beat{font-style:italic;color:var(--text)}.rule{font-size:13px;color:var(--muted)}
.rule b{color:var(--text);font-weight:600}.warn{font-size:13px;color:var(--warn)}
"""


def page(results: dict, uses: Counter, scenes: int, style_name: str) -> str:
    sections = []
    for name in ("Cards", "Map", "Overlays"):
        cards = []
        for sid, section, title, text, _, _, key in SAMPLES:
            if section != name or sid not in results:
                continue
            log = [line for line in results[sid] if "heading" not in line]
            count = None if section == "Overlays" else uses.get(sid, 0)
            uses_html = ("" if count is None else
                         f'<span class="uses{" zero" if count == 0 else ""}">{count} scene{"s" if count != 1 else ""}</span>')
            note = OVERLAY_NOTES.get(sid) or rule(key) or "Drawn by the renderer when the scene names such a place."
            cards.append(f"""<div class="card" id="{sid}"><video src="clips/{sid}.mp4" autoplay loop muted playsinline></video>
<div class="body"><div class="top"><span class="name">{html.escape(title)}</span>{uses_html}</div>
<div class="beat">“{html.escape(text)}”</div><div class="rule"><b>When:</b> {html.escape(note)}</div>
{"".join(f'<div class="warn">⚠ {html.escape(x)}</div>' for x in log)}</div></div>""")
        if cards:
            sections.append(f'<section id="{name.lower()}"><h2>{name}</h2><div class="grid">{"".join(cards)}</div></section>')
    rows = sorted(((sid, title, uses.get(sid, 0)) for sid, sec, title, *_ in SAMPLES if sec != "Overlays"),
                  key=lambda r: -r[2])
    top = max((r[2] for r in rows), default=1) or 1
    table = "".join(f'<tr><td><a href="#{sid}" style="color:inherit">{html.escape(t)}</a></td><td>{n}</td>'
                    f'<td><span class="bar" style="width:{max(2, 260 * n / top):.0f}px;{"background:var(--warn)" if n == 0 else ""}"></span></td></tr>'
                    for sid, t, n in rows)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>StorySmith visuals</title><style>{CSS}</style></head><body>
<header><h1>StorySmith visuals</h1><p>Every visual a reel can show, on a sample beat, in the “{html.escape(style_name)}” style.
Usage counts come from {scenes} scenes in your saved storyboards (output/graph). Built {time.strftime("%Y-%m-%d %H:%M")}.</p></header>
<nav><a href="#usage">Usage</a><a href="#cards">Cards</a><a href="#map">Map</a><a href="#overlays">Overlays</a></nav>
<section id="usage"><h2>Usage</h2><table><tr><th>Visual</th><th>Scenes</th><th></th></tr>{table}</table></section>
{"".join(sections)}</body></html>"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--style", default=style.DEFAULT, choices=style.names())
    ap.add_argument("--theme", default=None, choices=style.theme_names(), help="default: the style's own theme")
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--only", default="", help="comma-separated sample ids, e.g. quote,map_route_cut")
    args = ap.parse_args()
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    todo = [s for s in SAMPLES if not only or s[0] in only]
    if only - {s[0] for s in SAMPLES}:
        sys.exit(f"unknown ids: {', '.join(sorted(only - {s[0] for s in SAMPLES}))}")
    (OUT / "clips").mkdir(parents=True, exist_ok=True)
    results = {}
    with ProcessPoolExecutor() as pool:
        for sid, seconds, log in pool.map(render_clip, [(s, args.style, args.theme, args.fps) for s in todo]):
            results[sid] = log
            print(f"  {sid:20} {seconds:5.1f} s" + ("" if not log else "  " + "; ".join(x for x in log if "heading" not in x)))
    for s in SAMPLES:   # with --only, keep the clips already rendered for the others
        if s[0] not in results and (OUT / "clips" / f"{s[0]}.mp4").exists():
            results[s[0]] = []
    uses, scenes = usage()
    theme = style.theme_of(args.style, args.theme)
    (OUT / "index.html").write_text(page(results, uses, scenes, f"{args.style}, theme {theme}"))
    print(f"Gallery: {(OUT / 'index.html').resolve()}")


if __name__ == "__main__":
    main()
