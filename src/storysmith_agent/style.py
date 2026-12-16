"""Reads the style rules: style_guide.md (the base, for every reel) plus one style preset from styles/<name>.md,
and the color themes from themes/<name>.md.

A preset has two parts:
- settings at the top, between "---" lines ("key: value"), read by the code: colors, font, voice...
- rules tagged like the guide ([storyboard], [writer], [renderer], [voice]), added to the base rules.
A theme is only colors (plus glow and paper grain): the same palette for the map, the cards and the captions. A
style names its default theme (`theme: newsloop`); a run can pick another one.
Files are read on every call, so an edit applies to the next run without a restart.
"""

import re
from pathlib import Path

GUIDE = Path(__file__).parent / "style_guide.md"
STYLES = Path(__file__).parent / "styles"
THEMES = Path(__file__).parent / "themes"
DEFAULT = "map"
DEFAULT_THEME = "newsloop"   # the website's look


def names() -> list[str]:
    """The available styles, default first: ["map", ...]."""
    found = sorted(p.stem for p in STYLES.glob("*.md"))
    return [DEFAULT] + [n for n in found if n != DEFAULT]


def _split(name: str, folder: Path = STYLES, default: str = DEFAULT) -> tuple[dict[str, str], str]:
    """(settings, body) of <folder>/<name>.md; an unknown name falls back to the default."""
    path = folder / f"{name}.md"
    if not path.exists():
        path = folder / f"{default}.md"
    text = path.read_text()
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        return {}, text
    settings = {}
    for line in m.group(1).splitlines():
        if line.lstrip().startswith("#"):          # a comment
            continue
        key, sep, value = line.partition(":")
        if sep and key.strip():
            settings[key.strip()] = value.strip()
    return settings, m.group(2)


def settings(name: str = DEFAULT) -> dict[str, str]:
    """The preset's settings, e.g. settings("map")["voice"]."""
    return _split(name)[0]


def theme_names() -> list[str]:
    """The available color themes, default first: ["newsloop", ...]."""
    found = sorted(p.stem for p in THEMES.glob("*.md"))
    return [DEFAULT_THEME] + [n for n in found if n != DEFAULT_THEME]


def theme_settings(name: str = DEFAULT_THEME) -> dict[str, str]:
    """A theme's colors, e.g. theme_settings("atlas")["accent"]."""
    return _split(name, THEMES, DEFAULT_THEME)[0]


def theme_of(style_name: str = DEFAULT, chosen: str | None = None) -> str:
    """The theme a reel is drawn with: the one chosen for the run, else the style's own, else the default."""
    if chosen in theme_names():
        return chosen
    own = settings(style_name).get("theme", DEFAULT_THEME)
    return own if own in theme_names() else DEFAULT_THEME


def menu() -> str:
    """One line per style with its description, for the brief agent to choose from."""
    return "\n".join(f'- "{n}": {settings(n).get("description", "")}' for n in names())


def _tagged(text: str, tag: str) -> list[str]:
    found = []
    for line in text.splitlines():
        m = re.match(rf"\s*-\s*\[{tag}\]\s+([^/\s].+)", line)   # not the "[storyboard] / [writer]" legend line
        if m:
            found.append(m.group(1).strip())
    return found


def rules(tag: str, name: str = DEFAULT) -> list[str]:
    """Every rule tagged [tag]: the base guide's, then the style's own, e.g. rules("storyboard", "map")."""
    return _tagged(GUIDE.read_text(), tag) + _tagged(_split(name)[1], tag)


def prompt_section(tag: str, name: str = DEFAULT) -> str:
    """The rules for one agent, ready to paste at the end of its system prompt (empty when there are none)."""
    found = rules(tag, name)
    if not found:
        return ""
    return "\n\nStyle rules (always follow them):\n" + "\n".join(f"- {r}" for r in found)
