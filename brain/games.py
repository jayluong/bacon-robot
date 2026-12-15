"""Party games played with Bacon's body and screen, run by the brain itself
(no model round trips between moves, so they keep pace with a room of people).

Simon says ("let's play Simon says")
    He calls an action: tap my head, shake me, pick me up, wave at me, tap or
    swipe my screen. A card shows it and the ring counts the time down. About
    one round in three has no "Simon says": do it and you are out. The time to
    act shrinks every round. Only the named action counts, so a jolt the touch
    sensor also reads as a lift never knocks anyone out by accident.

Doodle guess ("let's play doodle guess", "pictionary")
    He picks a secret word and draws it slowly, shape by shape, from a library
    of hand-made drawings (instant, offline, always recognisable). Everyone
    shouts guesses; the microphone stays open while he draws. A wrong guess
    flashes the ring red, the right one ends the round. No luck: a first-letter
    hint, then the answer.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
import time

import fun
import senses

log = logging.getLogger("bacon.games")

SIMON_ASK = re.compile(r"(?i)\bsimon\s+says?\b.*\b(game|play)\b|\b(play|let'?s|start|game\s+of)\b.*\bsimon\s+says?\b|^\W*simon\s+says?\W*$")
DOODLE_ASK = re.compile(r"(?i)pictionary|\b(doodle|drawing)\s+(guess|game)\b|\bguess\b.{0,30}\b(drawing|doodle|draw)\w*\b"
                        r"|\b(draw|doodle)\b.{0,40}\b(i|we)('ll| will)?\s+guess\b"
                        # Whisper hears "let's play pictionary" as "let's play dictionary" (14 Dec 2026).
                        r"|\b(play|game\s+of)\s+(a\s+(game\s+of\s+)?)?(dictionary|fictionary)\b")
STOP = re.compile(r"(?i)\b(stop|quit|enough|end the game|game over)\b")

# -- Simon says ---------------------------------------------------------------

SIMON_ACTIONS = {  # action -> (what he says, the card, the robot events that count)
    "head": ("tap my head", "TAP MY HEAD", {("touch", "tap"), ("touch", "stroke")}),
    "shake": ("shake me", "SHAKE ME", {("motion", "shake")}),
    "lift": ("pick me up", "PICK ME UP", {("motion", "picked_up")}),
    "wave": ("wave at me", "WAVE AT ME", {("proximity", "wave")}),
    "screen": ("tap my screen", "TAP MY SCREEN", {("screen", "tap")}),
    "swipe": ("swipe my screen", "SWIPE MY SCREEN", fun.BODY["swipe"]),
}
SIMON_ROUNDS = 15
SIMON_FIRST_S, SIMON_MIN_S = 6.0, 3.0      # time to act: first round, fastest
SIMON_TRAP_SHARE = 0.3


def simon_window(round_no: int) -> float:
    return max(SIMON_MIN_S, SIMON_FIRST_S - 0.3 * (round_no - 1))


def simon_plan(rounds: int = SIMON_ROUNDS, rng: random.Random | None = None) -> list[tuple[str, bool]]:
    """(action, simon said it) for each round: never the same action twice in
    a row, the first two always real, never two traps in a row."""
    rng = rng or random.Random()
    out: list[tuple[str, bool]] = []
    for i in range(rounds):
        action = rng.choice([a for a in SIMON_ACTIONS if not out or a != out[-1][0]])
        trap = i >= 2 and (not out or out[-1][1]) and rng.random() < SIMON_TRAP_SHARE
        out.append((action, not trap))
    return out


async def simon_says(brain, mcp) -> int:
    """Play until someone slips (or fifteen rounds). Returns the score."""
    f = brain.fun
    brain.life.hold(300)
    await brain.call(mcp, "move_head", yaw=0, pitch=20, speed="mid")   # look at the players
    await brain.express(mcp, "simon_start")
    score, out_why = 0, ""
    f.game_events = asyncio.Queue()
    try:
        for n, (action, said) in enumerate(simon_plan(), start=1):
            spoken, big, kinds = SIMON_ACTIONS[action]
            window = simon_window(n)
            line = f"Simon says, {spoken}!" if said else f"{spoken[0].upper()}{spoken[1:]}!"
            await f.show(mcp, fun.card(big, "SIMON SAYS" if said else "", bg=(20, 40, 120) if said else (90, 30, 110),
                                       name="simon"), window + 6, hold=True)
            _drain(f.game_events)
            started = time.monotonic()
            log.info("simon round %d: %s (%.1f s)", n, line, window)
            await brain.say(mcp, senses.directed("commanding", line))
            hit, stop = await _wait_action(brain, mcp, kinds, started + 1.0 + window, window)
            log.info("simon round %d: %s%s -> %s", n, "" if said else "(trap) ", action, "done" if hit else "nothing")  # noqa
            if stop:
                out_why = "stopped"
                break
            if said and not hit:
                out_why = "slow"
                break
            if not said and hit:
                out_why = "trap"
                break
            score += 1
            await brain.call(mcp, "set_all_leds", r=0, g=200, b=60)
            await brain.express(mcp, "simon_good" if said else "simon_trap_ok", face=False)
        else:
            out_why = "won"
    finally:
        f.game_events = None
        _drain(brain.utterances)   # screen taps also reach the ears as wakes
        brain.held_utt = None
        await brain.call(mcp, "clear_leds")
    state = f._state()
    best = int(state.get("simon_best", 0))
    if score > best:
        state["simon_best"] = score
        f._save(state)
    await f.show(mcp, fun.card(str(score), "NEW BEST!" if score > best else f"BEST {max(best, score)}",
                               bg=(150, 0, 0) if out_why in ("slow", "trap") else (0, 110, 50), name="simon"), 8, hold=True)
    key = {"slow": "simon_out_slow", "trap": "simon_out_trap", "won": "simon_won", "stopped": "simon_stopped"}[out_why]
    await brain.express(mcp, key, face=False, score=score, best=max(best, score))
    await brain.stop_video()
    log.info("simon says: score %d (%s), best %d", score, out_why, max(best, score))
    return score


async def _wait_action(brain, mcp, kinds: set, deadline: float, window: float) -> tuple[bool, bool]:
    """(did the action, asked to stop) by the deadline. The ring runs down meanwhile."""
    f = brain.fun
    last_lit = -1
    while (left := deadline - time.monotonic()) > 0:
        lit = max(0, min(fun.LEDS, round(fun.LEDS * left / (window + 1.0))))
        if lit != last_lit:
            last_lit = lit
            asyncio.create_task(_quiet(brain.call(mcp, "set_leds", colors=fun.bar(lit / fun.LEDS, (255, 200, 0)))))
        try:
            kind, _ = await asyncio.wait_for(f.game_events.get(), timeout=min(0.5, left))
        except asyncio.TimeoutError:
            kind = None
        if kind in kinds:
            return True, False
        utt = brain.poll_utterance()
        if utt is not None and STOP.search(str(utt.get("text") or utt.get("question") or "")):
            return False, True
    return False, False


# -- Doodle guess -------------------------------------------------------------

def _rays(cx, cy, r1, r2, n, colour, width=5):
    import math
    return [{"type": "line", "points": [[cx + r1 * math.cos(2 * math.pi * i / n), cy + r1 * math.sin(2 * math.pi * i / n)],
                                         [cx + r2 * math.cos(2 * math.pi * i / n), cy + r2 * math.sin(2 * math.pi * i / n)]],
             "width": width, "color": colour} for i in range(n)]


# word -> (other answers that count, background, shapes drawn in order: vague first, giveaway last)
DRAWINGS: dict[str, tuple[list[str], str, list[dict]]] = {
    "sun": (["sunshine", "sunny"], "skyblue", [
        {"type": "circle", "x": 160, "y": 120, "r": 55, "fill": "gold", "outline": "orange", "width": 4},
        *_rays(160, 120, 70, 105, 12, "orange"),
        {"type": "circle", "x": 140, "y": 110, "r": 6, "fill": "black"},
        {"type": "circle", "x": 180, "y": 110, "r": 6, "fill": "black"},
        {"type": "line", "points": [[138, 138], [150, 148], [170, 148], [182, 138]], "width": 4, "color": "black"},
    ]),
    "house": (["home", "cottage"], "skyblue", [
        {"type": "rect", "x": 0, "y": 200, "w": 320, "h": 40, "fill": "green", "outline": "green"},
        {"type": "rect", "x": 90, "y": 110, "w": 140, "h": 95, "fill": "khaki"},
        {"type": "polygon", "points": [[75, 112], [160, 45], [245, 112]], "fill": "firebrick"},
        {"type": "rect", "x": 145, "y": 150, "w": 32, "h": 55, "fill": "saddlebrown"},
        {"type": "rect", "x": 103, "y": 125, "w": 30, "h": 28, "fill": "lightblue"},
        {"type": "rect", "x": 189, "y": 125, "w": 30, "h": 28, "fill": "lightblue"},
        {"type": "rect", "x": 195, "y": 55, "w": 20, "h": 40, "fill": "gray"},
    ]),
    "cat": (["kitty", "kitten"], "lavender", [
        {"type": "circle", "x": 160, "y": 130, "r": 70, "fill": "gray"},
        {"type": "polygon", "points": [[100, 95], [105, 35], [145, 70]], "fill": "gray"},
        {"type": "polygon", "points": [[220, 95], [215, 35], [175, 70]], "fill": "gray"},
        {"type": "ellipse", "x": 132, "y": 118, "rx": 11, "ry": 15, "fill": "yellowgreen"},
        {"type": "ellipse", "x": 188, "y": 118, "rx": 11, "ry": 15, "fill": "yellowgreen"},
        {"type": "polygon", "points": [[152, 148], [168, 148], [160, 158]], "fill": "pink"},
        {"type": "line", "points": [[150, 160], [95, 150]], "width": 2, "color": "black"},
        {"type": "line", "points": [[150, 165], [95, 172]], "width": 2, "color": "black"},
        {"type": "line", "points": [[170, 160], [225, 150]], "width": 2, "color": "black"},
        {"type": "line", "points": [[170, 165], [225, 172]], "width": 2, "color": "black"},
    ]),
    "fish": (["goldfish"], "deepskyblue", [
        {"type": "ellipse", "x": 150, "y": 120, "rx": 85, "ry": 50, "fill": "orange"},
        {"type": "polygon", "points": [[225, 120], [290, 70], [290, 170]], "fill": "darkorange"},
        {"type": "polygon", "points": [[130, 72], [165, 40], [180, 75]], "fill": "darkorange"},
        {"type": "circle", "x": 105, "y": 108, "r": 10, "fill": "white"},
        {"type": "circle", "x": 103, "y": 108, "r": 5, "fill": "black"},
        {"type": "circle", "x": 50, "y": 70, "r": 8, "outline": "white"},
        {"type": "circle", "x": 38, "y": 40, "r": 6, "outline": "white"},
    ]),
    "tree": ([], "skyblue", [
        {"type": "rect", "x": 0, "y": 205, "w": 320, "h": 35, "fill": "green", "outline": "green"},
        {"type": "rect", "x": 145, "y": 130, "w": 30, "h": 80, "fill": "saddlebrown"},
        {"type": "circle", "x": 160, "y": 95, "r": 55, "fill": "forestgreen"},
        {"type": "circle", "x": 115, "y": 115, "r": 40, "fill": "forestgreen"},
        {"type": "circle", "x": 205, "y": 115, "r": 40, "fill": "forestgreen"},
        {"type": "circle", "x": 140, "y": 90, "r": 7, "fill": "red"},
        {"type": "circle", "x": 190, "y": 110, "r": 7, "fill": "red"},
    ]),
    "pizza": (["pizza slice", "slice of pizza"], "white", [
        {"type": "polygon", "points": [[60, 50], [260, 50], [160, 220]], "fill": "gold"},
        {"type": "rect", "x": 52, "y": 38, "w": 216, "h": 24, "fill": "peru", "radius": 12},
        {"type": "circle", "x": 125, "y": 90, "r": 15, "fill": "firebrick"},
        {"type": "circle", "x": 185, "y": 95, "r": 15, "fill": "firebrick"},
        {"type": "circle", "x": 160, "y": 145, "r": 14, "fill": "firebrick"},
        {"type": "circle", "x": 150, "y": 110, "r": 5, "fill": "green"},
    ]),
    "ice cream": (["icecream", "ice-cream", "ice cream cone", "cone", "gelato"], "mistyrose", [
        {"type": "polygon", "points": [[115, 120], [205, 120], [160, 230]], "fill": "burlywood"},
        {"type": "line", "points": [[130, 140], [185, 185]], "width": 2, "color": "peru"},
        {"type": "line", "points": [[190, 140], [140, 185]], "width": 2, "color": "peru"},
        {"type": "circle", "x": 160, "y": 100, "r": 48, "fill": "pink"},
        {"type": "circle", "x": 160, "y": 55, "r": 35, "fill": "chocolate"},
        {"type": "circle", "x": 160, "y": 18, "r": 10, "fill": "red"},
    ]),
    "snowman": (["snow man", "frosty"], "lightsteelblue", [
        {"type": "circle", "x": 160, "y": 185, "r": 50, "fill": "white"},
        {"type": "circle", "x": 160, "y": 112, "r": 36, "fill": "white"},
        {"type": "circle", "x": 160, "y": 55, "r": 26, "fill": "white"},
        {"type": "line", "points": [[127, 110], [80, 80]], "width": 4, "color": "saddlebrown"},
        {"type": "line", "points": [[193, 110], [240, 80]], "width": 4, "color": "saddlebrown"},
        {"type": "circle", "x": 151, "y": 50, "r": 3, "fill": "black"},
        {"type": "circle", "x": 169, "y": 50, "r": 3, "fill": "black"},
        {"type": "polygon", "points": [[160, 58], [160, 66], [188, 63]], "fill": "orange"},
        {"type": "rect", "x": 140, "y": 5, "w": 40, "h": 26, "fill": "black"},
    ]),
    "rocket": (["rocket ship", "spaceship", "space ship"], "midnightblue", [
        {"type": "circle", "x": 40, "y": 40, "r": 2, "fill": "white"},
        {"type": "circle", "x": 270, "y": 60, "r": 2, "fill": "white"},
        {"type": "circle", "x": 60, "y": 190, "r": 2, "fill": "white"},
        {"type": "rect", "x": 135, "y": 70, "w": 50, "h": 110, "fill": "silver"},
        {"type": "polygon", "points": [[135, 72], [160, 20], [185, 72]], "fill": "red"},
        {"type": "polygon", "points": [[135, 140], [110, 185], [135, 180]], "fill": "red"},
        {"type": "polygon", "points": [[185, 140], [210, 185], [185, 180]], "fill": "red"},
        {"type": "circle", "x": 160, "y": 105, "r": 14, "fill": "lightblue"},
        {"type": "polygon", "points": [[140, 182], [160, 235], [180, 182]], "fill": "orange"},
    ]),
    "car": (["auto", "automobile"], "white", [
        {"type": "rect", "x": 0, "y": 200, "w": 320, "h": 40, "fill": "dimgray", "outline": "dimgray"},
        {"type": "rect", "x": 40, "y": 120, "w": 240, "h": 60, "fill": "royalblue", "radius": 15},
        {"type": "polygon", "points": [[90, 122], [120, 70], [210, 70], [240, 122]], "fill": "royalblue"},
        {"type": "polygon", "points": [[105, 118], [128, 80], [160, 80], [160, 118]], "fill": "lightblue"},
        {"type": "polygon", "points": [[168, 118], [168, 80], [203, 80], [225, 118]], "fill": "lightblue"},
        {"type": "circle", "x": 95, "y": 185, "r": 24, "fill": "black"},
        {"type": "circle", "x": 225, "y": 185, "r": 24, "fill": "black"},
    ]),
    "flower": (["daisy", "tulip", "rose"], "lightyellow", [
        {"type": "line", "points": [[160, 120], [160, 235]], "width": 8, "color": "green"},
        {"type": "ellipse", "x": 135, "y": 190, "rx": 25, "ry": 10, "fill": "green"},
        *[{"type": "circle", "x": 160 + dx, "y": 90 + dy, "r": 28, "fill": "hotpink"}
          for dx, dy in ((0, -40), (38, -12), (24, 32), (-24, 32), (-38, -12))],
        {"type": "circle", "x": 160, "y": 90, "r": 24, "fill": "gold"},
    ]),
    "apple": ([], "white", [
        {"type": "ellipse", "x": 160, "y": 205, "rx": 85, "ry": 14, "fill": "gainsboro", "outline": "gainsboro"},
        {"type": "circle", "x": 140, "y": 135, "r": 65, "fill": "red"},
        {"type": "circle", "x": 180, "y": 135, "r": 65, "fill": "red"},
        {"type": "line", "points": [[160, 75], [165, 35]], "width": 7, "color": "saddlebrown"},
        {"type": "ellipse", "x": 190, "y": 45, "rx": 25, "ry": 11, "fill": "green"},
        {"type": "line", "points": [[168, 47], [212, 43]], "width": 2, "color": "darkgreen"},
        {"type": "ellipse", "x": 130, "y": 110, "rx": 10, "ry": 18, "fill": "mistyrose"},
    ]),
    "umbrella": (["brolly", "parasol"], "lightgray", [
        *[{"type": "line", "points": [[x, y], [x - 8, y + 18]], "width": 2, "color": "steelblue"}
          for x, y in ((40, 30), (90, 180), (260, 40), (285, 170), (60, 120), (250, 120))],
        {"type": "polygon", "points": [[60, 110], [80, 70], [120, 42], [160, 35], [200, 42], [240, 70], [260, 110]],
         "fill": "purple"},
        {"type": "line", "points": [[160, 108], [160, 200], [148, 212], [136, 200]], "width": 6, "color": "black"},
    ]),
    "boat": (["sailboat", "sail boat", "ship", "yacht"], "skyblue", [
        {"type": "rect", "x": 0, "y": 185, "w": 320, "h": 55, "fill": "royalblue", "outline": "royalblue"},
        {"type": "circle", "x": 45, "y": 45, "r": 22, "fill": "gold", "outline": "orange"},
        {"type": "polygon", "points": [[60, 160], [260, 160], [225, 200], [95, 200]], "fill": "saddlebrown"},
        {"type": "line", "points": [[160, 160], [160, 30]], "width": 5, "color": "black"},
        {"type": "polygon", "points": [[165, 35], [165, 150], [245, 150]], "fill": "white"},
        {"type": "polygon", "points": [[155, 50], [155, 150], [95, 150]], "fill": "white"},
        {"type": "polygon", "points": [[160, 28], [188, 36], [160, 44]], "fill": "red"},
    ]),
    "mushroom": (["toadstool"], "honeydew", [
        {"type": "rect", "x": 0, "y": 205, "w": 320, "h": 35, "fill": "yellowgreen", "outline": "yellowgreen"},
        {"type": "rect", "x": 130, "y": 120, "w": 60, "h": 90, "fill": "wheat", "radius": 15},
        {"type": "polygon", "points": [[50, 130], [70, 75], [115, 40], [160, 30], [205, 40], [250, 75], [270, 130]],
         "fill": "red"},
        {"type": "circle", "x": 120, "y": 80, "r": 14, "fill": "white"},
        {"type": "circle", "x": 175, "y": 60, "r": 12, "fill": "white"},
        {"type": "circle", "x": 220, "y": 100, "r": 13, "fill": "white"},
        {"type": "circle", "x": 85, "y": 112, "r": 9, "fill": "white"},
    ]),
    "moon": (["crescent", "crescent moon", "half moon"], "midnightblue", [
        {"type": "circle", "x": 50, "y": 50, "r": 3, "fill": "white"},
        {"type": "circle", "x": 260, "y": 190, "r": 3, "fill": "white"},
        {"type": "circle", "x": 280, "y": 40, "r": 2, "fill": "white"},
        {"type": "circle", "x": 30, "y": 160, "r": 2, "fill": "white"},
        {"type": "circle", "x": 160, "y": 120, "r": 80, "fill": "khaki"},
        {"type": "circle", "x": 200, "y": 100, "r": 70, "fill": "midnightblue", "outline": "midnightblue"},
        {"type": "circle", "x": 105, "y": 140, "r": 9, "fill": "darkkhaki", "outline": "darkkhaki"},
        {"type": "circle", "x": 122, "y": 180, "r": 6, "fill": "darkkhaki", "outline": "darkkhaki"},
    ]),
    "spider": (["tarantula"], "white", [
        *[{"type": "line", "points": [[160, 130], [160 + sx * 70, 130 + dy], [160 + sx * 115, 130 + dy + 45]],
           "width": 4, "color": "black"} for sx in (-1, 1) for dy in (-60, -20, 20, 55)],
        {"type": "ellipse", "x": 160, "y": 140, "rx": 45, "ry": 52, "fill": "black"},
        {"type": "circle", "x": 160, "y": 80, "r": 25, "fill": "black"},
        {"type": "circle", "x": 151, "y": 75, "r": 6, "fill": "red"},
        {"type": "circle", "x": 169, "y": 75, "r": 6, "fill": "red"},
    ]),
    "banana": (["bananas"], "lightcyan", [
        {"type": "ellipse", "x": 165, "y": 205, "rx": 135, "ry": 24, "fill": "white", "outline": "lightgray", "width": 3},
        {"type": "line", "points": [[60, 70], [80, 130], [120, 175], [180, 195], [245, 180], [275, 150]],
         "width": 5, "color": "goldenrod"},
        {"type": "line", "points": [[85, 65], [100, 110], [130, 145], [180, 165], [240, 160], [275, 150]],
         "width": 5, "color": "goldenrod"},
        {"type": "polygon", "points": [[60, 70], [80, 130], [120, 175], [180, 195], [245, 180], [275, 150],
                                       [240, 160], [180, 165], [130, 145], [100, 110], [85, 65]], "fill": "gold"},
        {"type": "line", "points": [[75, 78], [100, 135], [150, 170], [210, 180], [258, 166]], "width": 2, "color": "goldenrod"},
        {"type": "circle", "x": 150, "y": 164, "r": 4, "fill": "sienna"},
        {"type": "circle", "x": 205, "y": 176, "r": 3, "fill": "sienna"},
        {"type": "line", "points": [[60, 70], [72, 45]], "width": 9, "color": "saddlebrown"},
        {"type": "circle", "x": 274, "y": 151, "r": 5, "fill": "saddlebrown"},
    ]),
}


def with_article(word: str) -> str:
    """"a snowman", "an apple", "ice cream"."""
    if word in ("ice cream",):
        return word
    return ("an " if word[0] in "aeiou" else "a ") + word


def normalise(text: str) -> str:
    return " " + re.sub(r"[^a-z ]+", " ", text.lower().replace("-", " ")).strip() + " "


def is_guess_right(word: str, heard: str) -> bool:
    """The word (or one of its other names, or a plural) somewhere in what was heard."""
    said = re.sub(r"\s+", " ", normalise(heard))
    for name in [word, *DRAWINGS[word][0]]:
        n = normalise(name).strip()
        if re.search(rf" {re.escape(n)}(s|es)? ", said) or re.search(rf" {re.escape(n.replace(' ', ''))}(s|es)? ", said):
            return True
    return False


DOODLE_DRAW_S = 1.4        # per shape: slow enough to guess before it is obvious
DOODLE_GUESS_S = 40        # the whole round, drawing included
DOODLE_HINT_AT = 25


async def doodle_guess(brain, mcp, word: str | None = None) -> tuple[str, bool]:
    """One round. Returns (the word, guessed)."""
    f = brain.fun
    state = f._state()
    recent = state.get("doodle_recent", [])[-6:]
    word = word or random.choice([w for w in DRAWINGS if w not in recent] or list(DRAWINGS))
    state["doodle_recent"] = recent + [word]
    f._save(state)
    others, background, shapes = DRAWINGS[word]
    brain.life.hold(DOODLE_GUESS_S + 20)
    clip, final, drawn = await asyncio.to_thread(fun.doodle, shapes, background, "guess", int(DOODLE_DRAW_S * 1000))
    await brain.express(mcp, "doodle_start")
    log.info("doodle guess: %s (%d shapes)", word, drawn)
    _drain(brain.utterances)
    # Hear guesses without the wake phrase, and tell the transcriber what to
    # expect: every word in the game, so the hint does not give the answer away.
    hot = ", ".join(sorted(DRAWINGS))
    await brain.attention(mcp, DOODLE_GUESS_S + 5, hotwords=hot)
    await f.show(mcp, clip, DOODLE_GUESS_S + 10, fps=0)
    started, hinted, guessed, wrong = time.monotonic(), False, False, 0
    try:
        while (left := started + DOODLE_GUESS_S - time.monotonic()) > 0:
            if not hinted and time.monotonic() - started > DOODLE_HINT_AT:
                hinted = True
                await brain.express(mcp, "doodle_hint", face=False, letter=word[0].upper(), n=len(word.replace(" ", "")))
                await brain.attention(mcp, left + 5, hotwords=hot)
            until_hint = DOODLE_HINT_AT - (time.monotonic() - started) if not hinted else left
            utt = await brain.next_utterance(max(0.05, min(1.0, left, until_hint)))
            if utt is None:
                continue
            heard = str(utt.get("question") or utt.get("text") or "")
            if not heard or heard == "(ambient)":
                continue
            log.info("doodle guess heard: %r", heard[:80])
            if is_guess_right(word, heard):
                guessed = True
                break
            if STOP.search(heard):
                break
            wrong += 1
            asyncio.create_task(_flash(brain, mcp, (255, 0, 0)))
    finally:
        _drain(brain.utterances)
        brain.held_utt = None
    if guessed:
        f.light_show("sparkle", 4)
        await brain.express(mcp, "doodle_right", face=False, answer=with_article(word))
    else:
        await brain.express(mcp, "doodle_reveal", face=False, answer=with_article(word))
    log.info("doodle guess: %s %s after %d wrong", word, "guessed" if guessed else "not guessed", wrong)
    return word, guessed


async def _flash(brain, mcp, rgb) -> None:
    try:
        await brain.call(mcp, "set_all_leds", r=rgb[0], g=rgb[1], b=rgb[2])
        await asyncio.sleep(0.35)
        await brain.call(mcp, "clear_leds")
    except Exception as exc:
        log.debug("flash: %s", exc)


async def _quiet(coro) -> None:
    try:
        await coro
    except Exception as exc:
        log.debug("game lights: %s", exc)


def _drain(q: asyncio.Queue) -> None:
    while True:
        try:
            q.get_nowait()
        except asyncio.QueueEmpty:
            return
