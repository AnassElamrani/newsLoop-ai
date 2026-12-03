"""Scorecard: one row per reel the graph makes, kept in evals/scorecard.csv, so quality can be followed over time.

  evals/scorecard.html  the page to read and score, rebuilt after every run (see scorecard_page.py). To score:
                          uv run python -m storysmith_agent.scorecard
                        opens it in the browser; your me_* cells are dropdowns there, saved to the csv at once.
                        Click a reel to play its video next to the judge's reasons.
  evals/scorecard.csv   the storage: plain csv, one row per reel (no need to open it; git diffs stay readable)
  <reel dir>/report.md  everything about one reel, in sentences: the judge's reasons, unsupported claims, checks

Columns, left to right: which reel, your scores, the judge's scores, what code measured, then the long text
(flags, your notes, the idea) and what ran it.
  - secs / target: spoken length / the brief's length. sb_retry: the storyboard needed its retry (yes/no).
    text_cards: scenes that fell back to a text card. captions_untimed: beats without word timings (captions
    split evenly). captions_off: beats whose timings count other words than the script (usually numbers).
  - me_*: left empty, for you to fill after watching the reel (1-5). me_facts / me_brief / me_hook score the
    same things as the judge, without looking at its score first: when you and the judge agree on a column over
    15-20 reels, stop scoring it yourself; when you don't, fix that part of the judge's prompt.
  - judge_*: an LLM reads the brief, the research and the script and scores them 1-5 (text only, cheap)
  - measured by code: length, rewrites, what the storyboard check dropped, missing icons, caption timings

The csv only grows: a run adds a row, and never changes the cells of earlier rows. Columns you add by hand are
kept (after the known ones). Find a row by its run_id (= the reel's folder name).
"""

import csv
import os
import subprocess
from pathlib import Path

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from storysmith_agent.agents.storyboard import map_problems
from storysmith_agent.llm import llm
from storysmith_agent.models import Brief, Script

REPO = Path(__file__).resolve().parents[2]
CSV_PATH = REPO / "evals" / "scorecard.csv"
JUDGE_MODEL = os.environ.get("CRITIC_MODEL") or os.environ["OPENAI_MODEL"]

# Short values first, so they line up as a compact grid; the long free text (flags, notes, idea, paths) last.
COLUMNS = [
    "run_id", "style",
    "me_overall", "me_voice", "me_sync", "me_hook", "me_brief", "me_facts",
    "judge_hook", "judge_brief", "judge_facts",
    "secs", "target", "rewrites", "beats", "words",
    "labels_dropped", "text_cards", "places_missing", "sb_retry",
    "icons", "icons_missing", "captions_untimed", "captions_off",
    "flags", "me_notes", "idea",
    "llm", "tts", "judge_model", "commit", "reel_dir",
]
SEP = "; "      # between flags


# ---------- the judge ----------
class Judgement(BaseModel):
    unsupported: list[str] = Field(description="Every claim of the script (a fact, number, date, name, cause) that "
                                               "no line of the research supports, quoted from the script. Empty "
                                               "if all are supported")
    grounding: int = Field(description="1-5. 5: every claim is in the research. 4: one minor detail is not. 3: one "
                                       "important claim or a few details are not. 2: several important claims are "
                                       "not. 1: the script mostly says things the research does not")
    grounding_why: str = Field(description="One sentence")
    missed: list[str] = Field(description="What the user's idea asks that the script does not answer, the brief's "
                                          "key questions it does not answer, and the out-of-scope subtopics it "
                                          "talks about anyway. Empty if none")
    brief: int = Field(description="1-5. 5: answers what the user's idea asks, tells the brief's angle as "
                                   "one story, stays in scope. 3: the idea's main question is answered but thinly, "
                                   "or a key question is missed. 2: the brief or the script answers other questions "
                                   "than the idea asks, however well. 1: unrelated to the idea, or a generic "
                                   "overview")
    brief_why: str = Field(description="One sentence")
    hook: int = Field(description="1-5. 5: the first beat makes a viewer stop scrolling: a concrete surprise, "
                                  "image or contrast, said in its first sentence. 3: interesting but slow, or a "
                                  "plain statement of the topic. 2: vague or abstract, or leans on a vague "
                                  "rhetorical question ('what might it become?'). 1: a greeting, a definition or "
                                  "'today we look at'")
    hook_why: str = Field(description="One sentence")


