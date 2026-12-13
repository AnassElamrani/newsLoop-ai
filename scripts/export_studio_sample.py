"""Copies finished local runs into web/public/sample/ so the web studio can be worked on with real reels, until the
api serves them. The folder is ignored by git. Reads what the runs saved: no LLM, TTS or Whisper call.
The headlines of the latest Scout run come from the agent server, when it is running (AGENT_URL).

    uv run python scripts/export_studio_sample.py        (from agent/; run again after making new reels)
"""

import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

import imageio_ffmpeg

from storysmith_agent.models import Script
from storysmith_agent.production import END_HOLD_S, PAUSE_S, clip_path, delivery, wav_seconds

AGENT = Path(__file__).resolve().parents[1]
RUNS = AGENT / "output" / "graph"
OUT = AGENT.parent / "web" / "public" / "sample"
NEEDED = ("final.mp4", "script.json", "storyboard.json", "facts.md", "judge.json", "brief.json", "scorecard.json")


def sentences(text: str) -> list[str]:
    """Splits a beat into sentences, not after an initial or an abbreviation like U.S."""
    return re.split(r"(?<=[.!?])(?<!\b[A-Z]\.)\s+(?=[A-Z“\"])", text)


def timed_beats(script: Script, style: str, audio: Path) -> list[dict]:
    """Every sentence with the second it starts at in the video (None when its audio is no longer cached)."""
    beats, beat_start = [], 0.0
    for beat in script.beats:
        clip = clip_path(beat.text, audio, delivery(beat, style))
        words_file = clip.with_suffix(".words.json")
        words = json.loads(words_file.read_text()) if words_file.exists() else []
        total, said, out = len(beat.text.split()), 0, []
        for s in sentences(beat.text):
            start = beat_start
            if start is not None and words and said:
                # Whisper may count words differently from the script: mapped by position
                start += words[min(len(words) - 1, round(said * len(words) / total))][1]
            out.append({"text": s, "start": None if start is None else round(start, 2)})
            said += len(s.split())
        beats.append({"id": beat.id, "sentences": out})
        if beat_start is not None:
            hold = END_HOLD_S if beat is script.beats[-1] else PAUSE_S
            beat_start = beat_start + wav_seconds(clip) + hold if clip.exists() else None
    return beats


def parse_facts(markdown: str) -> list[dict]:
    """"- [status] text (date) [url]" lines, under LATEST EVENT or BACKGROUND."""
    facts, section = [], "latest"
    for line in markdown.splitlines():
        if line.startswith("BACKGROUND"):
            section = "background"
        if not line.startswith("- "):
            continue
        body = line[2:]
        links = re.findall(r"https?://[^\s\]]+", body)
        body = re.sub(r"\s*\[[^\]]*https?://[^\]]*\]", "", body).strip()
        status = re.match(r"\[((?:confirmed|claimed|unknown)[^\]]*)\]\s*", body)
        facts.append({"section": section, "status": status.group(1) if status else None,
                      "text": body[status.end():] if status else body, "links": links})
    return facts


def ffmpeg(*args) -> None:
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", *map(str, args)], check=True)


def export(run: Path) -> dict:
    data = {f: json.loads((run / f).read_text()) for f in NEEDED if f.endswith(".json")}
    script = Script.model_validate(data["script.json"])
    judge, card = data["judge.json"], data["scorecard.json"]
    beats = timed_beats(script, card["style"], run.parent / "audio")
    starts = {b["id"]: b["sentences"][0]["start"] for b in beats}

    video = OUT / f"{run.name}.mp4"
    if not video.exists():      # smaller than the original, and starts playing before it is all downloaded
        ffmpeg("-i", run / "final.mp4", "-vf", "scale=720:-2", "-crf", 25, "-c:a", "copy", "-movflags", "+faststart",
               video)
    scenes = []
    for n, scene in enumerate(data["storyboard.json"]["scenes"]):
        start, image = starts.get(scene["beat_id"]), None
        if start is not None:
            following = [s for s in starts.values() if s is not None and s > start]
            middle = (start + (min(following) if following else card["secs"])) / 2
            image = f"{run.name}-{n}.jpg"
            ffmpeg("-ss", f"{middle:.2f}", "-i", video, "-frames:v", 1, "-vf", "scale=240:-2", OUT / image)
        scenes.append({"beatId": scene["beat_id"], "heading": scene["heading"], "when": scene["when"],
                       "kind": scene["visual"]["kind"], "start": start, "image": image and f"/sample/{image}"})
    return {
        "id": run.name, "title": script.title, "idea": card["idea"], "angle": data["brief.json"]["angle"],
        "seconds": card["secs"], "videoUrl": f"/sample/{video.name}", "publicUrl": None,
        "beats": beats, "scenes": scenes, "facts": parse_facts((run / "facts.md").read_text()),
        "judge": {"unsupported": judge["unsupported"], "missed": judge["missed"],
                  "facts": {"score": judge["grounding"], "why": judge["grounding_why"]},
                  "brief": {"score": judge["brief"], "why": judge["brief_why"]},
                  "hook": {"score": judge["hook"], "why": judge["hook_why"]}},
    }


def latest_scout() -> dict | None:
    """The newest run that went through Scout, with the same options the Pick interrupt shows (nodes.pick_news)."""
    url = os.environ.get("AGENT_URL", "http://localhost:8123") + "/threads/search"
    body = json.dumps({"limit": 100, "sort_by": "created_at", "sort_order": "desc"}).encode()
    request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        threads = json.load(response)
    for thread in threads:
        if proposals := (thread.get("values") or {}).get("proposals"):
            return {"scoutedAt": thread["created_at"], "options": [
                {"number": n, "title": p["item"]["title"], "score": round(p["score"], 1),
                 "places": p["subject"]["places"], "reason": p["subject"]["reason"],
                 "published": p["item"]["published"], "link": p["item"]["link"]}
                for n, p in enumerate(proposals, start=1)]}
    return None


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    runs = [r for r in RUNS.glob("*/20*") if all((r / f).exists() for f in NEEDED)]
    reels = [export(r) for r in sorted(runs, key=lambda r: r.name, reverse=True)]
    (OUT / "reels.json").write_text(json.dumps(reels, ensure_ascii=False, indent=1))
    print(f"{len(reels)} reels -> {OUT}")
    try:
        scout = latest_scout()
    except OSError as error:
        scout = None
        print(f"agent server not reached ({error}): headlines left as they were")
    if scout:
        (OUT / "scout.json").write_text(json.dumps(scout, ensure_ascii=False, indent=1))
        print(f"{len(scout['options'])} headlines, scouted {scout['scoutedAt']}")
