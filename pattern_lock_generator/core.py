"""card_gen.py — render the bilingual 'pattern lock password' card (PNG/PDF).

Layout mirrors the reference: header, dot-grid icon, big title, subtitle, the
shape with the drawn path (arrows + START/END), a black banner, footer stats
and the PATTERN_HASH.
"""
import datetime
import math
import os

from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops

W, H = 1240, 1754          # A4 @ 150 dpi
MARGIN = 70
INK = (10, 10, 10, 255)
WHITE = (255, 255, 255, 255)
GREY = (120, 120, 120, 255)
FILL = (245, 245, 245, 255)


def _truetype(candidates, size):
    for p in candidates:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _f_latin_bold(size):
    return _truetype([r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\Arial Bold.ttf"], size)


def _f_cjk_bold(size):
    return _truetype([r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc"], size)


def _f_mixed(size):
    # Microsoft YaHei carries Latin + CJK so mixed strings render cleanly.
    return _truetype([r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\arial.ttf"], size)


def _f_mono(size):
    return _truetype([r"C:\Windows\Fonts\consola.ttf", r"C:\Windows\Fonts\cour.ttf"], size)


def _shape_layer(shape_image, size):
    """Light fill + dark outline of the SVG shape, resized to size x size."""
    alpha = shape_image.getchannel("A").resize((size, size), Image.LANCZOS)
    mask = alpha.point(lambda v: 255 if v > 100 else 0)
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fill = Image.new("RGBA", (size, size), FILL)
    layer.paste(fill, (0, 0), mask)
    inner = mask.filter(ImageFilter.MinFilter(3))
    outer = mask.filter(ImageFilter.MaxFilter(3))
    boundary = ImageChops.add(ImageChops.subtract(mask, inner), ImageChops.subtract(outer, mask))
    ol = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ol.paste((20, 20, 20, 255), (0, 0), boundary)
    return Image.alpha_composite(layer, ol)


def _draw_lock(d, x, y, s):
    bw = s * 0.9
    bh = s * 0.7
    d.rounded_rectangle([x, y + s * 0.35, x + bw, y + s * 0.35 + bh], radius=3, outline=INK, width=3)
    d.arc([x + s * 0.18, y, x + bw - s * 0.18, y + s * 0.72], start=180, end=360, fill=INK, width=3)


def _pill(draw, cx, cy, text, font):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pw, ph = tw + 26, th + 14
    draw.rounded_rectangle([cx - pw / 2, cy - ph / 2, cx + pw / 2, cy + ph / 2],
                           radius=ph / 2, fill=INK)
    draw.text((cx, cy - 1), text, font=font, fill=WHITE, anchor="mm")


def render_card(shape_image, dots, pattern_ids, full_hash, source_size=800,
                shape_label="custom shape", issued=None,
                point_radius=12, line_width=2, path_width=4, active_radius=6):
    """Return a PIL RGB image of the password card."""
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)

    # ---- outer border frame (double line) --------------------------------
    d.rectangle([30, 30, W - 30, H - 30], outline=INK, width=4)
    d.rectangle([40, 40, W - 40, H - 40], outline=(180, 180, 180), width=1)

    # ---- header ---------------------------------------------------------
    f_head = _f_mixed(22)
    d.line([MARGIN, 112, W - MARGIN, 112], fill=INK, width=2)
    _draw_lock(d, MARGIN, 46, 26)
    d.text((MARGIN + 40, 62), "SECURE ACCESS · 安全访问", font=f_head, fill=INK, anchor="lm")
    d.text((W - MARGIN, 62), "PATTERN AUTHENTICATION · 图案验证", font=f_head, fill=INK, anchor="rm")

    # ---- icon (circle with 3x3 dots) ------------------------------------
    icx, icy, ir = W // 2, 178, 44
    d.ellipse([icx - ir, icy - ir, icx + ir, icy + ir], outline=INK, width=3)
    for r in range(3):
        for c in range(3):
            dx = icx - 16 + c * 16
            dy = icy - 16 + r * 16
            d.ellipse([dx - 3, dy - 3, dx + 3, dy + 3], fill=INK)

    # ---- title ----------------------------------------------------------
    d.text((W / 2, 290), "YOUR PATTERN LOCK PASSWORD", font=_f_latin_bold(62), fill=INK, anchor="mm")
    d.text((W / 2, 370), "您的图案锁密码", font=_f_cjk_bold(54), fill=INK, anchor="mm")
    d.line([W / 2 - 55, 420, W / 2 + 55, 420], fill=INK, width=3)
    d.text((W / 2, 462), "Keep this pattern private. Do not share it with anyone.",
           font=_f_mixed(22), fill=(60, 60, 60), anchor="mm")

    # ---- shape + dots + path -------------------------------------------
    area = 690
    ratio = area / 320.0
    sx = (W - area) // 2
    sy = 510
    scale = area / float(source_size)
    layer_img = _shape_layer(shape_image, area)
    img.paste(layer_img, (sx, sy), layer_img)
    pos = {pid: (sx + x * scale, sy + y * scale) for (x, y, pid) in dots}
    selected = []
    for n in pattern_ids:
        n = int(n)
        if n not in selected:
            selected.append(n)

    # path line + arrows
    if len(selected) >= 2:
        pts = [pos[p] for p in selected if p in pos]
        for i in range(len(pts) - 1):
            p1, p2 = pts[i], pts[i + 1]
            _pw = max(2, int(round(path_width * ratio)))
            d.line([p1, p2], fill=INK, width=_pw)
            seg = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if seg < max(30, point_radius * ratio * 2.6):
                continue
            _asz = max(6, int(round(path_width * ratio * 1.5)))
            ang = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
            mx = p1[0] + (p2[0] - p1[0]) * 0.55
            my = p1[1] + (p2[1] - p1[1]) * 0.55
            for da in (math.radians(150), math.radians(-150)):
                d.line([(mx, my), (mx + _asz * math.cos(ang + da), my + _asz * math.sin(ang + da))],
                       fill=INK, width=_pw)

    # dots (same proportion as the lock: pointRadius in 320 space)
    _R = point_radius * ratio
    _sw = max(1, int(round(line_width * ratio)))
    _inner = max(1, active_radius * ratio)
    for (x, y, pid) in dots:
        cx, cy = pos[pid]
        on_path = pid in selected
        if on_path:
            d.ellipse([cx - _R, cy - _R, cx + _R, cy + _R], fill=INK, outline=INK, width=_sw)
            d.ellipse([cx - _inner, cy - _inner, cx + _inner, cy + _inner], fill=WHITE)
        else:
            d.ellipse([cx - _R, cy - _R, cx + _R, cy + _R], fill=WHITE, outline=INK, width=_sw)

    # START / END pills
    if selected:
        f_pill = _f_latin_bold(18)
        first = pos.get(selected[0])
        last = pos.get(selected[-1])
        if first:
            _pill(d, first[0] - 52, first[1] - 26, "START", f_pill)
        if last:
            _pill(d, last[0] + 40, last[1] + 26, "END", f_pill)

    # ---- banner ---------------------------------------------------------
    by = 1236
    d.rectangle([MARGIN, by, W - MARGIN, by + 104], fill=INK)
    d.text((W / 2, by + 34), "JUST DRAW THE FULL PATH FROM TOP TO BOTTOM TO UNLOCK",
           font=_f_latin_bold(25), fill=WHITE, anchor="mm")
    d.text((W / 2, by + 76), "只需从上到下绘制完整路径即可解锁", font=_f_cjk_bold(24), fill=WHITE, anchor="mm")

    # ---- footer stats ---------------------------------------------------
    fy = 1358
    d.line([MARGIN, fy, W - MARGIN, fy], fill=INK, width=2)
    if issued is None:
        issued = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    seq = "-".join(str(n) for n in selected)
    f_lab = _f_mixed(16)
    f_val = _f_latin_bold(22)
    c1, c2, c3 = MARGIN, MARGIN + 340, MARGIN + 680
    d.text((c1, fy + 18), "DOTS · 节点数", font=f_lab, fill=GREY)
    d.text((c1, fy + 42), str(len(dots)), font=f_val, fill=INK)
    d.text((c2, fy + 18), "PATH · 路径长度", font=f_lab, fill=GREY)
    d.text((c2, fy + 42), str(len(selected)), font=f_val, fill=INK)
    d.text((c3, fy + 18), "ISSUED · 签发日期", font=f_lab, fill=GREY)
    d.text((c3, fy + 42), issued, font=f_val, fill=INK)

    sy = fy + 96
    d.text((MARGIN, sy), "SEQUENCE · 序列", font=f_lab, fill=GREY)
    _f_seq = _f_latin_bold(19)
    _maxw = W - 2 * MARGIN
    _cur = ""
    _yy = sy + 26
    for _tok in seq.split("-"):
        _t = (_cur + "-" + _tok) if _cur else _tok
        if d.textlength(_t, font=_f_seq) > _maxw and _cur:
            d.text((MARGIN, _yy), _cur, font=_f_seq, fill=INK)
            _yy += 26
            _cur = _tok
        else:
            _cur = _t
    if _cur:
        d.text((MARGIN, _yy), _cur, font=_f_seq, fill=INK)
    _yy += 30

    # ---- hash -----------------------------------------------------------
    d.line([MARGIN, _yy, W - MARGIN, _yy], fill=(200, 200, 200), width=1)
    d.text((MARGIN, _yy + 14), "PATTERN_HASH", font=_f_mixed(16), fill=GREY)
    f_hash = _f_mono(17)
    hy = _yy + 38
    for i in range(0, len(full_hash), 96):
        d.text((MARGIN, hy), full_hash[i:i + 96], font=f_hash, fill=(40, 40, 40))
        hy += 22

    return img


def export_card_pdf(img, out_path):
    img.save(out_path, "PDF", resolution=150.0)
    return out_path
