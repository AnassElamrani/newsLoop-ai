"""Render: storyboard + voice -> final.mp4. Plain Python, no AI calls.

Every frame is drawn with Skia (the drawing engine inside Chrome), 1080x1920, 30 per second: the beat's heading as
a tag in the top left, its visual (a card or a map) and the captions. Labels appear at the moment the narrator says
them, using Whisper's word timings. ffmpeg encodes the frames, then the narration is added.

Each file only imports from the ones above it:
  look       colors, fonts, options, and the theme that sets them
  canvas     the pen and small helpers
  cards      one draw_ function per card
  map/       the map: its camera, its marks, its background, one frame
  overlays   captions, chapter tag, dates, clocks, counts
  video      one whole frame, then the whole reel
"""

from storysmith_agent.render.look import H, W, use_style
from storysmith_agent.render.map.camera import plan_maps
from storysmith_agent.render.video import draw_frame, render_reel

__all__ = ["H", "W", "draw_frame", "plan_maps", "render_reel", "use_style"]
