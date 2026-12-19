"""Stage directions: the model acts out its own answers.

Besides the feeling emoji at the start of a sentence, the model may write a
direction between asterisks anywhere in it: "*shrug* No idea.", "I missed
you. *hearts*", "*lights rainbow* Ta-da!". The brain takes the direction out
of what is spoken and performs it when that sentence plays:

  a move        the head (gestures.py): nod, shake, shrug, droop, look left...
  a face extra  a mark drawn over the face (avatar/make_emotes.py): hearts,
                tears, sparkles, an anger mark, zzz, a light bulb...
  lights        the base ring for a few seconds: a pattern or a colour

Directions are read loosely ("*nods slowly*", "*heart eyes*"). "*beat*" or
"*pause*" is a moment of silence (a joke's timing). One that means nothing
here ("*does a backflip*") is dropped, never spoken. A
single unknown word is left alone: that is more likely emphasis ("that is
*really* big").

A feeling brings its own face extra when the model wrote none (MOOD_EMOTE):
hearts with love, zzz when sleepy, question marks when confused.
BACON_EMOTES=0 turns the face extras off.
"""
from __future__ import annotations

import math
import os
import re

EMOTES_ON = os.environ.get("BACON_EMOTES", "1") == "1"
LIGHTS_S = 3.0
TAG = re.compile(r"(?<!\*)\*\s*([A-Za-z][A-Za-z ,'_-]{1,38}?)\s*\*(?!\*)")     # not markdown **bold**
# Directions with nothing to perform; taken out so they are not read aloud.
SILENT = re.compile(r"(?i)^(deadpan|ahem|clears throat|rimshot|ba dum tss|stares|blinks|whispers?|grins?|smiles?|beams?)$")
# A moment of silence, for comic timing: "Why did the bacon laugh? *beat* Because the egg cracked a yolk."
# acts["pause"] says where it sits in the sentence: "before" its words or "after" them.
PAUSE = re.compile(r"(?i)^((a |dramatic |long |short |comic )?(pause|pauses|beat|silence)|wait|waits|wait for it)$")

# First match wins, so the more particular come first.
MOVES = [
    (r"look\w* (to (the|your|my|his) )?left|left\b", "look_left"), (r"look\w* (to (the|your|my|his) )?right|right\b", "look_right"),
    (r"look\w* up|sky|ceiling|eye ?roll|rolls? (his |my )?eyes", "look_up"), (r"look\w* down|floor", "look_down"),
    (r"look\w* away|turn\w* away|avert", "huff"), (r"double.?take", "double_take"),
    (r"nod", "nod"), (r"shak\w* (his |my )?head|shake|shaking|shakes", "shake"), (r"shrug", "shrug"), (r"tilt|cock\w* (his |my )?head", "tilt"),
    (r"bounc|hop|jump", "bounce"), (r"wiggl|danc|shimm|groov", "wiggle"), (r"droop|slump|hang\w* (his |my )?head|deflat", "droop"),
    (r"sigh", "sigh"), (r"recoil|gasp|jolt|startl", "recoil"), (r"flinch|cower|trembl|shiver|shudder", "flinch"),
    (r"duck|hid(e|es|ing)|shy|bashful", "duck"), (r"swoon|melt", "swoon"), (r"chin up|puff|proud", "chin_up"),
    (r"strut|swagger", "strut"), (r"lean", "lean_in"), (r"glanc|peek", "glance"), (r"wobbl|dizzy|sway", "wobble"),
    (r"chuckl|laugh|giggl|snicker|cackl", "chuckle"), (r"perk", "perk"), (r"smirk|wink", "smirk"),
    (r"ponder|think|hmm", "ponder"), (r"glar|scowl|frown", "glare"), (r"huff|pout|sulk", "huff"),
]
EMOTES = [
    (r"heart|love", "hearts"), (r"sparkl|star|twinkl|shin", "sparkles"), (r"tear|cry|cries|sob|weep", "tears"),
    (r"sweat|nervous|phew", "sweat"), (r"anger|angry|vein|fum|steam|rage", "anger"), (r"blush", "blush"),
    (r"zzz|snor|sleep|yawn|doz", "zzz"), (r"question|confus|puzzl", "question"), (r"exclaim|exclamation|shock|alarm", "exclaim"),
    (r"music|note|sing|hum|whistl", "music"), (r"idea|bulb|eureka", "idea"), (r"halo|angel|innocent", "halo"),
    (r"horn|devil|evil|mischie", "horns"), (r"gloom|dread|despair", "gloom"),
]
PATTERNS = ("rainbow", "police", "fire", "ocean", "party", "heartbeat", "sparkle")
COLOURS = {
    "red": (255, 0, 0), "orange": (255, 90, 0), "yellow": (255, 190, 0), "green": (0, 220, 60), "teal": (0, 200, 160),
    "cyan": (0, 200, 255), "blue": (0, 60, 255), "purple": (150, 40, 255), "pink": (255, 50, 130), "magenta": (255, 0, 200),
    "white": (255, 255, 255), "gold": (255, 170, 0),
}
LIGHT_WORD = re.compile(r"(?i)\b(lights?|glow\w*|flash\w*|ring|leds?)\b")
# The face extra that comes with a feeling when the model asks for none.
MOOD_EMOTE = {"love": "hearts", "sleepy": "zzz", "confused": "question", "angry": "anger", "scared": "sweat",
              "excited": "sparkles", "surprised": "exclaim", "cheeky": "horns", "sad": "gloom"}