JUDGE_PROMPT = """You evaluate the script of a short explainer reel, before anyone watches it.
You get the user's idea, the brief made from it, the research the script had to rely on, and the script (the
narration, beat by beat). Judge only what is written: you do not see the video or hear the voice.
The brief can misread the idea: score `brief` against what the idea's own words ask first, then the brief.
Be strict: a score of 5 means nothing to fix. Check every claim of the script against the research, one by one;
common knowledge (that Paris is in France) needs no source, anything a viewer could dispute does.
For a news reel (the brief's format is "news"), also check: a fact the research tags [claimed by X] or [unknown] that
the script states as a plain fact is unsupported; and `brief` is at most 3 when the script does not open on the latest
event with its date, or only recaps the event without explaining the subject behind it.
Write in English, whatever the language of the script."""

# CRITIC_MODEL when set: a model other than the writer's catches different mistakes
judge_llm = (ChatOpenAI(model=JUDGE_MODEL) if os.environ.get("CRITIC_MODEL") else llm).with_structured_output(Judgement)


def judge(brief: Brief, facts: str, script: Script) -> Judgement:
    return judge_llm.invoke([("system", JUDGE_PROMPT), ("user", (
        f"THE USER'S IDEA:\n{brief.original_idea}\n\nBRIEF:\n{brief.model_dump_json(indent=2)}\n\n"
        f"RESEARCH:\n{facts}\n\n"
        f"SCRIPT:\n{script.model_dump_json(indent=2)}"))])


# ---------- measured by code ----------
def storyboard_counts(log_path: Path) -> dict:
    """From storyboard_log.txt (written by the storyboard check): what it dropped, and whether its retry was kept."""
    log = log_path.read_text().splitlines() if log_path.exists() else []
    return {
        "labels_dropped": sum("dropped" in line for line in log),
        "text_cards": sum("-> text card" in line for line in log),
        "places_missing": len(map_problems(log)),
        "sb_retry": "yes" if log[:1] == ["(after one retry)"] else "no",
    }


def git_commit() -> str:
    """Short commit, with '+dirty' when there are uncommitted changes (then the commit alone doesn't say what ran)."""
    def git(*args):
        return subprocess.run(["git", *args], capture_output=True, text=True, cwd=REPO).stdout.strip()
    commit = git("rev-parse", "--short", "HEAD") or "?"
    return commit + ("+dirty" if git("status", "--porcelain", "--untracked-files=no") else "")


def flags(row: dict) -> list[str]:
    """What needs a look before this reel counts as good. Short, so the flags column stays readable."""
    found = []
    if row["secs"] > row["target"] * 1.2:
        found.append("too long")
    if row["places_missing"]:
        found.append("places missing")
    if row["captions_untimed"]:
        found.append("captions untimed")
    if row["icons_missing"]:
        found.append("icons missing")
    if row["judge_hook"] == "":
        found.append("judge failed")
    else:
        found += [f"{name} {row[f'judge_{key}']}/5" for key, name in
                  (("hook", "hook"), ("brief", "brief"), ("facts", "facts")) if row[f"judge_{key}"] <= 3]
    return found


def judge_scores(brief: Brief, facts: str, script: Script, out: Path) -> tuple[dict, Judgement | None]:
    """The judge's scores as columns (empty if it fails), its full answer saved as judge.json in the reel's folder."""
    try:
        j = judge(brief, facts, script)
    except Exception as e:
        print(f"  [scorecard] judge failed: {e}")
        return {"judge_hook": "", "judge_brief": "", "judge_facts": ""}, None
    (out / "judge.json").write_text(j.model_dump_json(indent=2))
    return {"judge_hook": j.hook, "judge_brief": j.brief, "judge_facts": j.grounding}, j


# ---------- the csv ----------
SCORE_COLUMNS = {"me_overall", "me_voice", "me_sync", "me_hook", "me_brief", "me_facts"}


def append(row: dict, path: Path | None = None) -> None:
    """Adds the row; earlier rows keep every cell, columns added by hand are kept. Then rebuilds the page."""
    path = path or CSV_PATH
    rows, old = read(path) if path.exists() else ([], [])
    header = COLUMNS + [c for c in old if c not in COLUMNS]
    header += [c for c in row if c not in header]
    write_csv(path, header, rows + [row])
    if path == CSV_PATH:
        from storysmith_agent.scorecard_page import write_page   # here: that module imports this one
        write_page()


