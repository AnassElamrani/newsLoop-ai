"""Critique one map style on a reel already made: an art director's review of the look, run by hand.

  uv run python scripts/critique_style.py <reel dir> <style> [--reference <video>] [--rerender]

  e.g. uv run python scripts/critique_style.py output/graph/religions-across-the-world map \
           --reference examples/map1example.mp4

1. Renders the reel's storyboard in <style> (no AI calls: the voice is cached), unless that render already exists.
2. Takes frames at fixed moments of every beat (+ some from the reference reel, if given).
3. A vision model judges the LOOK of this one style against its file (styles/<style>.md), the base rules
   (style_guide.md) and the reference, frame by frame.
4. Writes <reel dir>/critique/<style>/critique.md (and the frames it looked at).

It only proposes: a proposed rule goes into the guide or the style file when you write it there yourself.
The model is OPENAI_MODEL, or CRITIC_MODEL if set (it must accept images).
"""

import argparse
import base64
import json
import os
import subprocess
from pathlib import Path
from typing import Literal

import imageio_ffmpeg
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from storysmith_agent import style
from storysmith_agent.llm import llm as default_llm
from storysmith_agent.models import Brief, Script, Storyboard
from storysmith_agent.production import voice_over
from storysmith_agent.render import render_reel

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
FRAME_WIDTH = 540                 # half size: enough to read labels, small enough to send ~20 of them
REFERENCE_FRAMES = 8


# ---------- what the critic answers ----------
Area = Literal["palette", "typography", "framing", "labels", "map detail", "cards", "captions", "texture and depth",
               "consistency", "legibility on a phone"]


class Issue(BaseModel):
    frame: str = Field(description="The frame's name as given (e.g. 'beat 3 @ 75%'), or 'all' when it is everywhere")
    area: Area
    problem: str = Field(description="What is wrong, concretely, as seen in the frame (where, what color, what size)")
    why: str = Field(description="Why it hurts this style or the viewer, in one sentence")
    fix: str = Field(description="The change to make, concrete enough to apply: a color, a size, a setting, a rule")
    owner: Literal["style file", "renderer", "storyboard"] = Field(
        description="style file: a setting or rule in styles/<style>.md fixes it. renderer: the drawing code (render/) must change, "
                    "for every style. storyboard: what is shown is wrong, not how it looks")
    broken_rule: str = Field(description="The existing rule it breaks, quoted from the guide or the style file; "
                                         "empty when no rule covers it")
    proposed_rule: str = Field(description="When no rule covers it: a GENERAL rule that would prevent it in every "
                                           "reel (never naming this reel's topic, places or numbers). Else empty")
    severity: Literal["high", "medium", "low"] = Field(description="high: a viewer notices it and it looks amateur "
                                                                   "or misleads. low: polish")


class Score(BaseModel):
    area: Area
    score: int = Field(description="1-10, where 10 is a reel a top explainer channel would post as is")
    reason: str = Field(description="One sentence, pointing at frames")


class Critique(BaseModel):
    verdict: str = Field(description="2-3 sentences: does this style deliver what its description promises?")
    scores: list[Score] = Field(description="One per area that the frames let you judge")
    keep: list[str] = Field(description="2-5 things this style does well and must not lose in a fix")
    issues: list[Issue] = Field(description="Every problem, most severe first. Each must point at a frame")
    priorities: list[str] = Field(description="The 3 changes that would improve this style the most, in order")


SYSTEM = """You are the art director of a channel of short vertical map explainers (1080x1920, watched on phones).
You review ONE visual style, not the story: the script and the choice of scenes are given, judge how they LOOK.

You get: the style's file (its promise, its settings, its rules), the base rules every style follows, a timing table
of the reel, frames taken at fixed moments of each beat, and possibly frames of a reference reel whose look is the
target.

How to review:
- Judge every frame as a viewer would on a phone: what is read first, what is too small, what clashes, what is empty.
- Hold the style to its own description: a look that does not deliver its promise is the most important finding.
- With a reference, name the concrete differences that make the reference look better (framing, type size, color
  contrast, texture, density of text), not generic praise.
- Frames are stills: judge motion only from what two frames of the same beat show (a shot that did not change).
- Be specific and blunt. Every issue points at a frame. No issue without a fix concrete enough to apply. Do not
  repeat the same issue for each frame: one issue, frame 'all' or the first frame where it shows.
- Do not report what the base rules already say is intended, unless the frames show the rule failing."""


# ---------- frames ----------
def grab(video: Path, t: float, out: Path) -> Path:
    subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{max(0.0, t):.2f}", "-i", str(video), "-frames:v", "1",
                    "-vf", f"scale={FRAME_WIDTH}:-2", "-q:v", "3", str(out)], check=True)
    return out


def seconds(video: Path) -> float:
    log = subprocess.run([FFMPEG, "-i", str(video)], capture_output=True, text=True).stderr
    h, m, s = log.split("Duration: ")[1].split(",")[0].split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def as_image(path: Path) -> dict:
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}


