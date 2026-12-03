"""Extra HTTP routes served next to the LangGraph API (langgraph.json "http"), for a front end to build its forms:
which styles and color themes a run can ask for. Runs themselves go through the LangGraph API, with the input
{"idea", "style", "theme"} (state.ReelInput).

    GET /themes   [{name, description, default, colors: {bg, panel, text, accent, ocean, land, water, parties}}]
    GET /styles   [{name, description, theme, default}]
"""

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from storysmith_agent import style

SWATCH = ("bg", "panel", "text", "muted", "accent", "ocean", "land", "border", "water", "subject_fill")


def rgb(value: str) -> list:
    """"24 19 14" -> [24, 19, 14]; "1 2 3 | 4 5 6" -> [[1, 2, 3], [4, 5, 6]]."""
    if "|" in value:
        return [rgb(part) for part in value.split("|")]
    return [int(x) for x in value.replace(",", " ").split()]


async def themes(request):
    out = []
    for name in style.theme_names():
        t = style.theme_settings(name)
        colors = {k: rgb(t[k]) for k in SWATCH if k in t}
        if "parties" in t:
            colors["parties"] = rgb(t["parties"])
        out.append({"name": name, "description": t.get("description", ""), "default": name == style.DEFAULT_THEME,
                    "colors": colors})
    return JSONResponse(out)


async def styles(request):
    return JSONResponse([{"name": n, "description": style.settings(n).get("description", ""),
                          "theme": style.theme_of(n), "default": n == style.DEFAULT} for n in style.names()])


app = Starlette(routes=[Route("/themes", themes), Route("/styles", styles)])
