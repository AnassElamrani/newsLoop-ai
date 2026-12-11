from pydantic import BaseModel, Field

from storysmith_agent.models import Brief, NewsItem, Proposal, Script, Storyboard, StyleName, ThemeName


class ReelInput(BaseModel):
    """What a run is started with: the form of a front end (and of Studio). Everything else is made by the graph.
    The allowed styles and themes are listed in the graph's input schema; GET /themes and /styles describe them."""
    idea: str = Field("", description="What the reel is about. Empty: Scout proposes today's news to pick from")
    style: StyleName | None = Field(None, description="The reel's style; empty: the brief picks one")
    theme: ThemeName | None = Field(None, description="The color theme; empty: the style's own theme")


class ReelState(BaseModel):
    idea: str = ""                    # what the reel is about: typed by you, or set by Pick from the chosen news
    proposals: list[Proposal] = []    # set by Scout: the ranked news items to choose from
    news: NewsItem | None = None      # set by Pick: the news item the reel is about
    style: StyleName | None = None    # force a style from styles/ (otherwise the brief picks one)
    theme: ThemeName | None = None    # force a color theme from themes/ (otherwise the style's own)
    run_id: str | None = None         # set by Brief: this run's folder, output/graph/<idea>/<run_id>/
    brief: Brief | None = None
    facts: str | None = None
    script: Script | None = None
    narration: str | None = None      # path to narration.wav
    total_s: float | None = None      # real spoken length, measured from the audio
    feedback: str | None = None       # set by Voice-over when the script is too long
    rewrites: int = 0                 # how many times Voice-over sent the script back
    storyboard: Storyboard | None = None
    icons: dict[str, str] = {}        # set by Icons: {thing named in the storyboard: icon file in data/icons/}
    video: str | None = None          # path to final.mp4
    video_url: str | None = None
    flags: list[str] = []             # set by Scorecard: what needs a look before this reel counts as good
