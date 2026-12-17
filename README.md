<div align="center">

# newsLoop AI

**An AI agent that turns a news topic into a short, narrated map-explainer reel.**

Give it an idea. It researches the facts, writes the script, records the voice, plans every scene,<br>
draws the maps and gives you a finished vertical video.

![Python 3.12](https://img.shields.io/badge/Python-3.12-2C5AD6)
![LangGraph](https://img.shields.io/badge/LangGraph-agent-2C5AD6)
![OpenAI](https://img.shields.io/badge/OpenAI-LLM%20%2B%20voice-2C5AD6)
![Skia](https://img.shields.io/badge/Skia-renderer-2C5AD6)

<img src="assets/demo.gif" alt="Three sample scenes: oil flowing from Saudi Arabia to China on a globe, the 14 km between Morocco and Spain, and a cause and effect card" width="850">

<sub>Three sample scenes in the <code>graphite</code> theme, drawn by the real renderer.</sub>

</div>

## What you get

- **A finished reel**: 1080 × 1920, 30 fps, with voice-over and captions timed to each spoken word.
- **Maps drawn by code, not by an image model**: real borders, cities, rivers and flags on a moving globe.
- **Facts with their sources**: research uses web search, and each fact is saved with its date and link.
- **A quality check on every reel**: a second LLM scores the script, and code checks the length, captions and icons.
- **Everything saved**: the brief, facts, script, storyboard, audio and report of each run stay in one folder.

## How it works

```mermaid
flowchart LR
    S([No idea]) --> Scout --> Pick{{"Pick<br>(you choose)"}} --> Brief
    I([Your idea]) --> Brief
    Brief --> Research --> Script --> Voice[Voice-over]
    Voice -- too long --> Script
    Voice --> Storyboard --> Icons --> Render --> Scorecard --> Publish
```

| Step | What it does | Uses an LLM |
|---|---|:---:|
| **Scout** | Reads today's world news and ranks the best stories | ✓ |
| **Pick** | Pauses the run, so you choose one | |
| **Brief** | Sets the angle, the key questions and the length | ✓ |
| **Research** | Searches the web and writes down facts with sources | ✓ |
| **Script** | Writes the narration, beat by beat | ✓ |
| **Voice-over** | Records it and times every word; sends it back if it's too long | speech models |
| **Storyboard** | Chooses what each beat shows: a map, a chart, a quote, a timeline… | ✓ |
| **Icons** | Finds the icons it needs, and draws the missing ones | ✓ |
| **Render** | Draws every frame with Skia and encodes the video with ffmpeg | |
| **Scorecard** | Scores the reel and flags what needs a look | ✓ |
| **Publish** | Uploads the video to Cloudflare R2 | |

The LLM never draws a map. It only says *what* to show, and code checks that plan before drawing it: for example, a
label that isn't in the narration is dropped.

## Quick start

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and an [OpenAI API key](https://platform.openai.com/api-keys).
ffmpeg comes with the Python packages.

**1. Install**

```bash
git clone https://github.com/AnassElamrani/newsLoop-ai.git
cd newsLoop-ai
uv sync
```

On Linux, Skia and the fonts also need:
`apt-get install libgl1 libegl1 libfontconfig1 fontconfig fonts-urw-base35 fonts-dejavu-core`

**2. Add your settings**

```bash
cp .env.example .env
```

Then open `.env` and fill in `OPENAI_API_KEY` and `OPENAI_MODEL`. The rest has defaults or is optional.

**3. Make a reel**

```bash
uv run langgraph dev
```

This opens LangGraph Studio, where you start a run with:

| Field | Value |
|---|---|
| `idea` | What the reel is about. Leave it empty to choose from today's news |
| `style` | Optional. `map` is the only one today |
| `theme` | Optional. One of the five themes below |

Or run it from Python, with an idea:

```bash
uv run python -c "from storysmith_agent.graph import run; run('Why is the Strait of Hormuz so important?')"
```

Your video is in `output/graph/<idea>/<run_id>/final.mp4`.

> [!WARNING]
> **Each run costs money** on your OpenAI account: LLM calls, web search, speech and Whisper.

> [!NOTE]
> **Publish only works with my storage for now**, so your run will end with an error at that last step. Your video is
> already saved by then.

## Themes

<img src="assets/themes.png" alt="The same map scene in the newsloop, atlas, midnight, crimson and graphite themes" width="850">

From left to right: `newsloop` (default), `atlas`, `midnight`, `crimson`, `graphite`. A theme is one small text file of
colors in [`themes/`](src/storysmith_agent/themes), so adding your own needs no code.

## See the visuals without paying

The gallery draws a sample of every visual with no API calls. The settings in `.env` must exist, but they aren't used.

```bash
uv run python scripts/visual_gallery.py --theme midnight
```

Then open `output/gallery/index.html`.

## Find your way in the code

| To change | Open |
|---|---|
| The order of the steps | [`graph.py`](src/storysmith_agent/graph.py) |
| What an agent is told | [`agents/`](src/storysmith_agent/agents) |
| The rules on content and looks | [`style_guide.md`](src/storysmith_agent/style_guide.md) |
| The colors | [`themes/`](src/storysmith_agent/themes) |
| How cards and maps are drawn | [`render/`](src/storysmith_agent/render) |

[`CLAUDE.md`](CLAUDE.md) has the full map, for people and for coding agents. The Python package is named
`storysmith_agent`: StorySmith is newsLoop's internal name.

## Known limits

- AI can get facts wrong. **Check the sources in `facts.md` before you publish a reel.**
- Render one reel at a time per process: two at once can mix their theme colors.
- Scout reads one feed today, BBC World.
- There are no automated tests yet.

## Contributing

Issues and pull requests are welcome. For a change to the visuals, add a picture from the gallery in a light and a
dark theme.

This repo is published from a larger private one. I apply accepted pull requests there, then publish them here: you stay
the author of your commit, but GitHub shows the pull request as closed, not merged.

## Credits

- Borders, cities, rivers and regions: [Natural Earth](https://www.naturalearthdata.com/) (public domain)
- Place data: [GeoNames](https://www.geonames.org/) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)),
  filtered and converted
- Flags: [flag-icons](https://github.com/lipis/flag-icons) (MIT)
- Font: [Outfit](https://github.com/Outfitio/Outfit-Fonts) (SIL Open Font License)

## License

[MIT](LICENSE). The map data, flags and font keep their own licenses, listed in [Credits](#credits).
