"""Body language: small head moves that go with what is being said.

Each spoken sentence gets one gesture chosen from its words: a nod for a
yes, a shake for a no, a tilt for a question, a bob for an exclamation, a
glance aside for "let me check", and otherwise a small random drift so the
head is never frozen while the mouth moves. The head has two axes (yaw and
pitch), so everything is built from those.

The feeling of the sentence (moods.py) has its own posture too: a droop
when sad, chin up when proud, a flinch when scared, a bounce when excited.
Words win over feelings (a "no" is still a shake); a feeling wins over the
plain question tilt and the random drift.

The base ring joins in (ring()): for a second or so the gesture paints over
the mood's own animation, in a colour that fits it. A nod fills green, a
shake flips red from side to side, a shrug swaps amber halves, a recoil
flashes white. BACON_BODY_RING=0 leaves the ring to the mood alone.

A gesture is a list of steps (yaw offset, pitch offset, speed, seconds to
wait afterwards) relative to where the head was when the answer began.
Lower pitch looks down, higher looks up. BACON_BODY_LANGUAGE=0 turns it off;
BACON_BODY_SCALE scales the size (1.0 by default).
"""
from __future__ import annotations

import colorsys
import math
import os
import random
import re

ENABLED = os.environ.get("BACON_BODY_LANGUAGE", "1") == "1"
SCALE = float(os.environ.get("BACON_BODY_SCALE", "1.0"))
RING = os.environ.get("BACON_BODY_RING", "1") == "1"
LEDS = 12
SECONDS_PER_WORD = 0.36   # rough speaking pace, used to time a gesture to its sentence

NO = re.compile(r"(?i)^\W*(no\b|nope|nah\b|not really|never|sorry|can'?t|cannot|couldn'?t|don'?t|didn'?t|won'?t|"
                r"nothing|i'?m not|that'?s not|unfortunately)")
YES = re.compile(r"(?i)^\W*(yes|yeah|yep|yup|sure|got it|done|absolutely|exactly|right|okay|ok\b|of course|you bet|"
                 r"definitely|correct|no problem|on it|all set)")
THINK = re.compile(r"(?i)^\W*(hmm+|let me|lemme|checking|looking|searching|one sec|hold on|hang on|well\b|so\b|give me)")
SHRUG = re.compile(r"(?i)\b(i (really )?(don'?t|do not) know|no idea|not sure|who knows|beats me|hard to say|"
                   r"your guess|i guess|maybe|could be|no clue)\b")
WOW = re.compile(r"(?i)^\W*(whoa+|wow+|no way|what\?!|seriously\?|holy|oh my|yikes)")
GREET = re.compile(r"(?i)^\W*(hi\b|hello|hey\b|yo\b|good (morning|afternoon|evening)|welcome back|there you are|howdy)")
LAUGH = re.compile(r"(?i)\b(ha(ha)+|ha ha|he(he)+|lol|lmao)\b")
SHOW = re.compile(r"(?i)^\W*(here (it is|you go|we go|she is|he is)|ta-?da|behold|check (this|it) out|look at (this|that))")
EMOJI = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")

Step = tuple[int, int, str, float]

