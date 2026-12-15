"""Whole faces for the character cards (brain/characters.py).

Each character is a full 14-frame face set (make_sets.py engine), so he looks
like someone else entirely, and still blinks, makes expressions and moves his
mouth with his words:

  grandpa  an old robot: a warm-toned faceplate in a bronze frame, rivets, cheek vents,
           brass bolt ears and an antenna with an amber bulb; beady eyes in heavy
           tortoiseshell glasses, huge white brows, a walrus moustache, white tufts over the ears
  dj       neon purple, DJ headphones, dark shades with glowing eyes, a
           light-up equaliser along the bottom
  opera    red velvet curtain with gold fringe, a pale face in the spotlight,
           arched brows, a curled black moustache, rosy cheeks
  rogue    an angry robot: dark metal panel, glowing red eyes under heavy
           red-edged brow plates slanted down to the nose, a mean slanted mouth

Run: python avatar/make_characters.py   (writes char_<name>.rgb565 and characters_preview.png)
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

import make_sets as ms

OUT = Path(__file__).parent
W, H, S = ms.W, ms.H, ms.S
sc, lerp = ms.sc, ms.lerp


def poly(d, pts, fill, k=1):
    d.polygon([v * k for p in pts for v in p], fill=fill)


def over(fn):
    """A post hook drawing in full-face coordinates on top of everything (eyes and mouth included)."""
    def post(small: Image.Image) -> Image.Image:
        big = small.resize((W * S, H * S), Image.LANCZOS)
        fn(ImageDraw.Draw(big))
        return big.resize((W, H), Image.LANCZOS)
    return post


# -- resting mouths the engine lacks ------------------------------------------

_draw_mouth = ms.draw_mouth


def draw_mouth(d, st, shape):
    cx, cy, col, lw = 160, st["mouth_y"], st["mouth"], st["line"] * S
    if shape == "closed" and st["rest"] == "smirk":
        pts = [(cx - 30, cy + 2), (cx - 8, cy + 6), (cx + 14, cy + 2), (cx + 32, cy - 12)]
        d.line([v * S for p in pts for v in p], fill=col, width=lw, joint="curve")
        for fx in (cx - 14, cx + 10):                                  # two little fangs
            d.polygon(sc(fx - 5, cy + 5, fx + 5, cy + 4, fx, cy + 16), fill=(255, 250, 245))
        return
    if shape == "closed" and st["rest"] == "o":                       # mid-aria
        d.ellipse(sc(cx - 13, cy - 15, cx + 13, cy + 15), fill=col)
        d.ellipse(sc(cx - 7, cy - 8, cx + 7, cy + 8), fill=st["inner"])
        return
    _draw_mouth(d, st, shape)


ms.draw_mouth = draw_mouth


# -- grandpa ------------------------------------------------------------------

WHITE, WHITE_SHADE = (250, 248, 242), (196, 192, 186)
# A natural, warm skin tone: the old browns (86,64,52 / 104,80,64) read as grey on the screen (Jay, 15 Dec 2026).
# Still a robot (Jay, same day): the warm tone is his faceplate, set in a bronze frame with brass fittings.
SKIN, SKIN_EDGE, SKIN_LINE = (234, 186, 150), (214, 160, 124), (186, 126, 96)
FRAME, BRASS, BRASS_DARK, BULB = (112, 80, 56), (206, 156, 96), (138, 94, 56), (255, 186, 64)


def bolt(d, x, y, r):
    d.ellipse(sc(x - r, y - r, x + r, y + r), fill=BRASS, outline=BRASS_DARK, width=2 * S)
    d.line(sc(x - r * 0.6, y - r * 0.6, x + r * 0.6, y + r * 0.6), fill=BRASS_DARK, width=2 * S)   # screw slot


def pre_grandpa(im, d, st, mood):
    d.rectangle(sc(0, 0, 320, 240), fill=FRAME)
    d.rounded_rectangle(sc(12, 27, 308, 236), radius=28 * S, fill=SKIN, outline=BRASS_DARK, width=5 * S)
    d.line(sc(36, 38, 284, 38), fill=SKIN_LINE, width=3 * S)          # riveted seam across the forehead
    for x in (52, 106, 214, 268):
        d.ellipse(sc(x - 4, 34, x + 4, 42), fill=BRASS, outline=BRASS_DARK, width=1 * S)
    for x in (32, 288):                                               # screws in the lower corners
        bolt(d, x, 214, 6)
    for side in (-1, 1):
        bolt(d, 160 + side * 150, 116, 16)                            # bolt ears, under the white tufts
        for k in range(3):                                            # cheek vents
            y = 168 + k * 10
            x0, x1 = sorted((160 + side * 80, 160 + side * 112))
            d.rounded_rectangle(sc(x0, y, x1, y + 4), radius=2 * S, fill=SKIN_LINE)


def grandpa_on_top(d):
    d.rectangle(sc(157, 12, 163, 28), fill=BRASS_DARK)                # antenna, with a warm bulb on top
    d.ellipse(sc(146, 21, 174, 35), fill=BRASS, outline=BRASS_DARK, width=2 * S)
    d.ellipse(sc(150, 1, 170, 19), fill=BULB, outline=BRASS_DARK, width=2 * S)
    d.ellipse(sc(155, 5, 161, 10), fill=(255, 236, 180))              # glint
    for side in (-1, 1):
        cx = 160 + side * 62
        for i in range(8):                                            # brows: big drooping tufts
            x = cx - 40 + i * 11
            y = 52 + abs(x - (cx - side * 10)) * 0.25 + (i % 2) * 5
            d.ellipse(sc(x - 13, y - 11, x + 13, y + 11), fill=WHITE_SHADE if i % 2 else WHITE)
        for j in range(5):                                            # tufts over the ears
            x, y = 160 + side * (146 - j * 3), 90 + j * 13
            d.ellipse(sc(x - 16, y - 10, x + 16, y + 10), fill=WHITE if j % 2 else WHITE_SHADE)
    my = 164                                                          # walrus moustache over the top lip
    for side in (-1, 1):
        pts = [(160, my - 6), (160 + side * 26, my - 12), (160 + side * 52, my - 2), (160 + side * 64, my + 20),
               (160 + side * 54, my + 30), (160 + side * 34, my + 18), (160 + side * 12, my + 16), (160, my + 10)]
        poly(d, pts, WHITE, S)
        for k in range(5):
            x0 = 160 + side * (8 + k * 10)
            d.line(sc(x0, my + 2, x0 + side * 7, my + 16), fill=WHITE_SHADE, width=2 * S)


# -- dj -----------------------------------------------------------------------

NEON_C, NEON_M = (0, 240, 255), (255, 0, 200)


def pre_dj(im, d, st, mood):
    for i in range(6):                                                # laser beams
        x = 20 + i * 56
        d.line(sc(160, 250, x, -10), fill=lerp(st["bg"], NEON_M if i % 2 else NEON_C, 0.25), width=3 * S)
    heights = [14, 26, 38, 22, 30, 44, 18, 34, 24, 40, 16, 28, 36, 20, 32, 12]
    for i, hgt in enumerate(heights):                                 # equaliser
        x = 8 + i * 19.5
        for k in range(hgt // 6):
            y = 236 - k * 7
            d.rectangle(sc(x, y - 5, x + 14, y), fill=lerp(NEON_C, NEON_M, k / 7))
    d.arc(sc(28, -10, 292, 170), 195, 345, fill=(20, 20, 26), width=16 * S)   # headphone band
    d.arc(sc(28, -10, 292, 170), 200, 340, fill=NEON_M, width=3 * S)
    for side in (-1, 1):                                              # ear cups
        x = 160 + side * 138
        d.rounded_rectangle(sc(x - 22, 64, x + 22, 150), radius=14 * S, fill=(20, 20, 26))
        d.rounded_rectangle(sc(x - 14, 76, x + 14, 138), radius=10 * S, outline=NEON_C, width=3 * S)


# -- opera --------------------------------------------------------------------

GOLD = (240, 190, 70)


def pre_opera(im, d, st, mood):
    for i in range(0, 330, 22):                                       # curtain folds
        d.rectangle(sc(i, 0, i + 11, 240), fill=(88, 0, 18))
    d.ellipse(sc(44, 24, 276, 236), fill=(255, 226, 196))             # face in the spotlight
    d.rectangle(sc(0, 0, 320, 14), fill=GOLD)                         # gold fringe
    for x in range(6, 320, 16):
        d.polygon(sc(x - 5, 14, x + 5, 14, x, 28), fill=GOLD)


def opera_on_top(d):
    for side in (-1, 1):                                              # high dramatic brows
        cx = 160 + side * 58
        d.arc(sc(cx - 30, 54, cx + 30, 100), 200, 340, fill=(40, 16, 10), width=6 * S)
    my = 162                                                          # curled moustache
    for side in (-1, 1):
        pts = [(160, my), (160 + side * 20, my - 6), (160 + side * 40, my), (160 + side * 46, my - 14),
               (160 + side * 40, my - 20), (160 + side * 52, my - 18), (160 + side * 50, my + 2),
               (160 + side * 30, my + 8), (160, my + 6)]
        poly(d, pts, (40, 16, 10), S)


# -- rogue --------------------------------------------------------------------


def pre_rogue(im, d, st, mood):
    d.rectangle(sc(0, 0, 320, 240), fill=(14, 12, 14))
    d.rounded_rectangle(sc(14, 14, 306, 226), radius=18 * S, fill=(30, 28, 32), outline=(60, 10, 14), width=3 * S)
    for x, y in ((30, 30), (290, 30), (30, 210), (290, 210)):         # bolts
        d.ellipse(sc(x - 5, y - 5, x + 5, y + 5), fill=(70, 66, 72))
    d.line(sc(160, 14, 160, 50), fill=(50, 46, 52), width=3 * S)      # panel seams
    d.line(sc(14, 150, 60, 150), fill=(50, 46, 52), width=3 * S)
    d.line(sc(260, 150, 306, 150), fill=(50, 46, 52), width=3 * S)
    for side in (-1, 1):                                              # red glow behind each eye
        cx, cy = 160 + side * st["gap"], st["eye_y"]
        for r, c in ((40, (50, 4, 8)), (32, (100, 6, 12)), (25, (160, 10, 16))):
            d.ellipse(sc(cx - r, cy - r, cx + r, cy + r), fill=c)


def rogue_on_top(d):
    for side in (-1, 1):
        cx, cy = 160 + side * 62, 100
        inner, outer = cx - side * 44, cx + side * 40
        # Heavy metal brow plates, slanted hard down to the nose: always angry.
        plate = [(outer, cy - 52), (inner, cy - 30), (inner, cy - 2), (outer, cy - 30)]
        poly(d, plate, (24, 22, 26), S)
        poly(d, [(outer, cy - 32), (inner, cy - 4), (inner, cy + 4), (outer, cy - 24)], (230, 20, 24), S)
        for t in (0.3, 0.65):                                         # rivets on the plates
            x, y = outer + (inner - outer) * t, cy - 40 + 22 * t
            d.ellipse(sc(x - 3, y - 3, x + 3, y + 3), fill=(90, 86, 92))


SETS = {
    "char_grandpa": dict(label="Grandpa", bg=FRAME, eye=(36, 22, 16), mouth=(96, 40, 32), inner=(170, 74, 64),
                         accent=(220, 140, 120), shape="dot", r=9, gap=62, eye_y=104, mouth_y=192, line=6,
                         rest="flat", pre=pre_grandpa, post=over(grandpa_on_top),
                         glasses=dict(kind="round", color=(150, 92, 40), width=9, w=32, h=27, tint=(236, 226, 204))),
    "char_dj": dict(label="DJ", bg=(24, 4, 44), eye=NEON_C, mouth=(255, 255, 255), inner=NEON_M, accent=NEON_M,
                    shape="dot", r=8, gap=60, eye_y=98, mouth_y=170, line=6, rest="smile", pre=pre_dj,
                    glasses=dict(kind="square", color=NEON_M, width=5, w=44, h=28, tint=(8, 8, 12))),
    "char_opera": dict(label="Maestro", bg=(128, 8, 30), eye=(40, 16, 10), mouth=(110, 10, 24), inner=(220, 60, 70),
                       accent=(255, 150, 150), shape="dot", r=10, gap=58, eye_y=112, mouth_y=190, line=6, rest="o",
                       cheeks=True, pre=pre_opera, post=over(opera_on_top)),
    "char_rogue": dict(label="Rogue", bg=(14, 12, 14), eye=(255, 60, 40), mouth=(230, 20, 24), inner=(40, 0, 0),
                       accent=(255, 60, 50), shape="dot", r=17, gap=62, eye_y=104, mouth_y=180, line=7, rest="flat",
                       pre=pre_rogue, post=over(rogue_on_top)),
}
ms.SETS.update(SETS)


def main() -> None:
    rows = []
    for name in SETS:
        data = b"".join(ms.rgb565(ms.render(name, pose)) for pose in ms.ORDER)
        assert len(data) == 537600
        (OUT / f"{name}.rgb565").write_bytes(data)
        rows.append([ms.render(name, p).resize((320, 240)) for p in ("idle", "mouth_open", "happy", "eyes_closed")])
        print(f"wrote {name}.rgb565")
    sheet = Image.new("RGB", (4 * 330, len(rows) * 250), (230, 230, 230))
    for j, row in enumerate(rows):
        for i, im in enumerate(row):
            sheet.paste(im, (330 * i, 250 * j))
    sheet.save(OUT / "characters_preview.png")


if __name__ == "__main__":
    main()
