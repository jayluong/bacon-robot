"""Three live-demo acts that use Bacon's own senses, run by the brain itself
(no model round trips once an act starts, so they keep pace with a room).

Colour thief ("steal this colour", "colour thief")
    Hold something brightly coloured up to his face. He takes one photo,
    finds its strongest colour, slurps it up and the colour fills his lights.
    "Give it back" spits it out again with a burp.

Ticklish ("are you ticklish?")
    He swears he isn't. Bring a finger slowly to his nose (the proximity
    sensor, at the camera) or stroke his head: a tickle meter fills his lights
    front to back, green, amber, red, and his face goes from smug to alarmed.
    A finger right at his nose that then pulls away, or a full meter from
    strokes, makes him sneeze. Three sneezes and he has had enough.

Catch the firefly ("let's catch a firefly")
    A firefly is loose in his lights. Pick him up (or tip him on the desk) and
    tilt him: it rolls like a marble on a tray, front to back along the two
    light strips on top of his head and across from one strip to the other.
    Hold it still on the gold light and he swallows it. Three to catch.

Calibration ("calibrate your senses")
    He talks the owner through it: tip him left, tip him forward, bring a
    finger to the camera. Each step ends with a green flash and "Got it". The
    readings are kept in the profile (state/acts.json) and used from then on.

His twelve lights are two strips of six on the top edges of his head: 0 to 5
on his left, front to back, and 6 to 11 on his right, back to front (checked
on the robot 14 Dec 2026).

A stolen colour carries over: the firefly glows in it, and a sneeze blows it
out. Sounds come from ElevenLabs when a key is set (made once, then cached)
and from simple synthesised ones otherwise.

The robot reads its sensors through the same gate as speech, so the parts
that watch the sensors stay silent; lines are said between them.
"""
from __future__ import annotations

import asyncio
import colorsys
import logging
import math
import os
import random
import re
import time
import json
import wave
from pathlib import Path

import fun
import lines as phrases
import moods
import paths
import sounds

log = logging.getLogger("bacon.acts")

LEDS = fun.LEDS

COLOUR_ASK = re.compile(r"(?i)\bsteal\b.{0,25}\bcolou?rs?\b|\bcolou?r[- ]?thief\b"
                        r"|\b(eat|slurp|suck up|drink)\b.{0,20}\bcolou?rs?\b")
GIVE_BACK = re.compile(r"(?i)\b(give|spit|put|bring)\b.{0,25}\bback\b|\breturn\b.{0,20}\bcolou?r\b")
TICKLE_ASK = re.compile(r"(?i)\bticklish\b|\btickl(e|ing)\b.{0,20}\b(you|bacon|your nose|him)\b"
                        r"|\b(let'?s|let me|can i|try to)\s+tickle\b")
FIREFLY_ASK = re.compile(r"(?i)\bfire[- ]?fl(y|ies)\b")
CALIBRATE_ASK = re.compile(r"(?i)\bcalibrat\w*\b|\btune (up )?your (senses|sensors)\b")
STOP = re.compile(r"(?i)\b(stop|quit|enough|end the game|game over|i give up)\b")

STOLEN_KEEP_S = 300          # a stolen colour is still "in him" for this long
TMP = fun.TMP
CALIBRATION = paths.STATE_DIR / "acts.json"

# The two light strips, each listed front to back.
LEFT = (0, 1, 2, 3, 4, 5)
RIGHT = (11, 10, 9, 8, 7, 6)
ROWS = len(LEFT)
OFF = [0, 0, 0]


def strips(left_rows, right_rows=None) -> list[list[int]]:
    """A frame from each strip's colours, front row first (right copies left when not given)."""
    right_rows = left_rows if right_rows is None else right_rows
    frame = [list(OFF) for _ in range(LEDS)]
    for i, c in zip(LEFT, left_rows):
        frame[i] = [int(v) for v in c]
    for i, c in zip(RIGHT, right_rows):
        frame[i] = [int(v) for v in c]
    return frame


def rows_lit(n: int, colour, edge=None) -> list[list[int]]:
    """Rows from the front lit in a colour (both strips), an optional edge colour on the next row."""
    rows = [list(colour) if r < n else list(OFF) for r in range(ROWS)]
    if edge is not None and 0 <= n < ROWS:
        rows[n] = list(edge)
    return strips(rows)

# -- sounds -----------------------------------------------------------------

# kind -> (what to ask ElevenLabs for, seconds)
EFFECTS = {
    "slurp": ("a short cartoon slurp, like sucking the last drops of a milkshake through a straw, ending in a small pop", 1.6),
    "burp": ("a short cute cartoon burp", 1.0),
    "sneeze": ("a realistic human sneeze, close up: two quick gasping breaths in, ah... ah..., "
               "then one loud explosive CHOO, then silence. No music, no other sounds.", 2.6),
    "gulp": ("a single cartoon gulp, swallowing something small", 0.8),
}
SNEEZE_SAID = "[sneezing] Ah... ah... ACHOO!"   # the sneeze when there is no sound for it
BURP_SAID = "[burping] Buuurp."


def _synth(kind: str):
    """A stand-in for an effect, as 16 kHz float samples, or None (the line is said instead)."""
    import numpy as np

    tone = fun._tone
    if kind == "slurp":
        n = int(fun.SFX_RATE * 1.2)
        noise = np.random.default_rng(7).standard_normal(n) * 0.12
        t = np.arange(n) / fun.SFX_RATE
        warble = np.sin(2 * np.pi * (300 + 500 * (1 - t / t[-1])) * t) * 0.25 * (0.6 + 0.4 * np.sin(2 * np.pi * 9 * t))
        out = (noise + warble) * np.minimum(1, t / 0.05)
        pop = tone(900, 0.06, 0.6, "sine", slide=-500, decay=40)
        return np.concatenate([out, pop])
    if kind == "gulp":
        return np.concatenate([tone(220, 0.12, 0.6, "sine", slide=-120, decay=12), np.zeros(800),
                               tone(160, 0.15, 0.5, "sine", slide=-80, decay=10)])
    return None


