"""Reads the style rules: style_guide.md (the base, for every reel) plus one style preset from styles/<name>.md.

A preset has two parts:
- settings at the top, between "---" lines ("key: value"), read by the code: colors, font, voice...
- rules tagged like the guide ([storyboard], [writer], [renderer], [voice]), added to the base rules.
Files are read on every call, so an edit applies to the next run without a restart.
"""

import re
from pathlib import Path

GUIDE = Path(__file__).parent / "style_guide.md"
STYLES = Path(__file__).parent / "styles"
DEFAULT = "map"


def names() -> list[str]:
    """The available styles, default first: ["map", ...]."""
    found = sorted(p.stem for p in STYLES.glob("*.md"))
    return [DEFAULT] + [n for n in found if n != DEFAULT]


def _split(name: str) -> tuple[dict[str, str], str]:
    """(settings, body) of styles/<name>.md; an unknown name falls back to the default style."""
    path = STYLES / f"{name}.md"
    if not path.exists():
        path = STYLES / f"{DEFAULT}.md"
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
