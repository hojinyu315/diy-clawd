"""Build diy-clawd state animations from a single character image.

usage: python make_frames.py <source.png> <out_dir>
"""
import math
import os
import sys
from collections import deque

from PIL import Image, ImageDraw, ImageFilter, ImageFont

SRC, OUT = sys.argv[1], sys.argv[2]

OUT_W, OUT_H = 240, 240          # final 2x pixels (CHAR_W/H = 120pt)
SS = 2                           # supersampling factor
CW, CH = OUT_W * SS, OUT_H * SS  # working canvas
FRAME_MS = 25

# ---- source analysis (values for the given 320x320 image) -----------------
EYES = [  # (cx, cy, rx, ry) in source pixels, slightly padded
    (153.0, 165.0, 40.0, 40.0),
    (222.5, 155.0, 36.0, 40.0),
]
BODY_BOTTOM_SRC = 274
BODY_CX_SRC = 162


def load_cutout(path):
    im = Image.open(path).convert("RGB")
    W, H = im.size
    px = im.load()

    def bgish(c):
        return sum(c) > 690 and max(c) - min(c) < 25

    bg = bytearray(W * H)
    q = deque((x, y) for x in range(W) for y in (0, H - 1))
    q.extend((x, y) for y in range(H) for x in (0, W - 1))
    while q:
        x, y = q.popleft()
        i = y * W + x
        if bg[i] or not bgish(px[x, y]):
            continue
        bg[i] = 1
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < W and 0 <= ny < H and not bg[ny * W + nx]:
                q.append((nx, ny))
    mask = Image.frombytes("L", (W, H), bytes(0 if b else 255 for b in bg))
    # soften the jaggy edge and pull it in a hair to kill the white fringe
    mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
    rgba = im.convert("RGBA")
    rgba.putalpha(mask)
    return rgba


def remove_eyes(img):
    """Paint over the eyes with skin color interpolated across each row."""
    out = img.copy()
    px = out.load()
    rows = {}
    for cx, cy, rx, ry in EYES:
        for y in range(int(cy - ry), int(cy + ry) + 1):
            dy = (y - cy) / ry
            if abs(dy) >= 1:
                continue
            half = rx * math.sqrt(1 - dy * dy)
            a, b = int(cx - half) - 2, int(cx + half) + 2
            lo, hi = rows.get(y, (a, b))
            rows[y] = (min(lo, a), max(hi, b))
    for y, (x0, x1) in rows.items():
        if True:
            c0, c1 = px[x0, y], px[x1, y]
            for x in range(x0 + 1, x1):
                t = (x - x0) / (x1 - x0)
                px[x, y] = tuple(round(c0[k] * (1 - t) + c1[k] * t) for k in range(3)) + (255,)
    # blur only the patched area so seams disappear
    patch = Image.new("L", out.size, 0)
    d = ImageDraw.Draw(patch)
    for cx, cy, rx, ry in EYES:
        d.ellipse((cx - rx - 2, cy - ry - 2, cx + rx + 2, cy + ry + 2), fill=255)
    patch = patch.filter(ImageFilter.GaussianBlur(4))
    blurred = out.filter(ImageFilter.GaussianBlur(7))
    blurred.putalpha(img.getchannel("A"))
    return Image.composite(blurred, out, patch)


def draw_closed_eyes(img, style):
    """style: 'sleep' (downward arcs), 'happy' (^ ^), 'blink' (flat line)."""
    out = img.copy()
    d = ImageDraw.Draw(out)
    col = (25, 30, 45, 255)
    w = 7
    for cx, cy, rx, _ in EYES:
        r = rx * 0.75
        if style == "sleep":
            d.arc((cx - r, cy - r * 0.9, cx + r, cy + r * 0.9), 20, 160, fill=col, width=w)
        elif style == "happy":
            d.arc((cx - r, cy - r * 0.5, cx + r, cy + r * 1.3), 200, 340, fill=col, width=w)
        else:
            d.arc((cx - r, cy - r * 0.35, cx + r, cy + r * 0.35), 15, 165, fill=col, width=w)
    return out


# ---- sprite placement ------------------------------------------------------
BODY_W = 150 * SS                     # body width on working canvas
SCALE = BODY_W / (267 - 57)
BASE_Y = CH - 18 * SS                 # where the body's bottom rests
BASE_X = CW // 2


