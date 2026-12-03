"""Visual analysis of a reference reel, to build a style preset from it (styles/<name>.md).

  uv run python scripts/analyze_reel.py <video> <out dir> [seconds between samples]

Writes to <out dir>: sheet_01.png ... (contact sheets of frames sampled every N seconds, each stamped with its time),
cuts.txt (scene changes found by ffmpeg) and palette.txt (the main colors, as hex and share of the picture).
Visual only: the sound and the script are ignored.
"""

import re
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import skia

video, out = Path(sys.argv[1]), Path(sys.argv[2])
step = float(sys.argv[3]) if len(sys.argv) > 3 else 1.5
out.mkdir(parents=True, exist_ok=True)
ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

# 1. cuts: frames where the picture changes a lot
log = subprocess.run([ffmpeg, "-hide_banner", "-i", str(video), "-vf", "select='gt(scene,0.25)',showinfo", "-an",
                      "-f", "null", "-"], capture_output=True, text=True).stderr
cuts = [float(t) for t in re.findall(r"pts_time:([\d.]+)", log)]
(out / "cuts.txt").write_text("\n".join(f"{t:.2f}" for t in cuts))

# 2. frames every `step` seconds, small, as contact sheets of 4 x 3
reader = imageio_ffmpeg.read_frames(str(video))
meta = next(reader)
w, h = meta["size"]
fps = meta["fps"]
frames, n = [], 0
for raw in reader:
    t = n / fps
    if t >= len(frames) * step:
        frames.append((t, np.frombuffer(raw, np.uint8).reshape(h, w, 3)))
    n += 1
duration = n / fps

CW, CH, COLS, ROWS = 240, 427, 4, 3
font = skia.Font(skia.Typeface("Helvetica Neue", skia.FontStyle.Bold()), 22)
for s in range(0, len(frames), COLS * ROWS):
    surface = skia.Surface(COLS * CW + (COLS + 1) * 8, ROWS * CH + (ROWS + 1) * 8)
    c = surface.getCanvas()
    c.clear(skia.ColorWHITE)
    for k, (t, img) in enumerate(frames[s:s + COLS * ROWS]):
        rgba = np.dstack([img, np.full(img.shape[:2], 255, np.uint8)])
        sk = skia.Image.fromarray(np.ascontiguousarray(rgba), colorType=skia.kRGBA_8888_ColorType)
        x, y = 8 + (k % COLS) * (CW + 8), 8 + (k // COLS) * (CH + 8)
        c.drawImageRect(sk, skia.Rect.MakeXYWH(x, y, CW, CH), skia.SamplingOptions(skia.FilterMode.kLinear))
        c.drawRect(skia.Rect.MakeXYWH(x, y, 70, 30), skia.Paint(Color=skia.Color(0, 0, 0, 180)))
        c.drawString(f"{t:.1f}s", x + 6, y + 22, font, skia.Paint(Color=skia.ColorWHITE, AntiAlias=True))
    surface.makeImageSnapshot().save(str(out / f"sheet_{s // (COLS * ROWS) + 1:02d}.png"))

# 3. palette: the main colors over all sampled frames (k-means on a pixel sample)
rng = np.random.default_rng(0)
pixels = np.concatenate([img.reshape(-1, 3)[rng.choice(w * h, 4000)] for _, img in frames]).astype(float)
centers = pixels[rng.choice(len(pixels), 12, replace=False)]
for _ in range(25):
    label = np.argmin(((pixels[:, None] - centers[None]) ** 2).sum(-1), 1)
    centers = np.array([pixels[label == k].mean(0) if (label == k).any() else centers[k] for k in range(len(centers))])
share = np.bincount(label, minlength=len(centers)) / len(label)
order = np.argsort(-share)
(out / "palette.txt").write_text("\n".join(
    f"#{int(r):02X}{int(g):02X}{int(b):02X}  {share[k] * 100:5.1f}%" for k in order for r, g, b in [centers[k]]))

print(f"{video.name}: {duration:.1f} s, {w}x{h}, {fps:.2f} fps | {len(cuts)} cuts "
      f"({len(cuts) / duration * 60:.0f}/min) | {len(frames)} frames on "
      f"{(len(frames) + COLS * ROWS - 1) // (COLS * ROWS)} sheets -> {out}")
