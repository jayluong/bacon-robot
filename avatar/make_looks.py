"""Bacon's looks, redrawn (Dec 2026): outfits for the music he hears, and the
small animated status badges.

Outfits are overlays (overlays/<name>.overlay): 160x120 RGB565 then a 160x120
alpha plane, drawn by the firmware over whatever face is showing. Bacon's face
is fixed underneath (eyes at (48,49) and (110,49), radius ~10, mouth at (80,86),
cream stripes at y 12-27 and 96-110), so every outfit keeps clear of the eyes
and mouth: blinking and talking stay visible.

  ambient     a sleepy crescent moon and stars drifting over his head
  classical   powdered wig with rolled curls, black silk bow tie
  electronic  chunky DJ headphones with neon cups and an equaliser
  jazz        charcoal fedora with a red band, a couple of notes
  party       tarboush (fez) with a gold band and a swinging black tassel
  rock        hot-pink spiked mohawk, studded black leather collar
  diva        gold crown and big pink-tinted shades (flattery: compliment him three times)
  hiphop      NOT redrawn: the blue bandana and gold chain stay (make_wardrobe.py)

Badges (badges/<name>.badge) are the status icons, a 32x32 animation shown at
2x in the lower-left corner (firmware badge layer): "LTB1", w, h, frames, fps,
then per frame w*h RGB565 and a w*h alpha plane.

  research    the Firecrawl flame, flickering
  google      the Google G with four brand-colour dots circling it
  composio    the Composio mark with a pulsing ring

Run: python3 make_looks.py            (writes the files and looks_preview.png)
"""
from __future__ import annotations

import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).parent
BRAND = OUT / "brand"
W, H, S = 160, 120, 4                 # face size, supersampling
INK = (52, 16, 14, 255)               # the dark brown of his mouth and outlines
EYES = ((48, 49), (110, 49))


# ---- helpers -----------------------------------------------------------------

def canvas(w: int = W, h: int = H):
    im = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def p(*xy: float) -> list[float]:
    return [v * S for v in xy]


def finish(im: Image.Image, w: int = W, h: int = H) -> Image.Image:
    return im.resize((w, h), Image.LANCZOS)


