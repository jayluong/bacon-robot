"""Play: things that use the whole body at once (screen, lights, camera, touch, motion).

- Photo booth: a live viewfinder, the lights count down and flash, the photo
  is redrawn as a cartoon, sketch, comic, pixel art, neon or thermal picture
  on this computer (OpenCV, nothing uploaded), shown on the screen and saved
  in photos/.
- Light shows on the twelve base lights (rainbow, police, fire, ocean, party,
  heartbeat, sparkle, or one plain colour as a lamp).
- Games played with the body: a reflex game (the lights go green, tap the
  head or the screen), and wait_for_body, which lets the model wait for a
  shake, a pet, a tap, a wave or a lift (magic eight ball, Simon says).
- A timer whose progress shows on the base lights, with an optional
  full-screen countdown.
- Desk guard: watches for a face while the owner is away, sounds off and
  keeps the photo.
- Screen gestures (firmware 21): swipe up or down for volume, left to stop
  whatever is going on, right for a clock card, a long press to sleep.
- Room light and battery: the screen dims in a dark room, the robot falls
  asleep when the lights go out at night and wakes when they come back, and
  it says so when it is unplugged or running low.

Pictures and cards go to the screen through the gateway's video path, which
draws 320x240 (the picture overlay is 160x120).
"""

from __future__ import annotations

import asyncio
import colorsys
import datetime as dt
import json
import logging
import math
import os
import life
import lines as phrases
import paths
import random
import re
import shutil
import tempfile
import time
from pathlib import Path

log = logging.getLogger("bacon.fun")

ROOT = Path(__file__).resolve().parents[1]
PHOTOS = paths.PHOTOS_DIR
STATE = paths.STATE_DIR / "fun.json"
# One folder per robot's brain: a second robot's checkout on the same Mac has its own port.
TMP = Path(tempfile.gettempdir()) / f"bacon-{os.environ.get('BACON_BRAIN_PORT', '8771')}"
TMP.mkdir(exist_ok=True)
FONTS = ("/System/Library/Fonts/Supplemental/Arial Rounded Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
         "/System/Library/Fonts/Helvetica.ttc")
W, H = 320, 240
LEDS = 12

AMBIENT = os.environ.get("BACON_AMBIENT", "1") == "1"            # dim the screen in a dark room
NIGHT_SLEEP = os.environ.get("BACON_NIGHT_SLEEP", "1") == "1"    # sleep when the lights go out at night
DARK = int(os.environ.get("BACON_DARK_LEVEL", "4"))              # light sensor reading at or below this is "lights out"
DIM = int(os.environ.get("BACON_DIM_LEVEL", "30"))               # at or below this the room is dim
BATTERY_TALK = os.environ.get("BACON_BATTERY_TALK", "1") == "1"
BLINK = os.environ.get("BACON_BLINK", "1") == "1"                # blink at random (every 3 to 6 s) while awake
GUARD_MINUTES = float(os.environ.get("BACON_GUARD_MINUTES", "30"))

STYLES = ("cartoon", "sketch", "comic", "pixel", "neon", "thermal")
PATTERNS = ("rainbow", "police", "fire", "ocean", "party", "heartbeat", "sparkle")
COLOURS = {
    "red": (255, 0, 0), "orange": (255, 90, 0), "yellow": (255, 190, 0), "green": (0, 220, 60), "teal": (0, 200, 160),
    "cyan": (0, 200, 255), "blue": (0, 60, 255), "purple": (150, 40, 255), "pink": (255, 50, 130), "magenta": (255, 0, 200),
    "white": (255, 255, 255), "warm": (255, 150, 60), "off": (0, 0, 0),
}
# The robot's speaker volume, set on every connection and kept there (the
# owner wants it loud). BACON_SPEAKER_VOLUME=0 lets screen swipes change it.
# Head tilt for a photo. 55 is as high as still has people in it from a desk:
# at 70 and 85 the camera sees the ceiling (measured 9 Dec 2026).
PHOTO_PITCH = max(5, min(85, int(os.environ.get("BACON_PHOTO_PITCH", "55"))))
SPEAKER_VOLUME = max(0, min(100, int(os.environ.get("BACON_SPEAKER_VOLUME", "100"))))
# Said after the wake phrase, these end sentry mode at once, with no model round trip.
GUARD_OFF = re.compile(r"(?i)\b(stand\s+down|at\s+ease|sentry\s+(mode\s+)?off|(stop|end|exit|quit|turn\s+off|cancel)\s+"
                       r"(the\s+)?(sentry|century|guard\w*)(\s+mode)?|who\s+came\s+by|did\s+any(one|body)\s+come\s+by)\b")
BODY = {  # what wait_for_body can wait for -> the robot events that count
    "shake": {("motion", "shake")},
    "pet": {("touch", "stroke")},
    "tap": {("touch", "tap"), ("screen", "tap")},
    "lift": {("motion", "picked_up")},
    "wave": {("proximity", "wave")},
    "swipe": {("screen", "swipe_up"), ("screen", "swipe_down"), ("screen", "swipe_left"), ("screen", "swipe_right")},
    "turn": {("motion", "head_turned_left"), ("motion", "head_turned_right"), ("motion", "head_tilted_up"),
             ("motion", "head_tilted_down")},
}
BODY["anything"] = set().union(*BODY.values())


# -- drawing ------------------------------------------------------------------

