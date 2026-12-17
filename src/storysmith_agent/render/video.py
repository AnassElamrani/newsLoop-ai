"""Puts a frame together (draw_frame), then the whole reel: frames -> ffmpeg -> final.mp4 (render_reel)."""

import subprocess
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import skia

from storysmith_agent import style
from storysmith_agent.models import MapScene, Scene, Storyboard
from storysmith_agent.production import Voice
from storysmith_agent.render import cards, look
from storysmith_agent.render.canvas import Pen, appear, ease, paint
from storysmith_agent.render.cards import DRAW
from storysmith_agent.render.look import H, W, use_style
from storysmith_agent.render.map.camera import MapPlan, camera_at, plan_maps
from storysmith_agent.render.map.globe import draw_map
from storysmith_agent.render.overlays import (
    TAG_X,
    draw_atlas_frame,
    draw_caption,
    draw_cast,
    draw_clock,
    draw_counts,
    draw_date,
    draw_heading,
    draw_question,
    draw_time_axis,
    paper,
)

FPS = 30


# ---------- one frame ----------
CLOSING_MAP = MapScene(kind="map", places=[], routes=[], trace=[], measure=[], borders=[], tags=[], actors=[], events=[],
                       focus=[], stats=[], icons=[])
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
    cards.CARD_PLAN = plan                 # cards that show sides of the story (compare) take the parties' colors and flags

    surface = skia.Surface(W, H)
    d = Pen(surface.getCanvas())
    d.c.clear(skia.Color(*look.BG))
    if scene.visual.kind == "map" or plan.cameras[i]:   # the map is the background of the whole frame
        v = scene.visual if scene.visual.kind == "map" else CLOSING_MAP
        quiet = ease(appear(local, plan.question[0] - 0.8, 0.6)) if plan.question and i == len(scenes) - 1 else 0.0
        card_on_map = scene.visual.kind != "map"     # a closing card: the map behind it keeps no labels
        draw_map(d, v, camera_at(plan.cameras[i], local), local, words, plan, plan.gaps[i], i == 0, t,
                 1.0 if card_on_map else quiet)
        if card_on_map and quiet < 1:   # a closing card: over the dimmed map, until the question
            d.c.saveLayer(skia.Rect.MakeWH(W, H), skia.Paint(Alphaf=1 - quiet))
            d.c.drawRect(skia.Rect.MakeWH(W, H), paint(look.BG + (int(255 * CARD_DIM),)))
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
            d.c.drawRect(skia.Rect.MakeWH(W, H), paint(look.BG + (int(255 * CARD_DIM),)))
        d.c.save()
        s = 0.76 * (1 + 0.04 * min(1.0, local / 8))
        d.c.translate(W / 2, CARD_CY)
        d.c.scale(s, s)
        d.c.translate(-W / 2, -900)
        DRAW[scene.visual.kind](d, scene.visual, local, words)
        d.c.restore()
    if look.PAPER:                        # over the picture, under the titles and captions (they stay crisp)
        d.c.drawImage(paper(look.PAPER), 0, 0)
    if look.ATLAS_FRAME:
        draw_atlas_frame(d)

    if look.TIME_AXIS:                    # no progress bar: the chapter tag says where we are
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


# ---------- the whole reel ----------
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
