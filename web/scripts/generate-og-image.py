"""
Generates the link-preview image (public/og-image.png, 1200x630) and the iOS
home-screen icon (public/apple-touch-icon.png, 180x180) from the app's own
brand: Geist (the app's font, read straight from node_modules), the
blue-to-purple gradient and the plane glyph from public/favicon.svg.

Both outputs are committed - this script exists so they can be regenerated
when the branding changes, not as part of the build.

    pip install pillow numpy fonttools brotli
    python web/scripts/generate-og-image.py

(fonttools + brotli are only needed to read Geist's .woff2 and pin a weight.)
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import numpy as np
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.svgLib.path import parse_path
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
from PIL import Image, ImageDraw, ImageFilter, ImageFont

WEB = Path(__file__).resolve().parent.parent
FONT_DIR = WEB / "node_modules" / "@fontsource-variable" / "geist" / "files"
PUBLIC = WEB / "public"

BRAND_FROM = (0x00, 0xA6, 0xF4)
BRAND_TO = (0x98, 0x10, 0xFA)
BG = (10, 10, 10)
CARD = (23, 23, 23)
BORDER = (46, 46, 46)
FG = (250, 250, 250)
MUTED = (163, 163, 163)

W, H = 1200, 630
SS = 2  # draw at 2x, then downsample: smooth edges without per-shape antialiasing code


# --- fonts ---------------------------------------------------------------------------


_font_cache: dict[tuple, ImageFont.FreeTypeFont] = {}


def font(weight: int, size: int, subset: str = "latin") -> ImageFont.FreeTypeFont:
    """Geist (variable) pinned to one weight. `subset="latin-ext"` is where the
    rupee sign lives."""
    key = (weight, size, subset)
    if key not in _font_cache:
        variable = TTFont(FONT_DIR / f"geist-{subset}-wght-normal.woff2")
        static = instancer.instantiateVariableFont(variable, {"wght": weight})
        buf = io.BytesIO()
        static.save(buf)
        buf.seek(0)
        _font_cache[key] = ImageFont.truetype(buf, size * SS)
    return _font_cache[key]


# --- drawing helpers (all coordinates in 1x units; scaled by SS inside) --------------------


def gradient(size: tuple[int, int], c0=BRAND_FROM, c1=BRAND_TO) -> Image.Image:
    """Diagonal (top-left to bottom-right) gradient, like `bg-gradient-to-br`."""
    w, h = size
    ys, xs = np.mgrid[0:h, 0:w]
    t = ((xs / max(w - 1, 1)) + (ys / max(h - 1, 1))) / 2
    out = np.zeros((h, w, 3), dtype=np.float32)
    for i in range(3):
        out[..., i] = c0[i] + (c1[i] - c0[i]) * t
    return Image.fromarray(out.astype(np.uint8), "RGB")


def rounded_mask(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def paste_gradient_rrect(img: Image.Image, box: tuple[int, int, int, int], radius: int) -> None:
    x0, y0, x1, y1 = (v * SS for v in box)
    size = (x1 - x0, y1 - y0)
    img.paste(gradient(size), (x0, y0), rounded_mask(size, radius * SS))


def text(img, xy, s, fnt, fill, anchor="la"):
    ImageDraw.Draw(img).text((xy[0] * SS, xy[1] * SS), s, font=fnt, fill=fill, anchor=anchor)


def gradient_text(img, xy, s, fnt):
    """Text filled with the brand gradient (the hero's 'FlyScout' treatment)."""
    draw_mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(draw_mask).text((xy[0] * SS, xy[1] * SS), s, font=fnt, fill=255, anchor="la")
    bbox = draw_mask.getbbox()
    if not bbox:
        return
    fill = gradient((bbox[2] - bbox[0], bbox[3] - bbox[1]))
    img.paste(fill, (bbox[0], bbox[1]), draw_mask.crop(bbox))


# --- the plane glyph, straight from favicon.svg ---------------------------------------------


def plane_outlines() -> list[list[tuple[float, float]]]:
    """The favicon's Lucide plane path, flattened to polylines in its own
    24x24 space (curves sampled), each subpath closed."""
    svg = (PUBLIC / "favicon.svg").read_text(encoding="utf-8")
    d = re.search(r'\bd="([^"]+)"', svg).group(1)
    pen = DecomposingRecordingPen({})
    parse_path(d, pen)

    outlines, current, last = [], [], (0.0, 0.0)
    for op, args in pen.value:
        if op == "moveTo":
            current, last = [args[0]], args[0]
        elif op == "lineTo":
            current.append(args[0])
            last = args[0]
        elif op == "curveTo":
            p0, (p1, p2, p3) = last, args
            for i in range(1, 17):
                t = i / 16
                a, b, c, e = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t**2, t**3
                current.append((a * p0[0] + b * p1[0] + c * p2[0] + e * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + e * p3[1]))
            last = p3
        elif op in ("closePath", "endPath") and current:
            outlines.append(current + [current[0]])
            current = []
    if current:
        outlines.append(current)
    return outlines


def draw_plane(img: Image.Image, center: tuple[float, float], badge: float) -> None:
    """The badge glyph: rotated -45deg and scaled .95 inside a 32-unit badge,
    exactly as favicon.svg / BrandLogo.tsx place it. `badge` is the badge's
    size in 1x pixels; (cx, cy) its centre."""
    k = badge / 32 * SS
    cx, cy = center[0] * SS, center[1] * SS
    c, s = np.cos(np.radians(-45)), np.sin(np.radians(-45))
    draw = ImageDraw.Draw(img)
    stroke = max(2, round(2 * 0.95 * k))
    for outline in plane_outlines():
        pts = []
        for x, y in outline:
            x, y = (x - 12) * 0.95, (y - 12) * 0.95  # scale(.95) about the glyph's own centre
            rx, ry = x * c - y * s, x * s + y * c  # rotate(-45)
            pts.append((cx + rx * k, cy + ry * k))
        draw.line(pts, fill=(255, 255, 255), width=stroke, joint="curve")
        for px, py in pts[:: max(1, len(pts) // 40)]:  # round the joins
            draw.ellipse((px - stroke / 2, py - stroke / 2, px + stroke / 2, py + stroke / 2), fill=(255, 255, 255))


def brand_badge(img, x, y, size):
    paste_gradient_rrect(img, (x, y, x + size, y + size), round(size * 0.25))
    draw_plane(img, (x + size / 2, y + size / 2), size)


# --- the preview image ----------------------------------------------------------------------


def glow(img, center, radius, color, alpha):
    """A soft colored glow, for depth behind the content."""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    cx, cy, r = center[0] * SS, center[1] * SS, radius * SS
    ImageDraw.Draw(layer).ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*color, alpha))
    layer = layer.filter(ImageFilter.GaussianBlur(r * 0.55))
    img.alpha_composite(layer)


def pill(img, xy, label, fg, bg, border, fnt):
    x, y = xy
    w = ImageDraw.Draw(img).textlength(label, font=fnt) / SS
    box = (x, y, x + w + 34, y + 38)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([v * SS for v in box], radius=19 * SS, fill=bg, outline=border, width=SS)
    text(img, (x + 17, y + 19), label, fnt, fg, anchor="lm")
    return box[2]


def make_og() -> Image.Image:
    img = Image.new("RGBA", (W * SS, H * SS), (*BG, 255))
    glow(img, (130, 70), 330, BRAND_FROM, 105)
    glow(img, (1120, 600), 380, BRAND_TO, 120)

    # --- left column
    brand_badge(img, 72, 64, 68)
    text(img, (158, 98), "FlyScout", font(700, 40), FG, anchor="lm")

    headline = font(800, 78)
    text(img, (72, 200), "Find, compare,", headline, FG)
    gradient_text(img, (72, 286), "fly cheaper.", headline)

    sub = font(400, 31)
    text(img, (72, 424), "Your AI flight search copilot - live prices", sub, MUTED)
    text(img, (72, 466), "from every seller, in one chat.", sub, MUTED)

    # --- right: a flight card, like the one in the landing page's chat mockup
    cx0, cy0, cx1, cy1 = 726, 132, 1128, 498
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([(cx0) * SS, (cy0 + 14) * SS, cx1 * SS, (cy1 + 14) * SS], radius=30 * SS, fill=(0, 0, 0, 170))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(26 * SS)))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([cx0 * SS, cy0 * SS, cx1 * SS, cy1 * SS], radius=30 * SS, fill=CARD, outline=BORDER, width=2 * SS)

    badge_font = font(600, 19)
    end = pill(img, (cx0 + 30, cy0 + 30), "Cheapest", (52, 211, 153), (16, 56, 44), (28, 94, 72), badge_font)
    pill(img, (end + 10, cy0 + 30), "Fastest", (251, 191, 36), (60, 45, 12), (104, 78, 20), badge_font)

    d.ellipse([(cx0 + 32) * SS, (cy0 + 100) * SS, (cx0 + 50) * SS, (cy0 + 118) * SS], fill=(168, 85, 247))
    text(img, (cx0 + 66, cy0 + 99), "IndiGo", font(600, 27), FG, anchor="lm")
    text(img, (cx0 + 66, cy0 + 126), "6E 611", font(400, 20), MUTED, anchor="lm")

    # times: 18:30 DEL ---> 20:45 BOM
    t_font, c_font = font(700, 42), font(600, 20)
    text(img, (cx0 + 32, cy0 + 176), "18:30", t_font, FG, anchor="lm")
    text(img, (cx0 + 32, cy0 + 214), "DEL", c_font, MUTED, anchor="lm")
    text(img, (cx1 - 32, cy0 + 176), "20:45", t_font, FG, anchor="rm")
    text(img, (cx1 - 32, cy0 + 214), "BOM", c_font, MUTED, anchor="rm")
    ax0, ax1, ay = (cx0 + 168) * SS, (cx1 - 168) * SS, (cy0 + 176) * SS
    d.line([ax0, ay, ax1, ay], fill=(115, 115, 115), width=3 * SS)
    d.line([ax1 - 14 * SS, ay - 11 * SS, ax1, ay, ax1 - 14 * SS, ay + 11 * SS], fill=(115, 115, 115), width=3 * SS, joint="curve")
    text(img, ((cx0 + cx1) / 2, cy0 + 205), "2h 15m  -  Nonstop", font(500, 17), MUTED, anchor="mm")

    d.line([(cx0 + 30) * SS, (cy0 + 244) * SS, (cx1 - 30) * SS, (cy0 + 244) * SS], fill=BORDER, width=2 * SS)

    # price + Select
    ru = font(700, 46, "latin-ext")
    text(img, (cx0 + 32, cy0 + 285), "₹", ru, FG, anchor="lm")
    rw = ImageDraw.Draw(img).textlength("₹", font=ru) / SS
    text(img, (cx0 + 32 + rw + 2, cy0 + 285), "9,850", font(700, 46), FG, anchor="lm")
    text(img, (cx0 + 32, cy0 + 318), "round trip", font(400, 18), MUTED, anchor="lm")
    paste_gradient_rrect(img, (cx1 - 32 - 132, cy0 + 262, cx1 - 32, cy0 + 312), 14)
    text(img, (cx1 - 32 - 66, cy0 + 287), "Select", font(600, 23), (255, 255, 255), anchor="mm")

    return img.convert("RGB").resize((W, H), Image.LANCZOS)


def make_touch_icon() -> Image.Image:
    size = 180
    img = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 255))
    img.paste(gradient((size * SS, size * SS)), (0, 0))  # full-bleed: iOS applies its own rounded corners
    draw_plane(img, (size / 2, size / 2), size * 0.62)
    return img.convert("RGB").resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    og = make_og()
    og.save(PUBLIC / "og-image.png", optimize=True)
    make_touch_icon().save(PUBLIC / "apple-touch-icon.png", optimize=True)
    for name in ("og-image.png", "apple-touch-icon.png"):
        p = PUBLIC / name
        with Image.open(p) as im:
            print(f"{name}: {im.size[0]}x{im.size[1]}, {p.stat().st_size / 1024:.0f} KB")