# How each feeling carries the head. `s` is -1 or 1 (which side, picked at
# random); several per feeling so the same mood does not always look the same.
POSTURES: dict[str, list[tuple[str, list]]] = {
    "excited": [("bounce", [("6s", 8, "high", 0.18), ("-6s", -2, "high", 0.18), ("6s", 8, "high", 0.18), (0, 0, "mid", 0.0)]),
                ("wiggle", [("10s", 4, "high", 0.16), ("-10s", 4, "high", 0.16), ("10s", 4, "high", 0.16), (0, 0, "mid", 0.0)])],
    "angry": [("glare", [(0, -8, "high", 0.3), ("-6s", -8, "high", 0.15), ("6s", -8, "high", 0.15), (0, -6, "mid", 0.0)]),
              ("huff", [("22s", 3, "high", 0.5), (0, -5, "high", 0.0)])],
    "sad": [("droop", [("4s", -12, "low", 0.0)]),
            ("sigh", [(0, 5, "low", 0.6), ("-5s", -13, "low", 0.0)])],
    "surprised": [("recoil", [(0, 12, "high", 0.35), (0, 4, "mid", 0.0)]),
                  ("double_take", [("14s", 0, "high", 0.25), (0, 10, "high", 0.0)])],
    "thinking": [("ponder", [("16s", 12, "low", 0.0)]),
                 ("mull", [("-12s", 9, "low", 0.8), ("12s", 9, "low", 0.0)])],
    "embarrassed": [("duck", [("15s", -11, "mid", 0.5), ("9s", -7, "low", 0.0)])],
    "love": [("swoon", [("8s", 6, "low", 0.6), ("-8s", 6, "low", 0.6), (0, 3, "low", 0.0)])],
    "proud": [("chin_up", [(0, 11, "mid", 0.5), ("6s", 9, "low", 0.0)]),
              ("strut", [("-10s", 8, "mid", 0.4), ("10s", 8, "mid", 0.4), (0, 6, "mid", 0.0)])],
    "curious": [("lean_in", [("9s", -6, "mid", 0.4), ("-9s", -4, "mid", 0.0)])],
    "sleepy": [("nod_off", [(0, -12, "low", 0.9), (0, -2, "high", 0.3), (0, -9, "low", 0.0)])],
    "dizzy": [("wobble", [("10s", 6, "mid", 0.25), (0, -8, "mid", 0.25), ("-10s", 6, "mid", 0.25), (0, 0, "mid", 0.0)])],
    "laughing": [("chuckle", [(0, 5, "high", 0.14), (0, -3, "high", 0.14), (0, 5, "high", 0.14), (0, -3, "high", 0.14), (0, 0, "mid", 0.0)])],
    "cheeky": [("smirk", [("12s", 5, "mid", 0.3), ("12s", 0, "high", 0.15), ("12s", 5, "high", 0.0)])],
    "confused": [("puzzle", [("12s", 6, "mid", 0.5), ("-12s", 6, "mid", 0.0)])],
    "scared": [("flinch", [(0, -10, "high", 0.15), ("-4s", -10, "high", 0.1), ("4s", -10, "high", 0.1), (0, -8, "mid", 0.0)])],
}
# Word gestures written the same way.
WORD_MOVES = {
    "shake": [("-13s", 0, "high", 0.22), ("13s", 0, "high", 0.22), ("-8s", 0, "high", 0.2), (0, 0, "mid", 0.0)],
    "nod": [(0, -10, "high", 0.22), (0, 3, "high", 0.2), (0, -7, "high", 0.2), (0, 0, "mid", 0.0)],
    "shrug": [("10s", 7, "mid", 0.3), ("-10s", 7, "mid", 0.3), (0, 0, "mid", 0.0)],
    "recoil": [(0, 12, "high", 0.4), (0, 0, "mid", 0.0)],
    "perk": [(0, 9, "high", 0.2), ("7s", 6, "high", 0.18), ("-7s", 6, "high", 0.18), (0, 0, "mid", 0.0)],
    "chuckle": POSTURES["laughing"][0][1],
    "present": [("16s", 2, "mid", 0.45), (0, 0, "mid", 0.0)],
    "glance": [("20s", 7, "mid", 0.0)],
    "tilt": [("11s", 8, "mid", 0.0)],
    "bob": [("5s", 9, "high", 0.2), (0, -4, "high", 0.2), (0, 0, "mid", 0.0)],
    # Asked for by name in a stage direction (stage.py). Negative yaw is his own left.
    "look_left": [(-25, 0, "mid", 0.9), (0, 0, "mid", 0.0)],
    "look_right": [(25, 0, "mid", 0.9), (0, 0, "mid", 0.0)],
    "look_up": [(0, 14, "mid", 0.9), (0, 0, "mid", 0.0)],
    "look_down": [(0, -13, "mid", 0.9), (0, 0, "mid", 0.0)],
}
ALL: dict[str, list] = {**{n: m for ps in POSTURES.values() for n, m in ps}, **WORD_MOVES}