def sound(kind: str) -> str:
    """A WAV for this effect, or "" when the act should say its line instead."""
    what, seconds = EFFECTS[kind]
    if sounds.enabled():
        try:
            return sounds.effect(what, seconds)
        except Exception as exc:
            log.warning("acts: no %s sound from ElevenLabs (%r); using a stand-in", kind, exc)
    samples = _synth(kind)
    if samples is None:
        return ""
    import numpy as np

    path = TMP / f"bacon-act-{kind}.wav"
    if not path.exists():
        peak = float(np.max(np.abs(samples))) or 1.0
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(fun.SFX_RATE)
            w.writeframes((samples / peak * 0.6 * 32767).astype(np.int16).tobytes())
    return str(path)


def warm_sounds() -> None:
    """Make every effect now, so the first show does not wait on ElevenLabs."""
    for kind in EFFECTS:
        try:
            sound(kind)
        except Exception as exc:
            log.debug("acts: warm %s: %r", kind, exc)


# -- colour thief -------------------------------------------------------------

# hue (degrees) where each name starts, in order around the wheel
HUE_NAMES = ((0, "red"), (14, "orange"), (42, "yellow"), (70, "green"), (160, "teal"), (195, "blue"),
             (255, "purple"), (290, "pink"), (340, "red"))
FLAVOURS = {
    "red": "strawberries", "orange": "orange soda", "yellow": "lemon drops", "green": "lime",
    "teal": "mint", "blue": "blueberries", "purple": "grape jelly", "pink": "bubblegum",
}


def colour_name(rgb) -> str:
    h, _, _ = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    deg = h * 360
    name = "red"
    for start, n in HUE_NAMES:
        if deg >= start:
            name = n
    return name


def led_colour(rgb) -> tuple[int, int, int]:
    """The camera's colour made bold enough to read on the lights."""
    h, s, _ = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    r, g, b = colorsys.hsv_to_rgb(h, max(0.85, s), 1.0)
    return int(r * 255), int(g * 255), int(b * 255)


