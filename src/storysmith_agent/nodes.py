from storysmith_agent.state import ReelState
from storysmith_agent.agents.brief import execute_brief
from storysmith_agent.agents.writer import execute_writer
from storysmith_agent.agents.research import execute_research
from storysmith_agent.agents.storyboard import execute_storyboard
from storysmith_agent.agents.icons import execute_icons
from storysmith_agent.agents.scout import execute_scout
import json
import math
import os
import re
from datetime import datetime
from pathlib import Path

from langgraph.types import interrupt

from storysmith_agent import scorecard
from storysmith_agent.production import caption_report, concat_audio, voice_over, word_count
from storysmith_agent.render import render_reel
from storysmith_agent.r2Service import upload_reel

MAX_SECONDS = 120
MAX_REWRITES = 2       # the writer often under-cuts on its first rewrite
TARGET_SLACK = 1.2      # a script may run up to 20% over the brief's duration_s before it is sent back
OUTPUT = Path(__file__).resolve().parents[2] / "output" / "graph"   # agent/output/graph, wherever the server starts


def slug(text: str) -> str:
    """Folder name from the idea: "How do volcanoes erupt?" -> "how-do-volcanoes-erupt"."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50]


def run_dir(idea: str, run_id: str) -> Path:
    """output/graph/<idea>/<run_id>/: every step of one run saves what it made here, so each run stays inspectable
    (its scorecard row points here) and a rerun of the same idea doesn't overwrite it."""
    out = OUTPUT / slug(idea) / run_id
    out.mkdir(parents=True, exist_ok=True)
    return out


def out_dir(state: ReelState) -> Path:
    return run_dir(state.idea, state.run_id)


def audio_dir(state: ReelState) -> Path:
    """output/graph/<idea>/audio/: shared by every run of the idea, so a rerun doesn't pay for the same clips twice."""
    return OUTPUT / slug(state.idea) / "audio"


def find_news(state: ReelState) -> dict:
    """Scout: today's news, scored and ranked, for you to choose from in Pick."""
    return {"proposals": execute_scout()}


def pick_news(state: ReelState) -> dict:
    """Pick: pauses the run and shows you the proposals; resume with the number of the one to make a reel about.

    The node runs again from the top on resume, so nothing before `interrupt` may be costly or have side effects.
    """
    options = [{"number": n, "title": p.item.title, "score": round(p.score, 1), "places": p.subject.places,
                "reason": p.subject.reason, "published": p.item.published.isoformat(), "link": p.item.link}
               for n, p in enumerate(state.proposals, start=1)]
    question = f"Which news should the reel be about? Answer with a number from 1 to {len(options)}."
    while True:
        answer = interrupt({"question": question, "options": options})
        if str(answer).strip().isdigit() and 1 <= int(answer) <= len(options):
            break
        question = f"{answer!r} is not a number from 1 to {len(options)}. Which news should the reel be about?"
    chosen = state.proposals[int(answer) - 1].item
    return {"news": chosen, "idea": chosen.title}


def start_with(state: ReelState) -> str:
    """No idea given -> Scout finds today's news for you to pick from. An idea -> straight to Brief."""
    return "Brief" if state.idea.strip() else "Scout"


def make_brief(state: ReelState) -> dict:
    if not state.idea.strip():
        raise ValueError("Brief got no idea. When the run pauses at Pick, answer with a number through the "
                         "interrupt's Resume (not by editing the state), or start the run with an idea.")
    run_id = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    # a news item picked from Scout is news by definition; a typed idea: Brief decides from its wording
    brief = execute_brief(state.idea, state.style, forced_format="news" if state.news else None)
    (run_dir(state.idea, run_id) / "brief.json").write_text(brief.model_dump_json(indent=2))
    return {"brief": brief, "run_id": run_id}


def make_research(state: ReelState) -> dict:
    facts = execute_research(state.brief)
    (out_dir(state) / "facts.md").write_text(facts)
    return {"facts": facts}


def write_script(state: ReelState) -> dict:
    script = execute_writer(state.brief, state.facts, state.feedback)
    (out_dir(state) / "script.json").write_text(script.model_dump_json(indent=2))
    return {"script": script}


