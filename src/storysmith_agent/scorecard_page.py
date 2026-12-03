"""The scorecard as a web page: evals/scorecard.html, rebuilt from evals/scorecard.csv after every run.

  uv run python -m storysmith_agent.scorecard        opens it at http://127.0.0.1:8765, where you can score

Click a reel: its video, your review form (six 1-5 scores and notes, saved by "Submit review"), and the judge's
review, folded until you have scored so it doesn't sway you. Opened as a file (double-click), the page can't save:
open it through that command to review.
The server only listens on this computer, and only serves the page and files under output/.
"""

import json
import mimetypes
import re
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from storysmith_agent import scorecard

PAGE_PATH = scorecard.CSV_PATH.with_suffix(".html")
PORT = 8765
CHUNK = 4 * 1024 * 1024     # bytes of video sent per request

DESCRIPTIONS = {
    "run_id": "When the reel was made; also its folder name",
    "me_overall": "Your score: would you post it?",
    "me_voice": "Your score: does the voice sound natural?",
    "me_sync": "Your score: do visuals and captions land on the words?",
    "me_hook": "Your score for the hook. Score it before reading the judge's",
    "me_brief": "Your score: does it answer what you asked? Score it before reading the judge's",
    "me_facts": "Your score: are the claims right? Score it before reading the judge's",
    "me_notes": "Your notes: what to fix",
    "judge_hook": "LLM judge: does the first beat stop the scroll?",
    "judge_brief": "LLM judge: answers what the idea asks, then the brief (angle, key questions, scope)",
    "judge_facts": "LLM judge: is every claim backed by the research?",
    "secs": "Spoken length, seconds", "target": "The brief's length, seconds",
    "rewrites": "Times the script was sent back for being too long",
    "labels_dropped": "On-screen labels dropped by the storyboard check (not in the narration)",
    "text_cards": "Scenes that fell back to a plain text card",
    "places_missing": "Places the map does not know",
    "sb_retry": "Did the storyboard need its retry?",
    "icons": "Icons the storyboard asked for", "icons_missing": "Icons neither found nor drawn",
    "captions_untimed": "Beats without word timings: captions split evenly, may drift",
    "captions_off": "Beats whose timings count other words than the script (usually numbers)",
    "flags": "What needs a look", "commit": "Code version; +dirty = uncommitted changes",
}
LABELS = {"run_id": "run", "me_overall": "overall", "me_voice": "voice", "me_sync": "sync", "me_hook": "hook",
          "me_brief": "brief", "me_facts": "facts", "me_notes": "notes", "judge_hook": "hook",
          "judge_brief": "brief", "judge_facts": "facts", "labels_dropped": "labels dropped",
          "text_cards": "text cards", "places_missing": "places missing", "sb_retry": "storyboard retry",
          "icons_missing": "icons missing", "captions_untimed": "captions untimed", "captions_off": "captions off",
          "judge_model": "judge model", "reel_dir": "folder"}


def group(column: str) -> str:
    if column.startswith("me_"):
        return "you"
    if column.startswith("judge_") and column != "judge_model":
        return "judge"
    if column in ("run_id", "style", "idea", "flags"):
        return "reel"
    if column in ("llm", "tts", "judge_model", "commit", "reel_dir"):
        return "setup"
    return "checks"


def page_data() -> dict:
    rows, header = scorecard.read(scorecard.CSV_PATH) if scorecard.CSV_PATH.exists() else ([], scorecard.COLUMNS)
    details = {}
    for r in rows:
        judge = scorecard.REPO / r.get("reel_dir", "") / "judge.json"
        if r.get("reel_dir") and judge.exists():
            details[r["run_id"]] = json.loads(judge.read_text(encoding="utf-8"))
    order = {g: i for i, g in enumerate(("reel", "you", "judge", "checks", "setup"))}
    first = {c: i for i, c in enumerate(("run_id", "idea", "flags", "style"))}   # the text you read first
    header = sorted(header, key=lambda c: (order[group(c)], first.get(c, 99), header.index(c)))
    columns = [{"key": c, "label": LABELS.get(c, c), "group": group(c), "tip": DESCRIPTIONS.get(c, "")}
               for c in header]
    return {"columns": columns, "rows": rows, "details": details}