def place(canvas, sprite, dx=0, dy=0, sx=1.0, sy=1.0, angle=0.0):
    """Draw sprite with squash/stretch anchored at bottom center, then rotate."""
    w = round(sprite.width * SCALE * sx)
    h = round(sprite.height * SCALE * sy)
    s = sprite.resize((w, h), Image.LANCZOS)
    ax = BODY_CX_SRC / sprite.width * w
    ay = BODY_BOTTOM_SRC / sprite.height * h
    if angle:
        # rotate around the anchor by padding so anchor is the center
        pad = int(max(w, h) * 1.2)
        big = Image.new("RGBA", (pad * 2, pad * 2), (0, 0, 0, 0))
        big.paste(s, (int(pad - ax), int(pad - ay)), s)
        big = big.rotate(angle, resample=Image.BICUBIC, center=(pad, pad))
        canvas.alpha_composite(big, (int(BASE_X + dx - pad), int(BASE_Y + dy - pad)))
    else:
        canvas.alpha_composite(s, (int(BASE_X + dx - ax), int(BASE_Y + dy - ay)))


def shadow(canvas, lift):
    """Soft ground shadow; shrinks as the character lifts off."""
    k = max(0.45, 1 - lift / (60 * SS))
    w, h = 120 * SS * k, 16 * SS * k
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse(
        (BASE_X - w / 2, BASE_Y - h / 2 + 4 * SS, BASE_X + w / 2, BASE_Y + h / 2 + 4 * SS),
        fill=(20, 40, 80, int(70 * k)),
    )
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(4 * SS)))


def font(size):
    for path, idx in (
        ("/System/Library/Fonts/SFNSRounded.ttf", 0),
        ("/System/Library/Fonts/Avenir Next.ttc", 2),
        ("/System/Library/Fonts/Helvetica.ttc", 1),
    ):
        try:
            return ImageFont.truetype(path, size * SS, index=idx)
        except OSError:
            continue
    return ImageFont.load_default()


def outlined_text(canvas, xy, text, size, fill, angle=0.0, alpha=255):
    f = font(size)
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.text(xy, text, font=f, fill=fill[:3] + (alpha,), anchor="mm",
           stroke_width=4 * SS, stroke_fill=(255, 255, 255, alpha))
    if angle:
        layer = layer.rotate(angle, resample=Image.BICUBIC, center=xy)
    canvas.alpha_composite(layer)


def sparkle(canvas, cx, cy, r, color, alpha=255):
    d = ImageDraw.Draw(canvas)
    pts = []
    for i in range(8):
        a = math.pi / 4 * i - math.pi / 2
        rr = r if i % 2 == 0 else r * 0.32
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=color + (alpha,))


def finalize(canvas):
    small = canvas.convert("RGBa").resize((OUT_W, OUT_H), Image.LANCZOS).convert("RGBA")
    return small


def ease(t):
    return 0.5 - 0.5 * math.cos(2 * math.pi * t)


# ---- states ----------------------------------------------------------------
def gen_idle(spr, n=160):
    for i in range(n):
        t = i / n
        breath = math.sin(2 * math.pi * t * 2)
        dy = -4 * SS * ease(t * 2 % 1)
        c = Image.new("RGBA", (CW, CH))
        shadow(c, -dy)
        # blink around 70% of the loop
        s = spr["blink"] if 0.70 <= t < 0.73 else spr["open"]
        place(c, s, dy=dy, sx=1 + 0.012 * breath, sy=1 - 0.012 * breath)
        yield c


def gen_thinking(spr, n=128):
    for i in range(n):
        t = i / n
        ang = 7 * math.sin(2 * math.pi * t)
        c = Image.new("RGBA", (CW, CH))
        shadow(c, 0)
        place(c, spr["open"], angle=ang, dy=-2 * SS * ease(t * 2 % 1))
        qy = 40 * SS - 6 * SS * math.sin(2 * math.pi * t * 2)
        outlined_text(c, (CW - 42 * SS, qy), "?", 46, (110, 90, 220), angle=-ang * 1.5)
        for k, (ox, oy, r) in enumerate(((-30, 30, 6), (-20, 44, 4))):
            pass
        yield c


EYE_SHAPES = [(153.0, 164.0, 31.0, 32.0), (222.5, 153.5, 27.0, 32.0)]