def dominant_colour(path: str, min_share: float = 0.05) -> tuple[tuple[int, int, int], str, float] | None:
    """The strongest colour in the middle of a photo: (rgb as seen, its name,
    share of the middle it covers). None when nothing in the middle is
    colourful enough (a grey shirt, a dark room, nothing held up)."""
    import numpy as np
    from PIL import Image

    im = Image.open(path).convert("RGB")
    w, h = im.size
    im = im.crop((int(w * 0.2), int(h * 0.15), int(w * 0.8), int(h * 0.85))).resize((96, 84))
    rgb = np.asarray(im).reshape(-1, 3).astype(np.float32)
    hsv = np.asarray(im.convert("HSV")).reshape(-1, 3).astype(np.float32)
    hue, sat, val = hsv[:, 0] * 360 / 255, hsv[:, 1] / 255, hsv[:, 2] / 255
    keep = (sat > 0.35) & (val > 0.22)
    share = float(keep.mean())
    if share < min_share:
        return None
    bins = (hue[keep] // 10).astype(int) % 36
    weight = sat[keep] * val[keep]
    hist = np.bincount(bins, weights=weight, minlength=36)
    smooth = hist + np.roll(hist, 1) + np.roll(hist, -1)
    peak = int(np.argmax(smooth))
    near = np.isin(bins, [(peak - 1) % 36, peak, (peak + 1) % 36])
    picked = rgb[keep][near]
    colour = tuple(int(v) for v in np.median(picked, axis=0))
    return colour, colour_name(colour), float(near.sum()) / len(hue)


def fill_frames(colour, reverse: bool = False) -> list[list[list[int]]]:
    """Both strips filling from the front, row by row, a white sparkle on the
    leading row. Reversed, the colour drains out toward his mouth."""
    out = []
    for k in range(1, ROWS + 1):
        n = k if not reverse else ROWS - k
        out.append(rows_lit(n, colour, edge=(255, 255, 255)))
    return out


# -- ticklish -----------------------------------------------------------------

TICKLE_S = float(os.environ.get("BACON_TICKLE_S", "40"))          # the whole act, at most
TICKLE_SNEEZES = 3
TICKLE_HOLD_S = 2.5          # a finger held right at his nose this long: he sneezes anyway
TICKLE_FULL = 6.0            # strokes: the meter's top
TICKLE_DRAIN = 0.6           # stroke points lost per second without a touch
TICKLE_ADD = {("touch", "stroke"): 2.0, ("touch", "tap"): 1.2}
TICKLE_IDLE_S = 12           # nobody tickled him this long: the act ends
TICKLE_STAGES = (  # stage -> (mood for the face, light colour)
    ("cheeky", (0, 255, 0)),          # pure green: with any blue in it, it reads as blue on his LEDs
    ("surprised", (255, 150, 0)),
    ("scared", (255, 0, 0)),
)


def tickle_fill(level: float, charge: float, levels) -> float:
    """How full the meter is, 0 to 1: the finger at his nose or the strokes,
    whichever is more. The nose levels land on the colours: curious lights the
    first row, uneasy turns it amber, and the sneeze level turns it red, so red
    always means "pull away now and he sneezes"."""
    marks = ((0.0, 0.0), (levels[0], 1 / 6), (levels[1], 1 / 3), (levels[2], 2 / 3), (levels[2] * 1.6, 1.0))
    nose = 1.0
    for (l0, f0), (l1, f1) in zip(marks, marks[1:]):
        if level < l1:
            nose = f0 + (f1 - f0) * max(0.0, level - l0) / max(1e-9, l1 - l0)
            break
    return max(0.0, min(1.0, max(nose, charge / TICKLE_FULL)))


def tickle_stage(fill: float) -> int:
    """0 (a little), 1 (uneasy) or 2 (about to blow)."""
    return 0 if fill < 1 / 3 else 1 if fill < 2 / 3 else 2


def tickle_frame(fill: float) -> list[list[int]]:
    """Rows of lights from the front, green, amber, red."""
    return rows_lit(min(ROWS, math.ceil(max(0.0, fill) * ROWS - 1e-9)), TICKLE_STAGES[tickle_stage(fill)][1])


# Scrunched-shut eyes over the everyday face (avatar/make_sneeze.py).
SNEEZE_EYES = Path(__file__).resolve().parents[1] / "avatar" / "overlays" / f"sneeze_{os.environ.get('BACON_FACE', 'bacon')}.overlay"
SNEEZE_LAG_S = float(os.environ.get("BACON_SOUND_LAG_S", "0.35"))   # from say_push to sound out of the speaker
SNEEZE_FALLBACK = ([0.3, 0.8], 1.4, 2.0)       # (inhales, choo, length) for the spoken sneeze


def sneeze_timeline(samples, rate: int = 16000) -> tuple[list[float], float, float]:
    """(when each "ah" starts, when the "choo" hits, length), in seconds into the
    sound. The choo is the loudest moment; the breaths in are the bumps before it."""
    import numpy as np

    x = np.abs(np.asarray(samples, dtype=np.float32))
    length = len(x) / rate
    win = max(1, int(rate * 0.05))
    env = np.convolve(x, np.ones(win) / win, mode="same")[::win // 2 or 1]
    step = (win // 2 or 1) / rate
    if not len(env) or float(env.max()) <= 0:
        return list(SNEEZE_FALLBACK[0]), SNEEZE_FALLBACK[1], length
    peak_i = int(np.argmax(env))
    level = float(env[peak_i])
    # the choo starts where the sound first climbs to half its peak, just before it
    start_i = peak_i
    while start_i > 0 and env[start_i - 1] > level * 0.5:
        start_i -= 1
    choo = start_i * step
    inhales, quiet = [], True
    for i in range(start_i - int(0.2 / step)):
        loud = env[i] > level * 0.15
        if loud and quiet and (not inhales or i * step - inhales[-1] > 0.25):
            inhales.append(i * step)
        quiet = not loud
    if len(inhales) < 2:                         # could not hear them: space two "ah"s before the choo
        lead = max(0.6, choo)
        inhales = [max(0.0, choo - lead), max(0.0, choo - lead / 2)]
    return inhales[-3:], choo, length


def sneeze_mouth(inhales: list[float], choo: float, lag: float = SNEEZE_LAG_S) -> list[dict]:
    """The mouth through the sneeze: shut until the sound starts, opening on each
    breath in, shut tight just before the choo, wide open on it, then shut."""
    marks = [(0.0, "closed")]
    for i, t in enumerate(inhales):
        marks.append((lag + t, "half" if i < len(inhales) - 1 else "open"))
    marks += [(lag + max(inhales[-1] + 0.1 if inhales else 0, choo - 0.15), "closed"),
              (lag + choo, "open"), (lag + choo + 0.55, "closed")]
    steps = []
    for (t, shape), (t_next, _) in zip(marks, marks[1:] + [(marks[-1][0] + 0.4, "")]):
        ms = int(round((t_next - t) * 1000))
        if ms > 0:
            steps.append({"shape": shape, "duration_ms": ms})
    return steps


def sneeze_spray(colour, frames: int = 5) -> list[list[list[int]]]:
    """The burst on the choo: everything bright, then the light flies off the
    back of his head and fades."""
    out = [[list(colour)] * LEDS]
    for k in range(1, frames + 1):
        fade = 1 - k / (frames + 1)
        rows = [[int(c * fade) if r >= min(ROWS - 1, k) else 0 for c in colour] for r in range(ROWS)]
        out.append(strips(rows))
    return out


# -- calibration --------------------------------------------------------------

class Calibration:
    """What the robot taught us about itself. side and forward are +1 or -1:
    how the accelerometer's x axis and the head's "back" direction relate to
    his left and his front. tickle_levels are proximity counts above resting
    (curious, uneasy, about to sneeze)."""

    def __init__(self) -> None:
        self.side = -1 if os.environ.get("BACON_FIREFLY_SIDE", "1") == "-1" else 1
        self.forward = -1 if os.environ.get("BACON_FIREFLY_FORWARD", "1") == "-1" else 1
        # Measured on the robot 14 Dec 2026, a finger coming in: 80, 150, 300, 425, 950 on the camera; 10 to 15
        # at rest. He sneezes at 80, where Jay's finger first lit the meter, well clear of the screen.
        self.tickle_levels = tuple(int(x) for x in os.environ.get("BACON_TICKLE_LEVELS", "15,40,80").split(","))
        self.measured = False
        try:
            saved = json.loads(CALIBRATION.read_text())
            self.side = 1 if saved.get("side", self.side) >= 0 else -1
            self.forward = 1 if saved.get("forward", self.forward) >= 0 else -1
            if len(saved.get("tickle_levels", [])) == 3:
                self.tickle_levels = tuple(int(x) for x in saved["tickle_levels"])
            self.measured = True
        except FileNotFoundError:
            pass
        except Exception as exc:
            log.warning("acts: calibration file unreadable (%r); using defaults", exc)

    def save(self) -> None:
        CALIBRATION.parent.mkdir(parents=True, exist_ok=True)
        CALIBRATION.write_text(json.dumps({"side": self.side, "forward": self.forward,
                                           "tickle_levels": list(self.tickle_levels),
                                           "when": time.strftime("%Y-%m-%d %H:%M")}, indent=2))
        self.measured = True


def tickle_levels_from(peak: float) -> tuple[int, int, int]:
    """Curious, uneasy and sneeze levels from the strongest reading of a finger at his nose."""
    peak = max(300.0, peak)
    return max(15, int(peak * 0.025)), max(40, int(peak * 0.06)), max(80, int(peak * 0.12))


# -- firefly ------------------------------------------------------------------

FIREFLY_ROUNDS = 3
FIREFLY_ROUND_S = float(os.environ.get("BACON_FIREFLY_ROUND_S", "25"))
FIREFLY_PULL_Y = 70.0        # rows/s^2 per g of forward tilt
FIREFLY_PULL_X = 14.0        # strip widths/s^2 per g of sideways tilt
FIREFLY_DAMP = 1.8           # 1/s
FIREFLY_DEAD = 0.04          # tilt (g) too small to move it
FIREFLY_BOUNCE = 0.3
FIREFLY_CATCH_S = 0.5
FIREFLY_GLOW = (150, 255, 40)
TARGET = (255, 170, 0)


def _unit(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return [c / n for c in v]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def raw_tilt(g0, g) -> tuple[float, float]:
    """(x part, forward part) of the change in gravity since g0, before the
    calibration signs. The accelerometer is in the head, which the tilt servo
    holds at an angle, so the change is taken against g0, the reading before
    the tilt: x runs across his face whatever the head's pitch, and "back" is
    the part of +y at right angles to g0 (raising the head moves gravity
    toward +y: measured 14 Dec 2026, pitch 50 read y 0.65, z 0.76)."""
    g0, g = _unit(g0), _unit(g)
    d = [b - a for a, b in zip(g0, g)]
    y = [0.0, 1.0, 0.0]
    back = _unit([c - _dot(y, g0) * gc for c, gc in zip(y, g0)])
    return d[0], -_dot(d, back)


def tilt(g0, g, cal: Calibration) -> tuple[float, float]:
    """(side, forward) tilt in g since g0: side > 0 when his left dips,
    forward > 0 when his face dips."""
    x, fwd = raw_tilt(g0, g)
    return x * cal.side, fwd * cal.forward


class Marble:
    """The firefly: a marble on the tray of his head. x runs 0 (left strip) to
    1 (right strip), y runs 0 (front row) to ROWS - 1 (back row)."""

    def __init__(self, x: float = 0.0, y: float = 0.0) -> None:
        self.x, self.y = x, y
        self.vx = self.vy = 0.0

    def step(self, side: float, forward: float, dt: float) -> None:
        dt = max(0.0, min(0.25, dt))
        on = math.hypot(side, forward) >= FIREFLY_DEAD
        ax = (-FIREFLY_PULL_X * side if on else 0.0) - FIREFLY_DAMP * self.vx
        ay = (-FIREFLY_PULL_Y * forward if on else 0.0) - FIREFLY_DAMP * self.vy
        self.vx += ax * dt
        self.vy += ay * dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        if not 0.0 <= self.x <= 1.0:
            self.x = min(1.0, max(0.0, self.x))
            self.vx = -self.vx * FIREFLY_BOUNCE
        if not 0.0 <= self.y <= ROWS - 1:
            self.y = min(ROWS - 1.0, max(0.0, self.y))
            self.vy = -self.vy * FIREFLY_BOUNCE

    def on(self, cell: tuple[int, int]) -> bool:
        """Sitting still on this (strip, row): strip 0 is his left."""
        col, row = cell
        near_col = self.x < 0.3 if col == 0 else self.x > 0.7
        return near_col and abs(self.y - row) < 0.6 and abs(self.vy) < 2.5 and abs(self.vx) < 0.6


def marble_frame(m: Marble, target: tuple[int, int], colour, t: float) -> list[list[int]]:
    pulse = 0.35 + 0.25 * math.sin(t * 5)
    sides = [[list(OFF) for _ in range(ROWS)], [list(OFF) for _ in range(ROWS)]]
    col, row = target
    sides[col][row] = [int(c * pulse) for c in TARGET]
    flicker = 0.85 + 0.15 * math.sin(t * 23)
    lo = min(ROWS - 1, int(m.y))
    frac = m.y - lo
    for side, weight in ((0, 1.0 - m.x), (1, m.x)):
        for r, share in ((lo, 1.0 - frac), (min(ROWS - 1, lo + 1), frac)):
            k = weight * share * flicker
            sides[side][r] = [min(255, int(a + c * k)) for a, c in zip(sides[side][r], colour)]
    return strips(sides[0], sides[1])


def next_target(m: Marble, rng=random) -> tuple[int, int]:
    """A cell well away from the firefly: the other strip, or at least three rows off."""
    here_col = 0 if m.x < 0.5 else 1
    cells = [(c, r) for c in (0, 1) for r in range(ROWS) if c != here_col or abs(r - m.y) >= 3]
    return rng.choice(cells)


# -- the acts -----------------------------------------------------------------

class Acts:
    def __init__(self, brain) -> None:
        self.brain = brain
        self.stolen: tuple[tuple[int, int, int], str, float] | None = None   # (light colour, name, when)
        self.glow_task: asyncio.Task | None = None
        self.cal = Calibration()

    def stolen_colour(self):
        if self.stolen and time.monotonic() - self.stolen[2] < STOLEN_KEEP_S:
            return self.stolen
        return None

    # -- shared bits --

    async def line(self, mcp, key: str, **fields) -> None:
        """Say a canned line without changing the lights (express() would)."""
        _, text = phrases.pick(key, **fields)
        log.info("line %s: %s", key, text)
        await self.brain.say(mcp, text)

    async def face(self, mcp, mood: str | None) -> None:
        try:
            await self.brain.call(mcp, "set_avatar", face=moods.FACE.get(mood or "calm", "idle"))
        except Exception as exc:
            log.debug("acts face: %s", exc)

    async def effect(self, mcp, kind: str, mouth: list[dict] | None = None, said: str = "") -> float:
        """Play an effect; the mouth sequence goes first (it would wait out the
        sound otherwise). Returns roughly how long it lasts."""
        b = self.brain
        wav = await asyncio.to_thread(sound, kind)
        if mouth:
            await b.call(mcp, "set_mouth_sequence", steps=mouth)
        if wav:
            await b.play_sound(mcp, wav)
            return sounds.seconds_of(wav)
        if said:
            await b.say(mcp, said)
        return 0.0

    async def leds(self, mcp, colors) -> None:
        try:
            await self.brain.call(mcp, "set_leds", colors=colors)
        except Exception as exc:
            log.debug("acts leds: %s", exc)

    async def begin(self, mcp, hold_s: float) -> None:
        """Lights and head are the act's: no mood lights, no idle looks, body
        events go to the act (a lift or a wave must not start a chat)."""
        b = self.brain
        b.life.hold(hold_s)
        await b._stop_mood_lights()
        b.mood = None
        self.stop_glow()
        b.fun.game_events = asyncio.Queue()

    async def end(self, mcp) -> None:
        import games

        b = self.brain
        b.fun.game_events = None
        games._drain(b.utterances)
        b.held_utt = None
        b.life.hold_until = time.monotonic()      # the head is free again

    def stopped(self) -> bool:
        utt = self.brain.poll_utterance()
        return utt is not None and bool(STOP.search(str(utt.get("text") or utt.get("question") or "")))

    async def sensors(self, mcp) -> dict:
        try:
            return await self.brain.call(mcp, "sensors_read")
        except Exception as exc:
            log.debug("acts sensors: %s", exc)
            return {}

    async def gravity(self, mcp, n: int = 4) -> list[float] | None:
        """The accelerometer averaged over a few readings, or None."""
        got = []
        for _ in range(n):
            s = await self.sensors(mcp)
            if "ax" in s:
                got.append([float(s["ax"]), float(s["ay"]), float(s["az"])])
        if not got:
            return None
        return [sum(g[i] for g in got) / len(got) for i in range(3)]

    async def look_ahead(self, mcp) -> None:
        pitch = int(os.environ.get("BACON_EYE_LEVEL", "50"))
        await self.brain.call(mcp, "move_head", yaw=0, pitch=pitch, speed="mid")

    def can_shut_eyes(self) -> bool:
        b = self.brain
        return SNEEZE_EYES.exists() and bool(getattr(b, "overlays", False)) and getattr(b, "face_set", "default") == "default"

    async def shut_eyes(self, mcp, shut: bool) -> None:
        """Eyes squeezed shut (an overlay over the idle face) or open again."""
        try:
            if shut:
                await self.brain.call(mcp, "set_avatar", face="idle")
                await self.brain.call(mcp, "load_avatar_set", archive_path=str(SNEEZE_EYES), mode="overlay")
            else:
                await self.brain.call(mcp, "clear_overlay")
        except Exception as exc:
            log.debug("sneeze eyes: %s", exc)

    # -- colour thief --

    async def steal_colour(self, mcp) -> str:
        """Returns what happened: the colour's name, "none" or "camera"."""
        b = self.brain
        await self.begin(mcp, 30)
        try:
            await self.look_ahead(mcp)
            await self.line(mcp, "colour_ready")
            await b.call(mcp, "camera_preview", seconds=4, restore=False)
            for n in (6, 4, 2):
                await self.leds(mcp, rows_lit(n, (255, 255, 255)))
                await asyncio.sleep(0.7)
            photo = await b.call(mcp, "take_photo", question="colour thief")
            await self.leds(mcp, rows_lit(0, OFF))
            await b.call(mcp, "set_avatar", face="idle")
            path = photo.get("image_path", "")
            if not path or not Path(path).exists():
                await self.line(mcp, "colour_camera")
                return "camera"
            found = await asyncio.to_thread(dominant_colour, path)
            if not found:
                await self.face(mcp, "confused")
                await self.line(mcp, "colour_none")
                return "none"
            seen, name, share = found
            colour = led_colour(seen)
            log.info("colour thief: %s %s (seen %s, %.0f%% of the middle)", name, colour, seen, share * 100)
            mouth = [{"shape": "half", "duration_ms": 150}, {"shape": "open", "duration_ms": 1200},
                     {"shape": "closed", "duration_ms": 300}]
            await self.face(mcp, "surprised")
            seconds = await self.effect(mcp, "slurp", mouth)
            frames = fill_frames(colour)
            step = max(0.1, min(0.25, (seconds or 1.2) / len(frames)))
            for frame in frames:
                await self.leds(mcp, frame)
                await asyncio.sleep(step)
            await self.leds(mcp, [list(colour)] * LEDS)
            self.stolen = (colour, name, time.monotonic())
            await self.face(mcp, "happy")
            await self.line(mcp, "colour_got", colour=name.capitalize(), flavour=FLAVOURS.get(name, "rainbows"))
            self.glow(colour, 20)
            return name
        finally:
            await self.end(mcp)

    async def give_back(self, mcp) -> bool:
        stolen = self.stolen_colour()
        if not stolen:
            await self.line(mcp, "colour_nothing")
            return False
        colour, name, _ = stolen
        await self.begin(mcp, 10)
        try:
            await self.leds(mcp, [list(colour)] * LEDS)
            await self.effect(mcp, "burp", [{"shape": "open", "duration_ms": 500}, {"shape": "closed", "duration_ms": 200}],
                              said=BURP_SAID)
            for frame in fill_frames(colour, reverse=True):
                await self.leds(mcp, frame)
                await asyncio.sleep(0.12)
            await self.leds(mcp, rows_lit(0, OFF))
            self.stolen = None
            await self.line(mcp, "colour_returned", colour=name)
            return True
        finally:
            await self.end(mcp)

    def glow(self, colour, seconds: float) -> None:
        """Breathe the stolen colour for a while after the act."""
        self.stop_glow()

        async def breathe(robot) -> None:
            start = time.monotonic()
            while (t := time.monotonic() - start) < seconds:
                if self.brain.mood_task is not None and not self.brain.mood_task.done():
                    return              # a feeling owns the lights now
                v = 0.55 + 0.45 * math.cos(t * 2.2)
                fade = min(1.0, (seconds - t) / 3)
                await self.leds(robot, [[int(c * v * fade) for c in colour]] * LEDS)
                await asyncio.sleep(0.25)
            await self.leds(robot, rows_lit(0, OFF))

        async def run() -> None:
            # Its own robot session: the chat's one closes when the chat ends.
            try:
                await self.brain.with_robot(breathe)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.debug("glow: %s", exc)

        self.glow_task = asyncio.create_task(run())

    def stop_glow(self) -> None:
        if self.glow_task is not None and not self.glow_task.done():
            self.glow_task.cancel()
        self.glow_task = None

    # -- ticklish --

    async def tickle(self, mcp) -> int:
        """Returns how many times he sneezed."""
        b = self.brain
        levels = self.cal.tickle_levels
        await self.begin(mcp, TICKLE_S + 20)
        sneezes, charge, touches, peak = 0, 0.0, 0, 0.0
        try:
            await self.look_ahead(mcp)
            if self.can_shut_eyes():                 # the first load sends the picture; later ones are instant
                await self.shut_eyes(mcp, True)
                await self.shut_eyes(mcp, False)
            await self.face(mcp, "cheeky")
            await self.line(mcp, "tickle_start")
            touched = b.fun.game_events
            first = await self.sensors(mcp)
            nose = bool(first.get("proximity_sensor", True)) and "proximity" in first
            rest = float(first.get("proximity", 0))
            started = last_active = last = time.monotonic()
            stage, shown, armed_at = -1, None, 0.0
            while time.monotonic() - started < TICKLE_S and sneezes < TICKLE_SNEEZES:
                if self.stopped():
                    break
                level = 0.0
                if nose:
                    s = await self.sensors(mcp)
                    if "proximity" in s:
                        ps = float(s["proximity"])
                        rest = min(rest, ps)              # the resting level only ever goes down
                        level = ps - rest
                        if level < levels[0] * 0.5:
                            level = 0.0                   # the sensor's own wobble at rest
                        peak = max(peak, level)
                else:
                    await asyncio.sleep(0.2)
                now = time.monotonic()
                charge = max(0.0, charge - TICKLE_DRAIN * (now - last))
                last = now
                while not touched.empty():
                    kind, _ = touched.get_nowait()
                    if kind in TICKLE_ADD:
                        charge += TICKLE_ADD[kind]
                        touches += 1
                if level >= levels[0] or charge > 0.5:
                    last_active = now
                fill = tickle_fill(level, charge, levels)
                frame = tickle_frame(fill) if fill > 0.02 else rows_lit(0, OFF)
                if frame != shown:
                    asyncio.create_task(self.leds(mcp, frame))
                    shown = frame
                now_stage = tickle_stage(fill) if fill > 0.02 else -1
                if now_stage > stage and now_stage >= 0:
                    log.info("tickle: stage %d (nose %.0f, strokes %.1f)", now_stage, level, charge)
                    asyncio.create_task(self.face(mcp, TICKLE_STAGES[now_stage][0]))
                    if now_stage == 2:
                        await b.call(mcp, "set_mouth", shape="open")
                stage = now_stage
                if level >= levels[2] and not armed_at:
                    armed_at = now
                held = armed_at and now - armed_at > TICKLE_HOLD_S
                if (armed_at and (level < levels[0] or held)) or charge >= TICKLE_FULL:
                    sneezes += 1
                    await self.sneeze(mcp, sneezes)
                    while not touched.empty():            # touches during the sneeze do not count
                        touched.get_nowait()
                    charge, stage, shown, armed_at = 0.0, -1, None, 0.0
                    last = last_active = time.monotonic()
                    continue
                if now - last_active > TICKLE_IDLE_S:
                    break                                 # nobody is trying
            log.info("tickle: %d sneezes (nose peak %.0f, %d touches)", sneezes, peak, touches)
            await self.leds(mcp, rows_lit(0, OFF))
            await self.face(mcp, None)
            if not sneezes:
                await self.line(mcp, "tickle_bored")
            return sneezes
        finally:
            await self.end(mcp)

    async def sneeze(self, mcp, n: int) -> None:
        """A whole-body sneeze: eyes squeezed shut, the head lifts with each
        "ah" and the lights build; on the "choo" the mouth flies open,
        the head snaps all the way down and the lights burst; then he comes
        back up. Timed from the sound itself."""
        b = self.brain
        wav = await asyncio.to_thread(sound, "sneeze")
        if wav:
            inhales, choo, length = await asyncio.to_thread(lambda: sneeze_timeline(sounds.read(wav), sounds.RATE))
        else:
            inhales, choo, length = SNEEZE_FALLBACK
        log.info("sneeze: ah at %s, choo at %.2f s", ", ".join(f"{t:.2f}" for t in inhales), choo)
        try:
            a = await b.call(mcp, "get_head_angles")
            yaw, pitch = int(a.get("yaw", 0)), int(a.get("pitch", 50))
        except Exception:
            yaw, pitch = 0, 50
        stolen = self.stolen_colour()
        burst = list(stolen[0]) if stolen else [255, 255, 255]

        def later(coro) -> None:
            task = asyncio.create_task(coro)
            task.add_done_callback(lambda t: t.cancelled() or t.exception())

        eyes = self.can_shut_eyes()
        if eyes:
            await self.shut_eyes(mcp, True)          # it's coming: eyes squeezed shut
        else:
            await self.face(mcp, "surprised")
        # The mouth goes first: sent once the sound plays, it would wait for the sound to end.
        await b.call(mcp, "set_mouth_sequence", steps=sneeze_mouth(inhales, choo))
        start = time.monotonic() + SNEEZE_LAG_S
        if wav:
            await b.play_sound(mcp, wav)
        else:
            later(b.say(mcp, SNEEZE_SAID))

        async def at(t: float) -> None:
            await asyncio.sleep(max(0.0, start + t - time.monotonic()))

        for k, t in enumerate(inhales, start=1):
            await at(t - 0.05)
            later(b.call(mcp, "move_head", yaw=yaw, pitch=min(85, pitch + 12 * k), speed="mid"))
            later(self.leds(mcp, rows_lit(2 * k, (255, 190, 120))))
        await at(choo - 0.12)                    # the servo needs a moment to get going
        later(b.call(mcp, "move_head", yaw=yaw, pitch=5, speed="high"))
        if not eyes:
            later(self.face(mcp, "embarrassed"))
        for frame in sneeze_spray(burst):
            await self.leds(mcp, frame)
            await asyncio.sleep(0.06)
        await self.leds(mcp, rows_lit(0, OFF))
        await at(max(choo + 0.7, length))
        if eyes:
            await self.shut_eyes(mcp, False)
        await b.call(mcp, "move_head", yaw=yaw, pitch=pitch, speed="mid")
        await self.face(mcp, "embarrassed" if n < TICKLE_SNEEZES else "angry")
        if stolen:
            self.stolen = None
            await self.line(mcp, "tickle_sneeze_colour", colour=stolen[1])
        else:
            await self.line(mcp, f"tickle_sneeze_{min(n, TICKLE_SNEEZES)}")
        await self.face(mcp, None)

    # -- firefly --

    async def firefly(self, mcp) -> int:
        """Returns how many fireflies were caught."""
        b = self.brain
        await self.begin(mcp, FIREFLY_ROUNDS * FIREFLY_ROUND_S + 30)
        caught = 0
        try:
            first = await self.sensors(mcp)
            if not first.get("imu", True) or "ax" not in first:
                await self.line(mcp, "firefly_numb")
                return 0
            await self.look_ahead(mcp)
            stolen = self.stolen_colour()
            colour = stolen[0] if stolen else FIREFLY_GLOW
            await self.line(mcp, "firefly_start_colour" if stolen else "firefly_start", colour=stolen[1] if stolen else "")
            g0 = await self.gravity(mcp)        # level is however he rests when the game starts
            marble = Marble(random.choice((0.0, 1.0)), random.uniform(0, ROWS - 1))
            for round_no in range(1, FIREFLY_ROUNDS + 1):
                target = next_target(marble)
                won = await self._firefly_round(mcp, g0, marble, target, colour)
                if won is None:
                    break
                if not won:
                    await self.leds(mcp, rows_lit(0, OFF))
                    await self.line(mcp, "firefly_escaped")
                    break
                caught += 1
                await self.leds(mcp, [list(colour)] * LEDS)
                await self.effect(mcp, "gulp", [{"shape": "open", "duration_ms": 250}, {"shape": "closed", "duration_ms": 300}])
                await asyncio.sleep(0.3)
                await self.leds(mcp, rows_lit(0, OFF))
                if round_no < FIREFLY_ROUNDS:
                    await self.face(mcp, "happy")
                    await self.line(mcp, "firefly_caught", left=FIREFLY_ROUNDS - round_no)
                    await self.face(mcp, None)
                    marble.vx = marble.vy = 0.0
            if caught == FIREFLY_ROUNDS:
                b.fun.light_show("sparkle", 3)
                await self.face(mcp, "happy")
                await self.line(mcp, "firefly_won")
            log.info("firefly: caught %d", caught)
            return caught
        finally:
            await self.leds(mcp, rows_lit(0, OFF))
            await self.face(mcp, None)
            await self.end(mcp)

    async def _firefly_round(self, mcp, g0, m: Marble, target: tuple[int, int], colour) -> bool | None:
        """True caught, False ran out of time, None asked to stop."""
        started = last = time.monotonic()
        settled_since = 0.0
        sending: asyncio.Task | None = None
        log.info("firefly: target strip %s row %d", "left" if target[0] == 0 else "right", target[1])
        while time.monotonic() - started < FIREFLY_ROUND_S:
            if self.stopped():
                return None
            s = await self.sensors(mcp)
            now = time.monotonic()
            if "ax" in s and g0:
                side, forward = tilt(g0, [float(s["ax"]), float(s["ay"]), float(s["az"])], self.cal)
                m.step(side, forward, now - last)
            else:
                await asyncio.sleep(0.1)
            last = now
            if m.on(target):
                settled_since = settled_since or now
                if now - settled_since >= FIREFLY_CATCH_S:
                    return True
            else:
                settled_since = 0.0
            if sending is None or sending.done():      # never queue frames behind a slow one
                sending = asyncio.create_task(self.leds(mcp, marble_frame(m, target, colour, now)))
        return False

    # -- calibration --

    async def _wait_tilt(self, mcp, g0, want: float, hold_s: float, timeout_s: float) -> list[float] | None:
        """Gravity once it has moved at least `want` g from g0 and stayed there hold_s."""
        since, end = 0.0, time.monotonic() + timeout_s
        while time.monotonic() < end:
            s = await self.sensors(mcp)
            if "ax" not in s:
                await asyncio.sleep(0.2)
                continue
            g = [float(s["ax"]), float(s["ay"]), float(s["az"])]
            moved = math.dist(_unit(g0), _unit(g))
            if moved >= want:
                since = since or time.monotonic()
                if time.monotonic() - since >= hold_s:
                    return g
            else:
                since = 0.0
        return None

    async def _wait_flat(self, mcp, g0, timeout_s: float = 15) -> bool:
        since, end = 0.0, time.monotonic() + timeout_s
        while time.monotonic() < end:
            s = await self.sensors(mcp)
            if "ax" in s and math.dist(_unit(g0), _unit([float(s["ax"]), float(s["ay"]), float(s["az"])])) < 0.06:
                since = since or time.monotonic()
                if time.monotonic() - since >= 0.8:
                    return True
            else:
                since = 0.0
        return False

    async def _got_it(self, mcp, key: str = "calib_got") -> None:
        await self.leds(mcp, [[0, 255, 60]] * LEDS)
        await self.line(mcp, key)
        await self.leds(mcp, rows_lit(0, OFF))

    async def calibrate(self, mcp) -> str:
        """Talk the owner through tipping him and touching his nose. Returns a summary."""
        await self.begin(mcp, 180)
        cal, done = self.cal, []
        try:
            await self.look_ahead(mcp)
            await self.line(mcp, "calib_start")
            g0 = await self.gravity(mcp, 6)
            if g0 is None:
                await self.line(mcp, "firefly_numb")
                return "no accelerometer"
            # 1. His left side down: which way x runs.
            await self.leds(mcp, strips([(0, 80, 255)] * ROWS, [OFF] * ROWS))
            await self.line(mcp, "calib_left")
            g = await self._wait_tilt(mcp, g0, 0.2, 0.8, 25)
            if g is not None and abs(raw_tilt(g0, g)[0]) > 0.12:
                cal.side = 1 if raw_tilt(g0, g)[0] > 0 else -1
                done.append(f"side {cal.side:+d}")
                await self._got_it(mcp, "calib_got_flat")
                await self._wait_flat(mcp, g0)
            else:
                await self.leds(mcp, rows_lit(0, OFF))
                await self.line(mcp, "calib_missed")
            # 2. Face down: which way "forward" runs.
            await self.leds(mcp, rows_lit(2, (0, 80, 255)))
            await self.line(mcp, "calib_forward")
            g = await self._wait_tilt(mcp, g0, 0.2, 0.8, 25)
            if g is not None and abs(raw_tilt(g0, g)[1]) > 0.12:
                cal.forward = 1 if raw_tilt(g0, g)[1] > 0 else -1
                done.append(f"forward {cal.forward:+d}")
                await self._got_it(mcp, "calib_got_flat")
                await self._wait_flat(mcp, g0)
            else:
                await self.leds(mcp, rows_lit(0, OFF))
                await self.line(mcp, "calib_missed")
            # 3. A finger at his nose: how strong a close finger reads.
            await self.line(mcp, "calib_finger")
            rest, peak, began, end = None, 0.0, 0.0, time.monotonic() + 25
            while time.monotonic() < end:
                s = await self.sensors(mcp)
                if "proximity" not in s:
                    await asyncio.sleep(0.2)
                    continue
                ps = float(s["proximity"])
                rest = ps if rest is None else min(rest, ps)
                level = ps - rest
                peak = max(peak, level)
                if level > 150 and not began:
                    began = time.monotonic()
                asyncio.create_task(self.leds(mcp, rows_lit(math.ceil(min(1.0, level / 1000) * ROWS - 1e-9), (255, 150, 0))))
                if began and time.monotonic() - began > 2.0 and level < peak * 0.2:
                    break                        # came close, stayed a moment, pulled away
            if peak > 250:
                cal.tickle_levels = tickle_levels_from(peak)
                done.append(f"nose peak {peak:.0f} -> {list(cal.tickle_levels)}")
                await self._got_it(mcp)
            else:
                await self.leds(mcp, rows_lit(0, OFF))
                await self.line(mcp, "calib_missed")
            cal.save()
            log.info("calibration: %s", ", ".join(done) or "nothing measured")
            await self.line(mcp, "calib_done" if len(done) == 3 else "calib_partial")
            return ", ".join(done) or "nothing measured"
        finally:
            await self.leds(mcp, rows_lit(0, OFF))
            await self.end(mcp)
