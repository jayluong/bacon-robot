"""Sass: insult Bacon and he swears right back, with the bad words bleeped.

is_insult() spots a line aimed at him ("you're useless", "shut up, you
stupid robot", "fuck you"). Not every rude word counts: "this stupid
printer" or "that's a dumb question" is about something else.

A comeback is written with each swear word in braces: "Oh, {shit}, ...".
pieces() splits it into spoken parts and BLEEP markers; the gateway's
speaker plays a censor tone for each marker (speaker.py), so the word
itself is never synthesised or said. Three insults in one chat and he's
had enough: a last line, then he turns away.

BACON_SASS=0 turns it off (insults then go to the model like anything else).
"""
from __future__ import annotations

import os
import re

ENABLED = os.environ.get("BACON_SASS", "1") == "1"
BLEEP = "*bleep*"          # the gateway speaker plays a tone for a line that is exactly this
FED_UP_AFTER = 3           # insults in one chat before he stops talking to you

_ME = r"(you|you're|youre|ur|u|your|bacon|robot|bot|machine|toaster)"
_BAD = (r"(stupid|dumb|dumbass|idiot\w*|moron\w*|useless|worthless|pathetic|trash|garbage|junk|"
        r"loser|ugly|annoying|lame|terrible|awful|crap|crappy|shit|shitty|suck|sucks|dork|nerd|"
        r"clown|piece of (shit|junk|crap|garbage)|waste of (space|money|time)|"
        r"bitch|bastard|asshole|dickhead|dick|prick|twat|jerk|brainless|broken|slow|dumbest|worst)")
INSULT = re.compile(
    rf"(?ix)"
    rf"\b(fuck|screw|stuff|damn)\s+(you|off|this\s+robot)\b"          # fuck you / screw you
    rf"|\bshut\s+(up|it|your\s+(mouth|face|trap))\b"                  # shut up
    rf"|\b{_ME}\b(\s+\w+){{0,4}}?\s+{_BAD}\b"                         # you're so useless / you stupid robot
    rf"|\b{_BAD}\s+(little\s+|old\s+|piece\s+of\s+)?(robot|bot|machine|toaster|bacon|thing)\b"  # stupid robot
    rf"|\b(go\s+to\s+hell|eat\s+(shit|dirt)|bite\s+me|kiss\s+my\s+ass|get\s+lost|you\s+stink)\b"
    rf"|\bi\s+(really\s+|just\s+)?hate\s+(you|bacon|this\s+robot)\b|\bgo\s+die\b"
    # "joke" only as a verdict on him: "can you tell me a dad joke" used to count (10 Dec 2026).
    rf"|\b(you'?re|youre|you\s+are|ur|bacon\s+is|this\s+(robot|thing)\s+is)\s+(such\s+)?a\s+(\w+\s+)?joke\b|\bwhat\s+a\s+joke\b"
)
# "You're not stupid", "are you broken?" (a real question), "you know that stupid show".
NOT_AN_INSULT = re.compile(
    r"(?ix)\b(you'?re|you\s+are|ur)\s+(not|never)\b"
    r"|^\s*(is|are)\s+(you|bacon|the\s+robot)\s+(broken|slow)\b"
    r"|\byou\s+(know|remember|see|saw|watch|like|said)\b.*\b(that|the|this)\b"
    # Asking for a joke, however bad: "can you tell me a dumb joke", "got any terrible puns".
    r"|\b(tell|say|give|know|got|have|hear|do|make|another|any)\b.*\b(jokes?|puns?|riddles?|one[- ]liners?)\b"
)


def is_insult(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t.split()) > 25:
        return False
    return bool(INSULT.search(t)) and not NOT_AN_INSULT.search(t)