def look_down(base, eyeless, shift=9, squash=0.9):
    """Move the eyes down a little (and flatten them) so the character looks at its lap."""
    out = eyeless.copy()
    for cx, cy, rx, ry in EYE_SHAPES:
        box = (int(cx - rx), int(cy - ry), int(cx + rx) + 1, int(cy + ry) + 1)
        eye = base.crop(box)
        m = Image.new("L", eye.size, 0)
        ImageDraw.Draw(m).ellipse((0, 0, eye.width - 1, eye.height - 1), fill=255)
        m = m.filter(ImageFilter.GaussianBlur(0.8))
        nh = round(eye.height * squash)
        eye = eye.resize((eye.width, nh), Image.LANCZOS)
        m = m.resize((eye.width, nh), Image.LANCZOS)
        y = box[1] + shift + (box[3] - box[1] - nh) // 2
        # faint contact shadow so the eye sits in the body
        sh = Image.new("RGBA", out.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).ellipse((box[0] - 2, y - 1, box[2] + 2, y + nh + 3), fill=(20, 60, 120, 60))
        out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(3)))
        out.paste(eye, (box[0], y), m)
    return out


def draw_laptop_back(c, t):
    """Laptop seen from behind: we see the lid's back, the screen faces the character."""
    d = ImageDraw.Draw(c)
    cx = BASE_X
    base_y = BASE_Y + 4 * SS          # bottom of the laptop
    lw, lh = 116 * SS, 54 * SS        # lid size
    top = base_y - 8 * SS - lh
    # screen glow spilling up onto the character's face
    glow = Image.new("RGBA", c.size, (0, 0, 0, 0))
    gp = 0.85 + 0.15 * math.sin(2 * math.pi * t * 3)
    ImageDraw.Draw(glow).ellipse((cx - 56 * SS, top - 16 * SS, cx + 56 * SS, top + 14 * SS),
                                 fill=(170, 235, 255, int(80 * gp)))
    c.alpha_composite(glow.filter(ImageFilter.GaussianBlur(8 * SS)))
    # lid back (slightly tilted away -> trapezoid, wider at the top)
    tilt = 5 * SS
    d.polygon([(cx - lw / 2 - tilt, top), (cx + lw / 2 + tilt, top),
               (cx + lw / 2, base_y - 8 * SS), (cx - lw / 2, base_y - 8 * SS)],
              fill=(178, 184, 200, 255))
    # rounded look: lighter inner panel + top highlight
    inset = 4 * SS
    d.polygon([(cx - lw / 2 - tilt + inset, top + inset), (cx + lw / 2 + tilt - inset, top + inset),
               (cx + lw / 2 - inset, base_y - 8 * SS - inset), (cx - lw / 2 + inset, base_y - 8 * SS - inset)],
              fill=(203, 208, 222, 255))
    d.line([(cx - lw / 2 - tilt + 6 * SS, top + 2 * SS), (cx + lw / 2 + tilt - 6 * SS, top + 2 * SS)],
           fill=(240, 243, 250, 255), width=2 * SS)
    # sticker on the lid (a little heart)
    hx, hy, hr = cx, top + lh * 0.45, 9 * SS
    d.ellipse((hx - hr, hy - hr * 0.9, hx, hy + hr * 0.1), fill=(255, 140, 170, 255))
    d.ellipse((hx, hy - hr * 0.9, hx + hr, hy + hr * 0.1), fill=(255, 140, 170, 255))
    d.polygon([(hx - hr * 0.97, hy - hr * 0.25), (hx + hr * 0.97, hy - hr * 0.25), (hx, hy + hr * 1.05)],
              fill=(255, 140, 170, 255))
    # keyboard deck: thin slab in front
    d.rounded_rectangle((cx - lw / 2 - 12 * SS, base_y - 10 * SS, cx + lw / 2 + 12 * SS, base_y),
                        radius=4 * SS, fill=(158, 165, 184, 255))
    d.rounded_rectangle((cx - lw / 2 - 12 * SS, base_y - 10 * SS, cx + lw / 2 + 12 * SS, base_y - 6 * SS),
                        radius=3 * SS, fill=(222, 226, 236, 255))


def gen_working(spr, n=96):
    for i in range(n):
        t = i / n
        nod = abs(math.sin(2 * math.pi * t * 4))       # quick typing bob
        dy = -6 * SS - 3 * SS * nod
        c = Image.new("RGBA", (CW, CH))
        shadow(c, 0)
        place(c, spr["look"], dy=dy, sx=1 + 0.015 * (1 - nod), sy=1 - 0.015 * (1 - nod),
              angle=1.5 * math.sin(2 * math.pi * t * 2))
        draw_laptop_back(c, t)
        yield c