def write_page() -> Path:
    data = json.dumps(page_data(), ensure_ascii=False).replace("</", "<\\/")
    PAGE_PATH.write_text(TEMPLATE.replace("/*DATA*/null", data), encoding="utf-8")
    return PAGE_PATH


# ---------- the local server: serves the page and the reels' files, saves your scores ----------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code: int, body: bytes, kind: str = "text/plain; charset=utf-8", extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):   # the browser cancelled (normal for video)
                pass

    def do_GET(self):
        path = unquote(self.path.split("?")[0])
        if path in ("/", "/scorecard.html"):
            return self.send(200, write_page().read_bytes(), "text/html; charset=utf-8")
        file = (scorecard.REPO / path.lstrip("/")).resolve()
        allowed = scorecard.REPO / "output"
        if not file.is_relative_to(allowed) or not file.is_file():
            return self.send(404, b"not found")
        kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        if file.suffix in (".md", ".txt", ".json"):
            kind = "text/plain; charset=utf-8"
        size = file.stat().st_size
        match = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if match:   # a video needs ranges to seek (Safari won't play it without)
            start = int(match[1]) if match[1] else max(0, size - int(match[2] or 0))
            end = min(int(match[2]), size - 1) if match[1] and match[2] else size - 1
            end = min(end, start + CHUNK - 1)   # the browser asks for the next part as it plays
            with open(file, "rb") as f:
                f.seek(start)
                body = f.read(end - start + 1)
            return self.send(206, body, kind, {"Content-Range": f"bytes {start}-{end}/{size}",
                                               "Accept-Ranges": "bytes"})
        self.send(200, file.read_bytes(), kind, {"Accept-Ranges": "bytes"})

    do_HEAD = do_GET

    def do_POST(self):
        if self.path != "/api/review":
            return self.send(404, b"not found")
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            scorecard.set_review(body["run_id"], body["values"])
        except (ValueError, KeyError, AttributeError) as e:
            return self.send(400, str(e).encode())
        write_page()
        self.send(200, b"saved")