def shadow(im: Image.Image, dx: float = 1.2, dy: float = 1.6, alpha: int = 90) -> Image.Image:
    """A soft drop shadow under the drawing, so it sits on the face, not in it."""
    a = im.split()[3].filter(ImageFilter.GaussianBlur(S * 1.2))
    sh = Image.new("RGBA", im.size, (40, 8, 8, 0))
    sh.putalpha(a.point(lambda v: v * alpha // 255))
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.alpha_composite(sh, (int(dx * S), int(dy * S)))
    out.alpha_composite(im)
    return out


def poly(d: ImageDraw.ImageDraw, pts, fill, outline=INK, width: float = 1.4):
    d.polygon([v * S for xy in pts for v in xy], fill=fill)
    if outline:
        d.line([v * S for xy in list(pts) + [pts[0]] for v in xy], fill=outline, width=int(width * S), joint="curve")


def ellipse(d, box, fill, outline=INK, width: float = 1.4):
    d.ellipse(p(*box), fill=fill, outline=outline, width=int(width * S) if outline else 0)


def star(d, cx, cy, r, fill, points=5, inner=0.45, rot=-90, outline=INK, width=1.0):
    pts = []
    for i in range(points * 2):
        rr = r if i % 2 == 0 else r * inner
        a = math.radians(rot + i * 180 / points)
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    poly(d, pts, fill, outline, width)


def note(d, x, y, colour, size=1.0):
    """An eighth note."""
    ellipse(d, (x - 3.2 * size, y - 2.2 * size, x + 3.2 * size, y + 2.2 * size), colour, INK, 1.0)
    d.line(p(x + 2.6 * size, y, x + 2.6 * size, y - 11 * size), fill=INK, width=int(1.4 * S))
    d.line(p(x + 2.6 * size, y - 11 * size, x + 7 * size, y - 7 * size), fill=INK, width=int(1.6 * S))



def bezier(*ctrl: tuple[float, float], n: int = 24) -> list[tuple[float, float]]:
    """Points along a Bezier curve through the given control points."""
    out = []
    for k in range(n + 1):
        t = k / n
        pts = list(ctrl)
        while len(pts) > 1:
            pts = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(pts, pts[1:])]
        out.append(pts[0])
    return out


def vgrad(im: Image.Image, top, bottom, y0: float, y1: float) -> Image.Image:
    """Recolour the drawn pixels of `im` with a top-to-bottom gradient (alpha kept)."""
    w, h = im.size
    ys = np.clip((np.arange(h) / S - y0) / max(1e-6, y1 - y0), 0, 1)[:, None]
    rgb = np.zeros((h, w, 3))
    for c in range(3):
        rgb[..., c] = top[c] + (bottom[c] - top[c]) * ys
    a = np.asarray(im)[..., 3:4]
    return Image.fromarray(np.concatenate([rgb.astype(np.uint8), a], axis=2), "RGBA")


def brand_png(name: str, height: int) -> Image.Image:
    """A brand picture from brand/, cropped to its ink and scaled to `height` px."""
    im = Image.open(BRAND / name).convert("RGBA")
    im = im.crop(im.getbbox())
    return im.resize((max(1, round(im.width * height / im.height)), height), Image.LANCZOS)


def rgb565_alpha(im: Image.Image) -> bytes:
    a = np.asarray(im.convert("RGBA")).astype(np.uint16)
    r, g, b, al = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    px = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
    return px.astype("<u2").tobytes() + al.astype(np.uint8).tobytes()


# ---- outfits -----------------------------------------------------------------

def rock() -> Image.Image:
    im, d = canvas()
    # mohawk: five fat spikes leaning back, pink at the root to purple tips
    hair = Image.new("RGBA", im.size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(hair)
    roots = [(58, 63), (64, 71), (72, 80), (81, 89), (90, 98)]
    tips = [(56, 14), (64, 4), (75, 0), (88, 2), (101, 10)]
    outline = []
    for (a, b), (tx, ty) in zip(roots, tips):
        spike = bezier((a, 33), (a - 1, 20), (tx - 1, ty + 6), (tx, ty), n=10) + \
            bezier((tx, ty), (tx + 5, ty + 8), (b + 2, 22), (b, 33), n=10)
        hd.polygon([v * S for xy in spike for v in xy], fill=(255, 255, 255, 255))
        outline.append(spike)
    hd.rounded_rectangle(p(55, 27, 101, 36), radius=4 * S, fill=(255, 255, 255, 255))
    hair = vgrad(hair, (150, 60, 255), (255, 50, 140), 2, 30)
    edge = hair.split()[3].filter(ImageFilter.MaxFilter(int(1.6 * S) | 1))
    ink = Image.new("RGBA", im.size, INK)
    ink.putalpha(edge)
    im.alpha_composite(ink)
    im.alpha_composite(hair)
    for (a, b), (tx, ty) in zip(roots, tips):  # a shine down each spike
        d.line(p(a + 2, 28, (a + tx) / 2 + 1.5, (33 + ty) / 2 + 2), fill=(255, 190, 230, 200), width=int(1.0 * S))
    # studded black leather collar on the bottom stripe
    poly(d, [(36, 100), (124, 100), (120, 111), (40, 111)], (28, 26, 32, 255), INK, 1.4)
    d.line(p(39, 102.5, 121, 102.5), fill=(80, 78, 92, 255), width=int(0.9 * S))
    for x in range(44, 120, 9):
        star(d, x, 106, 2.8, (225, 228, 236, 255), points=4, inner=0.5, rot=-90, outline=(90, 90, 100, 255), width=0.6)
    return finish(shadow(im))


def jazz() -> Image.Image:
    im, d = canvas()
    # fedora: a soft crown with a pinched top, red band, brim turned up at the edges
    crown = bezier((57, 29), (55, 14), (62, 6), (71, 6), n=12) + bezier((71, 6), (76, 6), (78, 10), (82, 10), n=8) + \
        bezier((82, 10), (86, 10), (88, 5), (94, 5), n=8) + bezier((94, 5), (104, 5), (109, 15), (107, 28), n=12)
    poly(d, crown, (62, 62, 74, 255), INK, 1.6)
    d.line([v * S for xy in bezier((82, 11), (81, 15), (82, 18), (83, 20), n=6) for v in xy], fill=(40, 40, 50, 255), width=int(1.3 * S))
    d.line([v * S for xy in bezier((62, 22), (61, 14), (64, 9), (69, 8), n=8) for v in xy], fill=(104, 104, 120, 255), width=int(1.1 * S))
    band = bezier((56.5, 21), (80, 18.5), (95, 18), (107.5, 19.5), n=12) + bezier((107.5, 27), (95, 26), (80, 26.5), (56.5, 29), n=12)
    poly(d, band, (200, 38, 46, 255), INK, 1.2)
    d.line([v * S for xy in bezier((59, 22.5), (80, 20.3), (95, 19.8), (105, 21), n=12) for v in xy], fill=(250, 120, 120, 255), width=int(0.8 * S))
    brim = bezier((38, 30), (50, 33), (60, 31), (82, 30), n=14) + bezier((82, 30), (104, 29), (114, 31), (126, 24), n=14) + \
        bezier((126, 24), (124, 33), (106, 37), (82, 37), n=14) + bezier((82, 37), (58, 37), (42, 37), (38, 30), n=14)
    poly(d, brim, (74, 74, 88, 255), INK, 1.6)
    d.line([v * S for xy in bezier((44, 32.5), (62, 33.5), (100, 32), (120, 28), n=16) for v in xy], fill=(118, 118, 134, 255), width=int(0.9 * S))
    note(d, 137, 30, (255, 214, 90, 255), 1.0)
    note(d, 147, 17, (255, 214, 90, 255), 0.8)
    return finish(shadow(im))


def classical() -> Image.Image:
    im, d = canvas()
    cream, shade, deep = (250, 246, 236, 255), (220, 212, 198, 255), (196, 186, 170, 255)
    # the wig: a powdered dome with side panels falling past the glasses
    dome = bezier((25, 32), (25, 6), (58, 0), (80, 1), n=16) + bezier((80, 1), (102, 0), (135, 6), (135, 32), n=16)
    poly(d, dome + [(129, 32), (122, 21), (80, 17), (38, 21), (31, 32)], cream, INK, 1.4)
    for x0 in (44, 58, 72, 86, 100):  # combed waves on the dome
        d.arc(p(x0, 5, x0 + 16, 19), 200, 340, fill=shade, width=int(1.0 * S))
    for side in (-1, 1):
        cx = 80 + side * 55
        d.rounded_rectangle(p(cx - 6, 26, cx + 6, 76), radius=5 * S, fill=cream, outline=INK, width=int(1.3 * S))
        for i, cy in enumerate((38, 51, 64, 77)):  # tube curls, rolled outwards
            ccx = cx + side * 2
            ellipse(d, (ccx - 8, cy - 5.8, ccx + 8, cy + 5.8), cream, INK, 1.3)
            ex = ccx + side * 5
            d.arc(p(ex - 3.6, cy - 3.6, ex + 3.6, cy + 3.6), 0, 360, fill=deep, width=int(1.0 * S))
            d.arc(p(ex - 1.6, cy - 1.6, ex + 1.6, cy + 1.6), 0, 270, fill=deep, width=int(0.9 * S))
            d.line(p(ccx - side * 7, cy - 2, ccx + side * 1, cy - 4), fill=shade, width=int(0.8 * S))
    # black silk bow tie
    poly(d, [(80, 104), (66, 97), (64, 111)], (24, 22, 30, 255), INK, 1.2)
    poly(d, [(80, 104), (94, 97), (96, 111)], (24, 22, 30, 255), INK, 1.2)
    ellipse(d, (76, 100.5, 84, 107.5), (40, 38, 48, 255), INK, 1.0)
    d.line(p(68, 100, 74, 102.5), fill=(90, 88, 104, 255), width=int(0.8 * S))
    return finish(shadow(im))


def electronic() -> Image.Image:
    im, d = canvas()
    # band over the head
    d.arc(p(22, 4, 138, 92), 192, 348, fill=INK, width=int(6.5 * S))
    d.arc(p(23.5, 5.5, 136.5, 90.5), 194, 346, fill=(40, 42, 58, 255), width=int(4 * S))
    d.arc(p(25, 7, 135, 89), 200, 340, fill=(0, 240, 255, 255), width=int(1.2 * S))
    for side in (-1, 1):
        cx = 80 + side * 66
        d.rounded_rectangle(p(cx - 11, 33, cx + 11, 67), radius=7 * S, fill=(30, 32, 44, 255), outline=INK, width=int(1.5 * S))
        d.rounded_rectangle(p(cx - 7.5, 37, cx + 7.5, 63), radius=5 * S, fill=(14, 14, 22, 255))
        glow = (255, 60, 200, 255) if side < 0 else (0, 240, 255, 255)
        d.rounded_rectangle(p(cx - 7.5, 37, cx + 7.5, 63), radius=5 * S, outline=glow, width=int(1.2 * S))
        for i, h in enumerate((6, 11, 8, 13)):  # little equaliser
            x = cx - 4.5 + i * 3
            d.rectangle(p(x, 58 - h, x + 1.8, 58), fill=(glow[0], glow[1], glow[2], 230))
    return finish(shadow(im))


def ambient() -> Image.Image:
    im, d = canvas()
    # a crescent moon (a disc with a bite out of it)
    moon = Image.new("RGBA", im.size, (0, 0, 0, 0))
    md = ImageDraw.Draw(moon)
    md.ellipse(p(56, 1, 86, 31), fill=(255, 224, 140, 255))
    md.ellipse(p(64, -3, 94, 27), fill=(0, 0, 0, 0))
    md.ellipse(p(60, 8, 64, 12), fill=(240, 198, 110, 255))
    md.ellipse(p(65, 18, 68, 21), fill=(240, 198, 110, 255))
    im.alpha_composite(moon)
    # a sleepy cap: closed eye and smile on the moon
    d.arc(p(60, 12, 66, 16), 20, 160, fill=INK, width=int(1.0 * S))
    # stars and sparkles
    star(d, 100, 12, 6, (190, 170, 255, 255))
    star(d, 117, 24, 4, (230, 220, 255, 255))
    star(d, 40, 22, 4.5, (190, 170, 255, 255))
    for x, y in ((132, 10), (28, 10), (90, 30)):
        d.ellipse(p(x - 1.2, y - 1.2, x + 1.2, y + 1.2), fill=(255, 255, 255, 255))
    # a drifting "z"
    d.line(p(124, 34, 131, 34, 124, 41, 131, 41), fill=(230, 220, 255, 255), width=int(1.4 * S))
    return finish(shadow(im, alpha=70))


def party() -> Image.Image:
    im, d = canvas()
    # party hat: a striped cone tipped a little to one side, a fluffy pom-pom
    # and confetti in the air
    base_l, base_r, apex = (62, 33), (100, 31), (86, 7)
    cone = Image.new("RGBA", im.size, (0, 0, 0, 0))
    cd = ImageDraw.Draw(cone)
    stripes = [(255, 70, 150, 255), (255, 214, 60, 255), (60, 200, 255, 255), (130, 230, 90, 255)]
    for i in range(-4, 12):  # diagonal bands, clipped to the cone below
        x = 40 + i * 9
        cd.polygon(p(x, 40, x + 9, 40, x + 31, -4, x + 22, -4), fill=stripes[i % len(stripes)])
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).polygon(p(*base_l, *apex, *base_r), fill=255)
    cone.putalpha(Image.composite(cone.split()[3], mask, mask))
    edge = mask.filter(ImageFilter.MaxFilter(int(1.6 * S) | 1))
    ink = Image.new("RGBA", im.size, INK)
    ink.putalpha(edge)
    im.alpha_composite(ink)
    im.alpha_composite(cone)
    d.line(p(70, 28, 83, 10), fill=(255, 255, 255, 150), width=int(1.1 * S))  # shine
    # gold trim along the bottom
    poly(d, [(61, 30.5), (101, 28.5), (101.5, 33), (61.5, 35)], (242, 190, 60, 255), INK, 1.2)
    for x in range(64, 100, 5):
        d.ellipse(p(x - 0.8, 31.2 - (x - 61) * 0.05, x + 0.8, 32.8 - (x - 61) * 0.05), fill=(255, 240, 170, 255))
    # pom-pom
    for dx, dy in ((-2.5, 0), (2.5, 0), (0, -2.5), (0, 2.5), (-1.8, -1.8), (1.8, 1.8), (1.8, -1.8), (-1.8, 1.8)):
        ellipse(d, (apex[0] + dx - 3, apex[1] + dy - 3, apex[0] + dx + 3, apex[1] + dy + 3), (255, 255, 255, 255), INK, 0.9)
    ellipse(d, (apex[0] - 3.2, apex[1] - 3.2, apex[0] + 3.2, apex[1] + 3.2), (255, 255, 255, 255), None)
    # confetti
    for x, y, c, r in ((40, 14, 0, 0), (122, 10, 1, 30), (132, 26, 2, -20), (30, 30, 3, 45),
                       (112, 22, 0, 60), (50, 6, 2, -35)):
        a = math.radians(r)
        pts = [(x + ux * math.cos(a) - uy * math.sin(a), y + ux * math.sin(a) + uy * math.cos(a))
               for ux, uy in ((-2.6, -1.1), (2.6, -1.1), (2.6, 1.1), (-2.6, 1.1))]
        poly(d, pts, stripes[c], INK, 0.7)
    star(d, 136, 14, 3.5, (255, 214, 60, 255), outline=INK, width=0.8)
    star(d, 26, 20, 3, (255, 70, 150, 255), outline=INK, width=0.8)
    return finish(shadow(im))


def diva() -> Image.Image:
    """Flattered three times: big black shades over his eyes and a gold crown.
    The only outfit that covers the eyes, on purpose; the mouth still talks."""
    im, d = canvas()
    # crown
    gold, dark_gold = (255, 205, 50, 255), (200, 140, 20, 255)
    poly(d, [(60, 30), (100, 30), (104, 9), (92, 20), (80, 3), (68, 20), (56, 9)], gold, INK, 1.4)
    poly(d, [(60, 26), (100, 26), (100, 31), (60, 31)], dark_gold, INK, 1.1)
    for x, c in ((68, (230, 30, 60, 255)), (80, (40, 140, 255, 255)), (92, (230, 30, 60, 255))):
        ellipse(d, p(x - 2.4, 26.4, x + 2.4, 31.2), c, INK, 0.7)
    for x, y in ((56, 9), (80, 3), (104, 9)):
        ellipse(d, p(x - 2.2, y - 2.2, x + 2.2, y + 2.2), (255, 245, 200, 255), INK, 0.8)
    d.line(p(64, 23, 70, 16), fill=(255, 250, 210, 220), width=int(1.0 * S))   # shine
    # shades: two wide dark lenses with a pink tint, a gold bridge and arms
    for cx in (48, 110):
        d.rounded_rectangle(p(cx - 22, 33, cx + 22, 65), radius=11 * S, fill=INK)
        d.rounded_rectangle(p(cx - 20.5, 34.5, cx + 20.5, 63.5), radius=10 * S, fill=(30, 22, 40, 255))
        lens = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(lens).rounded_rectangle(p(cx - 20.5, 34.5, cx + 20.5, 63.5), radius=10 * S, fill=(255, 255, 255, 255))
        im.alpha_composite(vgrad(lens, (60, 30, 80), (170, 40, 120), 34, 64))
        d.line(p(cx - 14, 57, cx - 5, 40), fill=(255, 255, 255, 170), width=int(1.6 * S))   # glare
        d.line(p(cx - 7, 60, cx - 1, 50), fill=(255, 255, 255, 120), width=int(1.0 * S))
    d.line(p(70, 44, 79, 41.5, 88, 44), fill=gold, width=int(2.2 * S))
    d.line(p(26, 43, 12, 39), fill=gold, width=int(2.2 * S))
    d.line(p(132, 43, 146, 39), fill=gold, width=int(2.2 * S))
    # sparkles around the head
    for x, y, r in ((22, 22, 4.2), (140, 20, 3.6), (132, 74, 3.0), (26, 72, 3.2)):
        star(d, x, y, r, (255, 240, 120, 255), points=4, inner=0.35, outline=INK, width=0.7)
    return finish(shadow(im))


OUTFITS = {"rock": rock, "jazz": jazz, "classical": classical, "electronic": electronic,
           "ambient": ambient, "party": party, "diva": diva}


# ---- badges (32x32, animated) ------------------------------------------------

BW = BH = 32
CHIP_BG = (26, 18, 20, 235)


def chip(rim=(255, 255, 255, 255)):
    im, d = canvas(BW, BH)
    d.rounded_rectangle(p(1, 1, 31, 31), radius=8 * S, fill=CHIP_BG, outline=rim, width=int(1.6 * S))
    return im, d


def flame_frames() -> list[Image.Image]:
    logo = brand_png("logo-render.png", 19 * S)  # the Firecrawl flame
    frames = []
    for i in range(8):
        im, d = chip((250, 93, 25, 255))
        t = i / 8 * 2 * math.pi
        sx = 1 + 0.08 * math.sin(t * 2 + 0.4)
        sy = 1 + 0.16 * math.sin(t + 0.7) + 0.05 * math.sin(t * 3)
        lw, lh = int(logo.width * sx), int(logo.height * sy)
        f = logo.resize((lw, lh), Image.LANCZOS)
        x = (BW * S - lw) // 2 + int(math.sin(t * 2) * 0.7 * S)
        y = BH * S - 5 * S - lh  # flames grow upwards from a fixed base
        glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
        glow.alpha_composite(f, (x, y))
        glow = glow.filter(ImageFilter.GaussianBlur(S * 2.2))
        im.alpha_composite(glow)
        im.alpha_composite(f, (x, y))
        cd = ImageDraw.Draw(im)  # a hot yellow core that breathes with the flame
        r = 2.6 + 0.9 * math.sin(t * 2)
        cd.ellipse(p(16 - r, 21 - r * 1.3, 16 + r, 21 + r * 1.3), fill=(255, 214, 90, 210))
        frames.append(finish(im, BW, BH))
    return frames


def google_frames() -> list[Image.Image]:
    g = brand_png("g-render.png", 16 * S)
    colours = [(66, 133, 244, 255), (234, 67, 53, 255), (251, 188, 5, 255), (52, 168, 83, 255)]
    frames = []
    for i in range(8):
        im, d = canvas(BW, BH)
        d.rounded_rectangle(p(1, 1, 31, 31), radius=8 * S, fill=(255, 255, 255, 245), outline=INK, width=int(1.2 * S))
        im.alpha_composite(g, ((BW * S - g.width) // 2, (BH * S - g.height) // 2))
        for k, c in enumerate(colours):
            a = i / 8 * 2 * math.pi + k * math.pi / 2
            x, y = 16 + 12.2 * math.cos(a), 16 + 12.2 * math.sin(a)
            d.ellipse(p(x - 1.9, y - 1.9, x + 1.9, y + 1.9), fill=c)
        frames.append(finish(im, BW, BH))
    return frames


def composio_frames() -> list[Image.Image]:
    logo = brand_png("composio-mark.png", 15 * S)  # composio-black.svg via Quick Look, ink as alpha
    frames = []
    for i in range(10):
        im, d = chip((140, 120, 255, 255))
        t = i / 10
        r = 10 + 4.5 * t  # the pulse runs outside the mark
        d.ellipse(p(16 - r, 16 - r, 16 + r, 16 + r), outline=(170, 150, 255, int(220 * (1 - t))), width=int(1.3 * S))
        glow = 0.5 + 0.5 * math.cos(t * 2 * math.pi)
        tint = Image.new("RGBA", logo.size, (int(200 + 55 * glow), int(190 + 65 * glow), 255, 255))
        tint.putalpha(logo.split()[3])
        im.alpha_composite(tint, ((BW * S - logo.width) // 2, (BH * S - logo.height) // 2))
        frames.append(finish(im, BW, BH))
    return frames


BADGES = {"research": (flame_frames, 8), "google": (google_frames, 8), "composio": (composio_frames, 10)}


def badge_bytes(frames: list[Image.Image], fps: int) -> bytes:
    head = b"LTB1" + struct.pack("BBBB", BW, BH, len(frames), fps)
    return head + b"".join(rgb565_alpha(f) for f in frames)


# ---- main ----------------------------------------------------------------------

def face_frame() -> Image.Image:
    d = np.frombuffer((OUT / "bacon_face.rgb565").read_bytes()[:W * H * 2], dtype="<u2").reshape(H, W)
    r = ((d >> 11) & 31) * 255 // 31
    g = ((d >> 5) & 63) * 255 // 63
    b = (d & 31) * 255 // 31
    return Image.fromarray(np.dstack([r, g, b]).astype("uint8")).convert("RGBA")


def main() -> None:
    (OUT / "overlays").mkdir(exist_ok=True)
    (OUT / "badges").mkdir(exist_ok=True)
    face = face_frame()
    tiles = []
    for name, draw in OUTFITS.items():
        art = draw()
        (OUT / "overlays" / f"{name}.overlay").write_bytes(rgb565_alpha(art))
        t = face.copy()
        t.alpha_composite(art)
        tiles.append(t)
    badge_tiles = []
    for name, (make, fps) in BADGES.items():
        frames = make()
        (OUT / "badges" / f"{name}.badge").write_bytes(badge_bytes(frames, fps))
        for k in (0, 3):
            t = face.copy()
            big = frames[k].resize((BW * 2, BH * 2), Image.NEAREST)
            small = big.resize((BW, BH), Image.LANCZOS)  # the firmware draws it 2x on a 2x face: 32 px here
            t.alpha_composite(small, (4, H - 4 - BH))
            badge_tiles.append(t)
    cols = 6
    rows = (len(tiles) + len(badge_tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (W + 4), rows * (H + 4)), (230, 230, 230))
    for i, t in enumerate(tiles + badge_tiles):
        sheet.paste(t.convert("RGB"), ((i % cols) * (W + 4) + 2, (i // cols) * (H + 4) + 2))
    sheet.resize((sheet.width * 2, sheet.height * 2), Image.NEAREST).save(OUT / "looks_preview.png")
    print("wrote", ", ".join(OUTFITS), "and badges", ", ".join(BADGES))


if __name__ == "__main__":
    main()