def gen_done(spr, n=96):
    for i in range(n):
        t = i / n
        ph = (t * 2) % 1                      # two hops per loop
        if ph < 0.15:                         # crouch
            k = ph / 0.15
            dy, sx, sy = 0, 1 + 0.08 * k, 1 - 0.08 * k
        elif ph < 0.65:                       # airborne
            k = (ph - 0.15) / 0.5
            dy = -38 * SS * math.sin(math.pi * k)
            sx, sy = 0.96, 1.05
        elif ph < 0.8:                        # land squash
            k = (ph - 0.65) / 0.15
            dy, sx, sy = 0, 1 + 0.08 * math.sin(math.pi * k), 1 - 0.08 * math.sin(math.pi * k)
        else:
            dy, sx, sy = 0, 1, 1
        c = Image.new("RGBA", (CW, CH))
        shadow(c, -dy)
        place(c, spr["happy"], dy=dy, sx=sx, sy=sy)
        for k, (x, y, r, col) in enumerate((
            (36, 60, 14, (255, 205, 60)), (CW / SS - 34, 48, 16, (255, 140, 180)),
            (CW / SS - 50, 130, 10, (120, 210, 255)), (44, 140, 9, (170, 140, 255)),
        )):
            tw = 0.5 + 0.5 * math.sin(2 * math.pi * (t * 3 + k * 0.27))
            sparkle(c, x * SS, y * SS, r * SS * (0.5 + 0.6 * tw), col, int(120 + 135 * tw))
        yield c


def gen_notify(spr, n=96):
    for i in range(n):
        t = i / n
        ph = (t * 2) % 1
        shake = math.sin(2 * math.pi * ph * 6) * (1 - ph / 0.4) if ph < 0.4 else 0
        c = Image.new("RGBA", (CW, CH))
        hop = -10 * SS * math.sin(math.pi * min(ph / 0.25, 1)) if ph < 0.25 else 0
        shadow(c, -hop)
        place(c, spr["open"], dx=4 * SS * shake, dy=hop, angle=4 * shake, sx=0.98, sy=1.03)
        pulse = 1 + 0.12 * math.sin(2 * math.pi * t * 4)
        bx, by, br = CW - 44 * SS, 42 * SS, 22 * SS * pulse
        d = ImageDraw.Draw(c)
        d.ellipse((bx - br - 3 * SS, by - br - 3 * SS, bx + br + 3 * SS, by + br + 3 * SS), fill=(255, 255, 255, 255))
        d.ellipse((bx - br, by - br, bx + br, by + br), fill=(240, 70, 80, 255))
        f = font(int(32 * pulse))
        d.text((bx, by + 1 * SS), "!", font=f, fill=(255, 255, 255, 255), anchor="mm")
        yield c


def gen_sleeping(spr, n=160):
    for i in range(n):
        t = i / n
        breath = math.sin(2 * math.pi * t * 2)
        c = Image.new("RGBA", (CW, CH))
        shadow(c, 0)
        place(c, spr["sleep"], sx=1 + 0.03 * breath, sy=1 - 0.03 * breath, angle=-6)
        for k in range(3):
            p = (t * 2 + k / 3) % 1
            x = CW - 70 * SS + p * 40 * SS + 6 * SS * math.sin(2 * math.pi * p)
            y = 90 * SS - p * 70 * SS
            a = int(255 * min(1, p * 4) * (1 - p))
            outlined_text(c, (x, y), "z", int(20 + 16 * p), (110, 120, 200), alpha=a)
        yield c


def main():
    base = load_cutout(SRC)
    eyeless = remove_eyes(base)
    spr = {
        "open": base,
        "blink": draw_closed_eyes(eyeless, "blink"),
        "happy": draw_closed_eyes(eyeless, "happy"),
        "sleep": draw_closed_eyes(eyeless, "sleep"),
        "look": look_down(base, eyeless),
    }
    gens = {
        "idle": gen_idle, "thinking": gen_thinking, "working": gen_working,
        "done": gen_done, "notify": gen_notify, "sleeping": gen_sleeping,
    }
    only = sys.argv[3].split(",") if len(sys.argv) > 3 else list(gens)
    for name in only:
        d = os.path.join(OUT, name)
        os.makedirs(d, exist_ok=True)
        for f in os.listdir(d):
            if f.endswith(".png"):
                os.remove(os.path.join(d, f))
        for i, frame in enumerate(gens[name](spr)):
            finalize(frame).save(os.path.join(d, f"{i:03d}.png"), optimize=True)
        with open(os.path.join(d, "duration.txt"), "w") as f:
            f.write(str(FRAME_MS))
        print(name, i + 1, "frames")


if __name__ == "__main__":
    main()