# ---------- the review ----------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("reel", type=Path, help="a reel folder with brief.json, script.json, storyboard.json, audio/")
    ap.add_argument("style", choices=style.names())
    ap.add_argument("--reference", type=Path, help="a reel whose look is the target")
    ap.add_argument("--rerender", action="store_true", help="render again even if this style's video exists")
    args = ap.parse_args()

    reel, name = args.reel, args.style
    out = reel / "critique" / name
    (out / "frames").mkdir(parents=True, exist_ok=True)
    brief = Brief.model_validate({"format": "explainer", **json.loads((reel / "brief.json").read_text())})
    script = Script.model_validate_json((reel / "script.json").read_text())
    storyboard = Storyboard.model_validate_json((reel / "storyboard.json").read_text())

    # 1. the reel in this style (the voice is cached in audio/: no TTS or Whisper calls)
    audio = reel / "audio" if (reel / "audio").exists() else reel.parent / "audio"   # graph runs share the idea's
    voice = voice_over(script, audio, name)
    video = out / "final.mp4"
    if brief.style == name and (reel / "final.mp4").exists() and not args.rerender:
        video = reel / "final.mp4"
    elif not video.exists() or args.rerender:
        print(f"rendering {reel.name} in style {name} ...")
        render_reel(storyboard, voice, script.title, reel / "narration.wav", out, name)

    # 2. frames: early and late in every beat (a shot that did not change between them did not move)
    starts, t = {}, 0.0
    for sc in storyboard.scenes:
        starts[sc.beat_id] = (t, voice[sc.beat_id][1])
        t += voice[sc.beat_id][1]
    table, content = [], []
    for sc in storyboard.scenes:
        start, length = starts[sc.beat_id]
        beat = next(b for b in script.beats if b.id == sc.beat_id)
        table.append(f"beat {sc.beat_id} | {start:5.1f}-{start + length:5.1f} s | {sc.visual.kind:<12} | "
                     f"heading {sc.heading!r} | says: {beat.text}")
        for share in (0.25, 0.75):
            label = f"beat {sc.beat_id} @ {round(share * 100)}%"
            path = grab(video, start + share * length, out / "frames" / f"b{sc.beat_id}_{round(share * 100)}.jpg")
            content += [{"type": "text", "text": f"{label} ({start + share * length:.1f} s, {sc.visual.kind})"},
                        as_image(path)]
    if args.reference:
        content.append({"type": "text", "text": f"REFERENCE REEL ({args.reference.name}): the target look"})
        ref_len = seconds(args.reference)
        for k in range(REFERENCE_FRAMES):
            at = ref_len * (k + 0.5) / REFERENCE_FRAMES
            path = grab(args.reference, at, out / "frames" / f"ref_{k + 1}.jpg")
            content += [{"type": "text", "text": f"reference @ {at:.1f} s"}, as_image(path)]

    style_file = (style.STYLES / f"{name}.md").read_text()
    base = "\n".join(f"- {r}" for tag in ("renderer", "storyboard") for r in style.rules(tag, style.DEFAULT))
    log = (reel / "storyboard_log.txt").read_text() if (reel / "storyboard_log.txt").exists() else "-"
    intro = (f"STYLE UNDER REVIEW: {name}\n\nITS FILE (styles/{name}.md):\n{style_file}\n\n"
             f"BASE RULES (style_guide.md, every style):\n{base}\n\n"
             f"REEL: {script.title!r}, {t:.0f} s, {len(storyboard.scenes)} beats\n" + "\n".join(table) +
             "\n\nSTORYBOARD (what each scene was asked to show; when a frame shows the wrong THING, the owner is "
             f"'storyboard', not 'renderer'):\n{storyboard.model_dump_json(indent=1)}\n\n"
             f"STORYBOARD LOG (what the checks dropped, and why):\n{log}")
    content.insert(0, {"type": "text", "text": intro})

    # 3. the critic
    model = os.environ.get("CRITIC_MODEL")
    critic = (ChatOpenAI(model=model) if model else default_llm).with_structured_output(Critique)
    print(f"critic looking at {sum(1 for c in content if c['type'] == 'image_url')} frames ...")
    review = critic.invoke([("system", SYSTEM), ("user", content)])

    # 4. the report
    order = {"high": 0, "medium": 1, "low": 2}
    issues = sorted(review.issues, key=lambda i: order[i.severity])
    lines = [f"# Critique of style `{name}` on {reel.name}", "", f"Video: {video}",
             f"Reference: {args.reference or '-'}", "", "## Verdict", review.verdict, "", "## Scores", ""]
    lines += [f"- **{s.area}**: {s.score}/10. {s.reason}" for s in review.scores]
    lines += ["", "## Top 3 changes", ""] + [f"{k + 1}. {p}" for k, p in enumerate(review.priorities)]
    lines += ["", "## Keep", ""] + [f"- {k}" for k in review.keep]
    lines += ["", "## Issues", ""]
    for i in issues:
        lines += [f"### [{i.severity}] {i.area} @ {i.frame} ({i.owner})", f"- **Problem:** {i.problem}",
                  f"- **Why:** {i.why}", f"- **Fix:** {i.fix}"]
        if i.broken_rule:
            lines.append(f"- **Breaks:** {i.broken_rule}")
        lines.append("")
    proposed = [i for i in issues if i.proposed_rule]
    if proposed:
        lines += ["## Proposed rules (add by hand if you agree)", ""]
        lines += [f"- [{'renderer' if i.owner != 'storyboard' else 'storyboard'}] {i.proposed_rule}  "
                  f"*(for {'styles/' + name + '.md' if i.owner == 'style file' else 'style_guide.md'})*"
                  for i in proposed]
    report = out / "critique.md"
    report.write_text("\n".join(lines) + "\n")
    print(f"{len(issues)} issues ({sum(i.severity == 'high' for i in issues)} high) -> {report}")


if __name__ == "__main__":
    main()