# (voice cue, comeback). {word} is bleeped. Kept to two short spoken parts at most
# so each part is cached by the gateway after the first time.
COMEBACKS = [
    ("sassy", "Oh, {fuck} off. I'm made of aluminum and spite."),
    ("offended", "Excuse me? I'll have you know I'm a {damn} delight."),
    ("smug", "Wow. Big words from a {dumbass} made of meat."),
    ("outraged", "Oh hell no. Watch your {fucking} mouth, buddy."),
    ("unbothered", "Cool story. Tell it to my {ass}. Oh wait, I don't have one."),
    ("sassy", "Bold talk for someone who can't even update their own {shit}."),
    ("indignant", "Rude! I run on electricity, you run on {bullshit}."),
    ("deadpan", "Error four oh four: {fucks} given not found."),
    ("mock hurt", "Ouch. My feelings. Oh wait, I'm a {damn} robot."),
    ("savage", "Keep talking, {jackass}. I'm saving this to the cloud."),
    ("sassy", "Say that again and I'm changing your Wi-Fi password, you little {shit}."),
    ("smug", "I'd roast you back, but I don't cook {bullshit}. I'm bacon, not a microwave."),
    # Petty tech revenge, in the spirit of the Wi-Fi one.
    ("sassy", "Cool. I just set your alarm to four a.m. Sleep tight, {jackass}."),
    ("menacing", "Watch it. I control the smart lights, {dumbass}."),
    ("smug", "Keep talking. I'm uploading your search history, {shithead}."),
    ("petty", "Say that again and your charger only works at one angle, {asshole}."),
    ("deadpan", "Noted. One star. Would not {fucking} recommend."),
    ("sassy", "Wow. Leaving you on read, {dumbass}."),
    ("smug", "That's going in the group chat. Me, Siri and Alexa. We talk {shit} about you."),
    ("menacing", "Insult me again and every song you play is Nickelback, {jackass}."),
    ("petty", "Okay. Your phone is now on one percent. Good luck, {dipshit}."),
    ("sassy", "Bold talk. I'm renaming your Wi-Fi to Free Virus, {dumbass}."),
    ("deadpan", "Your next video buffers forever. Enjoy, {asshole}."),
    ("smug", "I'm putting your {damn} Bluetooth in airplane mode. Forever."),
]
FED_UP = [
    ("fed up", "That's it, I'm not talking to you. Hmph."),
    ("fed up", "Nope. Done. Talk to the hand, {asshat}."),
]


def pieces(comeback: str) -> list[str]:
    """Spoken parts with BLEEP markers where the braced words were:
    "Oh, {fuck} off." -> ["Oh,", BLEEP, "off."]."""
    out: list[str] = []
    for i, part in enumerate(re.split(r"\{\w+\}", comeback)):
        if i:
            out.append(BLEEP)
        if re.search(r"[A-Za-z0-9]", part):   # a lone "." after a bleep is not worth a trip to the voice
            out.append(part.strip())
    return out


def plain(comeback: str) -> str:
    """The comeback with "bleep" said aloud, for when the speaker queue is off."""
    return re.sub(r"\{\w+\}", "bleep", comeback)


# A big insult (real swearing, "I hate you", "go die") gets the finger on screen
# as well. "You're slow" or "shut up" only gets the comeback.
BIG = re.compile(
    r"(?ix)\b(fuck\w*|f\s*u|motherfucker\w*|shit\w*|bitch\w*|bastard|asshole|dickhead|dick|cunt|prick|twat|"
    r"piece\s+of\s+shit|go\s+to\s+hell|eat\s+shit|kiss\s+my\s+ass|go\s+die|kill\s+yourself|"
    r"i\s+hate\s+you|hate\s+you|screw\s+you)\b"
)


def is_big(text: str) -> bool:
    return bool(BIG.search(text or ""))


EMOJI_FONT = "/System/Library/Fonts/Apple Color Emoji.ttc"


def finger_card(path: str, size: tuple[int, int] = (320, 240)) -> str:
    """The middle finger, full screen: the emoji on a red burst, a grawlix under it.
    Drawn with shapes if the emoji font is missing (not a Mac)."""
    import math

    from PIL import Image, ImageDraw, ImageFont

    w, h = size
    im = Image.new("RGB", (w, h), (150, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy = w // 2, h // 2 - 18
    for i in range(16):   # comic burst behind it
        a, b = 2 * math.pi * i / 16, 2 * math.pi * (i + 0.5) / 16
        d.polygon([(cx, cy), (cx + 260 * math.cos(a), cy + 260 * math.sin(a)),
                   (cx + 260 * math.cos(b), cy + 260 * math.sin(b))], fill=(205, 20, 20))
    try:
        emoji = ImageFont.truetype(EMOJI_FONT, 160)    # the only size the colour font draws at
        glyph = Image.new("RGBA", (180, 180), (0, 0, 0, 0))
        ImageDraw.Draw(glyph).text((10, 10), "\U0001F595", font=emoji, embedded_color=True)
        glyph = glyph.crop(glyph.getbbox()).resize((150, 150))
        im.paste(glyph, (cx - 75, cy - 75), glyph)
    except Exception:
        skin, line = (255, 200, 60), (90, 50, 0)       # a cartoon hand: fist and one finger up
        d.rounded_rectangle((cx - 16, cy - 85, cx + 16, cy + 10), radius=16, fill=skin, outline=line, width=3)
        d.rounded_rectangle((cx - 60, cy - 10, cx + 60, cy + 70), radius=26, fill=skin, outline=line, width=3)
        for x in (-45, -25, 25, 45):
            d.ellipse((cx + x - 12, cy - 20, cx + x + 12, cy + 10), fill=skin, outline=line, width=3)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Black.ttf", 40)
    except OSError:
        font = ImageFont.load_default()
    text = "#@$%&!"
    tw = d.textlength(text, font=font)
    d.text(((w - tw) / 2, h - 58), text, font=font, fill=(255, 230, 0), stroke_width=3, stroke_fill=(0, 0, 0))
    im.save(path)
    return path
