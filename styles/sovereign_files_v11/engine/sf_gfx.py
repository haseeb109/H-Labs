"""Sovereign Files v11 - graphics (PIL) and the pack's own sounds (ffmpeg-made, so no file is shared with another pack).

Every picture uses the Sovereign Files palette and fonts from pack.json only."""
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080


def rgb(h, a=255):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


class Gfx:
    def __init__(self, pack, pack_dir, out_dir):
        self.p = pack
        self.dir = Path(pack_dir)
        self.out = Path(out_dir)
        self.out.mkdir(parents=True, exist_ok=True)
        pal = pack["palette"]
        self.navy, self.gold, self.white, self.red = rgb(pal["navy"]), rgb(pal["gold"]), rgb(pal["white"]), rgb(pal["red"])
        self.f_label = str(self.dir / pack["fonts"]["label"])
        self.f_cap = str(self.dir / pack["fonts"]["caption"])

    def font(self, size, label=True):
        return ImageFont.truetype(self.f_label if label else self.f_cap, size)

    @staticmethod
    def _fit(draw, text, font_fn, size, max_w):
        while size > 20:
            f = font_fn(size)
            if draw.textlength(text, font=f) <= max_w:
                return f
            size -= 2
        return font_fn(size)

    # ---------------------------------------------------------------- full-screen cards
    def chapter_card(self, label, name):
        """2.5 s card: navy, gold date line (Month Year), white place line. label = 'March 2024, Bexar County'."""
        date, _, place = label.partition(",")
        im = Image.new("RGBA", (W, H), self.navy)
        d = ImageDraw.Draw(im)
        fd = self._fit(d, date.strip().upper(), lambda s: self.font(s), 150, W - 300)
        fp = self._fit(d, place.strip().upper(), lambda s: self.font(s), 72, W - 300)
        d.text((W / 2, H / 2 - 40), date.strip().upper(), font=fd, fill=self.gold, anchor="ms")
        d.rectangle([W / 2 - 160, H / 2 - 10, W / 2 + 160, H / 2 - 4], fill=self.gold)
        d.text((W / 2, H / 2 + 80), place.strip().upper(), font=fp, fill=self.white, anchor="ms")
        p = self.out / name
        im.convert("RGB").save(p)
        return p

    def end_screen(self, name):
        """Navy, two video slots (gold frames, YouTube puts the videos there), subscribe button, the channel name."""
        im = Image.new("RGBA", (W, H), self.navy)
        d = ImageDraw.Draw(im)
        f = self.font(64)
        d.text((W / 2, 150), self.p["logo_text"], font=f, fill=self.gold, anchor="ms")
        slot_w, slot_h = 720, 405
        for x in (150, W - 150 - slot_w):
            d.rectangle([x, 300, x + slot_w, 300 + slot_h], outline=self.gold, width=5)
        d.text((W / 2, 300 + slot_h + 120), "WATCH NEXT", font=self.font(54), fill=self.white, anchor="ms")
        bx, by, bw, bh = W / 2 - 190, 860, 380, 100
        d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=14, fill=self.white)
        d.text((W / 2, by + bh / 2), "SUBSCRIBE", font=self.font(58), fill=self.navy, anchor="mm")
        p = self.out / name
        im.convert("RGB").save(p)
        return p

    def logo_frame(self, name):
        im = Image.new("RGBA", (W, H), self.navy)
        d = ImageDraw.Draw(im)
        f = self._fit(d, self.p["logo_text"], lambda s: self.font(s), 190, W - 260)
        d.text((W / 2, H / 2 + 60), self.p["logo_text"], font=f, fill=self.gold, anchor="ms")
        d.rectangle([W / 2 - 420, H / 2 + 100, W / 2 + 420, H / 2 + 106], fill=self.gold)
        p = self.out / name
        im.convert("RGB").save(p)
        return p

    # ---------------------------------------------------------------- overlays (RGBA, placed by the renderer)
    def lower_third(self, text, name, kind="label"):
        """Navy bar, gold edge, white text. kind 'charge': 'Charge, statute' -> two lines (statute smaller, gold)."""
        main, sub = text, ""
        if kind == "charge" and "," in text:
            main, sub = text.split(",", 1)
        main, sub = main.strip().upper(), sub.strip()
        tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        fm = self._fit(tmp, main, lambda s: self.font(s), 56, 1250)
        fs = self.font(34, label=False)
        tw = max(tmp.textlength(main, font=fm), tmp.textlength(sub, font=fs) if sub else 0)
        bw, bh = int(tw + 90), (150 if sub else 104)
        im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, bw, bh], fill=rgb(self.p["palette"]["navy"], 238))
        d.rectangle([0, 0, 10, bh], fill=self.gold)
        d.rectangle([0, bh - 5, bw, bh], fill=self.gold)
        d.text((40, 22), main, font=fm, fill=self.white)
        if sub:
            d.text((40, 92), sub, font=fs, fill=self.gold)
        p = self.out / name
        im.save(p)
        return p, bw, bh

    def speaker_tag(self, who, name):
        f = self.font(46)
        tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        tw = int(tmp.textlength(who.upper(), font=f))
        im = Image.new("RGBA", (tw + 60, 84), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, tw + 60, 84], fill=rgb(self.p["palette"]["navy"], 200))
        d.rectangle([0, 78, tw + 60, 84], fill=self.gold)
        d.text((30, 14), who.upper(), font=f, fill=self.gold)
        p = self.out / name
        im.save(p)
        return p

    def sentence_text(self, text, name):
        """Red centre text for the sentence freeze (dark halo so it reads on any frame)."""
        txt = text.strip().upper()
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        f = self._fit(d, txt, lambda s: self.font(s), 170, W - 200)
        halo = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        hd = ImageDraw.Draw(halo)
        hd.text((W / 2, H / 2), txt, font=f, fill=(0, 0, 0, 230), anchor="mm", stroke_width=14, stroke_fill=(0, 0, 0, 230))
        halo = halo.filter(ImageFilter.GaussianBlur(8))
        im.alpha_composite(halo)
        d.text((W / 2, H / 2), txt, font=f, fill=self.red, anchor="mm", stroke_width=3, stroke_fill=self.white)
        p = self.out / name
        im.save(p)
        return p


def make_sounds(out_dir):
    """The pack's own whoosh (logo sting) and low hit (sentence). Made with ffmpeg from noise / sine, so they are ours."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    wh, hit = out / "sf_whoosh.wav", out / "sf_hit.wav"
    if not wh.exists():
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=1.2:c=pink:a=0.6",
                        "-af", "highpass=f=300,lowpass=f=3500,afade=t=in:st=0:d=0.55,afade=t=out:st=0.6:d=0.6,"
                        "aecho=0.6:0.4:60:0.25,volume=0.8", "-ar", "48000", "-ac", "2", str(wh)], check=True)
    if not hit.exists():
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=48:d=1.4", "-f", "lavfi",
                        "-i", "anoisesrc=d=1.4:c=brown:a=0.5", "-filter_complex",
                        "[0]volume=2.2[s];[1]lowpass=f=160[n];[s][n]amix=2:normalize=0,afade=t=out:st=0.05:d=1.3,"
                        "alimiter=limit=0.9", "-ar", "48000", "-ac", "2", str(hit)], check=True)
    return wh, hit
