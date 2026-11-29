"""Draws every icon of the library on one sheet, at the size it has in a reel, with its name and whether it was
reviewed, so the set can be checked at a glance:

    uv run python scripts/icon_sheet.py [out.png]     (default: output/icon_sheet.png)

To approve an icon set "reviewed": true in src/storysmith_agent/data/icons/manifest.json; to have one drawn again,
delete its file and its entry.
"""

import sys
from pathlib import Path

import skia

from storysmith_agent import icons

COLS, CELL, ICON = 6, 170, 62          # 62 px: the icon's size in the reel's badge


def main(out: Path):
    entries = icons.manifest()
    if not entries:
        print("The icon library is empty.")
        return
    rows = -(-len(entries) // COLS)
    surface = skia.Surface(COLS * CELL, rows * CELL)
    c = surface.getCanvas()
    c.clear(skia.Color(6, 14, 22))
    font = skia.Font(skia.Typeface("Helvetica Neue"), 16)
    for i, e in enumerate(entries):
        x, y = (i % COLS) * CELL + CELL / 2, (i // COLS) * CELL + 66
        ring = (233, 175, 74) if e["reviewed"] else (240, 86, 86)
        c.drawCircle(x, y, 50, skia.Paint(Color=skia.Color(10, 11, 26), AntiAlias=True))
        c.drawCircle(x, y, 50, skia.Paint(Color=skia.Color(*ring), Style=skia.Paint.kStroke_Style, StrokeWidth=3,
                                          AntiAlias=True))
        img = skia.Image.fromarray(icons.drawn((icons.ICONS / e["file"]).read_text(), 128, (235, 226, 202)),
                                   colorType=skia.kRGBA_8888_ColorType)
        c.drawImageRect(img, skia.Rect.MakeXYWH(x - ICON / 2, y - ICON / 2, ICON, ICON),
                        skia.SamplingOptions(skia.FilterMode.kLinear))
        text = e["name"] + ("" if e["reviewed"] else "  (new)")
        c.drawString(text, x - font.measureText(text) / 2, y + 80, font,
                     skia.Paint(Color=skia.Color(235, 226, 202), AntiAlias=True))
    out.parent.mkdir(parents=True, exist_ok=True)
    surface.makeImageSnapshot().save(str(out))
    print(f"{out}: {len(entries)} icons, {sum(not e['reviewed'] for e in entries)} not reviewed (red ring)")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "output/icon_sheet.png"))