def serve() -> None:
    write_page()
    url = f"http://127.0.0.1:{PORT}/"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:   # port taken: most likely the scorecard is already running in another terminal
        print(f"Port {PORT} is busy (scorecard already running?): opening {url}")
        webbrowser.open(url)
        return
    print(f"Scorecard: {url}   (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Scorecard · storySmith</title>
<style>
  :root {
    --bg: #f7f7f5; --panel: #ffffff; --text: #1d1d1f; --muted: #6e6e73; --line: #e3e3e0;
    --reel: #e6f0e3; --you: #fff3cf; --judge: #dfeaf7; --checks: #ececec; --setup: #f1f1f1;
    --low-bg: #fde2e1; --low-text: #a1251b; --ok-bg: #e3f3e5; --ok-text: #1f6b2e; --accent: #2f6fde;
    --chip: #fff0e0; --chip-text: #8a4b08;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #161617; --panel: #1f1f21; --text: #ececec; --muted: #9a9aa0; --line: #333336;
      --reel: #23331f; --you: #3a3218; --judge: #1d2b3d; --checks: #2a2a2c; --setup: #252527;
      --low-bg: #4a1f1d; --low-text: #ffb4ab; --ok-bg: #1d3a24; --ok-text: #9fe0ae; --accent: #7aa7ff;
      --chip: #3d2a14; --chip-text: #ffc98a;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
         background: var(--bg); color: var(--text); }
  header { display: flex; flex-wrap: wrap; gap: 12px 24px; align-items: baseline; padding: 20px 24px 12px; }
  h1 { font-size: 20px; margin: 0; }
  .sub { color: var(--muted); }
  .bar { display: flex; gap: 12px; align-items: center; padding: 0 24px 12px; flex-wrap: wrap; }
  input[type=search] { padding: 7px 10px; border: 1px solid var(--line); border-radius: 8px; width: 280px;
                       background: var(--panel); color: var(--text); font: inherit; }
  label.toggle { color: var(--muted); user-select: none; }
  .mode { padding: 4px 10px; border-radius: 999px; font-size: 12px; background: var(--checks); color: var(--muted); }
  .mode.live { background: var(--ok-bg); color: var(--ok-text); }
  .wrap { overflow: auto; max-height: calc(100vh - 120px); margin: 0 24px 24px; background: var(--panel);
          border: 1px solid var(--line); border-radius: 10px; }
  table { border-collapse: separate; border-spacing: 0; min-width: 100%; }
  th, td { padding: 8px 14px; border-bottom: 1px solid var(--line); white-space: nowrap; text-align: center;
           vertical-align: top; }
  thead th { position: sticky; background: var(--panel); z-index: 2; font-weight: 600; }
  thead tr.groups th { top: 0; text-align: left; font-size: 11px; text-transform: uppercase; letter-spacing: .06em;
                       color: var(--muted); padding: 6px 14px; }
  thead tr.names th { top: 29px; cursor: pointer; }
  thead tr.names th:hover { color: var(--accent); }
  th.g-reel, td.g-reel { background-color: var(--reel); }
  th.g-you { background: var(--you); } th.g-judge { background: var(--judge); }
  th.g-checks { background: var(--checks); } th.g-setup { background: var(--setup); }
  td.first, th.first { position: sticky; left: 0; z-index: 1; text-align: left; }
  thead th.first { z-index: 3; }
  td.first { background: var(--panel); font-variant-numeric: tabular-nums; }
  td.long { white-space: normal; text-align: left; min-width: 240px; max-width: 340px; }
  td.num { font-variant-numeric: tabular-nums; }
  td.g-reel { background: none; }
  tbody tr.reel { cursor: pointer; }
  tbody tr.reel:hover td { background: color-mix(in srgb, var(--accent) 7%, var(--panel)); }
  tbody tr.reel.open td { background: color-mix(in srgb, var(--accent) 11%, var(--panel)); }
  .score { display: inline-block; min-width: 28px; padding: 2px 8px; border-radius: 6px; font-weight: 600; }
  .score.low { background: var(--low-bg); color: var(--low-text); }
  .score.good { background: var(--ok-bg); color: var(--ok-text); }
  .empty { color: var(--muted); }
  .chip { display: inline-block; margin: 1px 4px 1px 0; padding: 1px 8px; border-radius: 999px; font-size: 12px;
          background: var(--chip); color: var(--chip-text); white-space: nowrap; }
  tr.detail td { white-space: normal; text-align: left; background: var(--bg); padding: 0; }
  .detail-inner { position: sticky; left: 0; display: grid; grid-template-columns: 300px 340px minmax(0, 560px);
                  gap: 28px; padding: 18px 20px 22px; max-width: calc(100vw - 70px); }
  .todo { color: var(--chip-text); font-size: 10px; vertical-align: 2px; }
  form.review { display: flex; flex-direction: column; gap: 10px; }
  .q { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .qlabel { font-weight: 600; }
  .qlabel small { display: block; font-weight: 400; color: var(--muted); font-size: 12px; }
  .seg { display: flex; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; flex: none; }
  .seg label { position: relative; }
  .seg input { position: absolute; opacity: 0; pointer-events: none; }
  .seg span { display: block; width: 34px; padding: 5px 0; text-align: center; cursor: pointer;
              border-left: 1px solid var(--line); font-variant-numeric: tabular-nums; }
  .seg label:first-child span { border-left: none; }
  .seg span:hover { background: color-mix(in srgb, var(--accent) 10%, transparent); }
  .seg input:checked + span { background: var(--accent); color: #fff; font-weight: 600; }
  .seg .s1 input:checked + span, .seg .s2 input:checked + span, .seg .s3 input:checked + span { background: var(--low-text); }
  .seg input:focus-visible + span { outline: 2px solid var(--accent); outline-offset: -2px; }
  .seg input:disabled + span { cursor: default; opacity: .6; }
  form.review textarea { font: inherit; color: var(--text); background: var(--panel); border: 1px solid var(--line);
                         border-radius: 8px; padding: 8px 10px; resize: vertical; }
  .actions { display: flex; align-items: center; gap: 12px; }
  button { font: inherit; font-weight: 600; padding: 8px 18px; border-radius: 8px; border: none; cursor: pointer;
           background: var(--accent); color: #fff; }
  button:disabled { opacity: .45; cursor: default; }
  .status { color: var(--muted); }
  .status.ok { color: var(--ok-text); font-weight: 600; }
  .status.error { color: var(--low-text); }
  details.judge summary { cursor: pointer; font-weight: 600; margin-bottom: 10px; }
  code { font-size: 12px; }
  video { width: 100%; max-height: 560px; border-radius: 8px; background: #000; }
  .detail-inner h3 { margin: 0 0 4px; font-size: 14px; }
  .detail-inner p { margin: 0 0 12px; }
  .detail-inner ul { margin: 2px 0 14px; padding-left: 18px; }
  .detail-inner a { color: var(--accent); }
  .novideo { color: var(--muted); padding: 40px 0; }
  @media (max-width: 1100px) { .detail-inner { grid-template-columns: 300px minmax(0, 1fr); }
                               details.judge { grid-column: 1 / -1; } }
</style>
</head>
<body>
<header>
  <h1>Scorecard</h1>
  <span class="sub" id="count"></span>
  <span class="mode" id="mode"></span>
</header>
<div class="bar">
  <input type="search" id="filter" placeholder="Filter: idea, style, flag…">
  <label class="toggle"><input type="checkbox" id="setup"> show setup columns</label>
  <span class="sub">Click a reel to watch and review it · click a column name to sort</span>
</div>
<div class="wrap"><table id="t"></table></div>
<script>
const DATA = /*DATA*/null;
const LIVE = location.protocol.startsWith("http");
const LONG = new Set(["flags", "me_notes", "idea", "reel_dir"]);
const GROUP_NAMES = {reel: "reel", you: "your scores (1-5)", judge: "judge (1-5)", checks: "checks", setup: "setup"};
let sortKey = "run_id", sortDir = -1, openRun = decodeURIComponent(location.hash.slice(1)) || null;

const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const isScore = c => (c.group === "you" || c.group === "judge") && c.key !== "me_notes";
const base = LIVE ? "/" : "../";

function scoreHTML(v) {
  if (v === "" || v == null) return '<span class="empty">·</span>';
  const n = Number(v);
  return `<span class="score ${n <= 3 ? "low" : n >= 4 ? "good" : ""}">${esc(v)}</span>`;
}

const QUESTIONS = [
  ["me_overall", "Overall", "Would you post it?"],
  ["me_voice", "Voice", "Does it sound natural?"],
  ["me_sync", "Sync", "Do visuals and captions land on the words?"],
  ["me_hook", "Hook", "Does the first beat stop the scroll?"],
  ["me_brief", "Brief", "Does it answer what you asked?"],
  ["me_facts", "Facts", "Are the claims right?"],
];
const drafts = {};   // what you typed but haven't submitted, by run: survives re-rendering the table
const reviewed = row => QUESTIONS.some(([k]) => row[k] !== "" && row[k] != null) || !!row.me_notes;

function cellHTML(col, row) {
  const v = row[col.key] ?? "";
  if (col.key === "run_id") {
    const when = v.length >= 15 ? `${v.slice(5, 10)} ${v.slice(11, 13)}:${v.slice(13, 15)}` : v;
    return esc(when) + (reviewed(row) ? "" : ' <span class="todo" title="not reviewed yet">●</span>');
  }
  if (isScore(col)) return scoreHTML(v);
  if (col.key === "flags") return v ? v.split("; ").map(f => `<span class="chip">${esc(f)}</span>`).join("") : '<span class="empty">none</span>';
  return v === "" ? '<span class="empty">·</span>' : esc(v);
}

function reviewHTML(row) {
  const d = drafts[row.run_id] || {};
  const val = k => (k in d ? d[k] : row[k]) ?? "";
  const qs = QUESTIONS.map(([k, name, hint]) => `
      <div class="q"><div class="qlabel">${name}<small>${hint}</small></div><div class="seg">` +
      [1, 2, 3, 4, 5].map(n => `<label class="s${n}"><input type="radio" name="${k}" value="${n}"${String(val(k)) === String(n) ? " checked" : ""}${LIVE ? "" : " disabled"}><span>${n}</span></label>`).join("") +
      `</div></div>`).join("");
  return `<form class="review" data-run="${esc(row.run_id)}">
      <h3>Your review</h3>${qs}
      <textarea name="me_notes" rows="4" placeholder="Notes: what to fix…"${LIVE ? "" : " disabled"}>${esc(val("me_notes"))}</textarea>
      <div class="actions"><button type="submit"${LIVE ? "" : " disabled"}>Submit review</button><span class="status"></span></div>
      ${LIVE ? "" : '<p class="sub">This page was opened as a file, so it can\'t save. Run <code>uv run python -m storysmith_agent.scorecard</code> and review there.</p>'}
    </form>`;
}

function detailHTML(row, span) {
  const d = DATA.details[row.run_id];
  const dir = row.reel_dir || "";
  const list = xs => xs && xs.length ? "<ul>" + xs.map(x => `<li>${esc(x)}</li>`).join("") + "</ul>" : "<p class='empty'>none</p>";
  const judge = d ? `
      <h3>Hook ${scoreHTML(d.hook)}</h3><p>${esc(d.hook_why)}</p>
      <h3>Brief ${scoreHTML(d.brief)}</h3><p>${esc(d.brief_why)}</p>
      <div class="sub">Missed or out of scope</div>${list(d.missed)}
      <h3>Facts ${scoreHTML(d.grounding)}</h3><p>${esc(d.grounding_why)}</p>
      <div class="sub">Claims the research doesn't support</div>${list(d.unsupported)}`
    : "<p class='empty'>No judge answer for this reel.</p>";
  const video = dir ? `<video controls preload="metadata" src="${base}${esc(dir)}/final.mp4"></video>` : "";
  const done = reviewed(row);
  return `<tr class="detail"><td colspan="${span}"><div class="detail-inner">
      <div>${video || '<div class="novideo">No video folder.</div>'}
        <p class="sub" style="margin-top:8px">${esc(row.idea)}<br>
        <a href="${base}${esc(dir)}/report.md" target="_blank">report.md</a> ·
        <a href="${base}${esc(dir)}/script.json" target="_blank">script</a> ·
        <a href="${base}${esc(dir)}/facts.md" target="_blank">research</a></p></div>
      ${reviewHTML(row)}
      <details class="judge"${done ? " open" : ""}><summary>The judge's review${done ? "" : " <span class='sub'>(open it after scoring, so your scores stay your own)</span>"}</summary>${judge}</details>
    </div></td></tr>`;
}

function render() {
  const showSetup = document.getElementById("setup").checked;
  const cols = DATA.columns.filter(c => showSetup || c.group !== "setup");
  const q = document.getElementById("filter").value.toLowerCase();
  const rows = DATA.rows.filter(r => !q || Object.values(r).join(" ").toLowerCase().includes(q));
  rows.sort((a, b) => {
    const x = a[sortKey] ?? "", y = b[sortKey] ?? "";
    const nx = Number(x), ny = Number(y);
    const cmp = x !== "" && y !== "" && !isNaN(nx) && !isNaN(ny) ? nx - ny : String(x).localeCompare(String(y));
    return cmp * sortDir;
  });
  let groups = "", i = 0;
  while (i < cols.length) {
    let j = i; while (j < cols.length && cols[j].group === cols[i].group) j++;
    groups += `<th colspan="${j - i}" class="g-${cols[i].group}${i === 0 ? " first" : ""}">${GROUP_NAMES[cols[i].group]}</th>`;
    i = j;
  }
  const names = cols.map((c, k) => `<th class="g-${c.group}${k === 0 ? " first" : ""}" data-key="${c.key}" title="${esc(c.tip)}">` +
      `${esc(c.label)}${c.key === sortKey ? (sortDir > 0 ? " ▲" : " ▼") : ""}</th>`).join("");
  const body = rows.map(r => {
    const tds = cols.map((c, k) => `<td class="${k === 0 ? "first " : ""}${LONG.has(c.key) ? "long " : ""}num">${cellHTML(c, r)}</td>`).join("");
    const open = r.run_id === openRun;
    return `<tr class="reel${open ? " open" : ""}" data-run="${esc(r.run_id)}">${tds}</tr>` + (open ? detailHTML(r, cols.length) : "");
  }).join("");
  document.getElementById("t").innerHTML =
    `<thead><tr class="groups">${groups}</tr><tr class="names">${names}</tr></thead><tbody>${body}</tbody>`;
  const todo = DATA.rows.filter(r => !reviewed(r)).length;
  document.getElementById("count").textContent =
    `${DATA.rows.length} reel${DATA.rows.length === 1 ? "" : "s"}` + (todo ? ` · ${todo} to review ●` : " · all reviewed");
}

async function submitReview(form) {
  const run = form.dataset.run, status = form.querySelector(".status");
  const values = {};
  for (const [k] of QUESTIONS) values[k] = form.querySelector(`input[name=${k}]:checked`)?.value ?? "";
  values.me_notes = form.querySelector("textarea").value;
  status.textContent = "Saving…"; status.className = "status";
  try {
    const res = await fetch("/api/review", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({run_id: run, values})});
    if (!res.ok) throw new Error(await res.text());
  } catch (err) {
    status.textContent = "Not saved: " + (err.message || "is the scorecard command still running?");
    status.className = "status error";
    return;
  }
  Object.assign(DATA.rows.find(r => r.run_id === run), values);
  delete drafts[run];
  render();
  const again = document.querySelector(`form.review[data-run="${CSS.escape(run)}"] .status`);
  if (again) { again.textContent = "Saved ✓"; again.className = "status ok"; }
}

const mode = document.getElementById("mode");
mode.textContent = LIVE ? "reviewing on: click a reel, score it, submit" : "read-only: run  uv run python -m storysmith_agent.scorecard  to review";
mode.classList.toggle("live", LIVE);
document.getElementById("filter").addEventListener("input", render);
document.getElementById("setup").addEventListener("change", render);
document.getElementById("t").addEventListener("click", e => {
  const th = e.target.closest("thead tr.names th");
  if (th) { const k = th.dataset.key; sortDir = k === sortKey ? -sortDir : -1; sortKey = k; return render(); }
  if (e.target.closest("select, input, a, video, tr.detail")) return;
  const tr = e.target.closest("tr.reel");
  if (tr) {
    openRun = tr.dataset.run === openRun ? null : tr.dataset.run;
    history.replaceState(null, "", openRun ? "#" + encodeURIComponent(openRun) : location.pathname);
    render();
  }
});
const t = document.getElementById("t");
t.addEventListener("input", e => {
  const form = e.target.closest("form.review");
  if (form) (drafts[form.dataset.run] ??= {})[e.target.name] = e.target.value;
});
t.addEventListener("submit", e => { e.preventDefault(); submitReview(e.target); });
render();
</script>
</body>
</html>
"""
