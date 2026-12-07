"""pattern_core.py — SVG shape -> dot-lock layout -> scrypt hash -> image.

Pure logic, no GUI. SVG rendering uses PyQt5.QtSvg (bundled with PyQt5);
image output uses Pillow.
"""
from __future__ import annotations

import hashlib
import io
import secrets
from typing import Optional

from PIL import Image, ImageDraw, ImageFilter, ImageChops

# scrypt params MUST match LiMing patternSession.js scryptSync defaults
SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 64


def _ensure_gui_app():
    from PyQt5.QtGui import QGuiApplication
    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication([])
    return app


def render_svg(svg_path, size=800):
    """Render SVG to (mask, rgba_pillow_image). mask[row][col] = inside shape."""
    from PyQt5.QtCore import QBuffer, QRectF, Qt
    from PyQt5.QtGui import QImage, QPainter
    from PyQt5.QtSvg import QSvgRenderer

    _ensure_gui_app()
    renderer = QSvgRenderer(svg_path)
    if not renderer.isValid():
        raise ValueError("Invalid or unsupported SVG: " + svg_path)

    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()

    img = img.convertToFormat(QImage.Format_ARGB32)
    bpl = img.bytesPerLine()
    buf = img.constBits()
    buf.setsize(bpl * img.height())
    raw = bytes(buf)

    mask = [[False] * size for _ in range(size)]
    for y in range(size):
        off = y * bpl
        row = mask[y]
        for x in range(size):
            if raw[off + x * 4 + 3] > 100:
                row[x] = True

    qbuf = QBuffer()
    qbuf.open(QBuffer.ReadWrite)
    img.save(qbuf, "PNG")
    png_bytes = bytes(qbuf.data())
    qbuf.close()
    pil = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    return mask, pil


def _near_edge(mask, x, y, size, radius):
    """True if any sample at distance `radius` from (x,y) falls outside the shape."""
    import math
    r = max(1, int(radius))
    for ang in range(0, 360, 45):
        nx = x + int(round(r * math.cos(math.radians(ang))))
        ny = y + int(round(r * math.sin(math.radians(ang))))
        if not (0 <= nx < size and 0 <= ny < size) or not mask[ny][nx]:
            return True
    return False


def _inside_with_clearance(mask, x, y, size, r):
    """True if a circle of radius r around (x,y) is fully inside the shape."""
    if r <= 0:
        return True
    import math
    for ang in range(0, 360, 30):
        nx = x + int(round(r * math.cos(math.radians(ang))))
        ny = y + int(round(r * math.sin(math.radians(ang))))
        if not (0 <= nx < size and 0 <= ny < size) or not mask[ny][nx]:
            return False
    return True


def compute_dots(mask, size, gap=80, mode="fill", layout="hex", clearance=0):
    """Place dots on a square or hex (mosaic) grid; keep those fully inside the
    shape with `clearance` px to spare (so dots never touch the edge line).
    gap = pixel spacing between dots. Returns [(x, y, id), ...] row-major."""
    gap = max(16, int(gap))
    clearance = max(0, int(clearance))
    dots = []
    nid = 1
    row = 0
    y = float(gap)
    while y < size:
        if layout == "hex":
            start = gap * 0.5 + (gap * 0.5 if row % 2 == 1 else 0.0)
        else:
            start = float(gap)
        x = start
        while x < size:
            cx, cy = int(round(x)), int(round(y))
            if (0 <= cx < size and 0 <= cy < size and mask[cy][cx]
                    and _inside_with_clearance(mask, cx, cy, size, clearance)):
                if mode != "outline" or _near_edge(mask, cx, cy, size, max(gap * 0.6, clearance + gap * 0.4)):
                    dots.append((cx, cy, nid))
                    nid += 1
            x += gap
        y += gap * (0.866 if layout == "hex" else 1.0)
        row += 1
    return dots


def normalize_pattern(ids):
    """Dedupe preserving order (no grid-skip for arbitrary layouts)."""
    out = []
    for n in ids:
        n = int(n)
        if n not in out:
            out.append(n)
    return out


def pattern_key(ids):
    return "-".join(str(n) for n in normalize_pattern(ids))


def generate_hash(ids, salt=None):
    """Return (salt, hash_hex, salt:hash) compatible with LiMing."""
    if salt is None:
        salt = secrets.token_hex(16)  # 32 hex chars, used as ASCII not hex
    key = pattern_key(ids)
    digest = hashlib.scrypt(
        key.encode("ascii"),
        salt=salt.encode("ascii"),
        n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=SCRYPT_DKLEN,
    ).hex()
    return salt, digest, salt + ":" + digest