GREEN, RED, AMBER, WHITE, GOLD, PINK = (40, 255, 60), (255, 0, 0), (255, 140, 0), (255, 255, 255), (255, 170, 0), (255, 50, 130)
# What the ring does with each gesture: (pattern, colour or None for the mood's own, seconds).
ACCENTS: dict[str, tuple[str, tuple | None, float]] = {
    "nod": ("fill", GREEN, 1.0), "shake": ("halves", RED, 1.0), "shrug": ("halves", AMBER, 1.2),
    "puzzle": ("halves", AMBER, 1.4), "tilt": ("scan", (0, 200, 170), 1.4), "lean_in": ("scan", (0, 200, 170), 1.4),
    "recoil": ("flash", WHITE, 0.9), "double_take": ("flash", WHITE, 0.9), "flinch": ("strobe", (120, 220, 255), 0.9),
    "perk": ("rainbow", None, 1.2), "wobble": ("rainbow", None, 1.4),
    "chuckle": ("pulse", (255, 220, 0), 1.0), "bob": ("pulse", None, 0.8), "bounce": ("pulse", None, 1.0),
    "wiggle": ("pulse", None, 1.0),
    "glance": ("comet", None, 1.2), "ponder": ("comet", None, 1.6), "mull": ("comet", None, 1.6), "present": ("comet", None, 1.0),
    "glare": ("strobe", RED, 1.0), "huff": ("strobe", RED, 0.8),
    "droop": ("fade", None, 1.6), "sigh": ("fade", None, 1.8), "nod_off": ("fade", None, 2.0),
    "duck": ("cheeks", PINK, 1.4), "swoon": ("beat", (255, 0, 90), 1.6),
    "look_left": ("comet", None, 1.0), "look_right": ("comet", None, 1.0), "look_up": ("fill", None, 1.0),
    "look_down": ("fade", None, 1.2),
    "chin_up": ("fill", GOLD, 1.2), "strut": ("fill", GOLD, 1.2), "smirk": ("alternate", (255, 0, 200), 1.2),
}


def _steps(moves: list, side: int) -> list[Step]:
    """Fill in the side: "10s" is ten degrees toward it, "-10s" away."""
    return [(int(y[:-1]) * side if isinstance(y, str) else y, p, speed, wait) for y, p, speed, wait in moves]


def pick(text: str, rng: random.Random | None = None, mood: str | None = None,
         move: str | None = None) -> tuple[str, list[Step]]:
    """The gesture for one sentence: its name and its steps. `mood` is the
    feeling the sentence itself shows (None when it shows none); `move` is a
    gesture asked for by name, which wins over everything."""
    rng = rng or random
    words = EMOJI.sub("", text).strip()
    side = rng.choice((-1, 1))
    if move in ALL:
        return move, _steps(ALL[move], side)
    if not words:
        return "none", []
    name = ("recoil" if WOW.search(words) else "shrug" if SHRUG.search(words) else "shake" if NO.search(words)
            else "nod" if YES.search(words) else "perk" if GREET.search(words) else "chuckle" if LAUGH.search(words)
            else "present" if SHOW.search(words) else "glance" if THINK.search(words) else "")
    if name:
        return name, _steps(WORD_MOVES[name], side)
    if mood in POSTURES:
        name, moves = rng.choice(POSTURES[mood])
        return name, _steps(moves, side)
    if words.rstrip().endswith("?"):
        return "tilt", _steps(WORD_MOVES["tilt"], side)
    if "!" in words:
        return "bob", _steps(WORD_MOVES["bob"], side)
    if len(words.split()) >= 9:
        # A longer sentence: lean one way, then the other, across its length.
        half = len(words.split()) * SECONDS_PER_WORD / 2
        return "sweep", [(9 * side, rng.randint(-3, 4), "low", half), (-7 * side, rng.randint(-3, 4), "low", 0.0)]
    if rng.random() < 0.8:
        return "drift", [(rng.randint(5, 10) * side, rng.randint(-4, 5), "mid", 0.0)]
    return "none", []