def record_voice(state: ReelState) -> dict:
    """Records the script (TTS + Whisper), measures it, and asks for a rewrite if it is too long: longer than the
    brief's target (with some slack), or than the hard limit."""
    out = out_dir(state)
    voice = voice_over(state.script, audio_dir(state), state.brief.style)
    total = sum(seconds for _, seconds, _ in voice.values())
    target = min(MAX_SECONDS, state.brief.duration_s * TARGET_SLACK)
    out_of_rewrites = state.rewrites >= MAX_REWRITES

    if total <= target or (out_of_rewrites and total <= MAX_SECONDS):
        if total > target:
            print(f"WARNING: narration is {total:.0f} s, over the brief's {state.brief.duration_s} s target")
        clips = [(voice[b.id][0], voice[b.id][1]) for b in state.script.beats]
        narration = concat_audio(clips, out / "narration.wav")
        return {"narration": str(narration), "total_s": total, "feedback": None}

    if out_of_rewrites:
        raise RuntimeError(f"Narration is {total:.1f} s, over the {MAX_SECONDS} s limit.")
    # an absolute budget from how fast THIS voice really speaks (a slow documentary voice says far fewer words per
    # second), and the script itself: the writer shortens it, instead of writing a new one blind
    words = word_count(state.script)
    budget = math.floor(words * state.brief.duration_s / total * 0.95)
    feedback = (f"Spoken aloud, your script lasts {total:.0f} seconds; the brief asks for {state.brief.duration_s}. "
                f"It has {words} words: shorten it to AT MOST {budget} words in total (this voice says about "
                f"{words / total:.1f} words per second). Keep the same story, angle and beats where you can: drop "
                f"the least important beat or detail rather than squeezing every sentence. Count the words before "
                f"answering.\n\nYour script:\n{state.script.model_dump_json(indent=2)}")
    return {"total_s": total, "feedback": feedback, "rewrites": state.rewrites + 1}


def after_voice(state: ReelState) -> str:
    """Too long -> back to Script. Fits -> on to Storyboard."""
    return "Script" if state.feedback else "Storyboard"


def make_storyboard(state: ReelState) -> dict:
    storyboard = execute_storyboard(state.script, state.brief.style, out_dir(state) / "storyboard_log.txt")
    (out_dir(state) / "storyboard.json").write_text(storyboard.model_dump_json(indent=2))
    return {"storyboard": storyboard}


def make_icons(state: ReelState) -> dict:
    """Finds each icon of the storyboard in the library, drawing the missing ones (they are kept for later reels)."""
    found = execute_icons(state.storyboard)
    (out_dir(state) / "icons.json").write_text(json.dumps(found, indent=2))
    return {"icons": found}


def make_video(state: ReelState) -> dict:
    """Draws the reel. Gets the clips and word timings again from voice_over: they are cached, so this is free."""
    out = out_dir(state)
    voice = voice_over(state.script, audio_dir(state), state.brief.style)
    video = render_reel(state.storyboard, voice, state.script.title, Path(state.narration), out, state.brief.style,
                        state.theme)
    return {"video": str(video)}
    

def make_scorecard(state: ReelState) -> dict:
    """Scores the reel (code checks + an LLM judge of the script) and appends its row to evals/scorecard.csv."""
    out = out_dir(state)
    wanted = {ic.thing for sc in state.storyboard.scenes if sc.visual.kind == "map" for ic in sc.visual.icons}
    fallbacks, mismatches = caption_report(state.script, audio_dir(state), state.brief.style)
    judge_cols, judgement = scorecard.judge_scores(state.brief, state.facts, state.script, out)
    row = {
        "run_id": state.run_id, "idea": state.idea, "style": state.brief.style,
        **judge_cols,
        "secs": round(state.total_s, 1), "target": state.brief.duration_s, "rewrites": state.rewrites,
        "beats": len(state.script.beats), "words": word_count(state.script),
        **scorecard.storyboard_counts(out / "storyboard_log.txt"),
        "icons": len(wanted), "icons_missing": len(wanted - set(state.icons)),
        "captions_untimed": fallbacks, "captions_off": mismatches,
        "llm": os.environ["OPENAI_MODEL"],
        "tts": f"{os.environ.get('TTS_MODEL', '')}/{os.environ.get('TTS_VOICE', '')}",
        "judge_model": scorecard.JUDGE_MODEL, "commit": scorecard.git_commit(), "reel_dir": str(out),
    }
    found = scorecard.flags(row)
    row["flags"] = scorecard.SEP.join(found)
    (out / "scorecard.json").write_text(json.dumps(row, indent=2, ensure_ascii=False))
    scorecard.write_report(row, judgement, out)
    scorecard.append(row)
    scorecard.print_summary(row)
    return {"flags": found}

def publish_reel(state: ReelState) -> dict:
    """Uploads the rendered reel to R2 and returns its public URL."""
    return {"video_url": upload_reel(state.video)}