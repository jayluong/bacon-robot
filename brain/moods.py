"""Mood lights: the base ring and the face show how the robot feels.

The mood comes from the emoji the model puts at the start of a reply, or
failing that from a few plain words in the sentence. No emoji and nothing
telling means calm. Canned lines carry their own mood (lines.py).

Each mood is a small animation on the twelve base lights (frame()): calm
breathes, thinking orbits, excited races, love beats like a heart, laughing sparkles, cheeky winks
lime on magenta, confused wanders in amber, scared shivers ice blue, and so
on. A gesture can paint over the mood for a moment (gestures.ring()). BACON_MOOD_LEDS=0 turns the lights off, BACON_MOOD_FACES=0 the
faces, BACON_MOOD_FPS sets how often the ring is repainted (default 6:
each frame is a message over Bacon's weak Wi-Fi).
"""
from __future__ import annotations

import colorsys
import math
import os
import random
import re

ENABLED = os.environ.get("BACON_MOOD_LEDS", "1") == "1"
FACES = os.environ.get("BACON_MOOD_FACES", "1") == "1"
LISTENING = (0, 70, 255)         # the ring while he waits for you to speak
FPS = max(1.0, min(15.0, float(os.environ.get("BACON_MOOD_FPS", "6"))))
LEDS = 12

COLOURS = {
    "calm": (0, 70, 200),          # blue
    "happy": (255, 190, 0),        # warm yellow
    "excited": (255, 90, 0),       # orange
    "angry": (255, 0, 0),          # red
    "sad": (50, 20, 150),          # dim indigo
    "surprised": (255, 255, 255),  # white
    "thinking": (150, 40, 255),    # purple
    "embarrassed": (255, 50, 130), # pink
    "love": (255, 0, 90),          # rose
    "proud": (40, 255, 60),        # green
    "curious": (0, 200, 170),      # teal
    "sleepy": (30, 20, 90),        # dim violet
    "dizzy": (150, 40, 255),       # purple (the ring spins a rainbow)
    "laughing": (255, 220, 0),     # bright yellow
    "cheeky": (255, 0, 200),       # magenta (with a lime wink)
    "confused": (255, 140, 0),     # amber
    "scared": (120, 220, 255),     # ice blue
}
# The robot has six faces; each mood borrows the closest one.
FACE = {
    "calm": "idle", "happy": "happy", "excited": "happy", "angry": "embarrassed", "sad": "sad",
    "surprised": "surprised", "thinking": "thinking", "embarrassed": "embarrassed", "love": "happy",
    "proud": "happy", "curious": "thinking", "sleepy": "idle", "dizzy": "embarrassed",
    "laughing": "happy", "cheeky": "happy", "confused": "thinking", "scared": "surprised",
}
EMOJI = {
    "calm": "😌🙂😇🧘", "happy": "😄😊😀😁😋🤗😅", "excited": "🤩🎉😆🔥🥳⚡", "angry": "😠😡🤬👿",
    "sad": "😢😭😞😔🙁😿", "surprised": "😮😲😯😱🤯", "thinking": "🤔💭", "embarrassed": "😳🫣",
    "love": "😍🥰❤💖", "proud": "😎💪🏆✅", "curious": "👀🧐", "sleepy": "😴🥱💤", "dizzy": "😵💫",
    "laughing": "😂🤣😹", "cheeky": "😏😜😉😈", "confused": "😕🤨❓", "scared": "😨😰😬🙀",
}
_BY_EMOJI = {ch: mood for mood, chars in EMOJI.items() for ch in chars}
WORDS = [
    ("laughing", re.compile(r"(?i)\b(ha(ha)+|ha ha|he(he)+|lol|lmao|that'?s hilarious|cracks me up)\b")),
    ("scared", re.compile(r"(?i)\b(yikes|uh oh|scary|creepy|terrif\w+|don'?t hurt|please no)\b")),
    ("confused", re.compile(r"(?i)\b(confus\w+|i don'?t (get|understand|follow)|makes no sense|wait,? what|huh\?)")),
    ("angry", re.compile(r"(?i)\b(angry|furious|annoy\w*|how dare|rude|mad at|ugh|grr+|outrageous|unacceptable)\b")),
    ("excited", re.compile(r"(?i)\b(awesome|amazing|let'?s go|incredible|can'?t wait|woo+|yes+!|huge|epic|fire)\b|!\s*$")),
    ("sad", re.compile(r"(?i)\b(sorry|sadly|unfortunately|bad news|i can'?t|couldn'?t|failed|miss you)\b")),
    ("thinking", re.compile(r"(?i)^\W*(hmm+|let me|checking|looking|searching|one sec|hold on|not sure)\b")),
    ("surprised", re.compile(r"(?i)\b(whoa|wow|no way|what\?!|seriously)\b")),
    ("happy", re.compile(r"(?i)\b(great|nice|glad|happy|love it|sweet|perfect|done|got it|haha)\b")),
]


def read(text: str) -> str | None:
    """The mood of one spoken sentence, or None when nothing says."""
    for ch in text:
        if ch in _BY_EMOJI:
            return _BY_EMOJI[ch]
    for mood, pattern in WORDS:
        if pattern.search(text):
            return mood
    return None


def _scale(rgb, v: float) -> list[int]:
    v = max(0.0, min(1.0, v))
    return [int(c * v) for c in rgb]


