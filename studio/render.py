"""Vertical video renderer: code-drawn graphics plus openly licensed photos. No stills, trailers or broadcast footage.

Text stays clear of the bottom ~420 px and the right ~130 px, where Shorts and TikTok draw their own buttons.
"""
from __future__ import annotations

import functools
import math
import random
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import config, media
from .facts import numbers

W, H, FPS = 1080, 1920, 30
INK, DIM = (246, 247, 250), (176, 186, 204)
BASES = {"circuit": ((8, 14, 28), (18, 42, 78)), "stadium": ((24, 11, 6), (86, 36, 14)), "cinema": ((4, 18, 20), (8, 62, 56))}


def rgb(h: str) -> tuple[int, int, int]:
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def lerp(a, b, t):
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))


# ---------------------------------------------------------------- fonts
@functools.lru_cache(maxsize=1)
def font_path() -> tuple[str, bool]:
    """(path, is_variable). Noto Sans SC is OFL-licensed; Microsoft YaHei is avoided because commercial use needs a licence."""
    win = Path("C:/Windows/Fonts")
    for p, var in [(config.ROOT / "assets" / "NotoSansSC-VF.ttf", True), (win / "NotoSansSC-VF.ttf", True),
                   (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"), False),
                   (Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc"), False)]:
        if p.exists():
            return str(p), var
    raise RuntimeError("没有找到 Noto Sans SC 字体，请运行 python install.py")


@functools.lru_cache(maxsize=128)
def font(size: int, weight: int = 900) -> ImageFont.FreeTypeFont:
    p, var = font_path()
    f = ImageFont.truetype(p, size)
    if var:
        f.set_variation_by_axes([weight])
    return f


def wrap(text: str, f, width: int) -> list[str]:
    """Wraps CJK by character but keeps Latin words and numbers whole. Two-line text breaks at punctuation when it can."""
    if width < f.getlength(text) <= width * 1.9:
        cuts = [m.end() for m in re.finditer(r"[，。！？；：、]", text) if m.end() < len(text)]
        cuts = [k for k in cuts if text[:k].count("《") == text[:k].count("》")]
        cuts += [m.start() for m in re.finditer("《", text) if m.start() > 2]  # a title starts the second line rather than being split
        fit = [k for k in cuts if max(f.getlength(text[:k].rstrip("，、；：")), f.getlength(text[k:])) <= width]
        if fit:
            k = min(fit, key=lambda k: abs(f.getlength(text[:k]) - f.getlength(text[k:])))
            return [text[:k].strip().rstrip('，、；：'), text[k:].strip()]
    lines, cur = [], ""
    for tok in re.findall(r"[A-Za-z0-9.,%$\-+'/]+|\s+|.", text):
        if cur and f.getlength(cur + tok) > width and not re.match(r"[，。！？；：、）》”%]", tok):
            lines.append(cur.strip())
            cur = tok.lstrip()
        else:
            cur += tok
    lines = [x for x in lines + [cur.strip()] if x]
    if len(lines) == 2 and f.getlength(lines[1]) < f.getlength(lines[0]) * .45:  # avoid a one-character last line
        cuts = [m.end() for m in re.finditer(r"[A-Za-z0-9.,%$\-+'/]+|\s+|.", text)][:-1]
        even = [(k, abs(f.getlength(text[:k]) - f.getlength(text[k:]))) for k in cuts
                if max(f.getlength(text[:k]), f.getlength(text[k:])) <= width and not re.match(r"[，。！？；：、）》”%]", text[k:])]
        if even:
            k = min(even, key=lambda x: x[1])[0]
            return [text[:k].strip().rstrip("，、；："), text[k:].strip()]
    return lines


def size_of(f) -> int:
    return f.size


def text_img(text: str, size: int, color=INK, weight=900, width: int | None = None, align="center", stroke=0,
             accent=None, marks: tuple[str, ...] = (), spacing=1.22) -> Image.Image:
    """Text as an RGBA sprite. Substrings in `marks` are drawn in the accent colour."""
    f = font(size, weight)
    lines = wrap(text, f, width) if width else [text]
    lh, pad = int(size * spacing), stroke + 6
    w = max(int(f.getlength(x)) for x in lines) + pad * 2
    im = Image.new("RGBA", (w, lh * len(lines) + pad * 2 + int(size * .1)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, line in enumerate(lines):
        lw = f.getlength(line)
        x = pad if align == "left" else (w - lw) / 2
        y = pad + i * lh - size * .07
        hot = [False] * len(line)
        for m in marks:
            for k in re.finditer(re.escape(m), line) if m else ():
                hot[k.start():k.end()] = [True] * (k.end() - k.start())
        if stroke:
            d.text((x, y), line, font=f, fill=(6, 8, 14), stroke_width=stroke, stroke_fill=(6, 8, 14, 235))
        j = 0
        while j < len(line):  # draw in runs so kerning and colour stay aligned
            k = j
            while k < len(line) and hot[k] == hot[j]:
                k += 1
            d.text((x + f.getlength(line[:j]), y), line[j:k], font=f, fill=accent if hot[j] and accent else color)
            j = k
    return im


# ---------------------------------------------------------------- icons (drawn at 2x, then reduced)
@functools.lru_cache(maxsize=64)
def icon(name: str, size: int, color: tuple, bg: tuple) -> Image.Image:
    S = 512
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c, b, lw = color + (255,), bg + (255,), 26

    def line(*pts, w=lw):
        d.line(pts, fill=c, width=w, joint="curve")
        for x, y in (pts[0], pts[-1]):
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=c)

    def ring(x, y, r, w=lw):
        d.ellipse((x - r, y - r, x + r, y + r), outline=c, width=w)

    def poly(cx, cy, r1, r2, n, rot=-90):
        return [(cx + (r1 if i % 2 == 0 else r2) * math.cos(math.radians(rot + 180 * i / n)),
                 cy + (r1 if i % 2 == 0 else r2) * math.sin(math.radians(rot + 180 * i / n))) for i in range(2 * n)]

    if name == "chip":
        for k in range(4):
            p = 166 + k * 60
            for seg in (((p, 60), (p, 120)), ((p, 392), (p, 452)), ((60, p), (120, p)), ((392, p), (452, p))):
                line(*seg, w=20)
        d.rounded_rectangle((116, 116, 396, 396), 36, outline=c, width=lw)
        d.rounded_rectangle((192, 192, 320, 320), 18, fill=c)
    elif name in ("shield", "lock"):
        if name == "shield":
            d.polygon([(256, 48), (430, 112), (430, 262), (380, 372), (256, 466), (132, 372), (82, 262), (82, 112)], fill=c)
            d.line([(172, 256), (236, 322), (350, 196)], fill=b, width=40, joint="curve")
        else:
            d.arc((152, 60, 360, 300), 180, 360, fill=c, width=38)
            line((171, 176), (171, 240), w=38)
            line((341, 176), (341, 240), w=38)
            d.rounded_rectangle((96, 226, 416, 460), 40, fill=c)
            d.ellipse((222, 294, 290, 362), fill=b)
            d.rounded_rectangle((242, 338, 270, 408), 10, fill=b)
    elif name == "globe":
        ring(256, 256, 196)
        d.ellipse((168, 60, 344, 452), outline=c, width=20)
        for y in (170, 256, 342):
            half = math.sqrt(196 ** 2 - (y - 256) ** 2)
            line((256 - half, y), (256 + half, y), w=18)
    elif name == "robot":
        line((256, 60), (256, 130), w=20)
        d.ellipse((228, 36, 284, 92), fill=c)
        d.rounded_rectangle((90, 130, 422, 400), 56, fill=c)
        for x in (190, 322):
            d.ellipse((x - 38, 212, x + 38, 288), fill=b)
        d.rounded_rectangle((186, 324, 326, 350), 12, fill=b)
        for x in (44, 440):
            d.rounded_rectangle((x, 216, x + 28, 316), 14, fill=c)
    elif name == "code":
        line((176, 136), (60, 256), (176, 376), w=40)
        line((336, 136), (452, 256), (336, 376), w=40)
        line((296, 96), (216, 416), w=34)
    elif name == "trophy":
        d.arc((52, 96, 212, 266), 60, 300, fill=c, width=28)
        d.arc((300, 96, 460, 266), 240, 120, fill=c, width=28)
        d.pieslice((126, -90, 386, 330), 0, 180, fill=c)
        d.rectangle((126, 72, 386, 122), fill=c)
        d.rectangle((234, 310, 278, 400), fill=c)
        d.rounded_rectangle((156, 392, 356, 452), 18, fill=c)
        d.polygon(poly(256, 196, 62, 26, 5), fill=b)
    elif name == "ball":
        d.ellipse((56, 56, 456, 456), fill=c)
        for box, a0, a1 in (((-190, 40, 200, 472), -62, 62), ((312, 40, 702, 472), 118, 242)):
            d.arc(box, a0, a1, fill=b, width=20)
        d.line((56, 256, 456, 256), fill=b, width=20)
        d.line((256, 56, 256, 456), fill=b, width=20)
    elif name == "football":
        d.pieslice((-10, 120, 522, 652), 208, 332, fill=c)
        d.pieslice((-10, -140, 522, 392), 28, 152, fill=c)
        d.line((166, 256, 346, 256), fill=b, width=18)
        for x in (196, 236, 276, 316):
            d.line((x, 228, x, 284), fill=b, width=16)
        im = im.rotate(35, resample=Image.BICUBIC, center=(256, 256))
    elif name == "stadium":
        d.ellipse((40, 130, 472, 400), outline=c, width=30)
        d.ellipse((130, 200, 382, 330), fill=c)
        d.line((256, 200, 256, 330), fill=b, width=12)
        for x in (90, 422):
            line((x, 170), (x, 70), w=18)
            d.rounded_rectangle((x - 46, 40, x + 46, 84), 10, fill=c)
    elif name == "whistle":
        d.ellipse((60, 170, 320, 430), fill=c)
        d.rounded_rectangle((180, 170, 460, 270), 22, fill=c)
        d.ellipse((136, 246, 244, 354), fill=b)
        for x0, x1 in ((230, 210), (300, 300), (370, 390)):
            line((x0, 130), (x1, 70), w=20)
    elif name == "film":
        d.rounded_rectangle((56, 190, 456, 450), 28, fill=c)
        d.polygon([(56, 176), (446, 76), (462, 136), (72, 236)], fill=c)
        for k in range(4):
            x = 104 + k * 96
            d.polygon([(x, 164), (x + 40, 154), (x + 22, 212), (x - 18, 222)], fill=b)
        d.polygon([(218, 262), (218, 392), (328, 327)], fill=b)
    elif name == "ticket":
        d.rounded_rectangle((50, 140, 462, 372), 30, fill=c)
        for x in (50, 462):
            d.ellipse((x - 40, 216, x + 40, 296), fill=(0, 0, 0, 0))
        for y in range(164, 360, 42):
            d.rounded_rectangle((330, y, 344, y + 22), 6, fill=b)
        d.polygon(poly(196, 256, 72, 30, 5), fill=b)
    elif name == "star":
        d.polygon(poly(256, 270, 220, 92, 5), fill=c)
    elif name == "music":
        line((190, 380), (190, 116), w=30)
        line((400, 330), (400, 70), w=30)
        d.polygon([(176, 100), (414, 54), (414, 128), (176, 174)], fill=c)
        d.ellipse((92, 326, 206, 430), fill=c)
        d.ellipse((302, 276, 416, 380), fill=c)
    elif name == "chart":
        for x, y in ((84, 330), (196, 246), (308, 176)):
            d.rounded_rectangle((x, y, x + 76, 440), 14, fill=c)
        line((90, 240), (220, 140), (300, 100), (430, 60), w=22)
        d.polygon([(456, 40), (436, 116), (388, 56)], fill=c)
    elif name == "clock":
        ring(256, 256, 196, 34)
        line((256, 256), (256, 136), w=30)
        line((256, 256), (340, 306), w=30)
    elif name == "people":
        for x, r, y in ((136, 56, 190), (376, 56, 190), (256, 72, 160)):
            d.ellipse((x - r - 14, y - r - 14, x + r + 14, y + r + 14), fill=(0, 0, 0, 0))
            d.ellipse((x - r, y - r, x + r, y + r), fill=c)
            d.pieslice((x - r * 1.7, y + r * 1.2, x + r * 1.7, y + r * 5.4), 180, 360, fill=c)
    elif name == "bolt":
        d.polygon([(300, 30), (96, 290), (236, 290), (196, 482), (416, 206), (270, 206)], fill=c)
    elif name == "heart":
        d.ellipse((60, 90, 272, 302), fill=c)
        d.ellipse((240, 90, 452, 302), fill=c)
        d.polygon([(82, 256), (430, 256), (256, 460)], fill=c)
    else:  # question
        d.text((256, 236), "?", font=font(500), fill=c, anchor="mm")
    return im.resize((size, size), Image.LANCZOS)


# ---------------------------------------------------------------- backgrounds
@functools.lru_cache(maxsize=4)
def backdrop(theme: str, accent: tuple) -> tuple[Image.Image, Image.Image, int]:
    """(base, moving pattern, pattern period in px). The pattern tiles vertically so it can scroll forever."""
    lo, hi = BASES[theme]
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    glow = np.exp(-(((x - W * .5) / 620) ** 2 + ((y - 720) / 640) ** 2))[..., None]
    base = np.array(lo, np.float32) + (np.array(hi, np.float32) - np.array(lo, np.float32)) * glow
    base *= (1 - .35 * (np.abs(y - H / 2) / (H / 2)) ** 2)[..., None]
    base_im = Image.fromarray(base.clip(0, 255).astype(np.uint8))
    P, rnd = 960, random.Random(7)
    tile = Image.new("RGBA", (W, P), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)

    def both(fn):  # draw across the seam
        for o in (-P, 0, P):
            fn(o)
    if theme == "circuit":
        for _ in range(26):
            x0, y0 = rnd.randrange(0, W, 60), rnd.randrange(0, P, 60)
            dx, l1, l2 = rnd.choice((-1, 1)), rnd.randrange(60, 260, 60), rnd.randrange(120, 420, 60)
            a = rnd.randrange(26, 62)

            def f(o, x0=x0, y0=y0, dx=dx, l1=l1, l2=l2, a=a):
                pts = [(x0, y0 + o), (x0, y0 + l2 + o), (x0 + dx * l1, y0 + l2 + l1 + o)]
                d.line(pts, fill=accent + (a,), width=3)
                for px, py in (pts[0], pts[-1]):
                    d.ellipse((px - 8, py - 8, px + 8, py + 8), outline=accent + (a + 40,), width=3)
            both(f)
    elif theme == "stadium":
        for k in range(-4, 6):
            def f(o, k=k):
                x0 = k * 240
                d.polygon([(x0, P + o), (x0 + 110, P + o), (x0 + 110 + 480, o), (x0 + 480, o)], fill=accent + (18,))
            both(f)
        for yy in range(0, P, 120):
            d.line((0, yy, 46, yy), fill=(255, 255, 255, 60), width=6)
            d.line((W - 46, yy, W, yy), fill=(255, 255, 255, 60), width=6)
            for q in range(1, 5):
                d.line((0, yy + q * 24, 22, yy + q * 24), fill=(255, 255, 255, 34), width=4)
                d.line((W - 22, yy + q * 24, W, yy + q * 24), fill=(255, 255, 255, 34), width=4)
    else:
        for x0 in (0, W - 54):
            d.rectangle((x0, 0, x0 + 54, P), fill=(0, 0, 0, 120))
            for yy in range(20, P, 80):
                d.rounded_rectangle((x0 + 13, yy, x0 + 41, yy + 42), 8, fill=(255, 255, 255, 46))
        for _ in range(16):
            cx, cy, r, a = rnd.randrange(80, W - 80), rnd.randrange(0, P), rnd.randrange(20, 90), rnd.randrange(12, 34)
            both(lambda o, cx=cx, cy=cy, r=r, a=a: d.ellipse((cx - r, cy - r + o, cx + r, cy + r + o), fill=accent + (a,)))
        tile = tile.filter(ImageFilter.GaussianBlur(1.2))
    long = Image.new("RGBA", (W, H + P), (0, 0, 0, 0))
    for o in range(0, H + P, P):
        long.paste(tile, (0, o))
    return base_im, long, P


# ---------------------------------------------------------------- motion helpers
def ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def place(im: Image.Image, spr: Image.Image, cx: float, cy: float, scale=1.0, alpha=1.0, anchor="mm") -> None:
    if alpha <= 0.01 or scale <= 0.01:
        return
    if abs(scale - 1) > .004:
        spr = spr.resize((max(1, int(spr.width * scale)), max(1, int(spr.height * scale))), Image.BILINEAR)
    x = cx - spr.width / 2 if anchor[0] == "m" else cx
    y = cy - spr.height / 2 if anchor[1] == "m" else cy
    mask = spr.getchannel("A")
    if alpha < .995:
        mask = mask.point(lambda v, a=alpha: int(v * a))
    im.paste(spr, (int(x), int(y)), mask)


def slam(t: float, at: float, dur=.17) -> tuple[float, float]:
    """(scale, alpha): the word drops from large to exact size and stops hard."""
    if t < at:
        return 1, 0
    p = min(1, (t - at) / dur)
    return 1 + 1.1 * (1 - p) ** 2, min(1, p * 2.2)


def shake(t: float, hits: list[float]) -> tuple[int, int]:
    for h in hits:
        k = t - h
        if 0 <= k < .16:
            a = 11 * (1 - k / .16)
            return int(a * math.sin(k * 170)), int(a * math.cos(k * 140))
    return 0, 0


def numeric(s: str) -> tuple[str, float, int, str] | None:
    m = re.match(r"^([^\d]*)(\d[\d,]*(?:\.\d+)?)(.*)$", s)
    if not m:
        return None
    n = m[2].replace(",", "")
    return m[1], float(n), len(n.split(".")[1]) if "." in n else 0, m[3]


# ---------------------------------------------------------------- one scene
class Scene:
    """Pre-renders sprites once; draw(t) only composites them."""

    def __init__(self, spec: dict):
        self.s, self.a = spec, tuple(spec["accent"])
        self.base, self.pattern, self.period = backdrop(spec["theme"], self.a)
        self.bg = lerp(BASES[spec["theme"]][0], BASES[spec["theme"]][1], .35)
        self.v, self.hit = dict(spec["visual"]), spec["hits"]
        if self.v["type"] in ("photo", "point"):
            self.v["type"] = "photo" if spec.get("photo") else "point"
        self.marks = tuple(x for x in [spec["headline"], *re.findall(r"\d[\d,.]*\s?[%万亿]*", spec["narration"])] if x)
        self.caps = [(a, b, text_img(c, 66, width=880, stroke=9, accent=lerp(self.a, (255, 255, 255), .28), marks=self.marks))
                     for a, b, c in spec["captions"]]
        self.header = self._header()
        self.kind = kind = self.v["type"]
        self.diagram = kind in SPORTS
        self.foot = text_img(spec["source_line"], 26, lerp(self.bg, (255, 255, 255), .62), 500, width=840, align="left") if spec["source_line"] else None
        self.icon = icon(spec["icon"], 380 if kind in ("hook", "outro") else 230, self.a, self.bg)
        size = 150 if len(spec["headline"]) <= 5 else 118 if len(spec["headline"]) <= 8 else 96
        self.head = text_img(spec["headline"], size, width=920, spacing=1.16, stroke=4)
        self.headsmall = text_img(spec["headline"], 104 if len(spec["headline"]) <= 7 else 84, width=640 if kind == "point" else 920, spacing=1.16, stroke=3)
        getattr(self, "_prep_play" if self.diagram else f"_prep_{kind}", lambda: None)()

    def _header(self) -> Image.Image:
        s = self.s
        im = Image.new("RGBA", (W, 260), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse((60, 128, 148, 216), fill=self.a)
        g = text_img(s["creator"][-1], 50)
        im.alpha_composite(g, (104 - g.width // 2, 172 - g.height // 2))
        im.alpha_composite(text_img(s["creator"], 40, weight=800), (164, 118))
        im.alpha_composite(text_img(s["tagline"], 28, DIM, 500), (164, 168))
        tag = text_img("AI 生成内容", 26, INK, 600)
        x1 = W - 60
        d.rounded_rectangle((x1 - tag.width - 24, 146, x1, 198), 26, outline=(255, 255, 255, 120), width=2)
        im.alpha_composite(tag, (x1 - tag.width - 12, 172 - tag.height // 2 + 1))
        return im

    def _card(self, w, h, strong=False) -> Image.Image:
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), 30, fill=lerp(self.bg, (255, 255, 255), .09) + (240,),
                            outline=(self.a if strong else (255, 255, 255)) + (255 if strong else 46,), width=4 if strong else 2)
        return im

    # -- preparation per visual type
    def _prep_stat(self):
        self.num = numeric(self.v["value"])
        big = self.v["value"]
        self.size = 300 if len(big) <= 4 else 230 if len(big) <= 6 else 170 if len(big) <= 9 else 126
        self.final = text_img(big, self.size, self.a, stroke=6)
        self.label = text_img(self.v["label"], 60, INK, 700, width=860)

    def _prep_list(self):
        self.cards = []
        for i, it in enumerate(self.v["items"][:4], 1):
            c = self._card(900, 148)
            d = ImageDraw.Draw(c)
            d.ellipse((30, 38, 102, 110), fill=self.a)
            n = text_img(str(i), 44)
            c.alpha_composite(n, (66 - n.width // 2, 74 - n.height // 2))
            lab = text_img(it["label"], 60, weight=800)
            c.alpha_composite(lab, (128, 74 - lab.height // 2))
            if it["value"]:
                val = text_img(it["value"], 44, DIM, 600)
                c.alpha_composite(val, (max(128 + lab.width + 16, 870 - val.width), 76 - val.height // 2))
            self.cards.append(c)

    def _prep_timeline(self):
        self.cards = []
        for it in self.v["items"][:4]:
            c = self._card(790, 150)
            c.alpha_composite(text_img(it["label"], 40, lerp(self.a, (255, 255, 255), .25), 800), (28, 8))
            c.alpha_composite(text_img(it["value"], 54, weight=800), (28, 60))
            self.cards.append(c)

    def _unit(self, im, t):
        """What the bars measure, for example "% of weekend sales". A bar without a unit says nothing."""
        if self.v["label"].strip():
            place(im, text_img(self.v["label"], 44, DIM, 700, width=900), 540, 482, alpha=ease((t - self.hit[0] - .1) / .3))

    def _prep_compare(self):
        a, b = self.v["items"][:2]
        na, nb = numeric(a["value"]), numeric(b["value"])
        va, vb = (numbers(x["value"]) or [0] for x in (a, b))
        same_unit = na and nb and re.sub(r"[万亿千百]", "", na[3]) == re.sub(r"[万亿千百]", "", nb[3])
        self.bars = (va[0], vb[0]) if same_unit and va[0] and vb[0] else None  # bars only when lengths can be honest
        self.sides = [(text_img(x["label"], 54, weight=800, width=420), text_img(x["value"], min(92, 410 // max(1, len(x["value"]))) if len(x["value"]) <= 6 else 62,
                       col, width=420, stroke=3)) for x, col in ((a, DIM), (b, self.a))]

    def _prep_point(self):
        self.quote = text_img(self.v["label"] or self.v["value"] or self.s["headline"], 74, INK, 700, width=840, align="left", spacing=1.36)

    def _prep_outro(self):
        self.sig = text_img(self.s["signature"], 58, INK, 700, width=880)
        self.ask = text_img("评论区说说你的看法", 44, INK, 700)

    # -- frame
    def draw(self, t: float) -> Image.Image:
        s, g = self.s, s_time(self.s, t)
        im = self.base.copy()
        speed = {"circuit": 40, "stadium": 90, "cinema": 60}[s["theme"]]
        off = int(g * speed) % self.period
        pat = self.pattern.crop((0, off, W, off + H))
        im.paste(pat, (0, 0), pat.getchannel("A"))
        d = ImageDraw.Draw(im)
        dx, dy = shake(t, self.hit)
        getattr(self, "_draw_play" if self.diagram else f"_draw_{self.kind}")(im, d, t, dx, dy)
        im.paste(self.header, (0, 0), self.header.getchannel("A"))
        n, gap = s["count"], 10
        seg = (W - 120 - gap * (n - 1)) / n
        for i in range(n):
            x = 60 + i * (seg + gap)
            d.rounded_rectangle((x, 92, x + seg, 100), 4, fill=lerp(self.bg, (255, 255, 255), .25))
            p = 1 if i < s["index"] else min(1, t / s["duration"]) if i == s["index"] else 0
            if p > .02:
                d.rounded_rectangle((x, 92, x + seg * p, 100), 4, fill=INK)
        for a, b, spr in self.caps:
            if a - .03 <= t < b + .04:
                k = ease((t - a + .03) / .12)
                place(im, spr, 500, 1318 + 18 * (1 - k), alpha=k)
                break
        if self.foot:
            im.paste(self.foot, (54, 1440), self.foot.getchannel("A"))
        if t < .2 and s["index"]:  # wipe between scenes
            p = ease(t / .2)
            x0 = -500 + p * (W + 900)
            d.polygon([(x0, 0), (x0 + 260 * (1 - p) + 30, 0), (x0 - 300 + 260 * (1 - p) + 30, H), (x0 - 300, H)], fill=self.a)
        return im

    def _head(self, im, t, y, dx, dy):
        sc, al = slam(t, self.hit[0] - .17)
        place(im, self.headsmall, 540 + dx, y + dy, sc, al)

    def _prep_hook(self):
        self.shot = Photo(self.s["photo"], (W, 1240), self.bg, fade=True) if self.s.get("photo") else None

    def _draw_hook(self, im, d, t, dx, dy):
        k = ease(t / .35)
        if self.shot:
            self.shot.paste(im, 0, 0, t / self.s["duration"])
        else:
            place(im, self.icon, 540, 590 + 14 * math.sin(t * 2.4), .6 + .4 * k, k)
        sc, al = slam(t, self.hit[0] - .17)
        place(im, self.head, 540 + dx, 970 + dy, sc, al)
        if t > self.hit[0]:
            w = 460 * ease((t - self.hit[0]) / .3)
            y = 990 + self.head.height / 2
            d.rounded_rectangle((540 - w / 2, y, 540 + w / 2, y + 12), 6, fill=self.a)

    def _draw_stat(self, im, d, t, dx, dy):
        self._head(im, t, 420, dx, dy)
        at = self.hit[-1]
        if self.num and t < at:
            pre, val, dec, suf = self.num
            p = ease((t - (at - .8)) / .8)
            if p > 0:
                cur = val * p
                txt = f"{pre}{cur:,.{dec}f}{suf}" if "," in self.v["value"] else f"{pre}{cur:.{dec}f}{suf}"
                place(im, text_img(txt, self.size, self.a, stroke=6), 540, 740, alpha=min(1, p * 3))
        else:
            sc, al = slam(t, at - .17)
            place(im, self.final, 540 + dx, 740 + dy, sc if not self.num else 1 + .12 * max(0, 1 - (t - at) / .15), 1 if self.num else al)
        k = ease((t - at + .3) / .3)
        place(im, self.label, 540, 960 + 20 * (1 - k), alpha=k)

    def _draw_list(self, im, d, t, dx, dy):
        self._head(im, t, 400, dx, dy)
        n = len(self.cards)
        for i, c in enumerate(self.cards):
            k = ease((t - self.s["beats"][i]) / .3)
            place(im, c, 540 - 120 * (1 - k), 590 + i * 172 + (4 - n) * 60, alpha=k)

    def _draw_timeline(self, im, d, t, dx, dy):
        self._head(im, t, 400, dx, dy)
        n = len(self.cards)
        y0 = 590 + (4 - n) * 60
        k = ease((t - self.s["beats"][0]) / max(.4, self.s["beats"][-1] - self.s["beats"][0] + .3))
        d.line((130, y0, 130, y0 + (n - 1) * 176 * k), fill=lerp(self.bg, self.a, .7), width=8)
        for i, c in enumerate(self.cards):
            k = ease((t - self.s["beats"][i]) / .3)
            if k > 0:
                y, r = y0 + i * 176, 22 * k
                d.ellipse((130 - r, y - r, 130 + r, y + r), fill=self.a, outline=INK, width=5)
                place(im, c, 580 + 60 * (1 - k), y, alpha=k)

    def _draw_compare(self, im, d, t, dx, dy):
        self._head(im, t, 370, dx, dy)
        self._unit(im, t)
        top = max(self.bars) if self.bars else 1
        for i, (lab, val) in enumerate(self.sides):
            k = ease((t - self.s["beats"][i]) / .5)
            if k <= 0:
                continue
            cx = 300 + i * 480
            if self.bars:
                h = max(16, 350 * self.bars[i] / top) * k
                d.rounded_rectangle((cx - 120, 1010 - h, cx + 120, 1010), 14, fill=self.a if i else lerp(self.bg, (255, 255, 255), .42))
                place(im, val, cx, 1010 - h - 66, alpha=k)
                place(im, lab, cx, 1072, alpha=k)
            else:
                c = self._card(440, 440, strong=bool(i))
                place(im, c, cx, 780, .9 + .1 * k, k)
                place(im, lab, cx, 680, alpha=k)
                place(im, val, cx, 830, alpha=k)
        if self.bars:
            d.line((120, 1012, 960, 1012), fill=lerp(self.bg, (255, 255, 255), .5), width=4)

    def _draw_point(self, im, d, t, dx, dy):
        k = ease(t / .3)
        place(im, self.icon, 200, 520 + 10 * math.sin(t * 2.2), .6 + .4 * k, k)
        sc, al = slam(t, self.hit[0] - .17)
        place(im, self.headsmall, 660 + dx, 520 + dy, sc, al)
        k = ease((t - self.hit[0] - .1) / .35)
        h = self.quote.height
        d.rounded_rectangle((90, 900 - h / 2 * k, 104, 900 + h / 2 * k), 7, fill=self.a)
        place(im, self.quote, 140 + 30 * (1 - k), 900, alpha=k, anchor="lm")

    def _draw_outro(self, im, d, t, dx, dy):
        k = ease(t / .35)
        place(im, self.icon, 540, 560 + 12 * math.sin(t * 2.4), .6 + .4 * k, k)
        sc, al = slam(t, self.hit[0] - .17)
        place(im, self.head, 540 + dx, 850 + dy, sc, al)
        k = ease((t - self.hit[0] - .15) / .35)
        place(im, self.sig, 540, 1010 + 16 * (1 - k), alpha=k)
        k = ease((t - self.hit[0] - .5) / .35)
        if k > .02:
            w = self.ask.width / 2 + 44
            d.rounded_rectangle((540 - w, 1100, 540 + w, 1180), 40, fill=lerp(self.bg, self.a, k))
            place(im, self.ask, 540, 1140, alpha=k)

    # -- photo, sums, bars and diagrams
    def _prep_photo(self):
        self.shot = Photo(self.s["photo"], (960, 700), self.bg)
        self.quote = text_img(self.v["label"] or self.v["value"], 56, INK, 700, width=900) if (self.v["label"] or self.v["value"]) else None

    def _draw_photo(self, im, d, t, dx, dy):
        k = ease(t / .3)
        self.shot.paste(im, 60, int(236 + 24 * (1 - k)), t / self.s["duration"])
        sc, al = slam(t, self.hit[0] - .17)
        place(im, self.headsmall, 540 + dx, 1030 + dy, sc, al)
        if self.quote:
            k = ease((t - self.hit[0] - .1) / .35)
            place(im, self.quote, 540, 1150 + 16 * (1 - k), alpha=k)

    def _prep_calc(self):
        self.cards, n = [], len(self.v["items"][:4])
        for i, it in enumerate(self.v["items"][:4]):
            last = i == n - 1
            c = self._card(940, 176 if last else 150, strong=last)
            lab = text_img(it["label"], 44, INK if last else DIM, 700, width=350, align="left", spacing=1.2)
            c.alpha_composite(lab, (30, (c.height - lab.height) // 2))
            val = fit(it["value"], 96 if last else 74, self.a if last else INK, 520)
            c.alpha_composite(val, (910 - val.width, (c.height - val.height) // 2))
            self.cards.append(c)

    def _draw_calc(self, im, d, t, dx, dy):
        self._head(im, t, 390, dx, dy)
        n = len(self.cards)
        y = 560 + (4 - n) * 70
        for i, c in enumerate(self.cards):
            at = self.s["beats"][i]
            if i == n - 1:
                sc, al = slam(t, at)
                place(im, c, 540 + dx, y + c.height / 2, 1 + (sc - 1) * .3, al)
            else:
                k = ease((t - at) / .3)
                place(im, c, 540 - 90 * (1 - k), y + c.height / 2, alpha=k)
            y += c.height + 22

    def _prep_bars(self):
        items = self.v["items"][:5]
        vals = [(numbers(x["value"]) or [0])[0] for x in items]
        unit = self.v["value"].strip()  # writers put the shared unit here: "%", "分"
        unit = "" if len(unit) > 4 or re.search(r"\d", unit) else unit if unit == "%" else f" {unit}"
        top, best = max(vals) or 1, max(range(len(vals)), key=vals.__getitem__)
        self.rows = [(text_img(x["label"], 46, INK, 700), fit(x["value"] + ("" if unit.strip() and unit.strip() in x["value"] else unit), 58, self.a if i == best else INK, 300), v / top, i == best) for i, (x, v) in enumerate(zip(items, vals))]

    def _draw_bars(self, im, d, t, dx, dy):
        self._head(im, t, 370, dx, dy)
        self._unit(im, t)
        n = len(self.rows)
        step = min(170, 720 / n)
        y = 520 + (720 - step * n) / 2
        for i, (lab, val, share, best) in enumerate(self.rows):
            k = ease((t - self.s["beats"][i]) / .5)
            if k > 0:
                place(im, lab, 70, y + 26, alpha=k, anchor="lm")
                w = max(14, 640 * share) * k
                d.rounded_rectangle((76, y + 60, 76 + w, y + 60 + step - 92), 12, fill=self.a if best else lerp(self.bg, (255, 255, 255), .42))
                place(im, val, 76 + w + 18, y + 60 + (step - 92) / 2, alpha=k, anchor="lm")
            y += step

    def _prep_frame(self):
        self.tags = [text_img(x["label"], 40, INK, 800, stroke=3) for x in self.v["items"][:4]]
        self.boxes = [[float(n) for n in x["value"].split(",")] for x in self.v["items"][:4]]
        self.note = text_img("构图示意，不是影片画面", 28, DIM, 500)

    def _draw_frame(self, im, d, t, dx, dy):
        self._head(im, t, 390, dx, dy)
        x0, y0, w, h = 60, 560, 960, 540
        d.rectangle((x0, y0, x0 + w, y0 + h), fill=lerp(self.bg, (0, 0, 0), .45), outline=lerp(self.bg, (255, 255, 255), .7), width=5)
        for k in (1, 2):
            d.line((x0 + w * k / 3, y0, x0 + w * k / 3, y0 + h), fill=lerp(self.bg, (255, 255, 255), .2), width=2)
            d.line((x0, y0 + h * k / 3, x0 + w, y0 + h * k / 3), fill=lerp(self.bg, (255, 255, 255), .2), width=2)
        for i, ((bx, by, bw, bh), tag) in enumerate(zip(self.boxes, self.tags)):
            k = ease((t - self.s["beats"][i]) / .4)
            if k <= 0:
                continue
            a = (x0 + w * bx / 100, y0 + h * by / 100)
            b = (min(x0 + w, a[0] + w * bw / 100 * k), min(y0 + h, a[1] + h * bh / 100 * k))
            tone = self.a if i % 2 == 0 else lerp(self.a, (255, 255, 255), .55)
            d.rounded_rectangle((*a, *b), 14, fill=lerp(self.bg, tone, .38), outline=tone, width=5)
            place(im, tag, min(max((a[0] + b[0]) / 2, x0 + tag.width / 2), x0 + w - tag.width / 2), (a[1] + b[1]) / 2, alpha=k)
        place(im, self.note, 540, y0 + h + 36)

    def _prep_play(self):
        self.moves = []
        for x in self.v["items"][:8]:
            a, b = x["value"].split(">")
            bx, by, team = b.split(",")
            ax, ay = a.split(",")
            self.moves.append((float(ax), float(ay), float(bx), float(by), team.strip(), text_img(x["label"], 48, INK, 800, width=880) if x["label"].strip() else None))
        self.court = court(self.kind, self.a, self.bg)
        self.note = text_img("战术示意", 26, DIM, 600)

    def _draw_play(self, im, d, t, dx, dy):
        self._head(im, t, 330, dx, dy)
        x0, y0, w, h = 90, 430, 900, 700
        im.paste(self.court, (x0, y0), self.court.getchannel("A"))
        place(im, self.note, x0 + w - 74, y0 + h - 30)
        label = None
        for (ax, ay, bx, by, team, tag), at in zip(self.moves, self.s["beats"]):
            p = ease((t - at) / .9)
            a, b = (x0 + w * ax / 100, y0 + h * ay / 100), (x0 + w * bx / 100, y0 + h * by / 100)
            cur = (a[0] + (b[0] - a[0]) * p, a[1] + (b[1] - a[1]) * p)
            tone = {"a": self.a, "b": (232, 236, 244)}.get(team, (255, 205, 84))
            if t >= at:
                label = tag or label
                n = max(1, int(math.dist(a, b) / 26))
                for i in range(n):
                    u, v = i / n, (i + .55) / n
                    if v <= p:
                        d.line((a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, a[0] + (b[0] - a[0]) * v, a[1] + (b[1] - a[1]) * v), fill=tone, width=7)
            r = 17 if team == "ball" else 32
            d.ellipse((cur[0] - r, cur[1] - r, cur[0] + r, cur[1] + r), fill=tone if team != "b" else lerp(self.bg, (0, 0, 0), .2), outline=tone if team == "b" else INK, width=5)
        if label:
            place(im, label, 540, y0 + h + 62)


SPORTS = ("court", "field", "pitch")


def fit(text: str, size: int, color, width: int) -> Image.Image:
    while size > 30 and font(size).getlength(text) > width:
        size -= 4
    return text_img(text, size, color)


class Photo:
    """A cropped still with a slow push-in, so a photo never looks frozen."""

    def __init__(self, path: str, box: tuple[int, int], bg, fade: bool = False):
        self.box = box
        with Image.open(path) as im:
            self.big = ImageOps.fit(ImageOps.exif_transpose(im).convert("RGB"), (int(box[0] * 1.12), int(box[1] * 1.12)), Image.LANCZOS, centering=(.5, .42))
        w, h = box
        if fade:  # dark at the top for the header, melts into the background below the headline
            y = np.linspace(0, 1, h)[:, None].repeat(w, 1)
            keep = np.interp(y, [0, .17, .34, .62, 1], [.35, .55, .95, .55, 0])
            self.mask = Image.fromarray((keep * 255).astype(np.uint8))
        else:
            self.mask = Image.new("L", box, 0)
            ImageDraw.Draw(self.mask).rounded_rectangle((0, 0, w - 1, h - 1), 34, fill=255)

    def paste(self, im, x, y, p):
        w, h = self.box
        s = 1.12 - .1 * min(1, max(0, p))
        cw, ch = self.big.width / 1.12 * s, self.big.height / 1.12 * s
        a, b = (self.big.width - cw) / 2, (self.big.height - ch) / 2
        im.paste(self.big.resize((w, h), Image.BILINEAR, box=(a, b, a + cw, b + ch)), (x, y), self.mask)


@functools.lru_cache(maxsize=4)
def court(kind: str, accent: tuple, bg: tuple) -> Image.Image:
    """Half a basketball court, a stretch of football field, or half a soccer pitch, seen from above with the goal at the top."""
    w, h = 900, 700
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    ln, lw = lerp(bg, (255, 255, 255), .55) + (255,), 5
    d.rounded_rectangle((0, 0, w - 1, h - 1), 18, fill=lerp(bg, accent, .16) + (255,), outline=ln, width=lw)
    if kind == "court":  # 50 ft wide, about 39 ft deep
        fx, fy = w / 50, h / 39
        d.rectangle((17 * fx, 0, 33 * fx, 19 * fy), outline=ln, width=lw)
        d.ellipse((19 * fx, 13 * fy, 31 * fx, 25 * fy), outline=ln, width=lw)
        side = 8.95 * fy + 4.2 * fy
        d.line((3 * fx, 0, 3 * fx, side), fill=ln, width=lw)
        d.line((47 * fx, 0, 47 * fx, side), fill=ln, width=lw)
        ang = math.degrees(math.asin((side - 5.25 * fy) / (23.75 * fy)))
        d.arc((25 * fx - 23.75 * fx, 5.25 * fy - 23.75 * fy, 25 * fx + 23.75 * fx, 5.25 * fy + 23.75 * fy), ang, 180 - ang, fill=ln, width=lw)
        d.line((22 * fx, 4 * fy, 28 * fx, 4 * fy), fill=ln, width=8)
        d.ellipse((25 * fx - 14, 5.25 * fy - 14, 25 * fx + 14, 5.25 * fy + 14), outline=accent + (255,), width=6)
    elif kind == "field":
        d.rectangle((0, 0, w - 1, h * .14), fill=lerp(bg, accent, .5) + (255,), outline=ln, width=lw)
        for i in range(1, 9):
            y = h * .14 + i * h * .86 / 9
            d.line((0, y, w, y), fill=ln, width=3)
            for x in range(20, w, 46):
                d.line((x, y - h * .048, x + 12, y - h * .048), fill=lerp(bg, (255, 255, 255), .3) + (255,), width=3)
    else:
        for bw, bh in ((.6, .32), (.28, .12)):
            d.rectangle((w * (1 - bw) / 2, 0, w * (1 + bw) / 2, h * bh), outline=ln, width=lw)
        d.rectangle((w * .42, 0, w * .58, 12), fill=accent + (255,))
        d.arc((w * .4, h * .22, w * .6, h * .42), 8, 172, fill=ln, width=lw)
        d.arc((w * .38, h * .86, w * .62, h * 1.14), 180, 360, fill=ln, width=lw)
    return im


def s_time(s: dict, t: float) -> float:
    return s["start"] + t


# ---------------------------------------------------------------- pipeline
def _render_segment(args) -> str:
    spec, out = args
    if sys.platform == "win32":  # stay polite while the user is working
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
    sc = Scene(spec)
    cmd = [media.ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-threads", "2", out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    if sys.platform == "win32":
        config.full_speed(int(p._handle))
    try:
        for f in range(spec["frames"]):
            p.stdin.write(sc.draw(f / FPS).tobytes())
        p.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    err = p.stderr.read().decode("utf-8", "replace")
    if p.wait():
        raise RuntimeError(f"ffmpeg 编码失败：{err[-300:]}")
    return out


def plan(script: dict, creator: dict, credits: list[str], photos: dict[int, str]) -> tuple[list[dict], np.ndarray, list, list]:
    """Speak every scene, then derive all animation timing from the real audio."""
    specs, voice, sfx, srt, start = [], [], [], [], 0.0
    speed = media.pace_to_speed(creator["voice"], creator["pace"])
    n = len(script["scenes"])
    for i, sc in enumerate(script["scenes"]):
        lead = .35 if i == 0 else .22
        x, caps = media.narrate(sc["narration"], creator["voice"], speed, lead)
        tail = 1.1 if i == n - 1 else .16
        frames = math.ceil((len(x) / media.SR + tail) * FPS)
        x = np.pad(x, (0, int(frames / FPS * media.SR) - len(x)))
        dur = frames / FPS
        head = sc["headline"]
        at = next((a for a, _, c in caps if head and head in c), caps[0][0])  # slam when the word is spoken
        hits = [min(at + .05, dur * .4) if sc["visual"]["type"] not in ("hook", "outro") else lead + .05]
        beats = []
        if sc["visual"]["type"] == "stat":
            v = re.sub(r"[,\s]", "", sc["visual"]["value"])
            when = next((a + (b - a) * .4 for a, b, c in caps if v and v in re.sub(r"[,\s]", "", c)), hits[0] + .9)
            hits.append(max(hits[0] + .85, min(when, dur - .8)))
        elif sc["visual"]["type"] in ("list", "timeline", "compare", "calc", "bars", "frame", *SPORTS):
            m = len(sc["visual"]["items"][:8])
            for k, it in enumerate(sc["visual"]["items"][:8]):
                guess = hits[0] + .35 + (dur - hits[0] - 1.0) * k / max(1, m)
                said = next((a for a, _, c in caps if (it["label"] and it["label"] in c) or (it["value"] and it["value"] in c)), None)
                beats.append(max(said if said is not None else guess, beats[-1] + .3) if beats else hits[0] + .45)  # the first item never waits, so no scene opens empty
            sfx += [(start + b, "tick") for b in beats]
        if i:
            sfx.append((max(0, start - .06), "whoosh"))
        sfx += [(start + h, "thud") for h in hits]
        specs.append({"index": i, "count": n, "start": start, "duration": dur, "frames": frames, "captions": caps, "hits": hits,
                      "beats": beats, "headline": head, "narration": sc["narration"], "icon": sc["icon"], "visual": sc["visual"],
                      "theme": creator["theme"], "accent": rgb(creator["color"]), "creator": creator["name"],
                      "tagline": creator["tagline"], "signature": creator["signature"], "source_line": credits[i], "photo": photos.get(i)})
        srt += [(start + a, start + b, c) for a, b, c in caps]
        voice.append(x)
        start += dur
    return specs, np.concatenate(voice), sfx, srt


def _ts(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def cover(script: dict, creator: dict, out: Path, photo: str | None = None) -> None:
    a = rgb(creator["color"])
    base, pat, _ = backdrop(creator["theme"], a)
    im = base.copy()
    im.paste(pat.crop((0, 0, W, H)), (0, 0), pat.crop((0, 0, W, H)).getchannel("A"))
    bg = lerp(*BASES[creator["theme"]], .35)
    if photo:
        Photo(photo, (W, 1240), bg, fade=True).paste(im, 0, 0, .5)
    else:
        place(im, icon(script["scenes"][0]["icon"], 470, a, bg), 540, 560)
    t = script["cover"]
    size = 210 if len(t) <= 4 else 880 // len(t) if len(t) <= 6 else 200 if len(t) <= 8 else 160
    place(im, text_img(t, size, width=900, spacing=1.12, stroke=8, accent=lerp(a, (255, 255, 255), .2),
                       marks=tuple(re.findall(r"\d[\d,.]*[%万亿]*", t))), 540, 1060)
    d = ImageDraw.Draw(im)
    lab = text_img(f"{creator['name']} · {creator['role']}", 48, INK, 800)
    w = lab.width / 2 + 40
    d.rounded_rectangle((540 - w, 1390, 540 + w, 1480), 45, fill=a)
    place(im, lab, 540, 1436)
    im.save(out, quality=90)


def render(script: dict, creator: dict, credits: list[str], photos: dict[int, str], out_dir: Path, workers: int | None = None) -> dict:
    import os
    out_dir.mkdir(parents=True, exist_ok=True)
    workers = workers or max(1, min(6, (os.cpu_count() or 4) // 4))
    if workers > 1 and media.tts_engine() == "kokoro":  # fill the voice cache in parallel; plan() then reads from it
        speed = media.pace_to_speed(creator["voice"], creator["pace"])
        lines = [x for s in script["scenes"] for x in media.sentences(s["narration"])]
        with ProcessPoolExecutor(workers) as pool:
            list(pool.map(media.warm, lines, [creator["voice"]] * len(lines), [speed] * len(lines)))
    specs, voice, sfx, srt = plan(script, creator, credits, photos)
    wav = out_dir / "audio.wav"
    media.write_wav(wav, media.mix(voice, sfx, creator["theme"]))
    jobs = [(s, str(out_dir / f"seg{s['index']:02}.mp4")) for s in specs]
    if workers == 1:
        segs = [_render_segment(j) for j in jobs]
    else:
        with ProcessPoolExecutor(workers) as pool:
            segs = list(pool.map(_render_segment, jobs))
    lst = out_dir / "segments.txt"
    lst.write_text("".join(f"file '{Path(s).name}'\n" for s in segs), encoding="utf-8")
    mp4 = out_dir / "video.mp4"
    r = subprocess.run([media.ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst.name, "-i", wav.name,
                        "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000",
                        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest", mp4.name],
                       cwd=out_dir, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError(f"合成失败：{r.stderr[-300:]}")
    for f in [*segs, lst, wav]:  # intermediates created above
        Path(f).unlink(missing_ok=True)
    (out_dir / "captions.srt").write_text("\n".join(f"{i}\n{_ts(a)} --> {_ts(b)}\n{c}\n" for i, (a, b, c) in enumerate(srt, 1)), encoding="utf-8")
    cover(script, creator, out_dir / "cover.jpg", next((photos[i] for i in sorted(photos)), None))
    return {"path": mp4, "srt": out_dir / "captions.srt", "thumb": out_dir / "cover.jpg", "duration": len(voice) / media.SR,
            "frames": sum(s["frames"] for s in specs)}