def make_outline_image(shape_image, fill=(242, 242, 242, 255), line=(17, 17, 17, 255)):
    """White bg + very light fill + a clean grey outline traced from the SVG alpha."""
    alpha = shape_image.getchannel("A")
    mask_l = alpha.point(lambda v: 255 if v > 100 else 0)
    base = Image.new("RGBA", shape_image.size, (255, 255, 255, 255))
    fill_layer = Image.new("RGBA", shape_image.size, fill)
    base.paste(fill_layer, (0, 0), mask_l)
    inner = mask_l.filter(ImageFilter.MinFilter(3))
    outer = mask_l.filter(ImageFilter.MaxFilter(3))
    boundary = ImageChops.add(ImageChops.subtract(mask_l, inner),
                              ImageChops.subtract(outer, mask_l))
    edge_layer = Image.new("RGBA", shape_image.size, (0, 0, 0, 0))
    edge_layer.paste(line, (0, 0), boundary)
    return Image.alpha_composite(base, edge_layer)


def draw_pattern_image(base_image, dots, pattern_ids, dot_size=14,
                       show_numbers=True, show_pattern=True):
    """Draw dots + the drawn pattern on top of a prepared base image."""
    img = base_image.copy()
    d = ImageDraw.Draw(img)
    pos = {pid: (x, y) for (x, y, pid) in dots}

    if show_pattern and len(pattern_ids) >= 2:
        pts = [pos[p] for p in pattern_ids if p in pos]
        if len(pts) >= 2:
            d.line(pts, fill=(0, 0, 0, 255), width=max(2, dot_size // 6), joint="curve")

    for (x, y, pid) in dots:
        active = pid in pattern_ids
        r = dot_size
        d.ellipse([x - r, y - r, x + r, y + r],
                  fill=(0, 0, 0, 255) if active else (255, 255, 255, 255),
                  outline=(0, 0, 0, 255), width=2)
        if active:
            d.ellipse([x - r // 2, y - r // 2, x + r // 2, y + r // 2],
                      fill=(255, 255, 255, 255))
        if show_numbers:
            d.text((x + r + 2, y - r - 2), str(pid), fill=(0, 0, 0, 255))

    return img


def export_pdf(image, pattern_ids, full_hash, dot_count, out_path, shape_label="custom shape"):
    """Save a one-page PDF: the pattern image + sequence + hash."""
    import datetime
    img = image.convert("RGB")
    page = Image.new("RGB", (img.width + 120, img.height + 220), (255, 255, 255))
    page.paste(img, (60, 140))
    d = ImageDraw.Draw(page)
    d.text((60, 40), "Pattern Lock — " + shape_label, fill=(0, 0, 0, 255))
    d.text((60, 70), "Dots: " + str(dot_count) + "   " + datetime.date.today().isoformat(), fill=(0, 0, 0, 255))
    d.text((60, 100), "Pattern: " + "-".join(str(n) for n in normalize_pattern(pattern_ids)), fill=(0, 0, 0, 255))
    y = img.height + 160
    d.text((60, y), "PATTERN_HASH =", fill=(0, 0, 0, 255))
    # wrap the long hash
    import textwrap
    for line in textwrap.wrap(full_hash, 64):
        y += 22
        d.text((60, y), line, fill=(0, 0, 0, 255))
    page.save(out_path, "PDF", resolution=150.0)
    return out_path




def shape_layer_png(shape_image, size=480, fill=(242, 242, 242, 255), line=(17, 17, 17, 255)):
    """Clean silhouette PNG bytes: transparent bg + light fill + dark outline."""
    import io
    alpha = shape_image.getchannel("A").resize((size, size), Image.LANCZOS)
    mask = alpha.point(lambda v: 255 if v > 100 else 0)
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fillimg = Image.new("RGBA", (size, size), fill)
    layer.paste(fillimg, (0, 0), mask)
    inner = mask.filter(ImageFilter.MinFilter(3))
    outer = mask.filter(ImageFilter.MaxFilter(3))
    boundary = ImageChops.add(ImageChops.subtract(mask, inner), ImageChops.subtract(outer, mask))
    ol = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ol.paste(line, (0, 0), boundary)
    out = Image.alpha_composite(layer, ol)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()