def _font(size: int):
    from PIL import ImageFont
    for path in FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def mugshot(photo: str, when: str, why: str) -> str:
    """The intruder's snapshot as a wanted poster: red frame, GOTCHA on top,
    the time and what they did underneath. Returns the PNG's path."""
    from PIL import Image, ImageDraw, ImageOps
    im = Image.new("RGB", (W, H), (150, 0, 0))
    shot = ImageOps.fit(Image.open(photo).convert("RGB"), (W - 16, H - 74))
    im.paste(shot, (8, 40))
    d = ImageDraw.Draw(im)
    d.text((W // 2, 21), "GOTCHA!", font=_font(30), fill=(255, 255, 255), anchor="mm")
    caught = {"face": "SPOTTED", "touch": "TOUCHED ME", "lift": "TRIED TO TAKE ME", "wave": "TOO CLOSE"}.get(why, why.upper())
    d.text((W // 2, H - 17), f"{caught}  {when}", font=_font(17), fill=(255, 230, 120), anchor="mm")
    path = TMP / "bacon-gotcha.png"
    im.save(path)
    return str(path)


def card(big: str, small: str = "", bg=(16, 18, 30), fg=(255, 255, 255), name: str = "card") -> str:
    """A full-screen card: one big line, one small line under it. Returns the PNG's path."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)
    size = 120
    while size > 24 and d.textlength(big, font=_font(size)) > W - 24:
        size -= 6
    f = _font(size)
    box = d.textbbox((0, 0), big, font=f)
    y = (H - (box[3] - box[1])) // 2 - box[1] - (22 if small else 0)
    d.text(((W - (box[2] - box[0])) // 2 - box[0], y), big, font=f, fill=fg)
    if small:
        size = 30
        while size > 14 and d.textlength(small, font=_font(size)) > W - 20:
            size -= 2
        f2 = _font(size)
        d.text(((W - d.textlength(small, font=f2)) // 2, H - 62), small, font=f2, fill=tuple(int(c * 0.72) for c in fg))
    path = TMP / f"bacon-{name}.png"
    im.save(path)
    return str(path)


# The photo booth redraws with an image model when BACON_IMAGE_MODEL names one:
#   elevenlabs:<model_id>  ElevenLabs Image API (the photo goes to ElevenLabs
#                          and costs credits), e.g. elevenlabs:gemini-3.1-flash-lite-image
#   <model>                a model on the home gateway (OpenAI-style /v1/images/edits)
# Without it, or when the call fails, the built-in filters below do the job.
IMAGE_MODEL = os.environ.get("BACON_IMAGE_MODEL", "").strip()
IMAGE_TIMEOUT_S = int(os.environ.get("BACON_IMAGE_TIMEOUT_S", "90"))
ELEVEN_IMAGES = "https://api.elevenlabs.io/v1/flows/image"
REDRAW_PROMPTS = {
    "cartoon": "Redraw this photo as a bright, clean cartoon with bold outlines and flat colours.",
    "sketch": "Redraw this photo as a hand-drawn pencil sketch on white paper.",
    "comic": "Redraw this photo as a comic book panel with heavy ink lines and halftone dots.",
    "pixel": "Redraw this photo as retro 16-bit pixel art.",
    "neon": "Redraw this photo as glowing neon line art on a black background.",
    "thermal": "Redraw this photo as a thermal camera image in purple, red and yellow.",
}
REDRAW_KEEP = " Keep the same people, faces, poses and framing. No text."


def redraw(src: str, style: str, dst: str) -> str:
    """Redraw a photo in one of STYLES: the home image model when one is set,
    the built-in filter otherwise. Returns which did it ("model" or "filter")."""
    if IMAGE_MODEL:
        try:
            _model_redraw(src, style, dst)
            return "model"
        except Exception as exc:
            log.warning("photo booth: image model %s failed (%r); using the built-in filter", IMAGE_MODEL, exc)
    stylise(src, style, dst)
    return "filter"


def _eleven_redraw(src: str, style: str, dst: str, model: str) -> None:
    """ElevenLabs Image API: start a generation with the photo as a reference,
    poll until it is done, download the result (docs read 9 Dec 2026)."""
    import base64
    import io
    import urllib.error
    import urllib.request

    from PIL import Image

    key = (os.environ.get("STACKCHAN_ELEVENLABS_KEY") or os.environ.get("ELEVENLABS_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("no ElevenLabs key")

    def api(url: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                     headers={"xi-api-key": key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"ElevenLabs {exc.code}: {exc.read()[:300].decode(errors='replace')}") from None

    body = {"model_id": model, "prompt": REDRAW_PROMPTS.get(style, REDRAW_PROMPTS["cartoon"]) + REDRAW_KEEP,
            "aspect_ratio": "4:3",
            "images": [{"type": "inline_base64", "mime_type": "image/jpeg",
                        "content_base64": base64.b64encode(Path(src).read_bytes()).decode()}]}
    job = api(ELEVEN_IMAGES, body)
    deadline = time.monotonic() + IMAGE_TIMEOUT_S
    while True:
        time.sleep(2.0)
        state = api(f"{ELEVEN_IMAGES}/{job['id']}")
        if state.get("status") == "completed":
            break
        if state.get("status") == "failed":
            raise RuntimeError(f"ElevenLabs: {state.get('failure_reason')} {state.get('error_message') or ''}".strip())
        if time.monotonic() > deadline:
            raise TimeoutError("ElevenLabs image took too long")
    with urllib.request.urlopen(state["content_url"], timeout=30) as r:
        raw = r.read()
    Image.open(io.BytesIO(raw)).convert("RGB").resize((640, 480)).save(dst, quality=90)


def _model_redraw(src: str, style: str, dst: str) -> None:
    import base64
    import io
    import urllib.request
    import uuid

    import music
    from PIL import Image

    if IMAGE_MODEL.startswith("elevenlabs:"):
        return _eleven_redraw(src, style, dst, IMAGE_MODEL.split(":", 1)[1])
    base = (os.environ.get("BACON_LITELLM_URL") or os.environ.get("ANTHROPIC_BASE_URL", "")).rstrip("/")
    key = os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY", "")
    if not base or not key:
        raise RuntimeError("the model gateway is not configured")
    b = uuid.uuid4().hex
    fields = {"model": IMAGE_MODEL, "prompt": REDRAW_PROMPTS.get(style, REDRAW_PROMPTS["cartoon"]) + REDRAW_KEEP,
              "n": "1", "response_format": "b64_json"}
    form = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items()).encode()
    form += (f'--{b}\r\nContent-Disposition: form-data; name="image"; filename="photo.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'
             ).encode() + Path(src).read_bytes() + f"\r\n--{b}--\r\n".encode()
    out = music._post(base + "/v1/images/edits", key, form, f"multipart/form-data; boundary={b}", IMAGE_TIMEOUT_S)
    item = (out.get("data") or [{}])[0]
    if item.get("b64_json"):
        raw = base64.b64decode(item["b64_json"])
    elif item.get("url"):
        with urllib.request.urlopen(item["url"], timeout=30) as r:
            raw = r.read()
    else:
        raise RuntimeError(f"no image in the reply: {str(out)[:120]}")
    Image.open(io.BytesIO(raw)).convert("RGB").resize((640, 480)).save(dst, quality=90)


def stylise(src: str, style: str, dst: str) -> str:
    """Redraw a photo in one of STYLES with OpenCV, on this computer."""
    import cv2
    import numpy as np

    img = cv2.imread(src)
    if img is None:
        raise ValueError("photo unreadable")
    img = cv2.resize(img, (640, 480), interpolation=cv2.INTER_CUBIC)

    def edges(gray, block=9, c=7):
        return cv2.adaptiveThreshold(cv2.medianBlur(gray, 7), 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, block, c)

    def flat(image, levels):
        for _ in range(4):
            image = cv2.bilateralFilter(image, 9, 75, 75)
        step = 256 // levels
        return (image // step) * step + step // 2

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if style == "sketch":
        blur = cv2.GaussianBlur(255 - gray, (21, 21), 0)
        out = cv2.cvtColor(cv2.divide(gray, 255 - blur, scale=256), cv2.COLOR_GRAY2BGR)
    elif style == "comic":
        hsv = cv2.cvtColor(flat(img, 4).astype(np.uint8), cv2.COLOR_BGR2HSV)
        hsv[..., 1] = np.clip(hsv[..., 1].astype(int) * 2, 0, 255)
        out = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        yy, xx = np.mgrid[0:480, 0:640]
        dots = (((xx % 8 - 4) ** 2 + (yy % 8 - 4) ** 2) < (1 - gray / 255.0) * 18)   # bigger dots where it is darker
        out[dots] = (out[dots] * 0.55).astype(np.uint8)
        out[edges(gray, 9, 6) == 0] = 0
    elif style == "pixel":
        small = cv2.resize(img, (64, 48), interpolation=cv2.INTER_AREA)
        small = (small // 52) * 52 + 26
        out = cv2.resize(small.astype(np.uint8), (640, 480), interpolation=cv2.INTER_NEAREST)
    elif style == "neon":
        e = cv2.dilate(cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 40, 110), np.ones((2, 2), np.uint8))
        hue = np.zeros((480, 640, 3), np.uint8)
        hue[..., 0] = (np.mgrid[0:480, 0:640][1] * 180 // 640 + 120) % 180
        hue[..., 1] = 255
        hue[..., 2] = e
        glow = cv2.cvtColor(hue, cv2.COLOR_HSV2BGR)
        out = cv2.addWeighted(glow, 1.0, cv2.GaussianBlur(glow, (15, 15), 0), 0.9, 0)
    elif style == "thermal":
        out = cv2.applyColorMap(cv2.equalizeHist(cv2.GaussianBlur(gray, (9, 9), 0)), cv2.COLORMAP_INFERNO)
    else:  # cartoon
        out = flat(img, 8).astype(np.uint8)
        out[edges(gray) == 0] = (out[edges(gray) == 0] * 0.15).astype(np.uint8)
    cv2.imwrite(dst, cv2.resize(out, (W, H), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 92])
    return dst


def doodle(shapes: list, background: str = "white", title: str = "", step_ms: int = 0) -> tuple[str, str, int]:
    """Draw the model's own picture, one shape at a time, as a clip that plays
    like it is being drawn. Shapes are dicts on a 320x240 canvas:
      circle x y r | ellipse x y rx ry | rect x y w h | line points width |
      polygon points | text x y text size
    each with fill and/or outline (or color). Returns (clip, final picture, shapes drawn)."""
    from PIL import Image, ImageColor, ImageDraw

    def colour(value, default=None):
        if value in (None, "", "none", "transparent"):
            return default
        try:
            return ImageColor.getrgb(str(value).strip().lower().replace(" ", ""))
        except ValueError:
            return default

    def num(shape, key, default=0.0):
        try:
            return float(shape.get(key, default))
        except (TypeError, ValueError):
            return float(default)

    def points(shape):
        out = []
        for p in shape.get("points") or []:
            try:
                out.append((float(p[0]), float(p[1])))
            except (TypeError, ValueError, IndexError, KeyError):
                continue
        return out

    im = Image.new("RGB", (W, H), colour(background, (255, 255, 255)))
    d = ImageDraw.Draw(im)
    frames, drawn = [im.copy()], 0
    for shape in list(shapes)[:60]:
        if not isinstance(shape, dict):
            continue
        kind = str(shape.get("type", "")).lower()
        fill = colour(shape.get("fill"))
        outline = colour(shape.get("outline") or shape.get("color") or shape.get("stroke"),
                         None if fill else (20, 20, 20))
        width = max(1, min(20, int(num(shape, "width", 3))))
        x, y = num(shape, "x"), num(shape, "y")
        try:
            if kind == "circle":
                r = abs(num(shape, "r", 20))
                d.ellipse((x - r, y - r, x + r, y + r), fill=fill, outline=outline, width=width)
            elif kind == "ellipse":
                rx, ry = abs(num(shape, "rx", 30)), abs(num(shape, "ry", 20))
                d.ellipse((x - rx, y - ry, x + rx, y + ry), fill=fill, outline=outline, width=width)
            elif kind in ("rect", "rectangle"):
                w, h = abs(num(shape, "w", 40)), abs(num(shape, "h", 30))
                d.rounded_rectangle((x, y, x + w, y + h), radius=max(0, min(40, int(num(shape, "radius", 0)))),
                                    fill=fill, outline=outline, width=width)
            elif kind == "line":
                pts = points(shape)
                if len(pts) < 2:
                    continue
                d.line(pts, fill=outline or fill or (20, 20, 20), width=width, joint="curve")
            elif kind == "polygon":
                pts = points(shape)
                if len(pts) < 3:
                    continue
                d.polygon(pts, fill=fill, outline=outline, width=width)
            elif kind == "text":
                d.text((x, y), str(shape.get("text", ""))[:40], font=_font(max(10, min(80, int(num(shape, "size", 24))))),
                       fill=fill or outline or (20, 20, 20))
            else:
                continue
        except Exception as exc:   # one bad shape does not spoil the picture
            log.debug("doodle shape skipped: %s", exc)
            continue
        drawn += 1
        frames.append(im.copy())
    if not drawn:
        return "", "", 0
    PHOTOS.mkdir(parents=True, exist_ok=True)
    safe = "-".join(_safe_words(title)[:4]) or "doodle"
    final = PHOTOS / f"doodle-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{safe}.png"
    im.save(final)
    step = step_ms or max(120, min(450, 6000 // len(frames)))   # about six seconds at most, unless told (doodle guess)
    clip = TMP / "bacon-doodle.gif"
    pal = [f.convert("P", palette=Image.ADAPTIVE, colors=64) for f in frames]
    pal[0].save(clip, save_all=True, append_images=pal[1:] + [pal[-1]] * max(1, 14000 // step), duration=step)
    return str(clip), str(final), drawn


def _safe_words(text: str) -> list[str]:
    import re
    return re.findall(r"[a-z0-9]+", text.lower())


def sentry_clip() -> str:
    """The guard face: a red lens that slowly pulses on black, a scan line
    crossing it, and a blinking record dot. A four-second loop."""
    from PIL import Image, ImageDraw, ImageFilter
    frames = []
    n = 16
    for i in range(n):
        pulse = 0.5 + 0.5 * math.sin(2 * math.pi * i / n)
        im = Image.new("RGB", (W, H), (0, 0, 0))
        d = ImageDraw.Draw(im)
        cx, cy = W // 2, H // 2 + 6
        d.ellipse((cx - 86, cy - 86, cx + 86, cy + 86), fill=(26, 26, 30), outline=(70, 70, 78), width=4)   # housing
        d.ellipse((cx - 72, cy - 72, cx + 72, cy + 72), fill=(8, 0, 0))
        for r, shade in ((62, 0.22), (50, 0.38), (38, 0.6), (27, 0.85)):
            v = shade * (0.65 + 0.35 * pulse)
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(int(255 * v), int(18 * v), int(10 * v)))
        core = 10 + int(5 * pulse)
        d.ellipse((cx - core, cy - core, cx + core, cy + core), fill=(255, int(150 + 80 * pulse), int(60 + 60 * pulse)))
        im = im.filter(ImageFilter.GaussianBlur(1.6))
        d = ImageDraw.Draw(im)
        d.ellipse((cx - 44, cy - 50, cx - 26, cy - 38), fill=(255, 190, 180))        # glint on the glass
        y = int(cy - 70 + 140 * i / n)
        d.line((cx - 60, y, cx + 60, y), fill=(255, 60, 40), width=1)                 # scan line
        f = _font(17)
        d.text(((W - d.textlength("SENTRY MODE", font=f)) // 2, 6), "SENTRY MODE", font=f, fill=(230, 40, 30))
        if i < n // 2:
            d.ellipse((12, H - 24, 24, H - 12), fill=(255, 0, 0))
        f2 = _font(13)
        d.text((30, H - 26), "REC", font=f2, fill=(200, 200, 200))
        d.text((W - 8 - d.textlength("watching the desk", font=f2), H - 26), "watching the desk", font=f2, fill=(150, 150, 150))
        frames.append(im.convert("P", palette=Image.ADAPTIVE, colors=64))
    path = TMP / "bacon-sentry.gif"
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=250, loop=0)
    return str(path)


EIGHT_ANSWERS = (  # short enough for the triangle; yes, no and shrug in equal parts
    "YES", "FOR SURE", "COUNT ON IT", "LOOKS GOOD", "OH YES",
    "NO", "NO WAY", "DOUBT IT", "NOT A CHANCE", "NOPE",
    "MAYBE", "ASK LATER", "TOO HAZY", "TRY AGAIN", "CAN'T SAY",
)


def _ball(d, cx: int, cy: int, r: int = 104) -> None:
    """A glossy black pool ball."""
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(12, 12, 16))
    for i, shade in enumerate((26, 34, 44)):                           # soft highlight, upper left
        k = r - 18 - i * 16
        d.ellipse((cx - r + 14 + i * 9, cy - r + 10 + i * 8, cx - r + 14 + i * 9 + k, cy - r + 10 + i * 8 + k * 0.7),
                  fill=(shade, shade, shade + 6))


def eight_ball_clip() -> str:
    """The face as an eight ball: a black ball with the white spot and an 8, bobbing a little. A two-second loop."""
    from PIL import Image, ImageDraw, ImageFilter
    frames, n = [], 12
    f = _font(64)
    for i in range(n):
        dy = int(round(4 * math.sin(2 * math.pi * i / n)))
        im = Image.new("RGB", (W, H), (20, 14, 44))
        d = ImageDraw.Draw(im)
        cx, cy = W // 2, H // 2 + dy
        d.ellipse((cx - 80, H - 22, cx + 80, H - 6), fill=(10, 7, 26))    # shadow on the table
        _ball(d, cx, cy)
        im = im.filter(ImageFilter.GaussianBlur(1.2))
        d = ImageDraw.Draw(im)
        d.ellipse((cx - 46, cy - 50, cx + 46, cy + 42), fill=(245, 245, 240))
        box = d.textbbox((0, 0), "8", font=f)
        d.text((cx - (box[0] + box[2]) / 2, cy - 4 - (box[1] + box[3]) / 2), "8", font=f, fill=(10, 10, 14))
        f2 = _font(15)
        if i < n * 3 // 4:
            d.text(((W - d.textlength("ask, then shake me", font=f2)) // 2, 2), "ask, then shake me", font=f2, fill=(190, 170, 255))
        frames.append(im.convert("P", palette=Image.ADAPTIVE, colors=64))
    path = TMP / "bacon-eightball.gif"
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=160, loop=0)
    return str(path)


def eight_answer_clip(answer: str, seconds: float = 10.0) -> str:
    """The ball turns over to its window and a blue triangle floats up out of
    the dark with the answer on it, then bobs there."""
    from PIL import Image, ImageDraw, ImageFilter
    words = answer.upper().split()
    lines = words if len(words) <= 3 else [" ".join(words[:2]), " ".join(words[2:])]
    cx, cy = W // 2, H // 2
    f8 = _font(64)

    def triangle(alpha: float, angle: float, lift: float):
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        a = int(255 * alpha)
        top, base, half = cy - 80, cy + 56, 84
        d.polygon([(cx, top), (cx - half, base), (cx + half, base)], fill=(36, 64, 214, a), outline=(110, 140, 255, a))
        size = 26
        while size > 9:
            f = _font(size)
            gap = size + 2
            y0 = base - 8 - gap * len(lines)
            # the triangle is narrower higher up: every line must fit the width at its own top edge
            if y0 > top + 30 and all(d.textlength(t, font=f) <= 2 * half * (y0 + i * gap - top) / (base - top) - 10
                                    for i, t in enumerate(lines)):
                break
            size -= 1
        for i, t in enumerate(lines):
            d.text((cx - d.textlength(t, font=f) / 2, y0 + i * gap), t, font=f, fill=(255, 255, 255, a))
        return layer.rotate(angle, center=(cx, cy)).transform(layer.size, Image.AFFINE, (1, 0, 0, 0, 1, lift))

    def frame(turn: float, alpha: float, angle: float, lift: float):
        """turn 0 = the 8 faces us, 1 = the window does."""
        im = Image.new("RGB", (W, H), (20, 14, 44))
        d = ImageDraw.Draw(im)
        d.ellipse((cx - 80, H - 22, cx + 80, H - 6), fill=(10, 7, 26))
        _ball(d, cx, cy)
        im = im.filter(ImageFilter.GaussianBlur(1.2))
        bare = im.copy()
        d = ImageDraw.Draw(im)
        if turn < 1:                                                    # the spot slides up over the top and flattens
            sy = cy - 4 - int(150 * turn)
            hh = max(2, int(46 * (1 - turn) ** 0.7))
            if sy + hh > cy - 104:
                d.ellipse((cx - 46, sy - hh, cx + 46, sy + hh), fill=(245, 245, 240))
                if turn < 0.35:
                    box = d.textbbox((0, 0), "8", font=f8)
                    d.text((cx - (box[0] + box[2]) / 2, sy - (box[1] + box[3]) / 2), "8", font=f8, fill=(10, 10, 14))
        if turn > 0:                                                    # the window rolls up from underneath
            wy = cy + int(150 * (1 - turn))
            hh = max(2, int(94 * turn ** 0.7))
            if wy - hh < cy + 104:
                d.ellipse((cx - 94, wy - hh, cx + 94, wy + hh), fill=(4, 6, 30), outline=(60, 60, 72), width=3)
        on_ball = Image.new("L", (W, H), 0)                             # the spot and window stay on the ball
        ImageDraw.Draw(on_ball).ellipse((cx - 103, cy - 103, cx + 103, cy + 103), fill=255)
        im = Image.composite(im, bare, on_ball)
        if alpha > 0:
            im.paste(triangle(alpha, angle, lift), (0, 0), triangle(alpha, angle, lift))
        return im.convert("P", palette=Image.ADAPTIVE, colors=64)

    frames = [frame(t / 7, 0, 0, 0) for t in range(8)]                           # turn over: one second
    frames += [frame(1, (i + 1) / 10, 24 * (1 - (i + 1) / 10), -14 * (1 - (i + 1) / 10)) for i in range(10)]   # float up
    hold = max(8, int(seconds * 8) - len(frames))
    frames += [frame(1, 1, 2.5 * math.sin(2 * math.pi * i / 24), 2 * math.sin(2 * math.pi * i / 16)) for i in range(24)] \
        * (hold // 24 + 1)
    path = TMP / "bacon-eightanswer.gif"
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=125, loop=0)
    return str(path)


def reflex_clip(delay: float) -> str:
    """The reflex game's screen as one clip: red WAIT for `delay` seconds, then green TAP!."""
    from PIL import Image
    wait = Image.open(card("WAIT", "tap when I go green", bg=(120, 0, 0), name="reflex")).convert("RGB")
    go = Image.open(card("TAP!", bg=(0, 130, 40), name="reflex-go")).convert("RGB")
    frames = []
    for i in range(int(delay * 10) + 70):      # ten a second; a real frame each time, so the stream keeps pace
        im = (wait if i < int(delay * 10) else go).copy()
        im.putpixel((0, 0), (i % 2 * 8, 0, 0))  # otherwise identical frames are merged into one long one
        frames.append(im.convert("P", palette=Image.ADAPTIVE, colors=32))
    path = TMP / "bacon-reflex.gif"
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100, loop=0)
    return str(path)


SLOT_SYMBOLS = ("bacon", "seven", "cherry", "lemon", "star", "diamond")
SLOT_WEIGHTS = (2, 3, 5, 5, 4, 4)          # bacon is the rare one
SLOT_START, SLOT_COST = 20, 1
# Faster than this is not a reaction to the green light: nobody sees and taps that quickly.
REFLEX_MIN_MS = 100
SLOT_IDLE_S = float(os.environ.get("BACON_SLOT_IDLE_S", "300"))   # the machine closes itself after this long untouched
SLOT_SPIN = {("touch", "tap"), ("touch", "stroke")}                  # a tap on the head pulls the lever
SLOT_EXIT = {("screen", "tap"), ("screen", "hold")}                  # a tap on the face leaves the game


def slot_pay(reels: tuple) -> tuple[int, str]:
    """(coins won, what happened) for three symbols."""
    a, b, c = reels
    if a == b == c:
        return (50, "JACKPOT") if a == "bacon" else (25, "TRIPLE SEVENS") if a == "seven" else (10, "THREE OF A KIND")
    if a == b or b == c or a == c:
        return 2, "PAIR"
    return 0, "NO LUCK"


def _slot_symbol(im, name: str, cx: int, cy: int) -> None:
    """Draw one reel symbol, about 64 pixels across, centred on (cx, cy)."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(im)
    if name == "bacon":
        for k, colour in enumerate(((150, 30, 30), (245, 215, 170), (190, 45, 40), (245, 215, 170), (150, 30, 30))):
            pts = [(cx - 30 + x, cy - 20 + k * 9 + 5 * math.sin(x / 9.0)) for x in range(0, 61, 4)]
            d.line(pts, fill=colour, width=9, joint="curve")
    elif name == "seven":
        f = _font(64)
        box = d.textbbox((0, 0), "7", font=f)
        d.text((cx - (box[0] + box[2]) / 2 + 2, cy - (box[1] + box[3]) / 2 + 2), "7", font=f, fill=(90, 0, 0))
        d.text((cx - (box[0] + box[2]) / 2, cy - (box[1] + box[3]) / 2), "7", font=f, fill=(235, 30, 30))
    elif name == "cherry":
        d.line([(cx - 14, cy + 8), (cx + 4, cy - 26), (cx + 16, cy + 6)], fill=(40, 140, 50), width=4, joint="curve")
        d.ellipse((cx + 2, cy - 32, cx + 22, cy - 22), fill=(60, 170, 70))
        for x in (-14, 16):
            d.ellipse((cx + x - 15, cy - 2, cx + x + 15, cy + 28), fill=(215, 20, 45))
            d.ellipse((cx + x - 9, cy + 3, cx + x - 2, cy + 10), fill=(255, 150, 160))
    elif name == "lemon":
        d.ellipse((cx - 30, cy - 21, cx + 30, cy + 21), fill=(250, 215, 40))
        d.ellipse((cx - 36, cy - 6, cx - 22, cy + 6), fill=(250, 215, 40))
        d.ellipse((cx + 22, cy - 6, cx + 36, cy + 6), fill=(250, 215, 40))
        d.ellipse((cx - 16, cy - 13, cx - 2, cy - 5), fill=(255, 245, 170))
    elif name == "star":
        pts = []
        for k in range(10):
            r, ang = (32 if k % 2 == 0 else 13), -math.pi / 2 + k * math.pi / 5
            pts.append((cx + r * math.cos(ang), cy + 2 + r * math.sin(ang)))
        d.polygon(pts, fill=(255, 190, 0), outline=(190, 120, 0))
    else:  # diamond
        d.polygon([(cx, cy - 30), (cx + 28, cy - 6), (cx, cy + 30), (cx - 28, cy - 6)], fill=(60, 200, 245), outline=(20, 110, 170))
        d.polygon([(cx - 28, cy - 6), (cx + 28, cy - 6), (cx, cy - 30)], fill=(150, 232, 255), outline=(20, 110, 170))


def _slot_frame(cells: list, top: str, bottom: str, lit: bool = False, flash=None):
    """One screen of the machine. cells: per reel, a list of (symbol, y offset from the window centre)."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (W, H), (70, 12, 90))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((6, 34, W - 7, 196), radius=14, fill=(250, 190, 40) if not flash else flash, outline=(120, 70, 0), width=3)
    for i in range(12):                                   # bulbs along the cabinet, alternate ones lit
        on = (i % 2 == 0) == lit
        x = 18 + i * 26
        for y in (40, 190):
            d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(255, 255, 220) if on else (150, 90, 20))
    for r in range(3):
        x0 = 20 + r * 96
        reel = Image.new("RGB", (88, 124), (250, 250, 244))
        for name, dy in cells[r]:
            if -110 < dy < 110:
                _slot_symbol(reel, name, 44, 62 + int(dy))
        rd = ImageDraw.Draw(reel)
        for k in range(10):                               # shade the top and bottom so the reel looks round
            shade = 250 - (10 - k) * 9
            rd.line((0, k, 88, k), fill=(shade, shade, shade - 6))
            rd.line((0, 123 - k, 88, 123 - k), fill=(shade, shade, shade - 6))
        im.paste(reel, (x0 + 4, 53))
        d.rectangle((x0 + 2, 51, x0 + 93, 178), outline=(90, 50, 0), width=3)
    d.line((14, 115, W - 15, 115), fill=(220, 30, 30), width=1)          # the pay line
    f = _font(20)
    d.text(((W - d.textlength(top, font=f)) // 2, 6), top, font=f, fill=(255, 220, 90))
    f2 = _font(24)
    while d.textlength(bottom, font=f2) > W - 12 and f2.size > 12:
        f2 = _font(f2.size - 2)
    d.text(((W - d.textlength(bottom, font=f2)) // 2, 205), bottom, font=f2, fill=(255, 255, 255))
    return im.convert("P", palette=Image.ADAPTIVE, colors=64)


def slot_idle_clip(last: tuple, coins: int) -> str:
    """The machine waiting for a pull: the last reels showing, bulbs chasing, "tap to spin" blinking."""
    frames = [_slot_frame([[(sym, 0)] for sym in last], f"COINS {coins}", "TAP ME TO SPIN" if i % 4 < 3 else "", lit=i % 2 == 0)
              for i in range(8)]
    path = TMP / "bacon-slot-idle.gif"
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=250, loop=0)
    return str(path)


SLOT_SOUND = os.environ.get("BACON_SLOT_SOUND", "1") == "1"
SFX_RATE = 16000


def _tone(freq: float, seconds: float, volume: float = 0.5, shape: str = "square", slide: float = 0.0, decay: float = 0.0):
    """One chiptune note as float samples; slide moves the pitch by that many Hz over the note."""
    import numpy as np

    t = np.arange(int(SFX_RATE * seconds)) / SFX_RATE
    f = freq + slide * t / max(seconds, 1e-6)
    phase = 2 * np.pi * np.cumsum(f) / SFX_RATE
    wave_ = np.sign(np.sin(phase)) * 0.6 if shape == "square" else np.sin(phase)
    env = np.minimum(1.0, t / 0.004) * (np.exp(-t * decay) if decay else np.minimum(1.0, (seconds - t) / 0.02))
    return wave_ * env * volume


def slot_sounds(stops_s: tuple, won: int, verdict: str) -> tuple:
    """The spin's sound track: ticks while reels turn, a clunk as each lands,
    then a jingle for the result. Returns (16 kHz int16 samples, seconds)."""
    import numpy as np

    end_jingle = {"JACKPOT": 2.6, "PAIR": 0.7}.get(verdict, 1.3 if won else 0.9)
    total = stops_s[-1] + 0.25 + end_jingle
    out = np.zeros(int(SFX_RATE * total))

    def put(at: float, samples) -> None:
        i = int(at * SFX_RATE)
        n = min(len(samples), len(out) - i)
        if n > 0:
            out[i:i + n] += samples[:n]

    rng = np.random.default_rng()
    t, gap = 0.0, 0.06
    while t < stops_s[-1] - 0.03:                          # the ticking slows as the reels land
        spinning = sum(1 for s in stops_s if s > t)
        tick = _tone(1500 + 200 * rng.random(), 0.012, 0.18 + 0.05 * spinning, "square", decay=180)
        put(t, tick)
        t += gap + 0.02 * (3 - spinning)
    for i, at in enumerate(stops_s):                       # clunk, a little higher for each reel
        put(at, _tone(140 + 30 * i, 0.12, 0.7, "sine", slide=-60, decay=28))
        put(at, _tone(900 + 150 * i, 0.05, 0.25, decay=60))
    at = stops_s[-1] + 0.25
    c, e, g, c2, e2, g2 = 523, 659, 784, 1047, 1319, 1568
    if verdict == "JACKPOT":
        for rep in range(3):
            for j, f in enumerate((c, e, g, c2, e2, g2)):
                put(at + rep * 0.72 + j * 0.1, _tone(f, 0.1, 0.4))
        put(at + 2.16, _tone(c2, 0.4, 0.45))
        put(at + 2.16, _tone(g2, 0.4, 0.2))
    elif won >= 10:
        for j, f in enumerate((c, e, g, c2)):
            put(at + j * 0.12, _tone(f, 0.12, 0.4))
        put(at + 0.5, _tone(g2, 0.5, 0.4, decay=4))
    elif won:
        put(at, _tone(g, 0.18, 0.4))
        put(at + 0.2, _tone(c2, 0.4, 0.4, decay=6))
    else:                                                  # wah wah
        put(at, _tone(392, 0.35, 0.4, slide=-20))
        put(at + 0.4, _tone(370, 0.5, 0.4, slide=-70, decay=2))
    peak = float(np.max(np.abs(out))) or 1.0
    return (out / peak * 0.6 * 32767).astype(np.int16), total


def with_sound(gif: str, samples, name: str) -> str:
    """The GIF and its sound track as one MP4 for play_video(sound=True). "" if it cannot be made."""
    import subprocess
    import wave as wavmod

    ffmpeg = shutil.which("ffmpeg") or next((p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg")
                                             if os.path.exists(p)), None)
    if not ffmpeg:
        return ""
    wav, mp4 = TMP / f"{name}.wav", TMP / f"{name}.mp4"
    with wavmod.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SFX_RATE)
        w.writeframes(samples.tobytes())
    r = subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", gif, "-i", str(wav),
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", "10",
                        "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:a", "aac", "-b:a", "64k", str(mp4)],
                       capture_output=True, text=True, timeout=30)
    if r.returncode != 0 or not mp4.exists():
        log.warning("slot sound: ffmpeg failed: %s", r.stderr[-200:])
        return ""
    return str(mp4)


def slot_spin_clip(reels: tuple, coins_before: int, coins_after: int, verdict: str, won: int, hold_s: float = 7.0) -> tuple[str, float]:
    """The reels spin and stop left to right on `reels`, then the result shows. Returns (path, seconds until the last reel stops)."""
    rng = random.Random()
    strips = [[rng.choice(SLOT_SYMBOLS) for _ in range(12)] for _ in range(3)]
    stops = (14, 22, 30)                                  # the frame each reel lands on, at ten a second
    step, cell = 46, 110                                  # pixels a spinning reel moves per frame; distance between symbols
    frames = []
    for f in range(stops[2] + 1):
        cells = []
        for r in range(3):
            left = stops[r] - f
            if left <= 0:                                 # landed: a small bounce on the two frames after
                cells.append([(reels[r], {0: 9, -1: -4}.get(left, 0))])
                continue
            travel = left * step                          # how far above its resting place the result still is
            row = [(reels[r], -travel)]
            k = 1
            while -travel + k * cell < 120:               # the symbols passing through the window ahead of it
                row.append((strips[r][(k + r) % 12], -travel + k * cell))
                k += 1
            cells.append(row)
        frames.append(_slot_frame(cells, f"COINS {coins_before - SLOT_COST}", "", lit=f % 2 == 0))
    bottom = f"{verdict}!  +{won}" if won else "NO LUCK"
    for i in range(int(hold_s * 10)):
        blink = won and i % 4 < 2
        frames.append(_slot_frame([[(sym, 0)] for sym in reels], f"COINS {coins_after}", bottom, lit=i % 2 == 0,
                                  flash=(255, 240, 150) if blink and won >= 10 else None))
    path = TMP / "bacon-slot-spin.gif"
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100, loop=0)
    return str(path), stops[2] / 10


def led_frame(pattern: str, t: float) -> list[list[int]]:
    """The twelve light colours of a pattern at time t (seconds)."""
    def hsv(h, s=1.0, v=1.0):
        return [int(c * 255) for c in colorsys.hsv_to_rgb(h % 1.0, s, max(0.0, min(1.0, v)))]

    if pattern == "rainbow":
        return [hsv(i / LEDS + t * 0.35) for i in range(LEDS)]
    if pattern == "police":
        left = int(t * 4) % 2 == 0
        return [([255, 0, 0] if left else [0, 0, 0]) if i < LEDS // 2 else ([0, 0, 0] if left else [0, 0, 255])
                for i in range(LEDS)]
    if pattern == "fire":
        return [hsv(0.02 + 0.06 * random.random(), 1.0, 0.35 + 0.65 * random.random()) for _ in range(LEDS)]
    if pattern == "ocean":
        return [hsv(0.5 + 0.1 * math.sin(t * 1.2 + i * 0.6), 1.0, 0.45 + 0.4 * math.sin(t * 2 + i * 0.9)) for i in range(LEDS)]
    if pattern == "heartbeat":
        beat = t % 1.1
        v = max(math.exp(-((beat - 0.1) / 0.06) ** 2), 0.7 * math.exp(-((beat - 0.38) / 0.07) ** 2))
        return [[int(255 * v), 0, int(40 * v)]] * LEDS
    if pattern == "sparkle":
        return [[255, 255, 255] if random.random() < 0.18 else [8, 8, 24] for _ in range(LEDS)]
    return [hsv(random.random()) for _ in range(LEDS)]  # party


def bar(fraction: float, colour=(0, 200, 255)) -> list[list[int]]:
    """That fraction of the twelve lights lit (a volume bar, a timer running down)."""
    lit = max(0, min(LEDS, math.ceil(fraction * LEDS - 1e-9)))
    return [list(colour) if i < lit else [0, 0, 0] for i in range(LEDS)]


def slot_line(reels, verdict: str, won: int, after: int, refilled: bool) -> str:
    """What he calls out after a spin, like a casino host."""
    shown = ", ".join(reels)
    stake = "Fresh twenty on the house. " if refilled else ""
    if verdict == "JACKPOT":
        head = phrases.choose("slot", phrases.SLOT["jackpot"])
    elif won >= 10:
        head = phrases.choose("slot", phrases.SLOT["three"])
    elif won:
        head = phrases.choose("slot", phrases.SLOT["pair"])
    else:
        head = phrases.choose("slot", phrases.SLOT["none"])
    tail = f"Plus {won}. " if won else ""
    return f"{stake}{shown}. {head} {tail}{after} coins.".replace("  ", " ")


class Fun:
    def __init__(self, brain) -> None:
        self.brain = brain
        self.waiter: tuple[set, asyncio.Future] | None = None
        self.seen_at: dict[tuple, float] = {}  # robot event kind -> monotonic time it last came (offer)
        self.show_task: asyncio.Task | None = None
        self.face_task: asyncio.Task | None = None
        self.timers: list[dict] = []
        self.timer_task: asyncio.Task | None = None
        self.guard_task: asyncio.Task | None = None
        self.armed = False               # sentry mode is past its twenty seconds of grace
        self.guard_moved_at = 0.0        # when the sentry last turned its own head
        self.guard_ignore_until = 0.0    # a patrol leg has just started (its own servo twitch)
        self.guard_quiet_until = 0.0     # no new alert before this (an alert is playing out)
        self.sentry_clip = ""
        self.sightings: list[dict] = []
        self.volume: int | None = None
        self.brightness: int | None = None
        self.dark_ticks = self.light_ticks = 0
        self.want, self.want_ticks = None, 0   # the brightness the room calls for, and for how many readings
        self.night_asleep = False       # asleep because the lights went out (light wakes it again)
        self.unplugged = False          # believed to be running on battery
        self.peak = None                # highest battery level seen since it last charged
        self.low_said = False
        self.light = None               # last room light reading
        self.slot_queue: asyncio.Queue | None = None   # the slot machine is open while this is set
        self.game_events: asyncio.Queue | None = None   # games.py: every body event goes here while set
        self.slot_task: asyncio.Task | None = None
        self.slot_closed_at = 0.0
        self.reflex_last: tuple = ("none", 0, 0)   # how the last reflex game went: (how, ms, best)

    # -- body events ----------------------------------------------------------

    def offer(self, kind: tuple) -> bool:
        """A robot event arrived. True when a game was waiting for it (and took it)."""
        self.seen_at[kind] = time.monotonic()
        # While a game or act runs every motion and hand event is its own (a
        # finger at his camera mid-tickle is not a "someone's here" moment).
        if self.game_events is not None and (kind in BODY["anything"] or kind[0] in ("motion", "proximity")):
            self.game_events.put_nowait((kind, time.monotonic()))
            return True
        if self.slot_queue is not None and kind in SLOT_SPIN | SLOT_EXIT:
            self.slot_queue.put_nowait(kind)
            return True
        if self.waiter is None:
            return False
        kinds, fut = self.waiter
        if kind not in kinds or fut.done():
            return False
        fut.set_result((kind, time.monotonic()))
        return True

    async def wait_event(self, kinds: set, timeout_s: float, early: set = frozenset(), since: float = 0.0):
        """Wait for one of these robot events. (kind, when) or None. An event
        in `early` that already came after `since` counts at once."""
        for kind in early:
            at = self.seen_at.get(kind, 0.0)
            if since and at >= since:
                return (kind, at)
        fut = asyncio.get_running_loop().create_future()
        self.waiter = (set(kinds), fut)
        try:
            return await asyncio.wait_for(fut, timeout_s)
        except asyncio.TimeoutError:
            return None
        finally:
            self.waiter = None

    # -- screen ---------------------------------------------------------------

    async def show(self, mcp, path: str, seconds: float, fps: int = 0, hold: bool = False,
                   up_for: float | None = None) -> bool:
        """Hold a picture or play a silent clip on the screen, microphone left open.
        up_for: how long a held card stays before the face comes back (default: seconds)."""
        b = self.brain
        try:
            await b.call(mcp, "camera_preview", seconds=0)
            r = await b.call(mcp, "play_video", source=path, seconds=seconds, sound=False, mic=True, fps=fps, hold=hold)
        except Exception as exc:
            log.warning("show failed: %s", exc)
            return False
        b.video_on = bool(r.get("ok"))
        if not r.get("ok"):
            log.info("show %s: %s", Path(path).name, str(r)[:140])
        else:
            up = seconds if up_for is None else up_for
            gen = b.video_for(up)
            if self.face_task is not None and not self.face_task.done():
                self.face_task.cancel()
            self.face_task = asyncio.create_task(self._face_back(up, gen))
        return b.video_on

    async def _face_back(self, seconds: float, gen: int | None = None) -> None:
        """Put the face back when a picture or card leaves the screen. The
        camera viewfinder hides the face, and the firmware draws nothing while
        a video is up, so without this the stock yellow face showed through
        after a photo (27 Nov 2026)."""
        b = self.brain
        end = time.monotonic() + seconds + 4
        try:
            await asyncio.sleep(1.0)
            while time.monotonic() < end:
                playing = await b.with_robot(lambda mcp: b.call(mcp, "video_state"))
                if not playing.get("playing"):
                    break
                await asyncio.sleep(0.7)
            if gen is not None:
                b.video_ended(gen)
            await asyncio.sleep(0.3)
            if not b.asleep:
                await b.with_robot(lambda mcp: b.call(mcp, "set_avatar", face="idle"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.debug("face back: %s", exc)

    # -- photo booth ----------------------------------------------------------

    async def photo_booth(self, mcp, style: str = "cartoon") -> tuple[str, str]:
        """Viewfinder, light countdown, flash, photo, redraw, show. (what to say, styled file)."""
        b = self.brain
        style = style if style in STYLES else "cartoon"
        b.life.hold(40)
        self.stop_show()
        await b.use_face(mcp, "default")
        # He sits on a desk, so people are above him: tilt up and stay facing
        # the way he already is. No looking around; if a face is in view he
        # only nudges to centre it.
        try:
            yaw = round(float((await b.call(mcp, "get_head_angles")).get("yaw", 0)))
        except Exception:
            yaw = 0
        await b.call(mcp, "move_head", yaw=max(-90, min(90, yaw)), pitch=PHOTO_PITCH, speed="mid")
        await asyncio.sleep(0.6)
        try:
            await b.life.find_face(mcp, looks=3, search=False)
        except Exception as exc:
            log.warning("photo booth framing: %r", exc)
        await b.call(mcp, "camera_preview", seconds=6, restore=False)
        for colour, lit in (((255, 0, 0), 12), ((255, 150, 0), 8), ((0, 220, 60), 4)):
            await b.call(mcp, "set_leds", colors=bar(lit / LEDS, colour))
            await asyncio.sleep(0.9)
        await b.call(mcp, "set_all_leds", r=255, g=255, b=255)   # the flash
        photo = await b.call(mcp, "take_photo", question="photo booth")
        await b.call(mcp, "clear_leds")
        src = photo.get("image_path", "")
        if not src or not Path(src).exists():
            return "the camera did not fire", ""
        PHOTOS.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        original = PHOTOS / f"{stamp}.jpg"
        shutil.copyfile(src, original)
        styled = PHOTOS / f"{stamp}-{style}.jpg"
        try:
            how = await asyncio.to_thread(redraw, str(original), style, str(styled))
        except Exception as exc:
            log.warning("photo booth: %s", exc)
            return "took the photo but could not redraw it", ""
        await self.show(mcp, str(styled), 15)
        log.info("photo booth: %s (redrawn by the %s)", styled.name, how)
        return (f"Photo taken and redrawn as {style} art. It is on your screen for 15 seconds and saved in the photos folder. "
                "You can see it here: say one short, playful line about how he looks in it. If nobody is in the picture, say so "
                "and offer another go; never take another photo unless he asks. Other styles: "
                + ", ".join(s for s in STYLES if s != style) + "."), str(styled)

    async def draw(self, mcp, title: str, background: str, shapes) -> str:
        if isinstance(shapes, str):
            try:
                shapes = json.loads(shapes)
            except ValueError:
                return "shapes must be a JSON list of shape objects"
        if isinstance(shapes, dict):
            shapes = shapes.get("shapes") or []
        if not isinstance(shapes, list) or not shapes:
            return "shapes must be a JSON list of shape objects"
        clip, final, drawn = await asyncio.to_thread(doodle, shapes, background or "white", title)
        if not clip:
            return "none of those shapes could be drawn; use circle, ellipse, rect, line, polygon or text"
        self.brain.life.hold(25)
        shown = await self.show(mcp, clip, 20, fps=6)
        log.info("doodle %r: %d shapes, %s", title[:40], drawn, Path(final).name)
        return (f"Drew {drawn} shapes" + (". It is appearing on your screen now, shape by shape, and stays for a while."
                                          if shown else ", but the screen did not take it.")
                + " It is saved in the photos folder. Say one short proud line about your drawing.")

    # -- lights ---------------------------------------------------------------

    def stop_show(self) -> bool:
        task, self.show_task = self.show_task, None
        if task is None or task.done():
            return False
        task.cancel()
        return True

    def light_show(self, pattern: str, seconds: float = 20) -> str:
        pattern = pattern.strip().lower()
        self.stop_show()
        if pattern in ("off", "stop", "none"):
            asyncio.create_task(self._lights_off())
            return "Lights off."
        if pattern not in PATTERNS and pattern not in COLOURS:
            return f"Unknown pattern. Patterns: {', '.join(PATTERNS)}. Plain colours: {', '.join(c for c in COLOURS if c != 'off')}."
        seconds = max(2.0, min(float(seconds or 20), 3600.0 if pattern in COLOURS else 120.0))
        self.show_task = asyncio.create_task(self._light_show(pattern, seconds))
        return f"Lights: {pattern} for {seconds:.0f} seconds. He can say stop the lights."

    async def _lights_off(self) -> None:
        try:
            await self.brain.with_robot(lambda mcp: self.brain.call(mcp, "clear_leds"))
        except Exception as exc:
            log.debug("lights off: %s", exc)

    async def _light_show(self, pattern: str, seconds: float) -> None:
        b = self.brain

        async def run(mcp) -> None:
            start, frames = time.monotonic(), 0
            log.info("light show: %s for %.0f s", pattern, seconds)
            try:
                while (t := time.monotonic() - start) < seconds:
                    frames += 1
                    if pattern in COLOURS:
                        r, g, bl = COLOURS[pattern]
                        await b.call(mcp, "set_all_leds", r=r, g=g, b=bl)   # repainted: mood lights paint over it
                        await asyncio.sleep(2.0)
                    else:
                        await b.call(mcp, "set_leds", colors=led_frame(pattern, t))
                        await asyncio.sleep(0.03)
            finally:
                log.info("light show: %d frames in %.1f s", frames, time.monotonic() - start)
                await asyncio.shield(b.call(mcp, "clear_leds"))

        try:
            await b.with_robot(run)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.info("light show ended: %r", exc)

    # -- games ----------------------------------------------------------------

    async def reflex(self, mcp) -> str:
        """Lights red, then green after a random wait: tap the head or the screen."""
        b = self.brain
        b.life.hold(30)
        self.stop_show()
        # One clip holds both screens, red WAIT then green TAP!, so the change
        # needs no new video (a second video took about a second to appear and
        # the word TAP! came after the lights, 28 Nov 2026). The lights follow
        # the clip: they go green when the gateway has sent the first green frame.
        delay, fps = random.uniform(2.0, 5.0), 10
        clip = await asyncio.to_thread(reflex_clip, delay)
        await b.call(mcp, "set_all_leds", r=255, g=0, b=0)
        await self.show(mcp, clip, delay + 7, fps=fps)
        b.video_on = False            # the tap is the game, not "put the picture away"
        tap = asyncio.create_task(self.wait_event(BODY["tap"] | BODY["pet"], delay + 9))
        started, green_at = time.monotonic(), int(delay * fps) + 1
        while not tap.done() and time.monotonic() - started < delay + 2.5:
            sent = (await b.call(mcp, "video_state")).get("frames_sent")
            if isinstance(sent, (int, float)) and sent >= green_at:
                break
            if not isinstance(sent, (int, float)) and time.monotonic() - started >= delay:
                break                 # no frame count to follow: go by the clock
            await asyncio.sleep(0.03)
        # The clock starts when the screen is green, before the lights are sent: that
        # call can take most of a second, and a quick tap during it came out as
        # -695 ms (13 Dec 2026).
        go = time.monotonic()
        if tap.done() and tap.result():
            return await self._reflex_too_soon(mcp)
        await b.call(mcp, "set_all_leds", r=0, g=255, b=0)
        log.info("reflex: green after %.1f s (planned %.1f)", go - started, delay)
        try:
            hit = await asyncio.wait_for(tap, 6.0)
        except asyncio.TimeoutError:
            hit = None
        await b.call(mcp, "clear_leds")
        if not hit:
            await b.call(mcp, "stop_video")
            self.reflex_last = ("none", 0, 0)
            return "He never tapped. Six seconds went by. Tease him gently."
        ms = int((hit[1] - go) * 1000)
        log.info("reflex: %d ms", ms)
        if ms < REFLEX_MIN_MS:
            return await self._reflex_too_soon(mcp)   # pressed before he could have seen green
        state = self._state()
        best = state.get("reflex_best_ms")
        record = best is None or ms < best
        if record:
            state["reflex_best_ms"] = ms
            self._save(state)
        await self.show(mcp, card(f"{ms} ms", "new record!" if record else f"best {best} ms",
                                  bg=(0, 60, 130), name="reflex"), 5)
        self.reflex_last = ("record" if record else "time", ms, best or ms)
        return (f"His reaction time was {ms} milliseconds" + (", a new record." if record else f". The record is {best}.")
                + " (A touch is felt when the finger lifts, so about 300 is quick.) Say the number and react.")

    async def _reflex_too_soon(self, mcp) -> str:
        await self.brain.call(mcp, "clear_leds")
        await self.show(mcp, card("TOO SOON", bg=(60, 60, 60), name="reflex"), 3)
        self.reflex_last = ("soon", 0, 0)
        return "He tapped before the lights went green. Too soon! Tease him and offer another go."

    async def eight_ball(self, mcp) -> str:
        """The screen becomes an eight ball; a shake turns it over to the answer."""
        b = self.brain
        last_at, last = getattr(self, "eight_last", (0.0, ""))
        if time.monotonic() - last_at < 15:
            # The model sometimes calls this twice in a row, which put the ball back over the answer (28 Nov 2026).
            return f"The ball already answered: {last}. Say that in one short line and stop. Do not call eight_ball again until he asks a new question."
        b.life.hold(45)
        answer = random.choice(EIGHT_ANSWERS)
        ball, reveal = await asyncio.gather(asyncio.to_thread(eight_ball_clip), asyncio.to_thread(eight_answer_clip, answer))
        await b.call(mcp, "camera_preview", seconds=0)
        r = await b.call(mcp, "play_video", source=ball, seconds=40, sound=False, mic=True, fps=6, loop=True, hold=True)
        b.video_on = False        # a touch must not put the ball away
        if not r.get("ok"):
            log.info("eight ball screen: %s", str(r)[:120])
        # "Shake me!" is said before the ball is up: a friend who shakes at
        # once (during the line, or while the ball loads) still gets a fortune.
        hit = await self.wait_event(BODY["shake"] | {("screen", "tap")}, 25,
                                    early=BODY["shake"], since=time.monotonic() - 10)
        log.info("eight ball: %s -> %s", hit[0] if hit else "no shake", answer if hit else "-")
        if not hit:
            await b.call(mcp, "stop_video")
            return "He never shook you, so the ball stays silent. Tell him to ask again and give you a shake."
        self.light_show("sparkle", 5)
        await self.show(mcp, reveal, 10, fps=8)
        self.eight_last = (time.monotonic(), answer)
        return (f"The ball has spoken: {answer}. It is on your screen now. Say that answer in one short line, "
                "like a fortune teller. Do not change it.")

    def slot_open(self, grace_s: float = 3.0) -> bool:
        """The slot machine is on screen, or closed only a moment ago (the
        screen tap that closed it also reaches the brain as a wake)."""
        return self.slot_queue is not None or time.monotonic() - self.slot_closed_at < grace_s

    async def slot_machine(self, mcp) -> str:
        """Open the slot machine. It stays on the screen: every tap on his head
        spins, a tap on the screen closes it. Returns at once."""
        if self.slot_queue is not None:
            return "The slot machine is already open. A tap on your head spins, a tap on your screen closes it."
        state = self._state()
        coins = int(state.get("slot_coins", SLOT_START))
        self.slot_queue = asyncio.Queue()
        try:
            await self._slot_idle(mcp, state)
        except Exception:
            self.slot_queue = None
            raise
        self.slot_task = asyncio.create_task(self._slot_session())
        log.info("slot machine open, %d coins", coins)
        return (f"The slot machine is on your screen and stays there. He has {coins} coins. A tap on your head spins "
                "(a coin a spin), a tap on your screen closes the machine. You call out each spin yourself, so do not "
                "call this again for another spin. Say one short line inviting him to tap your head.")

    async def _slot_idle(self, mcp, state: dict) -> None:
        b = self.brain
        coins = int(state.get("slot_coins", SLOT_START))
        idle = await asyncio.to_thread(slot_idle_clip, tuple(state.get("slot_reels") or ("seven", "bacon", "seven")), coins)
        b.life.hold(SLOT_IDLE_S + 30)
        await b.call(mcp, "camera_preview", seconds=0)
        self.stop_show()
        await b.call(mcp, "play_video", source=idle, seconds=SLOT_IDLE_S + 30, sound=False, mic=True, fps=4, loop=True, hold=True)
        b.video_on = False        # a head tap is the lever, not "put the video away"

    async def _slot_session(self) -> None:
        b, queue = self.brain, self.slot_queue
        reason = "idle"
        try:
            while True:
                try:
                    kind = await asyncio.wait_for(queue.get(), SLOT_IDLE_S)
                except asyncio.TimeoutError:
                    break
                if kind in SLOT_EXIT:
                    reason = "tap on the screen"
                    break
                await self._slot_spin()
                # Taps made while the reels turned and he talked do not count (the head
                # sensor also reports strokes nobody made while he speaks), but leaving does.
                late = [queue.get_nowait() for _ in range(queue.qsize())]
                if any(k in SLOT_EXIT for k in late):
                    reason = "tap on the screen"
                    break
        except asyncio.CancelledError:
            reason = "cancelled"
            raise
        except Exception as exc:
            log.warning("slot machine stopped: %s", exc)
            reason = "error"
        finally:
            self.slot_queue, self.slot_closed_at = None, time.monotonic()
            coins = int(self._state().get("slot_coins", SLOT_START))
            log.info("slot machine closed (%s), %d coins", reason, coins)
            b.life.hold_until = time.monotonic()   # the head may move again

            async def close(mcp):
                await b.call(mcp, "stop_video")
                await b.say(mcp, f"Cashing out with {coins} coins. Come back soon." if reason != "idle"
                            else "Closing the slot machine.")
            try:
                await b.with_robot(close)
            except Exception as exc:
                log.warning("slot machine close failed: %s", exc)

    async def _slot_spin(self) -> None:
        b = self.brain
        state = self._state()
        coins = int(state.get("slot_coins", SLOT_START))
        refilled = coins < SLOT_COST
        if refilled:
            coins = SLOT_START
        reels = tuple(random.choices(SLOT_SYMBOLS, weights=SLOT_WEIGHTS, k=3))
        won, verdict = slot_pay(reels)
        after = coins - SLOT_COST + won
        clip, spin_s = await asyncio.to_thread(slot_spin_clip, reels, coins, after, verdict, won)
        sound_s = 0.0
        if SLOT_SOUND and spin_s > 0:
            try:
                samples, sound_s = await asyncio.to_thread(slot_sounds, (1.4, 2.2, spin_s), won, verdict)
                clip = await asyncio.to_thread(with_sound, clip, samples, "bacon-slot-spin") or clip
                if not clip.endswith(".mp4"):
                    sound_s = 0.0
            except Exception as exc:
                log.warning("slot sound failed: %s", exc)
        state["slot_coins"], state["slot_reels"] = after, list(reels)
        state["slot_best"] = max(int(state.get("slot_best", 0)), won)
        self._save(state)
        log.info("slot machine: %s -> %s, +%d, coins %d", " ".join(reels), verdict, won, after)
        self.light_show("party", spin_s + 1.5)
        line = slot_line(reels, verdict, won, after, refilled)

        async def spin(mcp):
            await b.call(mcp, "play_video", source=clip, seconds=spin_s + 7, sound=bool(sound_s), mic=True, fps=10, hold=True)
            b.video_on = False
            await asyncio.sleep(max(spin_s + 1.3, sound_s + 0.2))   # speak once the reels and the jingle are done
            if won >= 10:
                self.light_show("rainbow", 6)
            elif won:
                self.light_show("sparkle", 4)
            await b.say(mcp, line)
            await asyncio.sleep(1.0)
            await self._slot_idle(mcp, state)

        await b.with_robot(spin)

    async def wait_for_body(self, action: str, seconds: float) -> str:
        action = action.strip().lower()
        kinds = BODY.get(action)
        if kinds is None:
            return f"action must be one of: {', '.join(BODY)}"
        log.info("waiting for %s", action)
        hit = await self.wait_event(kinds, max(2.0, min(float(seconds or 15), 30.0)))
        log.info("waited for %s: %s", action, hit[0] if hit else "nothing")
        if not hit:
            return f"Nothing happened: no {action} in time."
        return f"It happened: {hit[0][0]} {hit[0][1].replace('_', ' ')}."

    # -- timer ----------------------------------------------------------------

    async def start_timer(self, mcp, minutes: float, label: str, show: bool) -> str:
        minutes = max(0.1, min(float(minutes), 180.0))
        now = time.monotonic()
        label = (label or "").strip()[:60]
        if re.fullmatch(r"(?i)(a |the |my )?(timer|countdown|\d+[\w ]*(second|minute|hour)s?( timer)?)\W*", label):
            label = ""   # "Time's up! timer" (12 Dec 2026): a label that only says it is a timer is no label
        timer = {"end": now + minutes * 60, "total": minutes * 60, "label": label,
                 "show": show, "shown": False}
        self.timers.append(timer)
        if self.timer_task is None or self.timer_task.done():
            self.timer_task = asyncio.create_task(self._run_timers())
        shown = ""
        if show and minutes <= 10:
            if await self._show_countdown(mcp, timer):
                shown = " The countdown is on your screen; a tap on your head hides it."
        elif show:
            shown = " The full-screen countdown comes up for the last ten minutes."
        return (f"Timer set for {minutes:g} minutes. Your base lights show the time running down and you will call out "
                f"when it ends.{shown} Timers are lost if your brain restarts.")

    async def _show_countdown(self, mcp, timer: dict) -> bool:
        """Full-screen countdown for the time this timer has left (at most ten minutes)."""
        timer["shown"] = True  # one attempt per timer, so a refusal does not repeat every tick
        seconds = int(timer["end"] - time.monotonic())
        if seconds <= 0:
            return False
        clip = await asyncio.to_thread(countdown_clip, seconds, timer["label"])
        return bool(clip) and await self.show(mcp, clip, seconds + 1, fps=1)

    def timer_left(self) -> list[tuple[str, float]]:
        now = time.monotonic()
        return [(t["label"], t["end"] - now) for t in self.timers if t["end"] > now]

    def cancel_timers(self) -> str:
        n, self.timers = len(self.timers), []
        return f"Cancelled {n} timer{'s' if n != 1 else ''}." if n else "No timer was running."

    async def _run_timers(self) -> None:
        b = self.brain
        while self.timers:
            nearest = min(t["end"] for t in self.timers) - time.monotonic()
            await asyncio.sleep(max(0.2, min(nearest, 2 if nearest < 20 else 5 if nearest < 120 else 10)))
            now = time.monotonic()
            for t in [t for t in self.timers if t["end"] <= now]:
                self.timers.remove(t)
                b.announce(f"Time's up! {t['label']}".strip() if t["label"] else "Time's up!", leds=(255, 0, 0),
                           urgent=True, source="timer", repeat_ok=True)
                b.say_announcements()
            idle = not b.engaged() and (self.show_task is None or self.show_task.done())
            due = [t for t in self.timers if t["show"] and not t["shown"] and t["end"] - now <= 600]
            if due and idle:
                async def countdown(mcp, t=min(due, key=lambda x: x["end"])):
                    if (await b.call(mcp, "video_state")).get("playing"):
                        return False  # never cover a video or picture that is up; try again next tick
                    return await self._show_countdown(mcp, t)
                try:
                    await b.with_robot(countdown)
                except Exception as exc:
                    log.debug("timer countdown: %s", exc)
            if self.timers and not b.engaged() and (self.show_task is None or self.show_task.done()):
                t = min(self.timers, key=lambda x: x["end"])
                left = max(0.0, (t["end"] - now) / t["total"])
                colour = (0, 200, 255) if left > 0.25 else (255, 120, 0) if left > 0.1 else (255, 0, 0)
                try:
                    await b.with_robot(lambda mcp: b.call(mcp, "set_leds", colors=bar(left, colour)))
                except Exception as exc:
                    log.debug("timer lights: %s", exc)

    # -- desk guard -----------------------------------------------------------
    # Sentry mode: a red lens on the screen, dim red lights, the head sweeping
    # the room. A face in the camera, a touch, a lift or a hand close to it
    # sets it off: the live camera on screen (they see themselves), red
    # blinks, a flash and a snapshot, then a GOTCHA mugshot, police lights
    # and a warning. The photo is kept in photos/ (and more on the SD card).

    GUARD_LINES = phrases.GUARD
    GUARD_EVENTS = {"touch": "touch", "screen": "touch", "proximity": "wave"}

    def guarding(self) -> bool:
        return self.guard_task is not None and not self.guard_task.done()

    def guard(self, on: bool) -> str:
        if self.guarding():
            if on:
                return "Sentry mode is already on. Say one short, calm line."
            self.guard_task.cancel()
            self.guard_task = None
            return "Sentry mode off. " + self.guard_report()
        elif not on:
            return "You were not on guard. " + self.guard_report()
        self.sightings = []
        self.guard_task = asyncio.create_task(self._guard())
        return (f"Sentry mode on for up to {GUARD_MINUTES:g} minutes. Your screen shows a red lens and you arm in twenty "
                "seconds, so he can walk away. A face, a touch, a lift or a hand close to you sets you off and you keep a "
                "photo. He ends it by saying your name and 'stand down' or asking who came by. Say one short, calm line.")

    def stand_down(self) -> str:
        """End sentry mode now. Returns the short line to say ("" if it was not on)."""
        if not self.guarding():
            return ""
        n = len(self.sightings)
        self.guard(False)
        log.info("guard: stood down, %d alerts", n)
        return "Standing down. " + ("Nobody came by." if not n else
                                    f"I caught {n} intruder{'s' if n != 1 else ''}. The photos are saved.")

    def guard_report(self) -> str:
        if not self.sightings:
            return "Nobody came by."
        what = {"face": "saw a face", "touch": "was touched", "lift": "was picked up", "wave": "saw a hand close up"}
        times = ", ".join(f"{what.get(s['why'], s['why'])} at {s['at']}" for s in self.sightings)
        return f"{len(self.sightings)} alert{'s' if len(self.sightings) != 1 else ''}: {times}. The photos are in the photos folder."

    async def guard_event(self, kind: tuple) -> bool:
        """A robot event while armed. True when it set the alarm off (or was the robot's own doing)."""
        if kind == ("screen", "swipe_left") and self.guarding():
            # The owner's way out without the voice: swipe left on the lens.
            line = self.stand_down()
            asyncio.create_task(self.brain.quick_say(line, "calm"))
            return True
        if not self.armed:
            return False
        why = "lift" if kind in (("motion", "picked_up"), ("motion", "shake")) or str(kind[1]).startswith("head_") \
            else self.GUARD_EVENTS.get(kind[0])
        if why is None:
            return False
        now = time.monotonic()
        # Its own head moving and its own voice set the touch sensor off: not an intruder.
        if now - self.guard_moved_at < 1.2 or now < self.guard_quiet_until or now < self.guard_ignore_until:
            log.info("guard: %s/%s ignored (its own movement or an alert in progress)", *kind)
            return True
        asyncio.create_task(self._alarm(why))
        return True

    async def _card_burst(self, why: str) -> None:
        try:
            import sdcard
            await self.brain.with_robot(lambda mcp: sdcard.guard_burst(self.brain.call, mcp, why))
        except Exception as exc:
            log.debug("guard burst: %s", exc)

    async def _snapshot(self, mcp) -> str:
        """Live camera on the screen so the intruder sees themselves, then a
        flash and a snapshot. Returns the photo's path ("" if the camera failed)."""
        b = self.brain
        self.stop_show()
        await b.call(mcp, "stop_video")   # the sentry lens gives the screen to the camera
        try:
            await b.life.find_face(mcp, looks=2, search=False)   # centre the intruder; no time to go looking
        except Exception as exc:
            log.debug("guard framing: %s", exc)
        await b.call(mcp, "camera_preview", seconds=4, restore=False)
        for _ in range(3):                # red blinks: "you're being recorded"
            await b.call(mcp, "set_all_leds", r=255, g=0, b=0)
            await asyncio.sleep(0.35)
            await b.call(mcp, "clear_leds")
            await asyncio.sleep(0.35)
        await b.call(mcp, "set_all_leds", r=255, g=255, b=255)   # the flash
        photo = await b.call(mcp, "take_photo", question="sentry snapshot")
        await b.call(mcp, "clear_leds")
        return photo.get("image_path", "") if isinstance(photo, dict) else ""

    async def _alarm(self, why: str, photo: str = "") -> None:
        b = self.brain
        self.guard_quiet_until = time.monotonic() + 25
        try:
            snap = await b.with_robot(self._snapshot)
        except Exception as exc:
            log.debug("guard snapshot: %s", exc)
            snap = ""
        if snap and Path(snap).exists():
            if photo and photo != snap:
                Path(photo).unlink(missing_ok=True)   # the face-check frame; the snapshot is better
            photo = snap
        elif not photo:
            try:
                photo = await b.quiet_photo(even_if_talking=True)
            except Exception as exc:
                log.debug("guard photo: %s", exc)
        now = dt.datetime.now()
        kept = ""
        if photo and Path(photo).exists():
            PHOTOS.mkdir(parents=True, exist_ok=True)
            kept = str(PHOTOS / f"guard-{now.strftime('%Y%m%d-%H%M%S')}-{why}.jpg")
            shutil.move(photo, kept)
        self.sightings.append({"at": now.strftime("%-I:%M %p"), "photo": kept, "why": why})
        asyncio.create_task(self._card_burst(why))  # more photos, kept on the robot's own memory card
        log.info("guard: alert (%s), photo %s", why, Path(kept).name if kept else "none")
        self.light_show("police", 7)
        try:
            poster = await asyncio.to_thread(mugshot, kept, now.strftime("%-I:%M %p"), why) if kept \
                else card("ALERT", "you are on camera", bg=(150, 0, 0), name="alert")
            await b.with_robot(lambda mcp: self.show(mcp, poster, 14, hold=True))
        except Exception as exc:
            log.debug("guard card: %s", exc)
        await b.quick_say(phrases.choose("guard_" + why, self.GUARD_LINES[why]), "angry")
        self.guard_quiet_until = time.monotonic() + 15
        if self.guarding():
            # Straight back to the lens (not the everyday face) once the warning is said.
            if self.face_task is not None and not self.face_task.done():
                self.face_task.cancel()
            try:
                await b.with_robot(lambda mcp: self._sentry_tick(mcp, 0))
            except Exception as exc:
                log.debug("guard screen: %s", exc)

    # The patrol: a slow figure of eight, side to side and up and down, never
    # parked. He stops for a moment at each end and in the middle to take the
    # photo he checks for faces. Slow moves (tested 9 Dec 2026: nine legs at
    # 30 deg/s, no touch or motion events) do not set his own alarms off, so
    # touch and pick-up stay live while he moves.
    PATROL = ((-40, 22), (-20, 32), (0, 22), (20, 12), (40, 22), (20, 32), (0, 22), (-20, 12))
    PATROL_DPS = max(6, min(30, int(os.environ.get("BACON_GUARD_PAN_DPS", "14"))))

    async def _patrol_move(self, mcp, yaw: int, pitch: int, screen: bool = False) -> None:
        if screen:   # put the lens and the red lights back if something took them
            await self._sentry_screen(mcp)
        self.guard_ignore_until = time.monotonic() + 0.4   # the servo's start-up twitch, no more
        await self.brain.call(mcp, "move_head", yaw=yaw, pitch=pitch, speed=self.PATROL_DPS)

    async def _sentry_tick(self, mcp, yaw: int) -> None:
        """Keep the sentry face and lights up, and turn the head to the next spot."""
        await self._sentry_screen(mcp)
        self.guard_moved_at = time.monotonic()
        await self.brain.call(mcp, "move_head", yaw=yaw, pitch=22, speed="low")
        self.guard_moved_at = time.monotonic()

    async def _sentry_screen(self, mcp) -> None:
        b = self.brain
        if not (await b.call(mcp, "video_state")).get("playing"):
            await b.call(mcp, "camera_preview", seconds=0)
            r = await b.call(mcp, "play_video", source=self.sentry_clip, seconds=590, sound=False, mic=True, fps=4, loop=True, hold=True)
            b.video_on = False   # a touch must not put this screen away; it sets the alarm off instead
            if not r.get("ok"):
                log.info("guard screen: %s", str(r)[:120])
        if self.show_task is None or self.show_task.done():
            await b.call(mcp, "set_all_leds", r=45, g=0, b=0)

    async def _guard(self) -> None:
        b = self.brain
        self.sentry_clip = await asyncio.to_thread(sentry_clip)
        log.info("guard: on")
        try:
            try:
                await b.with_robot(lambda mcp: self._sentry_tick(mcp, 0))
            except Exception as exc:
                log.info("guard screen: %r", exc)
            await asyncio.sleep(20)
            self.armed = True
            self.guard_quiet_until = 0.0
            end = time.monotonic() + GUARD_MINUTES * 60
            step, at = 0, (0, 22)
            while time.monotonic() < end and len(self.sightings) < 8:
                if b.engaged() or time.monotonic() < self.guard_quiet_until:
                    await asyncio.sleep(1)
                    continue
                yaw, pitch = self.PATROL[step % len(self.PATROL)]
                look = step % 2 == 0          # the two ends and the middle: stop and take a photo
                step += 1
                path, n = "", 0
                try:
                    await b.with_robot(lambda mcp: self._patrol_move(mcp, yaw, pitch, screen=look))
                    await asyncio.sleep(max(abs(yaw - at[0]), abs(pitch - at[1])) / self.PATROL_DPS)
                    at = (yaw, pitch)
                    if not look or not self.armed or time.monotonic() < self.guard_quiet_until:
                        continue
                    await asyncio.sleep(0.6)   # let the head settle so the photo is sharp
                    path = await b.quiet_photo()
                    n = await asyncio.to_thread(b.senses._faces, path) if path else 0
                except Exception as exc:
                    log.debug("guard look: %s", exc)
                    await asyncio.sleep(1)
                    continue
                if n:
                    await self._alarm("face", path)
                elif path:
                    Path(path).unlink(missing_ok=True)
        finally:
            self.armed = False
            log.info("guard: off, %d alerts", len(self.sightings))
            asyncio.create_task(self._guard_cleanup())

    async def _guard_cleanup(self) -> None:
        b = self.brain

        async def tidy(mcp):
            await b.call(mcp, "stop_video")   # also gives the held lens frame back to the face
            await b.call(mcp, "clear_leds")
            if not b.asleep:
                await b.call(mcp, "set_avatar", face="idle")
                if not b.busy.locked():
                    await b.call(mcp, "move_head", yaw=0, pitch=life.EYE_LEVEL, speed="low")

        try:
            await b.with_robot(tidy)
        except Exception as exc:
            log.debug("guard cleanup: %s", exc)

    # -- screen gestures ------------------------------------------------------

    async def on_screen(self, gesture: str) -> None:
        b = self.brain
        if gesture in ("swipe_up", "swipe_down"):
            async def act(mcp):
                if SPEAKER_VOLUME:     # the owner keeps the speaker at one level: a swipe only re-asserts it
                    self.volume = SPEAKER_VOLUME
                else:
                    if self.volume is None:
                        info = await b.call(mcp, "get_device_info")
                        self.volume = int((info.get("audio_speaker") or {}).get("volume", 70))
                    self.volume = max(10, min(100, self.volume + (15 if gesture == "swipe_up" else -15)))
                await b.call(mcp, "set_volume", volume=self.volume)
                await b.call(mcp, "set_leds", colors=bar(self.volume / 100, (0, 200, 255)))
                if not b.busy.locked():
                    await self.show(mcp, card(f"{self.volume}", "volume", name="volume"), 2)
                await asyncio.sleep(1.5)
                await b.call(mcp, "clear_leds")
            log.info("screen: volume %s", f"stays at {SPEAKER_VOLUME}" if SPEAKER_VOLUME
                     else "up" if gesture == "swipe_up" else "down")
            await b.with_robot(act)
        elif gesture == "swipe_left":
            log.info("screen: stop everything")
            stopped = self.stop_show()
            b.life.set_follow(False)
            await b.interrupt()
            if await b.stop_video() or stopped:
                return
            await b.with_robot(lambda mcp: b.call(mcp, "clear_leds"))
        elif gesture == "swipe_right":
            if b.busy.locked():
                return
            now = dt.datetime.now()
            small = now.strftime("%A %-d %B")
            left = self.timer_left()
            if left:
                secs = int(min(s for _, s in left))
                small = f"timer {secs // 60}:{secs % 60:02d} left"
            log.info("screen: clock card")
            await b.with_robot(lambda mcp: self.show(mcp, card(now.strftime("%-I:%M"), small, name="clock"), 6))
        elif gesture == "hold":
            if b.engaged():
                return
            log.info("screen: long press, going to sleep")
            b.asleep = True
            b.sleep_task = asyncio.create_task(b.sleep())

    # -- room light and battery -----------------------------------------------

    async def ambient_tick(self, tick: int) -> None:
        """Every 15 s while nothing else is going on."""
        b = self.brain
        if not (AMBIENT or NIGHT_SLEEP or BATTERY_TALK or BLINK) or b.busy.locked() or b.starting:
            return

        async def read(mcp):
            # The firmware does the blinking (a random gap each time) once told to. Told again
            # every minute, because a restarted robot forgets; never while asleep, eyes shut.
            want = BLINK and not b.asleep
            if want != getattr(self, "blinking", None) or (want and tick % 4 == 0):
                await b.call(mcp, "set_blink", enabled=want)
                self.blinking = want
            sensors = await b.call(mcp, "sensors_read")
            info = await b.call(mcp, "get_device_info") if tick % 4 == 0 else {}
            return sensors, info

        try:
            sensors, info = await b.with_robot(read)
        except Exception as exc:
            log.debug("ambient: %s", exc)
            return
        if not b.busy.locked():
            b.senses.note_rest(sensors)  # how gravity reads at rest, for telling a lift from a slide
        light = sensors.get("light")
        if isinstance(light, (int, float)):
            self.light = light
            await self._room_light(light, (info.get("screen") or {}).get("brightness"))
        battery = info.get("battery") or {}
        self.battery_now = (battery.get("level"), battery.get("charging"))   # for "how are you?" (Brain.state_line)
        if BATTERY_TALK and isinstance(battery.get("charging"), bool):
            self._battery(bool(battery["charging"]), battery.get("level"))

    def screen_level(self, light: float | None = None) -> int:
        """Screen brightness for the room light (the last reading if none)."""
        light = self.light if light is None else light
        if self.brain.asleep:
            return 15
        if light is None:
            return 75
        return 25 if light <= DARK else 45 if light <= DIM else 75

    async def set_screen_now(self, mcp) -> None:
        """Going to sleep or waking: set the brightness at once instead of
        waiting for two ambient readings to agree (up to a minute or more,
        5 Dec 2026: the screen stayed dim after a wake)."""
        if not AMBIENT:
            return
        want = self.screen_level()
        await self.brain.call(mcp, "set_brightness", brightness=want)
        self.brightness = self.want = want
        self.want_ticks = 2

    async def _room_light(self, light: float, brightness_now) -> None:
        b = self.brain
        if isinstance(brightness_now, int) and self.brightness is None:
            self.brightness = brightness_now
        self.dark_ticks = self.dark_ticks + 1 if light <= DARK else 0
        self.light_ticks = self.light_ticks + 1 if light > DARK * 3 + 4 else 0
        hour = dt.datetime.now().hour
        if NIGHT_SLEEP and not b.asleep and self.dark_ticks >= 8 and (hour >= 21 or hour < 7) and not b.engaged():
            log.info("lights out (light %s): going to sleep", light)
            self.night_asleep = True
            b.asleep = True
            b.sleep_task = asyncio.create_task(b.sleep())
        elif self.night_asleep and b.asleep and self.light_ticks >= 2:
            log.info("lights back (light %s): waking quietly", light)
            self.night_asleep = False
            await b.wake_up(quiet=True)
        if not b.asleep:
            self.night_asleep = False
        if not AMBIENT:
            return
        want = self.screen_level(light)
        # Two readings in a row must agree (a hand passing over the sensor is one).
        self.want_ticks = self.want_ticks + 1 if want == self.want else 1
        self.want = want
        if self.brightness is not None and want != self.brightness and self.want_ticks >= 2:
            try:
                await b.with_robot(lambda mcp: b.call(mcp, "set_brightness", brightness=want))
                log.info("screen brightness %s -> %s (light %s)", self.brightness, want, light)
                self.brightness = want
            except Exception as exc:
                log.debug("brightness: %s", exc)

    def _battery(self, charging: bool, level) -> None:
        """A full battery also reports "not charging", so being unplugged is
        only believed once the level has dropped two points below its peak."""
        b = self.brain
        if not isinstance(level, (int, float)):
            return
        if charging:
            if self.unplugged:
                b.announce(phrases.text("plugged"), source="battery", mood=phrases.LINES["plugged"][0])
            self.unplugged, self.low_said, self.peak = False, False, level
            return
        self.peak = max(self.peak if self.peak is not None else level, level)
        if not self.unplugged and level <= self.peak - 2:
            self.unplugged = True
            b.announce(phrases.text("unplugged"), source="battery", mood=phrases.LINES["unplugged"][0])
        if level <= 20 and not self.low_said:
            self.low_said = True
            b.announce(phrases.text("battery_low", level=int(level)), urgent=True, source="battery", mood="sad")

    # -- state ----------------------------------------------------------------

    def _state(self) -> dict:
        try:
            return json.loads(STATE.read_text())
        except Exception:
            return {}

    def _save(self, state: dict) -> None:
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps(state, indent=2))
        except OSError as exc:
            log.debug("state not saved: %s", exc)


def countdown_clip(seconds: int, label: str = "") -> str:
    """A one-frame-per-second countdown as a GIF the gateway can play. '' on failure."""
    from PIL import Image
    try:
        frames = []
        for left in range(seconds, -1, -1):
            frac = left / max(1, seconds)
            bg = (16, 18, 30) if frac > 0.1 else (110, 0, 0)
            frames.append(Image.open(card(f"{left // 60}:{left % 60:02d}", label or "timer", bg=bg, name="tick"))
                          .convert("P", palette=Image.ADAPTIVE, colors=16))
        path = TMP / "bacon-countdown.gif"
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=1000)
        return str(path)
    except Exception as exc:
        log.warning("countdown clip: %s", exc)
        return ""
