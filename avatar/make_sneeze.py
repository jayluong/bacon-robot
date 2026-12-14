"""Scrunched-shut eyes for a sneeze, as an overlay over the everyday face.

The robot has no "eyes closed" command (blinks are its own), so the sneeze in
brain/acts.py puts this overlay over the idle face: the same background and
glasses as the face set, with the eyes squeezed into > < marks. Only the
lens areas are drawn; the rest of the overlay is clear, so the mouth (moved
by set_mouth_sequence) still shows.

Run: python avatar/make_sneeze.py [face set ...]   (default: bacon)
Writes avatar/overlays/sneeze_<set>.overlay and sneeze_preview.png.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

import make_sets as ms
from make_wardrobe import overlay_bytes

OUT = Path(__file__).parent / "overlays"


def scrunched(name: str) -> Image.Image:
    """The overlay as an RGBA picture, 320 x 240."""
    st = ms.SETS[name]
    W, H, S = ms.W, ms.H, ms.S
    im = Image.new("RGB", (W * S, H * S), st["bg"])
    d = ImageDraw.Draw(im)
    if st.get("pre"):
        st["pre"](im, d, st, "")
    ey = st["eye_y"]
    centres = [(160 + sx * st["gap"], ey) for sx in (-1, 1)]
    glasses = st.get("glasses", {})
    if glasses.get("tint"):
        ms.draw_glasses(d, st, centres)
    ink, lw = st.get("eye"), st["line"] * S
    for (cx, cy), sx in zip(centres, (-1, 1)):
        w, h = st["r"] * 0.9, st["r"] * 0.6
        tip = cx - sx * w * 0.55          # each mark points at the nose: > on his right eye (screen left), < on the other
        back = cx + sx * w * 0.75
        d.line([v * S for pt in ((back, cy - h), (tip, cy), (back, cy + h)) for v in pt], fill=ink, width=lw,
               joint="curve")
    if glasses and not glasses.get("tint"):
        ms.draw_glasses(d, st, centres)
    im = im.resize((W, H), Image.LANCZOS).convert("RGBA")
    # Clear everywhere except round patches over the lenses.
    mask = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(mask)
    rr = max(st["r"] + 8, glasses.get("w", 0) // 2 + glasses.get("width", 0) + 4)
    for cx, cy in centres:
        md.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=255)
    im.putalpha(mask)
    return im


def main(names) -> None:
    OUT.mkdir(exist_ok=True)
    previews = []
    for name in names:
        pic = scrunched(name)
        (OUT / f"sneeze_{name}.overlay").write_bytes(overlay_bytes(pic))
        face = ms.render(name, "idle").resize((320, 240)).convert("RGBA")
        face.alpha_composite(pic)
        previews.append(face)
        print(f"wrote overlays/sneeze_{name}.overlay")
    sheet = Image.new("RGB", (320 * len(previews), 240))
    for i, face in enumerate(previews):
        sheet.paste(face.convert("RGB"), (320 * i, 0))
    sheet.save(Path(__file__).parent / "sneeze_preview.png")


if __name__ == "__main__":
    main(sys.argv[1:] or ["bacon"])
