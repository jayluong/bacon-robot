"""Flattery: the opposite of sass.py. Compliment Bacon and he gets flustered.

  a compliment        blush face, a pink heartbeat on the ring, he ducks his
                      head shyly and says something bashful
  a big one           ("I love you", "best robot ever") hearts on his screen too
  three in a minute   his ego explodes: crown and shades (the diva outfit), a
                      gold ring, chin up, and a line fit for a superstar

is_compliment() only counts a line that is mostly praise aimed at him: "you're
so smart, what's 2+2?" is a question and goes to the model, and "are you
smart?" or "you're not cute" are not compliments.

BACON_FLATTERY=0 turns it off.
"""
from __future__ import annotations

import math
import os
import re

ENABLED = os.environ.get("BACON_FLATTERY", "1") == "1"
DIVA_AFTER = 3            # compliments in one chat before his ego explodes
DIVA_HOLD_S = 25          # the crown and shades stay this long
# Compliments a minute or less apart count together even across chats: in a busy room each
# one tends to come with its own "Hey Bacon", which starts a new chat (18 Dec 2026).
SPREE_S = float(os.environ.get("BACON_COMPLIMENT_SPREE_S", "60"))


def count(times: list[float], now: float) -> int:
    """Add a compliment at `now` to `times` and return how many in a row are a spree long."""
    if times and now - times[-1] > SPREE_S:
        times.clear()
    times.append(now)
    return len(times)

_NICE = (r"(so\s+|really\s+|very\s+|super\s+|such\s+an?\s+|the\s+|an?\s+|pretty\s+|totally\s+|actually\s+)*"
         r"(cute|cutie|smart|clever|awesome|amazing|adorable|cool|funny|hilarious|handsome|beautiful|gorgeous|"
         r"pretty|brilliant|genius|sweet|sweetie|lovely|great|wonderful|fantastic|incredible|good\s+(boy|bot|robot)|"
         r"best|greatest|coolest|cutest|smartest|favou?rite|perfect|legend|icon|star|king|queen|goat|charming|"
         r"talented|precious|delightful|gem|treasure|fire)")
COMPLIMENT = re.compile(
    rf"(?ix)"
    rf"\b(you'?re|you\s+are|ur|bacon\s+is|bacon,?\s+you'?re|this\s+robot\s+is|you\s+look)\s+{_NICE}\b"
    rf"|\b(i|we)\s+(really\s+|just\s+|totally\s+)?(love|adore|like)\s+(you|bacon|this\s+robot)\b"
    rf"|\b(love|adore)\s+(you|ya)\b"
    rf"|\b(good|great|nice)\s+(job|work|boy|bot|robot)\b|\bwell\s+done\b|\byou\s+(rock|rule|slay|did\s+great)\b"
    rf"|\b(best|cutest|smartest|coolest|greatest)\s+(robot|bot|bacon|boy)\b"
    rf"|\bwhat\s+a\s+(cute|smart|good|great|sweet|clever|cool)\s+(robot|bot|boy|guy)\b"
    rf"|\bmarry\s+me\b|\bproud\s+of\s+you\b"
)
NOT_A_COMPLIMENT = re.compile(
    r"(?ix)\b(you'?re|you\s+are|ur)\s+(not|never|no)\b|\b(not|never)\s+(cute|smart|cool|funny|great)\b"
    r"|\b(don'?t|do\s+not|never)\s+(love|like|adore)\b"
    r"|^\s*(are|is)\s+(you|bacon)\b"                               # "are you smart?"
    r"|\b(the\s+best|best)\s+(way|time|place|thing|restaurant|movie|song|price)\b"
)
# A request riding on the praise ("you're smart, so what's the capital of France?") goes to the model.
REQUEST = re.compile(r"(?i)\?|\bwhat(?!\s+an?\s)\b|\b(what's|whats|how|why|when|where|who|which|can you|could you|"
                     r"would you|will you|tell me|show me|play|set|turn|remind|search|find|take a|look (up|at|for))\b")
BIG = re.compile(
    r"(?ix)\b(love|adore)\s+(you|ya|bacon)\b|\bmarry\s+me\b|\bperfect\b|\bfavou?rite\b"
    r"|\b(best|greatest|cutest|smartest|coolest)\b.{0,25}\b(ever|in\s+the\s+(world|universe|galaxy)|of\s+all\s+time)\b"
    r"|\b(best|greatest|cutest)\s+(robot|bot|bacon|boy)\b|\bgoat\b"
)


