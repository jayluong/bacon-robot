"""Alternative face sets for the robot, in the same 14-frame layout as make_face.py.

    python3 make_sets.py preview OUT_DIR      # 160x120 PNG per frame, per set
    python3 make_sets.py build NAME OUT.rgb565  # the file the robot loads

Every frame is the whole face. The eye frames and mouth frames are the idle
face with only that part changed, so blinking and lip sync do not jump.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

import make_face

W, H, S = 320, 240, 4
ORDER = ["idle", "happy", "thinking", "sad", "surprised", "embarrassed",
         "eyes_open", "eyes_half", "eyes_closed",
         "mouth_closed", "mouth_half", "mouth_open", "mouth_e", "mouth_u"]
# name: (eye state, mouth shape, mood extras)
POSES = {
    "idle": ("open", "closed", ""), "happy": ("happy", "grin", ""), "thinking": ("glance", "hmm", "think"),
    "sad": ("small", "frown", "tear"), "surprised": ("wide", "o", "up"), "embarrassed": ("half", "wavy", "blush"),
    "eyes_open": ("open", "closed", ""), "eyes_half": ("half", "closed", ""), "eyes_closed": ("closed", "closed", ""),
    "mouth_closed": ("open", "closed", ""), "mouth_half": ("open", "half", ""), "mouth_open": ("open", "open", ""),
    "mouth_e": ("open", "e", ""), "mouth_u": ("open", "u", ""),
}

SETS = {
    "classic": dict(label="Classic", note="The original StackChan look: white dots and a line on black.",
                    bg=(0, 0, 0), eye=(255, 255, 255), mouth=(255, 255, 255), inner=(0, 0, 0), accent=(120, 200, 255),
                    shape="dot", r=13, gap=62, eye_y=96, mouth_y=160, line=7, rest="flat"),
    "bubble": dict(label="Bubble", note="Big glossy eyes, pink cheeks, small smile.",
                   bg=(34, 28, 62), eye=(255, 255, 255), mouth=(255, 170, 190), inner=(150, 60, 90), accent=(255, 130, 165),
                   shape="big", r=25, gap=66, eye_y=100, mouth_y=172, line=6, rest="smile", pupil=(44, 34, 80), cheeks=True),
    "pixel": dict(label="Pixel", note="Chunky green pixels, like an old handheld.",
                  bg=(10, 30, 16), eye=(120, 255, 130), mouth=(120, 255, 130), inner=(10, 30, 16), accent=(255, 220, 90),
                  shape="square", r=16, gap=64, eye_y=92, mouth_y=164, line=8, rest="flat", pixel=8),
    "visor": dict(label="Visor", note="A dark visor band with tall glowing cyan eyes.",
                  bg=(14, 18, 30), eye=(90, 235, 255), mouth=(90, 235, 255), inner=(14, 18, 30), accent=(255, 120, 60),
                  shape="tall", r=11, gap=54, eye_y=96, mouth_y=178, line=6, rest="flat", band=(34, 42, 66)),
    "cat": dict(label="Cat", note="Amber cat eyes, whiskers and ears.",
                bg=(40, 30, 26), eye=(255, 196, 70), mouth=(255, 236, 214), inner=(210, 90, 90), accent=(255, 150, 150),
                shape="cat", r=20, gap=64, eye_y=102, mouth_y=166, line=5, rest="cat", pupil=(30, 22, 18), whiskers=True),
}


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def pre_emoji(im, d, st, mood):
    """A round yellow head with a soft lower shadow."""
    d.ellipse(sc(52, 8, 268, 232), fill=(214, 150, 20))
    d.ellipse(sc(54, 8, 266, 224), fill=(255, 204, 40))
    d.ellipse(sc(76, 16, 244, 150), fill=(255, 220, 80))


def pre_orb(im, d, st, mood):
    """Brushed-metal faceplate: a vertical gradient with a bevelled inner panel."""
    for y in range(H):
        d.rectangle(sc(0, y, W, y + 1), fill=lerp((70, 78, 96), (22, 26, 36), y / H))
    d.rounded_rectangle(sc(22, 22, 298, 218), radius=34 * S, fill=(18, 21, 30), outline=(120, 130, 150), width=3 * S)
    d.rounded_rectangle(sc(28, 28, 292, 212), radius=30 * S, outline=(40, 46, 60), width=2 * S)


def pre_anime(im, d, st, mood):
    """Skin, a dark fringe of hair and thin brows."""
    hair = (58, 44, 92)
    d.rectangle(sc(0, 0, W, 40), fill=hair)
    for i in range(7):
        x = -10 + i * 52
        d.polygon(sc(x, 36, x + 60, 36, x + 22 + (i % 2) * 14, 74 - (i % 3) * 8), fill=hair)
    d.polygon(sc(0, 0, 34, 0, 20, 150, 0, 170), fill=hair)
    d.polygon(sc(W, 0, W - 34, 0, W - 20, 150, W, 170), fill=hair)


def pre_sketch(im, d, st, mood):
    for y in range(30, H, 30):
        d.line(sc(0, y, W, y), fill=(196, 214, 232), width=1 * S)
    d.line(sc(34, 0, 34, H), fill=(236, 170, 170), width=1 * S)


def post_glow(im):
    """Neon: the lines plus a wide and a tight blurred copy of themselves."""
    from PIL import ImageChops, ImageFilter
    wide = im.filter(ImageFilter.GaussianBlur(9))
    tight = im.filter(ImageFilter.GaussianBlur(3))
    return ImageChops.add(ImageChops.add(im, tight), wide)


def post_sketch(im):
    """Pencil on paper: the same small wobble on every frame, plus grain."""
    import numpy as np
    rng = np.random.default_rng(7)
    a = np.asarray(im).astype(np.int16)
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    dx = (2.2 * np.sin(yy / 9.0) + 1.4 * np.sin(yy / 3.7 + xx / 23.0)).round().astype(int)
    dy = (2.0 * np.sin(xx / 11.0) + 1.2 * np.sin(xx / 4.3)).round().astype(int)
    a = a[np.clip(yy + dy, 0, h - 1), np.clip(xx + dx, 0, w - 1)]
    a = a + rng.integers(-9, 10, size=(h, w, 1))
    return Image.fromarray(np.clip(a, 0, 255).astype("uint8"))


SETS.update({
    "anime": dict(label="Anime", note="Tall shaded eyes with lashes and highlights under a fringe of hair.",
                  bg=(255, 226, 208), eye=(60, 120, 220), mouth=(190, 80, 90), inner=(120, 40, 60), accent=(255, 150, 160),
                  shape="anime", r=24, gap=66, eye_y=112, mouth_y=186, line=5, rest="smile", pupil=(20, 24, 60),
                  cheeks=True, pre=pre_anime, lash=(40, 30, 60)),
    "neon": dict(label="Neon", note="Glowing outline tubes on black, pink eyes and a cyan mouth.",
                 bg=(4, 2, 12), eye=(255, 60, 200), mouth=(60, 240, 255), inner=(4, 2, 12), accent=(255, 230, 80),
                 shape="ring", r=22, gap=64, eye_y=96, mouth_y=170, line=6, rest="smile", post=post_glow),
    "orb": dict(label="Orb", note="Shaded glass eyes set in a brushed-metal faceplate.",
                bg=(30, 34, 46), eye=(40, 150, 255), mouth=(200, 210, 225), inner=(30, 34, 46), accent=(255, 170, 60),
                shape="orb", r=27, gap=64, eye_y=98, mouth_y=176, line=6, rest="flat", pre=pre_orb, lid=(18, 21, 30)),
    "emoji": dict(label="Emoji", note="The round yellow smiley, on a deep blue background.",
                  bg=(20, 30, 70), eye=(74, 46, 12), mouth=(74, 46, 12), inner=(214, 70, 70), accent=(255, 130, 100),
                  shape="dot", r=14, gap=44, eye_y=96, mouth_y=166, line=7, rest="smile", pre=pre_emoji),
    "sketch": dict(label="Sketch", note="Wobbly pencil on lined notebook paper.",
                   bg=(250, 247, 236), eye=(44, 44, 54), mouth=(44, 44, 54), inner=(250, 247, 236), accent=(230, 110, 110),
                   shape="ring", r=20, gap=60, eye_y=98, mouth_y=170, line=5, rest="smile", pre=pre_sketch,
                   post=post_sketch, ring_pupil=True),
    "sprite": dict(label="Sprite", note="Hand-placed 8-bit pixel art in a console palette.", custom="sprite"),
})


def draw_glasses(d, st, centres):
    """Frames around both eyes, a bridge between them and arms out to the edges."""
    g = st["glasses"]
    col, lw, hw, hh = g["color"], g["width"] * S, g["w"], g["h"]
    kind = g["kind"]
    for i, (cx, cy) in enumerate(centres):
        if kind == "monocle":
            if i == 1:
                d.ellipse(sc(cx - hw, cy - hh, cx + hw, cy + hh), outline=col, width=lw)
                d.ellipse(sc(cx - hw + 5, cy - hh + 5, cx + hw - 5, cy + hh - 5), outline=lerp(col, (255, 255, 255), 0.5), width=1 * S)
                pts = [(cx + hw - 2 + 16 * math.sin(t / 6.0), cy + hh * 0.6 + t * 4) for t in range(34)]
                d.line([v * S for pt in pts for v in pt], fill=col, width=2 * S, joint="curve")
            continue
        box = sc(cx - hw, cy - hh, cx + hw, cy + hh)
        tint = g.get("tint")
        if tint and isinstance(tint, list):
            tint = tint[i]
        if kind == "aviator":   # teardrop lens: wide at the brow, narrowing toward the cheek
            side = -1 if i == 0 else 1
            shape_pts = sc(cx - hw, cy - hh, cx + hw, cy - hh, cx + hw - side * 2, cy + hh * 0.35,
                           cx - side * hw * 0.25, cy + hh, cx - hw + side * 2 if side < 0 else cx - hw, cy + hh * 0.35)
            d.polygon(shape_pts, fill=tint or st["bg"], outline=col, width=lw)
            d.line(sc(cx - hw * 0.5, cy - hh + 9, cx - hw * 0.1, cy - hh + 9), fill=lerp(tint or col, (255, 255, 255), 0.5), width=3 * S)
        elif tint:
            (d.ellipse if kind == "round" else d.rounded_rectangle)(box, fill=tint, **({} if kind == "round" else {"radius": 10 * S}))
        if kind == "round":
            d.ellipse(box, outline=col, width=lw)
        elif kind == "square":
            d.rounded_rectangle(box, radius=9 * S, outline=col, width=lw)
        elif kind == "halfrim":   # rim along the top and sides only
            d.arc(sc(cx - hw, cy - hh, cx + hw, cy + hh * 2.2), 180, 360, fill=col, width=lw)
            d.line(sc(cx - hw, cy + hh * 0.6, cx - hw, cy + hh * 0.05), fill=col, width=lw)
            d.line(sc(cx + hw, cy + hh * 0.6, cx + hw, cy + hh * 0.05), fill=col, width=lw)
        elif kind == "cateye":
            side = -1 if i == 0 else 1
            d.rounded_rectangle(box, radius=14 * S, outline=col, width=lw)
            d.polygon(sc(cx + side * hw, cy - hh - 2, cx + side * (hw + 14), cy - hh - 12, cx + side * (hw - 12), cy - hh + 2), fill=col)
        side = -1 if i == 0 else 1
        if g.get("arms", True):
            d.line(sc(cx + side * hw, cy - hh * 0.3, 160 + side * 160, cy - hh * 0.3 - 8), fill=col, width=lw)
    if kind == "monocle":
        return
    (ax, ay), (bx, by) = centres
    d.line(sc(ax + hw, ay - hh * 0.25, bx - hw, by - hh * 0.25), fill=col, width=lw)
    if kind == "aviator":
        d.line(sc(ax + hw, ay - hh + 3, bx - hw, by - hh + 3), fill=col, width=lw)


def pre_bacon(im, d, st, mood):
    """A rasher: wavy bands of meat and fat running across the screen."""
    bands = [((112, 30, 28), 0), ((246, 214, 190), 30), ((176, 44, 40), 52), ((200, 62, 52), 150),
             ((246, 214, 190), 196), ((150, 36, 32), 218)]
    for colour, top in bands:
        pts = [(x, top + 7 * math.sin(x / 26.0 + top / 40.0)) for x in range(-4, W + 8, 4)]
        d.polygon([v * S for pt in pts + [(W + 8, H + 8), (-4, H + 8)] for v in pt], fill=colour)
    for x in range(20, W, 46):                      # a little marbling in the meat
        d.line(sc(x, 70 + (x % 3) * 22, x + 22, 74 + (x % 3) * 22), fill=(214, 96, 80), width=3 * S)


def pre_gent(im, d, st, mood):
    """A waxed moustache above the mouth."""
    c = (236, 214, 170)
    for side in (-1, 1):
        d.chord(sc(160 + side * 4 - (40 if side < 0 else 0), 136, 160 + side * 4 + (40 if side > 0 else 0), 166), 0, 180, fill=c)
        d.arc(sc(160 + side * 34 - 12, 128, 160 + side * 34 + 12, 152), 20 if side > 0 else 70, 110 if side > 0 else 160, fill=c, width=5 * S)


def specs(base, label, note, **glasses):
    return {**SETS[base], "label": label, "note": note, "glasses": glasses}


SETS.update({
    "classic_round": specs("classic", "Round Specs", "The classic dots behind thin round wire frames.",
                           kind="round", color=(255, 255, 255), width=4, w=34, h=34),
    "bubble_nerd": specs("bubble", "Bookworm", "Bubble eyes in thick square frames.",
                         kind="square", color=(255, 200, 90), width=7, w=40, h=38),
    "anime_megane": specs("anime", "Megane", "Anime eyes with slim red half-rim glasses.",
                          kind="halfrim", color=(210, 50, 70), width=5, w=36, h=34),
    "neon_specs": specs("neon", "Neon Specs", "Glowing yellow frames around the neon eyes.",
                        kind="square", color=(255, 230, 80), width=4, w=38, h=34),
    "emoji_nerd": specs("emoji", "Nerd Emoji", "The yellow smiley in heavy black frames.",
                        kind="square", color=(40, 28, 12), width=8, w=32, h=28, tint=(255, 236, 150), arms=False),
    "cat_eye": specs("cat", "Cat-Eye", "The cat in winged cat-eye frames.",
                     kind="cateye", color=(255, 120, 150), width=5, w=38, h=30),
    "sketch_round": specs("sketch", "Doodle Specs", "Pencil face with big round glasses.",
                          kind="round", color=(44, 44, 54), width=4, w=36, h=36),
    "bacon": dict(label="Bacon", note="A rasher of bacon in round cream glasses, for the robot's new name.",
                  bg=(112, 30, 28), eye=(255, 250, 240), mouth=(60, 14, 14), inner=(255, 190, 170), accent=(255, 170, 150),
                  shape="big", r=20, gap=62, eye_y=100, mouth_y=172, line=6, rest="smile", pupil=(50, 16, 14), pre=pre_bacon,
                  glasses=dict(kind="round", color=(255, 244, 224), width=6, w=34, h=34)),
    "aviator": dict(label="Aviator", note="Gold teardrop aviators with green lenses.",
                    bg=(12, 22, 30), eye=(240, 250, 240), mouth=(240, 240, 240), inner=(12, 22, 30), accent=(240, 190, 80),
                    shape="dot", r=11, gap=64, eye_y=94, mouth_y=176, line=7, rest="smile",
                    glasses=dict(kind="aviator", color=(236, 190, 84), width=5, w=44, h=38, tint=(24, 70, 60))),
    "hipster": dict(label="Hipster", note="Dark dots in heavy round black frames on warm paper.",
                    bg=(246, 236, 218), eye=(34, 32, 44), mouth=(34, 32, 44), inner=(214, 90, 90), accent=(244, 160, 150),
                    shape="dot", r=12, gap=62, eye_y=98, mouth_y=172, line=7, rest="smile", cheeks=True,
                    glasses=dict(kind="round", color=(24, 22, 30), width=9, w=40, h=40)),
    "three_d": dict(label="3-D Glasses", note="Paper cinema glasses, one red lens and one cyan.",
                    bg=(8, 8, 14), eye=(255, 255, 255), mouth=(255, 255, 255), inner=(8, 8, 14), accent=(255, 220, 90),
                    shape="dot", r=12, gap=62, eye_y=96, mouth_y=170, line=7, rest="smile",
                    glasses=dict(kind="square", color=(245, 245, 245), width=8, w=44, h=32, tint=[(200, 30, 40), (0, 150, 190)])),
    "pixel_specs": specs("pixel", "Pixel Specs", "The green pixel face in chunky yellow frames.",
                         kind="square", color=(255, 220, 90), width=8, w=36, h=32),
    "gent": dict(label="Monocle", note="A gentleman: one gold monocle on a chain and a waxed moustache.",
                 bg=(44, 14, 26), eye=(246, 230, 200), mouth=(246, 230, 200), inner=(44, 14, 26), accent=(230, 180, 80),
                 shape="dot", r=12, gap=58, eye_y=92, mouth_y=188, line=6, rest="flat", pre=pre_gent,
                 glasses=dict(kind="monocle", color=(230, 180, 80), width=5, w=30, h=30)),
    "sprite_specs": dict(label="Sprite Specs", note="The 8-bit character wearing pixel glasses.", custom="sprite", glasses=True),
})

# -- 8-bit sprite: drawn on a 40x30 grid, one grid cell = 4x4 screen pixels ----
SPR = {"bg": (48, 32, 88), "bg2": (64, 44, 112), "skin": (252, 216, 168), "shade": (228, 160, 112), "dark": (24, 16, 40),
       "white": (252, 252, 252), "blue": (60, 140, 252), "red": (228, 60, 68), "pink": (252, 128, 152),
       "hair": (252, 152, 56), "tear": (104, 200, 252)}


def render_sprite(pose: str, glasses: bool = False) -> Image.Image:
    eye, mouth, mood = POSES[pose]
    im = Image.new("RGB", (40, 30), SPR["bg"])
    px = im.load()

    def rect(x0, y0, x1, y1, c):
        for y in range(max(0, y0), min(30, y1 + 1)):
            for x in range(max(0, x0), min(40, x1 + 1)):
                px[x, y] = SPR[c]

    for y in range(30):                      # dithered backdrop
        for x in range(40):
            if (x + y) % 2 == 0 and (y // 5) % 2 == 0:
                px[x, y] = SPR["bg2"]
    rect(9, 5, 30, 26, "dark"); rect(8, 7, 31, 24, "dark")           # outline
    rect(10, 6, 29, 25, "skin"); rect(9, 8, 30, 23, "skin")          # head
    rect(10, 24, 29, 25, "shade"); rect(28, 8, 30, 23, "shade")      # shading
    rect(9, 3, 30, 7, "hair"); rect(8, 5, 10, 11, "hair"); rect(29, 5, 31, 11, "hair")
    for x in (12, 17, 22, 27):
        rect(x, 8, x + 1, 9, "hair")
    ey = 13 + (-1 if mood == "up" else 1 if mood == "tear" else 0)
    for i, ex in enumerate((13, 23)):
        y = ey + ((1 - 2 * i) if mood == "think" else 0)
        if eye == "happy":
            rect(ex, y + 1, ex + 4, y + 1, "dark"); px[ex, y + 2] = SPR["dark"]; px[ex + 4, y + 2] = SPR["dark"]
        elif eye == "closed":
            rect(ex, y + 2, ex + 4, y + 2, "dark")
        elif eye == "half":
            rect(ex, y + 1, ex + 4, y + 1, "dark"); rect(ex, y + 2, ex + 4, y + 3, "white"); rect(ex + 2, y + 2, ex + 3, y + 3, "blue")
        elif eye == "small":
            rect(ex + 1, y + 1, ex + 3, y + 3, "white"); rect(ex + 2, y + 2, ex + 2, y + 3, "dark")
        else:
            top = y - (1 if eye == "wide" else 0)
            rect(ex, top, ex + 4, y + 4, "white"); rect(ex + 2, top + 1, ex + 3, y + 3, "blue")
            px[ex + 3, y + 2] = SPR["dark"]; px[ex + 2, top + 1] = SPR["white"]
            rect(ex, top - 1, ex + 4, top - 1, "dark")
    if glasses:
        for i, ex in enumerate((13, 23)):
            y = ey + ((1 - 2 * i) if mood == "think" else 0)
            rect(ex - 1, y - 2, ex + 5, y - 2, "red"); rect(ex - 1, y + 5, ex + 5, y + 5, "red")
            rect(ex - 1, y - 2, ex - 1, y + 5, "red"); rect(ex + 5, y - 2, ex + 5, y + 5, "red")
        rect(19, ey + 1, 21, ey + 1, "red"); rect(9, ey, 11, ey, "red"); rect(29, ey, 30, ey, "red")
    mx, my = 20, 21
    if mouth == "closed":
        rect(mx - 3, my, mx + 2, my, "dark"); px[mx - 4, my - 1] = SPR["dark"]; px[mx + 3, my - 1] = SPR["dark"]
    elif mouth == "half":
        rect(mx - 3, my - 1, mx + 2, my, "dark"); rect(mx - 2, my, mx + 1, my, "red")
    elif mouth == "open":
        rect(mx - 3, my - 2, mx + 2, my + 1, "dark"); rect(mx - 2, my - 1, mx + 1, my, "red"); rect(mx - 2, my - 2, mx + 1, my - 2, "white")
    elif mouth == "e":
        rect(mx - 5, my - 1, mx + 4, my, "dark"); rect(mx - 4, my - 1, mx + 3, my - 1, "white")
    elif mouth == "u":
        rect(mx - 1, my - 1, mx, my + 1, "dark"); px[mx - 1, my] = SPR["red"]
    elif mouth == "grin":
        rect(mx - 5, my - 2, mx + 4, my - 2, "dark"); rect(mx - 4, my - 1, mx + 3, my, "white"); rect(mx - 4, my + 1, mx + 3, my + 1, "dark")
        px[mx - 5, my - 1] = SPR["dark"]; px[mx + 4, my - 1] = SPR["dark"]; px[mx - 5, my] = SPR["dark"]; px[mx + 4, my] = SPR["dark"]
    elif mouth == "flat":
        rect(mx - 2, my, mx + 3, my, "dark")
    elif mouth == "frown":
        rect(mx - 3, my - 1, mx + 2, my - 1, "dark"); px[mx - 4, my] = SPR["dark"]; px[mx + 3, my] = SPR["dark"]
    elif mouth == "o":
        rect(mx - 2, my - 2, mx + 1, my + 1, "dark"); rect(mx - 1, my - 1, mx, my, "red")
    elif mouth == "wavy":
        for i in range(-4, 5):
            px[mx + i, my - (i % 2)] = SPR["dark"]
    if mood == "blush":
        rect(10, 18, 12, 19, "pink"); rect(27, 18, 29, 19, "pink"); rect(33, 4, 34, 7, "tear"); px[33, 3] = SPR["tear"]
    if mood == "tear":
        rect(15, ey + 5, 15, ey + 7, "tear")
    if mood == "think":
        for i in range(3):
            rect(32 + i * 2, 5 - i, 32 + i * 2, 5 - i, "white")
    return im.resize((160, 120), Image.NEAREST)



def sc(*v):
    return [x * S for x in v]


def draw_eye(d, st, cx, cy, state):
    r, col = st["r"], st["eye"]
    shape = st["shape"]
    lw = st["line"] * S
    if shape == "anime" and state in ("happy", "closed"):
        col = st["lash"]
    if shape == "orb" and state in ("happy", "closed"):
        d.ellipse(sc(cx - r - 5, cy - r - 5, cx + r + 5, cy + r + 5), fill=(8, 9, 14), outline=(110, 120, 140), width=2 * S)
    if state == "dizzy":   # a spiral in each eye
        back = col if shape in ("dot", "big", "square", "cat", "orb", "anime") else st["bg"]
        ink = st.get("pupil") or (st["bg"] if back == col else col)
        rr = max(r, 16) * 1.15
        d.ellipse(sc(cx - rr, cy - rr, cx + rr, cy + rr), fill=back)
        pts = [(cx + rr * 0.86 * (t / 60) * math.cos(t / 60 * 5.2 * math.pi), cy + rr * 0.86 * (t / 60) * math.sin(t / 60 * 5.2 * math.pi))
               for t in range(61)]
        d.line([v * S for pt in pts for v in pt], fill=ink, width=4 * S, joint="curve")
        return
    if state == "happy":
        d.arc(sc(cx - r - 4, cy - r * 0.6, cx + r + 4, cy + r * 1.6), 200, 340, fill=col, width=lw)
        return
    if state == "closed":
        if shape == "big":
            d.arc(sc(cx - r, cy - r * 1.2, cx + r, cy + r * 0.5), 20, 160, fill=col, width=lw)
        else:
            d.rounded_rectangle(sc(cx - r - 3, cy - 3, cx + r + 3, cy + 3), radius=3 * S, fill=col)
        return
    if state == "glance":   # thinking: eyes wide open, looking up and off to the side ("hmm...")
        if shape == "big":
            rx, ry = r, r * 1.15
            d.ellipse(sc(cx - rx, cy - ry, cx + rx, cy + ry), fill=col)
            px, py = cx + rx * 0.3, cy - ry * 0.34
            d.ellipse(sc(px - rx * 0.55, py - ry * 0.52, px + rx * 0.55, py + ry * 0.52), fill=st["pupil"])
            d.ellipse(sc(px - rx * 0.32, py - ry * 0.36, px - rx * 0.06, py - ry * 0.1), fill=col)
            return
        state = "open"
    k = {"open": 1.0, "half": 1.0, "small": 0.55, "wide": 1.3}[state]
    squash = 0.42 if state == "half" else 1.0
    if shape == "dot":
        d.ellipse(sc(cx - r * k, cy - r * k * squash, cx + r * k, cy + r * k * squash), fill=col)
    elif shape == "square":
        d.rectangle(sc(cx - r * k, cy - r * k * squash, cx + r * k, cy + r * k * squash), fill=col)
    elif shape == "tall":
        h = r * 2.1 * k * squash
        d.rounded_rectangle(sc(cx - r * k, cy - h, cx + r * k, cy + h), radius=r * k * 0.8 * S, fill=col)
    elif shape == "big":
        rx, ry = r * k, r * 1.15 * k * squash
        d.ellipse(sc(cx - rx, cy - ry, cx + rx, cy + ry), fill=col)
        d.ellipse(sc(cx - rx * 0.62, cy - ry * 0.62, cx + rx * 0.62, cy + ry * 0.62), fill=st["pupil"])
        if squash == 1.0:
            d.ellipse(sc(cx - rx * 0.45, cy - ry * 0.5, cx - rx * 0.05, cy - ry * 0.1), fill=col)
            d.ellipse(sc(cx + rx * 0.1, cy + ry * 0.15, cx + rx * 0.32, cy + ry * 0.37), fill=col)
    elif shape == "ring":
        d.ellipse(sc(cx - r * k, cy - r * k * squash, cx + r * k, cy + r * k * squash), outline=col, width=lw)
        if st.get("ring_pupil") and squash == 1.0:
            d.ellipse(sc(cx - r * k * 0.35 + 3, cy - r * k * 0.35 + 2, cx + r * k * 0.35 + 3, cy + r * k * 0.35 + 2), fill=col)
    elif shape == "orb":
        rr = r * k
        d.ellipse(sc(cx - rr - 5, cy - rr - 5, cx + rr + 5, cy + rr + 5), fill=(8, 9, 14), outline=(110, 120, 140), width=2 * S)
        dark, light = lerp(col, (0, 0, 0), 0.75), lerp(col, (255, 255, 255), 0.45)
        for i in range(14):
            t = i / 13
            q = rr * (1 - 0.8 * t)
            ox = -rr * 0.22 * t
            d.ellipse(sc(cx + ox - q, cy + ox - q, cx + ox + q, cy + ox + q), fill=lerp(dark, light, t))
        d.ellipse(sc(cx - rr * 0.3, cy - rr * 0.3, cx + rr * 0.3, cy + rr * 0.3), fill=(6, 8, 16))
        d.ellipse(sc(cx - rr * 0.55, cy - rr * 0.6, cx - rr * 0.2, cy - rr * 0.25), fill=(255, 255, 255))
        if state == "half":
            d.chord(sc(cx - rr - 4, cy - rr - 4, cx + rr + 4, cy + rr + 4), 180, 360, fill=st["lid"])
            d.line(sc(cx - rr - 4, cy, cx + rr + 4, cy), fill=(110, 120, 140), width=2 * S)
    elif shape == "anime":
        rx, ry = r * 0.82 * k, r * 1.25 * k
        lash = st["lash"]
        d.ellipse(sc(cx - rx - 3, cy - ry - 3, cx + rx + 3, cy + ry + 3), fill=(255, 255, 255))
        for i in range(10):
            t = i / 9
            d.ellipse(sc(cx - rx * 0.86, cy - ry * 0.86 + ry * 0.7 * t, cx + rx * 0.86, cy + ry * 0.9),
                      fill=lerp(lerp(col, (0, 0, 40), 0.55), lerp(col, (255, 255, 255), 0.35), t))
        d.ellipse(sc(cx - rx * 0.36, cy - ry * 0.4, cx + rx * 0.36, cy + ry * 0.3), fill=st["pupil"])
        d.ellipse(sc(cx - rx * 0.62, cy - ry * 0.68, cx - rx * 0.08, cy - ry * 0.22), fill=(255, 255, 255))
        d.ellipse(sc(cx + rx * 0.2, cy + ry * 0.3, cx + rx * 0.5, cy + ry * 0.56), fill=(255, 255, 255))
        if state == "half":
            d.rectangle(sc(cx - rx - 6, cy - ry - 6, cx + rx + 6, cy - ry * 0.1), fill=st["bg"])
            d.line(sc(cx - rx - 7, cy - ry * 0.1, cx + rx + 7, cy - ry * 0.1), fill=lash, width=6 * S)
        else:
            d.arc(sc(cx - rx - 6, cy - ry - 6, cx + rx + 6, cy + ry), 190, 350, fill=lash, width=7 * S)
            d.line(sc(cx + rx + 2, cy - ry * 0.55, cx + rx + 11, cy - ry * 0.8), fill=lash, width=4 * S)
            d.line(sc(cx - rx - 2, cy - ry * 0.55, cx - rx - 11, cy - ry * 0.8), fill=lash, width=4 * S)
    elif shape == "cat":
        rx, ry = r * 1.15 * k, r * 0.95 * k * squash
        d.ellipse(sc(cx - rx, cy - ry, cx + rx, cy + ry), fill=col)
        slit = rx * (0.5 if state == "wide" else 0.2)
        d.ellipse(sc(cx - slit, cy - ry * 0.85, cx + slit, cy + ry * 0.85), fill=st["pupil"])


def draw_mouth(d, st, shape):
    cx, cy = 160, st["mouth_y"]
    col, inner, lw = st["mouth"], st["inner"], st["line"] * S
    rad = 0 if st["shape"] == "square" else None

    def box(w, h, fill, r=None):
        r = (min(w, h) / 2 if r is None else r) if rad is None else 0
        d.rounded_rectangle(sc(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), radius=r * S, fill=fill)

    if shape == "closed":
        rest = st["rest"]
        if rest == "flat":
            box(46, st["line"], col)
        elif rest == "smile":
            d.arc(sc(cx - 20, cy - 22, cx + 20, cy + 6), 20, 160, fill=col, width=lw)
        elif rest == "cat":
            d.arc(sc(cx - 22, cy - 14, cx, cy + 8), 10, 170, fill=col, width=lw)
            d.arc(sc(cx, cy - 14, cx + 22, cy + 8), 10, 170, fill=col, width=lw)
    elif shape == "half":
        box(48, 20, col); box(36, 9, inner)
    elif shape == "open":
        box(54, 40, col); box(40, 26, inner)
    elif shape == "e":
        box(74, 18, col); box(62, 7, inner)
    elif shape == "u":
        box(28, 30, col); box(15, 17, inner)
    elif shape == "o":
        box(38, 44, col); box(24, 30, inner)
    elif shape == "grin":
        if rad == 0:
            box(72, 12, col); d.rectangle(sc(cx - 28, cy + 6, cx + 28, cy + 20), fill=col)
        else:
            d.chord(sc(cx - 42, cy - 34, cx + 42, cy + 26), 0, 180, fill=col)
            d.chord(sc(cx - 30, cy - 20, cx + 30, cy + 18), 0, 180, fill=inner)
    elif shape == "flat":
        d.line(sc(cx - 20, cy + 3, cx + 24, cy - 4), fill=col, width=lw)
    elif shape == "hmm":   # a small mouth pulled to one side, as in "hmm, let me think"
        d.arc(sc(cx - 8, cy - 4, cx + 26, cy + 16), 205, 335, fill=col, width=lw)
    elif shape == "frown":
        d.arc(sc(cx - 28, cy - 4, cx + 28, cy + 32), 200, 340, fill=col, width=lw)
    elif shape == "wavy":
        pts = [(cx - 30 + i * 4, cy + 5 * math.sin(i * 0.9)) for i in range(16)]
        d.line([v * S for p in pts for v in p], fill=col, width=lw, joint="curve")


DIZZY = False   # build every frame with spiral eyes and a wobbly resting mouth
SLEEP = False   # build every frame asleep: eyes shut, a row of Zs drifting up
# How many Zs each frame shows. The brain steps idle > happy > thinking > sad
# while the robot sleeps, so the Zs appear one by one; every other frame
# (the firmware's own blink frames) shows them all.
SLEEP_ZS = {"idle": 1, "happy": 2, "thinking": 3, "sad": 4}


def draw_zs(d, st, count):
    # White with a dark edge, so they read on any face's background.
    for x, y, size in [(254, 80, 7), (266, 60, 9), (281, 39, 12), (299, 18, 15)][:count]:
        pts = sc(x - size, y - size, x + size, y - size, x - size, y + size, x + size, y + size)
        w = max(3, size // 3)
        d.line(pts, fill=(20, 12, 12), width=(w + 4) * S, joint="curve")
        d.line(pts, fill=(255, 255, 255), width=w * S, joint="curve")


def render(name: str, pose: str) -> Image.Image:
    if name == "shades":
        return make_face.FRAMES[pose]().resize((160, 120), Image.LANCZOS)
    st = SETS[name]
    if st.get("custom") == "sprite":
        return render_sprite(pose, bool(st.get("glasses")))
    eye, mouth, mood = POSES[pose]
    if SLEEP:
        eye, mouth, mood = "closed", "closed", ""
    if DIZZY:
        eye, mouth, mood = "dizzy", ("wavy" if mouth in ("closed", "flat", "grin", "frown") else mouth), ""
    im = Image.new("RGB", (W * S, H * S), st["bg"])
    d = ImageDraw.Draw(im)
    if st.get("pre"):
        st["pre"](im, d, st, mood)
    ey = st["eye_y"] + (-10 if mood == "up" else 6 if mood == "tear" else 0)
    if st.get("band"):
        d.rounded_rectangle(sc(34, ey - 44, 286, ey + 44), radius=40 * S, fill=st["band"])
    if st.get("whiskers"):
        for sx in (-1, 1):
            d.polygon(sc(160 + sx * 128, 6, 160 + sx * 62, 22, 160 + sx * 118, 66), fill=st["eye"])
            for k in (-1, 0, 1):
                d.line(sc(160 + sx * 78, 150 + k * 4, 160 + sx * 140, 146 + k * 14), fill=st["mouth"], width=3 * S)
        d.polygon(sc(152, 138, 168, 138, 160, 148), fill=st["accent"])
    centres = [(160 + sx * st["gap"], ey) for sx in (-1, 1)]
    tinted = st.get("glasses", {}).get("tint")
    if tinted:
        draw_glasses(d, st, centres)
    for cx, cy in centres:
        draw_eye(d, st, cx, cy, eye)
    if st.get("glasses") and not tinted:
        draw_glasses(d, st, centres)
    draw_mouth(d, st, mouth)
    if st.get("cheeks") or mood == "blush":
        for sx in (-1, 1):
            d.ellipse(sc(160 + sx * 106 - 20, 142, 160 + sx * 106 + 20, 156), fill=st["accent"])
    if mood == "blush":
        d.polygon(sc(284, 34, 274, 56, 294, 56), fill=(110, 190, 255))
        d.ellipse(sc(273, 48, 295, 68), fill=(110, 190, 255))
    if mood == "tear":
        x = 160 - st["gap"] + 4
        d.polygon(sc(x, ey + 26, x - 9, ey + 46, x + 9, ey + 46), fill=(110, 190, 255))
        d.ellipse(sc(x - 10, ey + 38, x + 10, ey + 58), fill=(110, 190, 255))
    if mood == "think":
        for i, r in enumerate((5, 7, 9)):
            d.ellipse(sc(246 + i * 20 - r, 34 - i * 5 - r, 246 + i * 20 + r, 34 - i * 5 + r), fill=st["accent"])
    if SLEEP:
        draw_zs(d, st, SLEEP_ZS.get(pose, 4))
    px = st.get("pixel")
    if px:
        small = im.resize((W // px, H // px), Image.BOX)
        small = small.point(lambda v: 0 if v < 70 else v)
        return small.resize((160, 120), Image.NEAREST)
    if st.get("post"):
        return st["post"](im.resize((W, H), Image.LANCZOS)).resize((160, 120), Image.LANCZOS)
    return im.resize((160, 120), Image.LANCZOS)


def rgb565(im: Image.Image) -> bytes:
    out = bytearray()
    for r, g, b in im.convert("RGB").getdata():
        v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
        out += bytes((v & 0xFF, v >> 8))
    return bytes(out)


def main():
    if sys.argv[1] == "preview":
        out = Path(sys.argv[2])
        for name in ["shades", *SETS]:
            (out / name).mkdir(parents=True, exist_ok=True)
            for pose in ORDER:
                render(name, pose).save(out / name / f"{pose}.png", optimize=True)
    elif sys.argv[1] == "build":
        global DIZZY, SLEEP
        DIZZY = "--dizzy" in sys.argv
        SLEEP = "--sleep" in sys.argv
        data = b"".join(rgb565(render(sys.argv[2], pose)) for pose in ORDER)
        assert len(data) == 537600
        Path(sys.argv[3]).write_bytes(data)
        print(f"wrote {sys.argv[3]}")


if __name__ == "__main__":
    main()