def _hsv(h: float, v: float = 1.0) -> list[int]:
    return [int(c * 255) for c in colorsys.hsv_to_rgb(h % 1.0, 1.0, max(0.0, min(1.0, v)))]


def _comet(rgb, pos: float, tail: float = 4.0, floor: float = 0.05) -> list[list[int]]:
    """A bright head at pos (in lights) with a fading tail behind it."""
    out = []
    for i in range(LEDS):
        behind = (pos - i) % LEDS
        out.append(_scale(rgb, max(floor, 1.0 - behind / tail) if behind < tail else floor))
    return out


def frame(mood: str, t: float) -> list[list[int]]:
    """The twelve light colours of a mood at time t (seconds since it began)."""
    if mood == "listening":    # not a feeling: the "your turn" cue, a clear blue pulse about once a second
        return [_scale(LISTENING, 0.12 + 0.88 * (0.5 - 0.5 * math.cos(t * 2 * math.pi * 0.9)) ** 1.5)] * LEDS
    rgb = COLOURS.get(mood, COLOURS["calm"])
    if mood == "calm":         # slow breath
        return [_scale(rgb, 0.45 + 0.35 * math.sin(t * 1.6))] * LEDS
    if mood == "sleepy":       # very slow, very dim breath
        return [_scale(rgb, 0.3 + 0.25 * math.sin(t * 0.9))] * LEDS
    if mood == "happy":        # warm glow with two bright spots drifting round
        return [_scale(rgb, 0.45 + 0.55 * max(0.0, math.cos((i / LEDS - t * 0.25) * 4 * math.pi)) ** 3)
                for i in range(LEDS)]
    if mood == "excited":      # three comets racing
        return [max(a, b, key=sum) for a, b in zip(_comet(rgb, t * 7 % LEDS, 3, 0.3),
                                                    _comet(rgb, (t * 7 + 6) % LEDS, 3, 0.3))]
    if mood == "angry":        # hot flicker throb
        v = 0.55 + 0.45 * abs(math.sin(t * 7))
        return [_scale(rgb, v * (0.75 + 0.25 * random.random())) for _ in range(LEDS)]
    if mood == "sad":          # dim, slow, half the ring
        v = 0.3 + 0.15 * math.sin(t * 1.1)
        return [_scale(rgb, v if i < LEDS // 2 else v * 0.25) for i in range(LEDS)]
    if mood == "surprised":    # a white flash that settles into a shimmer
        if t < 0.6:
            return [_scale(rgb, 1.0 - t)] * LEDS
        return [_scale(rgb, 0.35 + 0.3 * random.random()) for _ in range(LEDS)]
    if mood == "thinking":     # one comet orbiting
        return _comet(rgb, t * 4 % LEDS, 5, 0.15)
    if mood == "curious":      # a scanner sweeping back and forth
        pos = (LEDS - 1) * (0.5 + 0.5 * math.sin(t * 3))
        return [_scale(rgb, max(0.08, 1.0 - abs(i - pos) / 2.5)) for i in range(LEDS)]
    if mood == "embarrassed":  # blushing cheeks either side
        v = 0.55 + 0.45 * math.sin(t * 2.5)
        return [_scale(rgb, v if i in (2, 3, 8, 9) else 0.35) for i in range(LEDS)]
    if mood == "love":         # heartbeat
        beat = t % 1.2      # lub-dub, wide enough to show at a few frames a second
        v = max(math.exp(-((beat - 0.15) / 0.12) ** 2), 0.7 * math.exp(-((beat - 0.5) / 0.12) ** 2))
        return [_scale(rgb, 0.3 + 0.7 * v)] * LEDS
    if mood == "proud":        # fills the ring, then glows
        lit = min(LEDS, int(t * 10))
        return [_scale(rgb, 1.0 if i < lit else 0.1) for i in range(LEDS)] if lit < LEDS \
            else [_scale(rgb, 0.8 + 0.2 * math.sin(t * 2))] * LEDS
    if mood == "laughing":     # the whole ring shakes with it, sparks flying
        v = 0.5 + 0.5 * abs(math.sin(t * 9))
        return [[255, 255, 255] if random.random() < 0.12 else _scale(rgb, v) for _ in range(LEDS)]
    if mood == "cheeky":       # magenta with one lime light winking its way round
        wink = int(t * 3) % LEDS
        return [[60, 255, 0] if i == wink and int(t * 6) % 2 == 0 else _scale(rgb, 0.7) for i in range(LEDS)]
    if mood == "confused":     # two amber arcs that keep changing their mind about which way to turn
        pos = 3 * math.sin(t * 2.2) + 1.5 * math.sin(t * 5.1)
        return [_scale(rgb, max(0.08, 1.0 - min((i - pos) % 6, (pos - i) % 6) / 1.8)) for i in range(LEDS)]
    if mood == "scared":       # a pale shiver
        return [_scale(rgb, 0.25 + 0.6 * random.random() * (0.5 + 0.5 * abs(math.sin(t * 11)))) for _ in range(LEDS)]
    if mood == "dizzy":        # a spinning rainbow
        return [_hsv(i / LEDS + t * 0.4, 0.8) for i in range(LEDS)]
    return [list(rgb)] * LEDS