def set_review(run_id: str, values: dict) -> None:
    """Your review of one reel, submitted from the page: me_* scores (1-5, or empty) and me_notes."""
    clean = {}
    for column, value in values.items():
        value = str(value or "").strip()
        if column in SCORE_COLUMNS:
            if value not in ("", "1", "2", "3", "4", "5"):
                raise ValueError(f"{column}: a score is 1 to 5, or empty")
        elif column == "me_notes":
            value = " ".join(value.split())[:2000]
        else:
            raise ValueError(f"{column} is not one of your columns")
        clean[column] = value
    rows, header = read(CSV_PATH)
    match = [r for r in rows if r.get("run_id") == run_id]
    if not match:
        raise ValueError(f"no reel {run_id}")
    match[0].update(clean)
    write_csv(CSV_PATH, header, rows)


def read(path: Path) -> tuple[list[dict], list[str]]:
    """(rows, header) of the csv. Spaces around values are stripped, so a csv aligned by an editor still reads."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f, skipinitialspace=True)
        header = [h.strip() for h in next(reader, [])]
        rows = [dict(zip(header, (v.strip() for v in line))) for line in reader if any(v.strip() for v in line)]
    return rows, header


def write_csv(path: Path, header: list[str], rows: list[dict]) -> None:
    """Plain csv: no padding, so Excel and Numbers read the numbers as numbers."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_report(row: dict, j: Judgement | None, out: Path) -> Path:
    """report.md in the reel's folder: the whole scorecard of one reel, in sentences."""
    def bullets(items):
        return [f"- {x}" for x in items] or ["- none"]

    lines = [f"# {row['idea']}", "",
             f"Run `{row['run_id']}` · style `{row['style']}` · video: `final.mp4` in this folder", ""]
    lines += ["## Flags", ""] + bullets(row["flags"].split(SEP) if row["flags"] else []) + [""]
    lines += ["## The judge (script only, scores 1-5)", ""]
    if j is None:
        lines += ["The judge failed on this run: see the run's log.", ""]
    else:
        lines += [f"**Hook {j.hook}/5.** {j.hook_why}", "",
                  f"**Brief {j.brief}/5.** {j.brief_why}", "", "Missed or out of scope:"] + bullets(j.missed)
        lines += ["", f"**Facts {j.grounding}/5.** {j.grounding_why}", "",
                  "Claims the research doesn't support:"] + bullets(j.unsupported) + [""]
    retry = ", after one retry" if row["sb_retry"] == "yes" else ""
    lines += ["## Checks", "",
              f"- Length: {row['secs']} s for a {row['target']} s target, {row['rewrites']} rewrite(s), "
              f"{row['beats']} beats, {row['words']} words",
              f"- Storyboard{retry}: {row['labels_dropped']} label(s) dropped, {row['text_cards']} scene(s) "
              f"fell back to a text card, {row['places_missing']} place(s) not on the map",
              f"- Icons: {row['icons'] - row['icons_missing']} of {row['icons']} found or drawn",
              f"- Captions: {row['captions_untimed']} beat(s) without word timings (split evenly), "
              f"{row['captions_off']} with a different word count (mapped by position, usually numbers)", "",
              "## Setup", "",
              f"Writer `{row['llm']}` · voice `{row['tts']}` · judge `{row['judge_model']}` · "
              f"commit `{row['commit']}`", ""]
    report = out / "report.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    return report


def print_summary(row: dict) -> None:
    print(f"\nSCORECARD : {row['run_id']}   hook {row['judge_hook']}  brief {row['judge_brief']}  "
          f"facts {row['judge_facts']}   {row['secs']} s / {row['target']} s")
    print("  ⚠ " + "\n  ⚠ ".join(row["flags"].split(SEP)) if row["flags"] else "  no flags")
    print(f"  -> {row['reel_dir']}/report.md")
    print("  -> to score it: uv run python -m storysmith_agent.scorecard")


if __name__ == "__main__":   # the page, with scoring on
    from storysmith_agent.scorecard_page import serve
    serve()
