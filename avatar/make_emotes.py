"""Face extras: small manga-style marks drawn over whatever face is showing.

hearts, sparkles, tears, sweat, an anger mark with slanted brows, blush,
zzz, question marks, an exclamation, music notes, a light bulb, a halo,
devil horns and gloom lines. Each is one overlay (avatar/overlays/
emote_<name>.overlay) that the brain puts on for a sentence when the model
writes *hearts*, or when the feeling calls for it (brain/stage.py).

Run: python avatar/make_emotes.py   (writes the overlays and emotes_preview.png)
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from make_party import ORDER
from make_wardrobe import OUT, S, canvas, finish, overlay_bytes, p, poly

PINK, RED, BLUE, PALE, YELLOW, WHITE, AMBER, GOLD = ((255, 105, 160), (240, 60, 50), (90, 180, 255), (170, 215, 255),
                                                      (255, 215, 70), (255, 255, 255), (255, 160, 30), (242, 193, 78))
FONTS = ("/System/Library/Fonts/Supplemental/Arial Rounded Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def font(size):
    for path in FONTS:
        try:
            return ImageFont.truetype(path, size * S)
        except OSError:
            continue
    return ImageFont.load_default()


def heart(d, cx, cy, r, colour=PINK, edge=True):
    if edge:
        heart(d, cx, cy + 1, r + 3, (255, 255, 255), edge=False)
    d.ellipse(p(cx - r, cy - r, cx, cy), fill=colour)
    d.ellipse(p(cx, cy - r, cx + r, cy), fill=colour)
    d.polygon(poly([(cx - r * 0.98, cy - r * 0.35), (cx + r * 0.98, cy - r * 0.35), (cx, cy + r * 1.05)]), fill=colour)
    d.ellipse(p(cx - r * 0.7, cy - r * 0.75, cx - r * 0.35, cy - r * 0.4), fill=(255, 200, 220))


def star(d, cx, cy, r, colour=YELLOW):
    pts = []
    for i in range(8):
        a = math.pi / 4 * i - math.pi / 2
        rr = r if i % 2 == 0 else r * 0.28
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(poly(pts), fill=colour)


def drop(d, cx, cy, r, colour=BLUE):
    d.polygon(poly([(cx, cy - r * 2.1), (cx - r * 0.95, cy - r * 0.2), (cx + r * 0.95, cy - r * 0.2)]), fill=colour)
    d.ellipse(p(cx - r, cy - r, cx + r, cy + r), fill=colour)
    d.ellipse(p(cx - r * 0.55, cy - r * 0.3, cx - r * 0.1, cy + r * 0.3), fill=PALE)


def text(d, xy, s, size, colour, angle=0, im=None):
    if not angle:
        d.text(p(*xy), s, font=font(size), fill=colour, stroke_width=2 * S, stroke_fill=(45, 12, 14))
        return
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).text(p(*xy), s, font=font(size), fill=colour, stroke_width=2 * S, stroke_fill=(45, 12, 14))
    im.alpha_composite(layer.rotate(angle, resample=Image.BICUBIC, center=(xy[0] * S, xy[1] * S)))


def hearts():
    im, d = canvas()
    for cx, cy, r in ((48, 52, 17), (282, 44, 20), (262, 92, 10), (70, 96, 9), (160, 30, 11)):
        heart(d, cx, cy, r)
    return finish(im)


def sparkles():
    im, d = canvas()
    for cx, cy, r, c in ((44, 50, 20, YELLOW), (284, 46, 24, YELLOW), (268, 150, 12, WHITE), (50, 150, 13, WHITE),
                         (160, 28, 12, WHITE), (300, 104, 9, YELLOW), (22, 104, 9, YELLOW)):
        star(d, cx, cy, r, c)
    return finish(im)


def tears():
    im, d = canvas()
    for cx in (112, 222):                                  # a stream under each lens, and a drop falling
        d.rounded_rectangle(p(cx - 9, 138, cx + 9, 196), radius=9 * S, fill=BLUE)
        d.rounded_rectangle(p(cx - 4, 142, cx + 1, 186), radius=3 * S, fill=PALE)
        drop(d, cx, 218, 8)
    return finish(im)


def sweat():
    im, d = canvas()
    drop(d, 288, 66, 15)
    drop(d, 40, 92, 9)
    return finish(im)


def anger():
    im, d = canvas()
    for a, b in (((66, 52), (150, 70)), ((254, 52), (170, 70))):          # brows slanting in over the glasses
        d.line(p(*a, *b), fill=(45, 12, 14), width=10 * S)
    cx, cy, r, g = 34, 40, 20, 6                                        # the cross-shaped vein
    for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
        pts = poly([(cx + sx * r, cy + sy * g), (cx + sx * g, cy + sy * g), (cx + sx * g, cy + sy * r)])
        d.line(pts, fill=(45, 12, 14), width=11 * S, joint="curve")
        d.line(pts, fill=WHITE, width=6 * S, joint="curve")
    for cx, cy in ((30, 170), (292, 170)):                                # steam puffs
        for dx, dy, rr in ((0, 0, 10), (9, -8, 8), (-8, -9, 7)):
            d.ellipse(p(cx + dx - rr, cy + dy - rr, cx + dx + rr, cy + dy + rr), fill=(225, 225, 235))
    return finish(im)


def blush():
    im, d = canvas()
    for cx in (78, 258):
        d.ellipse(p(cx - 26, 136, cx + 26, 160), fill=(255, 105, 140, 210))
        for i in (-12, 0, 12):
            d.line(p(cx + i - 4, 156, cx + i + 4, 140), fill=(255, 200, 215), width=3 * S)
    return finish(im)


def zzz():
    im, d = canvas()
    for (x, y), size in (((218, 62), 22), ((246, 34), 30), ((280, 0), 40)):
        text(d, (x, y), "Z", size, PALE)
    return finish(im)


def question():
    im, d = canvas()
    text(d, (14, 2), "?", 64, AMBER, angle=14, im=im)
    text(d, (62, 6), "?", 36, AMBER, angle=-8, im=im)
    text(d, (282, 96), "?", 34, AMBER, angle=-14, im=im)
    return finish(im)


def exclaim():
    im, d = canvas()
    text(d, (268, 4), "!", 66, YELLOW, angle=-10, im=im)
    text(d, (292, 14), "!", 50, YELLOW, angle=-18, im=im)
    for a in (200, 225, 250):                                             # shock lines, top left
        x0, y0 = 60 + 34 * math.cos(math.radians(a)), 70 + 34 * math.sin(math.radians(a))
        x1, y1 = 60 + 58 * math.cos(math.radians(a)), 70 + 58 * math.sin(math.radians(a))
        d.line(p(x0, y0, x1, y1), fill=YELLOW, width=6 * S)
    return finish(im)


def note(d, x, y, s, colour, double=False):
    d.ellipse(p(x - 9 * s, y - 6 * s, x + 5 * s, y + 6 * s), fill=colour)
    d.line(p(x + 3 * s, y, x + 3 * s, y - 34 * s), fill=colour, width=int(4 * s * S))
    if double:
        d.ellipse(p(x + 17 * s, y - 12 * s, x + 31 * s, y), fill=colour)
        d.line(p(x + 29 * s, y - 6 * s, x + 29 * s, y - 40 * s), fill=colour, width=int(4 * s * S))
        d.line(p(x + 3 * s, y - 34 * s, x + 29 * s, y - 40 * s), fill=colour, width=int(7 * s * S))
    else:
        d.line(p(x + 3 * s, y - 34 * s, x + 15 * s, y - 24 * s), fill=colour, width=int(6 * s * S))


def music():
    im, d = canvas()
    note(d, 262, 70, 1.0, (120, 230, 255), double=True)
    note(d, 44, 76, 0.9, PINK)
    note(d, 300, 150, 0.6, YELLOW)
    note(d, 26, 150, 0.6, (150, 255, 150), double=True)
    return finish(im)


def idea():
    im, d = canvas()
    cx, cy = 282, 46
    for a in range(0, 360, 45):                                           # rays
        if 45 < a < 135:
            continue
        d.line(p(cx + 30 * math.cos(math.radians(a)), cy + 30 * math.sin(math.radians(a)),
                 cx + 42 * math.cos(math.radians(a)), cy + 42 * math.sin(math.radians(a))), fill=YELLOW, width=5 * S)
    d.ellipse(p(cx - 22, cy - 24, cx + 22, cy + 20), fill=YELLOW)
    d.ellipse(p(cx - 12, cy - 16, cx - 2, cy - 4), fill=(255, 250, 200))
    d.rounded_rectangle(p(cx - 10, cy + 16, cx + 10, cy + 34), radius=3 * S, fill=(180, 180, 190))
    d.line(p(cx - 10, cy + 24, cx + 10, cy + 24), fill=(110, 110, 120), width=2 * S)
    return finish(im)


def halo():
    im, d = canvas()
    d.ellipse(p(96, 8, 224, 42), outline=(255, 240, 170, 110), width=14 * S)   # glow
    d.ellipse(p(100, 12, 220, 38), outline=YELLOW, width=8 * S)
    star(d, 250, 26, 9, WHITE)
    star(d, 72, 30, 7, WHITE)
    return finish(im)


def horns():
    im, d = canvas()
    for sx in (-1, 1):
        cx = 160 + sx * 78
        d.polygon(poly([(cx - 23, 55), (cx + 23, 55), (cx + sx * 29, 0)]), fill=(45, 12, 14))
        d.polygon(poly([(cx - 18, 51), (cx + 18, 51), (cx + sx * 25, 8)]), fill=(120, 60, 200))
        d.polygon(poly([(cx - 6 * sx, 46), (cx + 8 * sx, 46), (cx + sx * 20, 20)]), fill=(190, 140, 255))
    d.line(poly([(250, 200), (280, 190), (296, 206), (300, 180)]), fill=(120, 60, 200), width=6 * S, joint="curve")   # a pointed tail
    d.polygon(poly([(290, 184), (312, 181), (302, 160)]), fill=(120, 60, 200))
    return finish(im)


def gloom():
    im, d = canvas()
    for i, x in enumerate(range(196, 312, 14)):                              # lines of dread hanging from the top
        d.line(p(x, 0, x, 44 + (i * 37) % 40), fill=(40, 45, 120), width=6 * S)
    d.ellipse(p(18, 150, 48, 166), fill=(150, 160, 230, 200))                # a little ghost of a sigh
    d.ellipse(p(8, 132, 28, 144), fill=(150, 160, 230, 150))
    return finish(im)


EMOTES = {"hearts": hearts, "sparkles": sparkles, "tears": tears, "sweat": sweat, "anger": anger, "blush": blush,
          "zzz": zzz, "question": question, "exclaim": exclaim, "music": music, "idea": idea, "halo": halo,
          "horns": horns, "gloom": gloom}
ON_FACE = {"hearts": "happy", "sparkles": "happy", "tears": "sad", "sweat": "idle", "anger": "embarrassed", "blush": "happy",
           "zzz": "eyes_closed", "question": "thinking", "exclaim": "surprised", "music": "happy", "idea": "surprised",
           "halo": "happy", "horns": "happy", "gloom": "sad"}


def face_frame(name: str) -> Image.Image:
    """One face from the default set (160x120 RGB565 frames, in ORDER), at screen size."""
    raw = (OUT / "bacon_face.rgb565").read_bytes()
    size = 160 * 120 * 2
    chunk = raw[ORDER.index(name) * size:(ORDER.index(name) + 1) * size]
    im = Image.new("RGB", (160, 120))
    px = []
    for i in range(0, size, 2):
        v = chunk[i] | (chunk[i + 1] << 8)
        px.append(((v >> 11) << 3, ((v >> 5) & 63) << 2, (v & 31) << 3))
    im.putdata(px)
    return im.resize((320, 240), Image.NEAREST).convert("RGBA")


def main() -> None:
    folder = OUT / "overlays"
    folder.mkdir(exist_ok=True)
    cols = 5
    sheet = Image.new("RGB", (330 * cols - 10, 262 * math.ceil(len(EMOTES) / cols)), (230, 230, 230))
    label = ImageFont.load_default()
    for i, (name, draw) in enumerate(EMOTES.items()):
        im = draw()
        (folder / f"emote_{name}.overlay").write_bytes(overlay_bytes(im))
        small = im.resize((160, 120), Image.LANCZOS).resize((320, 240), Image.NEAREST)   # as the robot shows it
        face = face_frame(ON_FACE[name])
        face.alpha_composite(small)
        x, y = 330 * (i % cols), 262 * (i // cols)
        sheet.paste(face.convert("RGB"), (x, y))
        ImageDraw.Draw(sheet).text((x + 4, y + 244), name, fill=(0, 0, 0), font=label)
    sheet.save(OUT / "emotes_preview.png")
    print(f"emotes: {', '.join(EMOTES)}")


if __name__ == "__main__":
    main()