_MOVES = [(re.compile(rf"(?i)\b({pat})"), name) for pat, name in MOVES]
_EMOTES = [(re.compile(rf"(?i)\b({pat})"), name) for pat, name in EMOTES]


def read(tag: str) -> dict:
    """What one direction asks for: any of move, emote, lights."""
    out: dict = {}
    if LIGHT_WORD.search(tag) or tag.strip().lower() in PATTERNS:
        for word in re.findall(r"[a-z]+", tag.lower()):
            if word in PATTERNS or word in COLOURS:
                out["lights"] = word
                break
        if "lights" in out:
            return out
    for pattern, name in _MOVES:
        if pattern.search(tag):
            out["move"] = name
            break
    for pattern, name in _EMOTES:
        if pattern.search(tag):
            out["emote"] = name
            break
    return out


def parse(text: str) -> tuple[str, dict]:
    """(the words to speak, the directions found: move, emote, lights)."""
    acts: dict = {}

    def take(m: re.Match) -> str:
        if PAUSE.match(m.group(1).strip()):
            said_before = re.search(r"[A-Za-z0-9]", TAG.sub(" ", text[:m.start()]))
            acts.setdefault("pause", "after" if said_before else "before")
            return " "
        found = read(m.group(1))
        if found:
            for kind, name in found.items():
                acts.setdefault(kind, name)
            return " "
        if SILENT.match(m.group(1).strip()) or len(m.group(1).split()) >= 2:
            return " "                                  # a direction with nothing to do here
        if m.group(1).strip()[0].islower() and not re.search(r"[A-Za-z0-9][^.!?]*$", TAG.sub(" ", text[:m.start()])):
            return " "                                  # opens a sentence: "*scans* No intruder." (18 Dec 2026)
        return m.group(0)                               # one unknown word mid-sentence: emphasis, keep it

    words = TAG.sub(take, text)
    return re.sub(r"\s+([,.!?])", r"\1", re.sub(r"[ \t]{2,}", " ", words)).strip(), acts


def strip(text: str) -> str:
    return parse(text)[0]


def lights_frame(what: str, t: float) -> list[list[int]] | None:
    """The ring for a lights direction, t seconds in. None when it is over."""
    if t < 0 or t >= LIGHTS_S:
        return None
    if what in PATTERNS:
        import fun
        return fun.led_frame(what, t)
    rgb = COLOURS.get(what)
    if rgb is None:
        return None
    v = 0.45 + 0.55 * abs(math.sin(t * math.pi * 1.5))
    return [[int(c * v) for c in rgb]] * 12
