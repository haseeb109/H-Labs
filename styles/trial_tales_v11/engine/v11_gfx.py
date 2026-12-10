"""Trial Tales v11 graphics (PIL, no browser): callout / context boxes, case card, logo wipe frames, end screen,
highlight ring, watermark, thumbnail text + pointer. 1920x1080 canvas; text in Anton caps, white with ONE yellow word,
black box at 70 %. Everything is a transparent PNG cut to its own size (the renderer places it)."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
PACK = HERE.parent
FONT = PACK / "hf" / "fonts" / "Anton-Regular.ttf"
WHITE = (255, 255, 255, 255)
YELLOW = (255, 212, 0, 255)
GOLD = (201, 162, 39, 255)
RED = (225, 6, 0, 255)
_F = {}


def hex_rgba(h, a=255):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


def font(px):
    px = int(px)
    if px not in _F:
        try:
            _F[px] = ImageFont.truetype(str(FONT), px)
        except OSError:                      # the pack's font is missing: any bold font, never a crash
            from ucf import cards
            _F[px] = cards.font(px, True)
    return _F[px]


def _words_w(d, words, f, space):
    return sum(d.textlength(w, font=f) for w in words) + space * (len(words) - 1)


def text_box(text, accent, out, scale=1.0, look=None):
    """One line of caps text in a black 70 % box; `accent` (one word) in yellow. -> (path, w, h)."""
    lk = look or {}
    pad = int(lk.get("padding_px", 18) * scale)
    box_a = int(255 * float(lk.get("opacity", 0.70)))
    col = hex_rgba(lk.get("color", "#FFFFFF"))
    acc_col = hex_rgba(lk.get("accent_color", "#FFD400"))
    words = (text or "").upper().split()
    acc = (accent or "").upper().strip(".,!?\"'")
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    px = int(92 * scale)                     # Anton caps at 92 px -> ~66 px tall letters = 6 % of 1080
    while px > 56 * scale:
        f = font(px)
        sp = probe.textlength(" ", font=f)
        if _words_w(probe, words, f, sp) + 2 * pad <= 1760 * scale:
            break
        px -= 4
    f = font(px)
    sp = probe.textlength(" ", font=f)
    tw = int(_words_w(probe, words, f, sp))
    asc, desc = f.getmetrics()
    th = asc + int(desc * 0.3)
    W, H = tw + 2 * pad, th + 2 * pad
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W - 1, H - 1], fill=(0, 0, 0, box_a))
    x = pad
    done = False
    for w in words:
        c = acc_col if (not done and w.strip(".,!?\"'") == acc) else col
        done = done or c == acc_col
        d.text((x, pad - int(desc * 0.15)), w, font=f, fill=c)
        x += d.textlength(w, font=f) + sp
    im.save(out)
    return Path(out), W, H


def case_card(lines, logo, out):
    """Three lines CHARGE · MAX SENTENCE · HEARING TYPE: dark box, gold top border, logo top-left of the card. Full canvas PNG."""
    im = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x0, y0, x1 = 260, 300, 1660
    rows = [(str(t or "").upper(), px, colr) for t, px, colr in
            ((lines[0], 70, WHITE), (lines[1], 58, WHITE), (lines[2], 52, GOLD))]
    fitted = []
    for t, px, colr in rows:
        while px > 30 and d.textlength(t, font=font(px)) > (x1 - x0 - 120):
            px -= 2
        fitted.append((t, px, colr))
    hh = 150 + sum(int(px * 1.35) for _t, px, _c in fitted) + 40
    y1 = y0 + hh
    d.rectangle([x0, y0, x1, y1], fill=(12, 12, 14, 235))
    d.rectangle([x0, y0, x1, y0 + 8], fill=GOLD)
    if logo and Path(logo).exists():
        lg = Image.open(logo).convert("RGBA")
        lh = 84
        lg = lg.resize((max(1, int(lg.width * lh / lg.height)), lh), Image.LANCZOS)
        im.alpha_composite(lg, (x0 + 40, y0 + 34))
    y = y0 + 150
    for t, px, colr in fitted:
        d.text((x0 + 60, y), t, font=font(px), fill=colr)
        y += int(px * 1.35)
    im.save(out)
    return Path(out)


def watermark(logo, out, width_ratio=0.08, opacity=0.70, corner="top_right"):
    """Channel logo, 8 % of the frame width, 70 % opacity, top-right. Full canvas PNG."""
    im = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    if logo and Path(logo).exists():
        lg = Image.open(logo).convert("RGBA")
        w = int(1920 * float(width_ratio))
        lg = lg.resize((w, max(1, int(lg.height * w / lg.width))), Image.LANCZOS)
        a = lg.getchannel("A").point(lambda v: int(v * float(opacity)))
        lg.putalpha(a)
        x = 1920 - w - 36 if "right" in corner else 36
        y = 32 if "top" in corner else 1080 - lg.height - 32
        im.alpha_composite(lg, (x, y))
    im.save(out)
    return Path(out)


def ring(w, h, out, colour="#E10600", stroke=8):
    """Red ellipse around a face box (w x h px)."""
    m = stroke * 2
    im = Image.new("RGBA", (int(w) + 2 * m, int(h) + 2 * m), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse([m // 2, m // 2, im.width - m // 2, im.height - m // 2], outline=hex_rgba(colour), width=stroke)
    im.save(out)
    return Path(out)


def kicker(text, out, x=80, y=880):
    """Small gold label (explainer segments: WHAT YOU NEED TO KNOW), bottom-left. Full canvas PNG."""
    f = font(46)
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    w = int(probe.textlength(text.upper(), font=f)) + 56
    im = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle([x, y, x + w - 1, y + 83], fill=(0, 0, 0, 178))
    d.rectangle([x, y, x + 8, y + 83], fill=GOLD)
    d.text((x + 32, y + 12), text.upper(), font=f, fill=GOLD)
    im.save(out)
    return Path(out)


def end_screen(logo, out, label="WATCH THIS NEXT"):
    """20 s end-screen background: room for YouTube's 'next video' and 'subscribe' elements (added in YouTube Studio)."""
    im = Image.new("RGBA", (1920, 1080), (10, 14, 26, 255))
    d = ImageDraw.Draw(im)
    for i in range(540):                     # soft top-down navy gradient
        c = int(10 + 18 * i / 540)
        d.line([(0, i), (1920, i)], fill=(c // 2, c // 2 + 4, c + 14, 255))
    if logo and Path(logo).exists():
        lg = Image.open(logo).convert("RGBA")
        lw = 360
        lg = lg.resize((lw, max(1, int(lg.height * lw / lg.width))), Image.LANCZOS)
        im.alpha_composite(lg, ((1920 - lw) // 2, 70))
    d.text((140, 300), label.upper(), font=font(64), fill=GOLD)
    d.rectangle([140, 400, 140 + 1040, 400 + 585], outline=(255, 255, 255, 150), width=4)       # next-video element area
    d.ellipse([1380, 470, 1380 + 380, 470 + 380], outline=(255, 255, 255, 150), width=4)        # subscribe element area
    d.text((1400, 880), "SUBSCRIBE", font=font(56), fill=WHITE)
    im.save(out)
    return Path(out)


def wipe_panel(logo, out):
    """The logo on a gold bar - the 2 s wipe between cases slides this across the frame."""
    im = Image.new("RGBA", (1920, 1080), (8, 10, 18, 255))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 520, 1920, 560], fill=GOLD)
    if logo and Path(logo).exists():
        lg = Image.open(logo).convert("RGBA")
        lw = 460
        lg = lg.resize((lw, max(1, int(lg.height * lw / lg.width))), Image.LANCZOS)
        im.alpha_composite(lg, ((1920 - lw) // 2, (1080 - lg.height) // 2))
    im.save(out)
    return Path(out)


# ------------------------------------------------------------------------------------------------ thumbnail
def grade(im):
    """Real frame only: contrast, clarity, warm skin, slightly darker background (no AI, the face is never changed)."""
    from PIL import ImageEnhance
    im = im.convert("RGB")
    im = ImageEnhance.Contrast(im).enhance(1.16)
    im = im.filter(ImageFilter.UnsharpMask(radius=2.2, percent=90, threshold=2))
    r, g, b = im.split()
    r = r.point(lambda v: min(255, int(v * 1.04)))
    b = b.point(lambda v: int(v * 0.95))
    im = Image.merge("RGB", (r, g, b))
    W, H = im.size
    vig = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vig).ellipse([-W * 0.15, -H * 0.25, W * 1.15, H * 1.25], fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(W // 10))
    dark = ImageEnhance.Brightness(im).enhance(0.62)
    return Image.composite(im, dark, vig)


def thumb_text(im, text, gold, face_box=None, outline=8):
    """3-4 words, one line, Anton caps, white + one yellow word, 8 px black outline, top area, never over the face.
    -> (image, text box)."""
    d = ImageDraw.Draw(im)
    W, H = im.size
    words = (text or "").upper().split()
    g = (gold or "").upper().strip(".,!?\"'")
    px = 150
    while px > 60:
        f = font(px)
        sp = d.textlength(" ", font=f)
        tw = _words_w(d, words, f, sp)
        if tw <= W - 90:
            break
        px -= 6
    f = font(px)
    sp = d.textlength(" ", font=f)
    tw = int(_words_w(d, words, f, sp))
    asc, desc = f.getmetrics()
    x = (W - tw) // 2
    y = 28
    if face_box:                                         # keep it off the face: shrink, then move to the free side
        fx0, fy0, fx1, fy1 = face_box
        while px > 60 and y + asc > fy0 and x < fx1 and x + tw > fx0:
            px -= 8
            f = font(px)
            sp = d.textlength(" ", font=f)
            tw = int(_words_w(d, words, f, sp))
            asc, desc = f.getmetrics()
            x = 40 if (fx0 + fx1) / 2 > W / 2 else W - tw - 40
    xx = x
    done = False
    for w in words:
        c = YELLOW if (not done and w.strip(".,!?\"'") == g) else WHITE
        done = done or c == YELLOW
        d.text((xx, y), w, font=f, fill=c, stroke_width=outline, stroke_fill=(0, 0, 0, 255))
        xx += d.textlength(w, font=f) + sp
    return im, (x, y, x + tw, y + asc + desc)


def pointer(im, face_box, kind="arrow", text_box=None):
    """Red arrow toward the face (from the text side) or a red circle around it."""
    d = ImageDraw.Draw(im)
    fx0, fy0, fx1, fy1 = face_box
    if kind == "circle":
        m = 18
        d.ellipse([fx0 - m, fy0 - m, fx1 + m, fy1 + m], outline=RED[:3], width=12)
        return im
    W, H = im.size
    tx = (fx0 - 210) if fx0 > W * 0.35 else (fx1 + 210)
    ty = min(H - 80, max(80, (fy0 + fy1) / 2 + 120))
    hx = fx0 - 14 if tx < fx0 else fx1 + 14
    hy = (fy0 + fy1) / 2
    d.line([(tx, ty), (hx, hy)], fill=RED[:3], width=22)
    import math
    ang = math.atan2(hy - ty, hx - tx)
    L_, A_ = 64, 0.55
    p1 = (hx - L_ * math.cos(ang - A_), hy - L_ * math.sin(ang - A_))
    p2 = (hx - L_ * math.cos(ang + A_), hy - L_ * math.sin(ang + A_))
    d.polygon([(hx + 6 * math.cos(ang), hy + 6 * math.sin(ang)), p1, p2], fill=RED[:3])
    return im