def target(base: tuple[int, int], step: Step) -> tuple[int, int]:
    """Where one step points, kept inside what the neck can do."""
    yaw = max(-70, min(70, round(base[0] + step[0] * SCALE)))
    pitch = max(8, min(60, round(base[1] + step[1] * SCALE)))
    return yaw, pitch


def _dim(rgb, v: float) -> list[int]:
    v = max(0.0, min(1.0, v))
    return [int(c * v) for c in rgb]


def ring(name: str, t: float, mood_rgb=(0, 70, 200)) -> list[list[int]] | None:
    """The twelve ring colours that go with a gesture, t seconds after it
    began. None once it is over (or for a gesture with no lights of its own):
    the mood's animation carries on."""
    accent = ACCENTS.get(name) if RING else None
    if accent is None or t < 0 or t >= accent[2]:
        return None
    pattern, rgb, seconds = accent
    rgb = rgb or mood_rgb
    x = t / seconds                                        # 0 to 1 through the accent
    if pattern == "fill":       # both sides rise from the bottom and meet, then glow
        lit = min(LEDS // 2, int(x * 2 * (LEDS // 2)) + 1)
        return [_dim(rgb, 1.0 if min(i, LEDS - 1 - i) < lit else 0.08) for i in range(LEDS)]
    if pattern == "halves":     # one half, then the other, like the head going side to side
        first = int(t * 4) % 2 == 0
        return [_dim(rgb, 1.0 if (i < LEDS // 2) == first else 0.06) for i in range(LEDS)]
    if pattern == "scan":       # a spot sweeping there and back
        pos = (LEDS - 1) * (0.5 - 0.5 * math.cos(x * 2 * math.pi))
        return [_dim(rgb, max(0.08, 1.0 - abs(i - pos) / 2.5)) for i in range(LEDS)]
    if pattern == "flash":      # full brightness, dying away
        return [_dim(rgb, max(0.1, 1.0 - x))] * LEDS
    if pattern == "strobe":     # hard on and off
        return [_dim(rgb, 1.0 if int(t * 8) % 2 == 0 else 0.05)] * LEDS
    if pattern == "pulse":      # quick throbs, one per bob
        return [_dim(rgb, 0.35 + 0.65 * abs(math.sin(t * 2 * math.pi * 2.5)))] * LEDS
    if pattern == "comet":      # one lap of a bright head with a tail
        pos = x * LEDS
        return [_dim(rgb, max(0.08, 1.0 - ((pos - i) % LEDS) / 4.0)) for i in range(LEDS)]
    if pattern == "fade":       # sinking to almost nothing
        return [_dim(rgb, max(0.06, 0.7 * (1.0 - x)))] * LEDS
    if pattern == "cheeks":     # two blushing spots, either side
        v = 0.5 + 0.5 * abs(math.sin(t * 2 * math.pi * 1.5))
        return [_dim(rgb, v if i in (2, 3, 8, 9) else 0.12) for i in range(LEDS)]
    if pattern == "beat":       # lub-dub
        b = t % 0.8
        v = max(math.exp(-((b - 0.12) / 0.09) ** 2), 0.7 * math.exp(-((b - 0.4) / 0.09) ** 2))
        return [_dim(rgb, 0.25 + 0.75 * v)] * LEDS
    if pattern == "alternate":  # every other light, swapping: a wink
        odd = int(t * 5) % 2
        return [_dim(rgb, 1.0) if i % 2 == odd else [60, 255, 0] for i in range(LEDS)]
    if pattern == "rainbow":    # a fast spin of every colour
        return [[int(c * 255) for c in colorsys.hsv_to_rgb((i / LEDS + t * 1.2) % 1.0, 1.0, 1.0)] for i in range(LEDS)]
    return None