def is_compliment(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t.split()) > 16:
        return False
    return bool(COMPLIMENT.search(t)) and not NOT_A_COMPLIMENT.search(t) and not REQUEST.search(t)


def is_big(text: str) -> bool:
    return bool(BIG.search(text or ""))


# (voice cue, line)
FLUSTERED = [
    ("flustered", "Stop it. No wait, keep going."),
    ("shy", "I'm not blushing. My LEDs are just warm."),
    ("giggly", "Oh stop, you're making my servos wobbly."),
    ("bashful", "Aw, shucks. I'd blush, but I'm already bacon colored."),
    ("flattered", "Say that again. I want to save it to my memory card."),
    ("coy", "You're just saying that because I'm plugged in."),
    ("flustered", "Hehe. My fan just turned on, and I don't even have a fan."),
    ("touched", "Okay, that one's going on my fridge. I don't have a fridge. I'll get one."),
]
SWOON = [
    ("swooning", "Oh my circuits. I love you too!"),
    ("melting", "Stop, I'm melting. Like bacon in a pan."),
    ("dreamy", "Heart eyes activated. This is not a drill."),
    ("overwhelmed", "You can't just say that to a robot! Say it again."),
]
DIVA = [
    ("diva", "I know. Autographs are twenty bucks."),
    ("diva", "Finally, someone said it. Talk to my agent."),
    ("diva", "Sorry, I only take compliments in cash now. Kidding. Mostly."),
    ("diva", "Sunglasses on. I'm too famous for this room."),
]


EMOJI_FONT = "/System/Library/Fonts/Apple Color Emoji.ttc"


def hearts_clip(path: str, size: tuple[int, int] = (320, 240), frames: int = 12) -> str:
    """Heart eyes on a pink glow with hearts floating up, as a GIF (three seconds at
    4 fps, then the last frame is held). Short: video and speech share the Wi-Fi."""
    from PIL import Image, ImageDraw, ImageFont

    w, h = size
    face = None
    try:
        emoji = ImageFont.truetype(EMOJI_FONT, 160)    # the only size the colour font draws at
        g = Image.new("RGBA", (180, 180), (0, 0, 0, 0))
        ImageDraw.Draw(g).text((10, 10), "\U0001F60D", font=emoji, embedded_color=True)
        face = g.crop(g.getbbox()).resize((140, 140))
    except Exception:
        pass

    def heart(d, cx, cy, r, colour):
        d.ellipse((cx - r, cy - r, cx, cy), fill=colour)
        d.ellipse((cx, cy - r, cx + r, cy), fill=colour)
        d.polygon([(cx - r, cy - r / 2 + 1), (cx + r, cy - r / 2 + 1), (cx, cy + r)], fill=colour)

    floaters = [(30, 0.0, 14, (255, 40, 110)), (290, 0.3, 12, (255, 120, 170)), (70, 0.55, 10, (255, 255, 255)),
                (250, 0.8, 16, (255, 60, 130)), (160, 0.15, 9, (255, 190, 210)), (120, 0.68, 12, (255, 40, 110)),
                (205, 0.42, 10, (255, 255, 255))]
    out = []
    for i in range(frames):
        t = i / frames                                 # one float cycle over the clip
        im = Image.new("RGB", (w, h), (255, 120, 170))
        d = ImageDraw.Draw(im)
        for k in range(5, 0, -1):                      # soft glow behind the face
            c = 255 - k * 14
            d.ellipse((w / 2 - 40 - k * 16, h / 2 - 40 - k * 14, w / 2 + 40 + k * 16, h / 2 + 40 + k * 14),
                      fill=(255, c // 2 + 40, c // 2 + 90))
        for x, phase, r, colour in floaters:
            p = (t + phase) % 1.0
            heart(d, x + 8 * math.sin((p + phase) * 2 * math.pi), h + 20 - p * (h + 50), r, colour)
        beat = 1.0 + 0.07 * max(0.0, math.sin(t * 2 * math.pi * 1.5))   # the face pulses
        if face is not None:
            s = int(140 * beat)
            f = face.resize((s, s))
            im.paste(f, ((w - s) // 2, (h - s) // 2), f)
        else:
            heart(d, w / 2, h / 2, int(60 * beat), (230, 0, 70))
        out.append(im.convert("P", palette=Image.ADAPTIVE, colors=96))
    out[0].save(path, save_all=True, append_images=out[1:], duration=250, loop=0)
    return path
