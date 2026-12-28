"""Local vertical video renderer. Windows, Python 3.12, Pillow, numpy, pywin32 and FFmpeg.
Usage: python renderer.py <job.json> <outdir>
Job: {"title":"...", "category":"科技", "scenes":[{"headline":"...", "highlight":"...", "text":"..."}]}.
No network calls, uploading, asset downloads or cloud APIs.
"""

import functools
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS, SR = 720, 1280, 25, 22050
WHITE = "#F6F9F4"
MUTED = "#A5C4CD"
DARK = "#091725"
LIME = "#C7FA69"
CYAN = "#71EED6"
AMBER = "#FFD46C"
FONT_DIR = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"


def get_ffmpeg():
    override = os.environ.get("IMAGEIO_FFMPEG_EXE")
    if override:
        if not Path(override).is_file():
            raise RuntimeError(
                "请将 IMAGEIO_FFMPEG_EXE 设为可用的 ffmpeg.exe 完整路径。"
            )
        return str(Path(override).resolve())
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        raise RuntimeError(
            "未找到 FFmpeg，请运行 python -m pip install imageio-ffmpeg"
        ) from None


@functools.lru_cache(160)
def font(size, kind):
    files = {
        "cn": ["Noto Sans SC Bold (TrueType).otf", "msyhbd.ttc", "simhei.ttf"],
        "regular": ["Noto Sans SC (TrueType).otf", "msyh.ttc", "simhei.ttf"],
        "num": ["segoeuib.ttf", "arialbd.ttf"],
    }[kind]
    extra = os.environ.get("MEDIA_FONT_DIR")
    folders = ([Path(extra)] if extra else []) + [FONT_DIR]
    if os.environ.get("LOCALAPPDATA"):
        folders.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft/Windows/Fonts")
    if kind != "num":
        files += [
            "NotoSansSC-Bold.ttf" if kind == "cn" else "NotoSansSC-Regular.ttf",
            "NotoSansSC-VF.ttf",
            "NotoSansCJKsc-Regular.otf",
            "msyh.ttc",
            "simsun.ttc",
        ]
    for folder in folders:
        for f in files:
            if (folder / f).is_file():
                return ImageFont.truetype(str(folder / f), int(size))
    raise RuntimeError(
        "字体不可用。请安装简体中文字体和 Segoe UI，或按 docs/VISUALS.md 设置 MEDIA_FONT_DIR。"
    )


def write(d, x, y, s, size, c=WHITE, kind="cn", limit=620, anchor="mm"):
    s = str(s)
    f = font(int(size), kind)
    if f.getlength(s) > limit:
        f = font(max(10, int(size * limit / f.getlength(s))), kind)
    d.text((int(x), int(y)), s, font=f, fill=c, anchor=anchor)


def speech_parts(s):
    parts = []
    for chunk in re.findall(r"[^，、。！？；,!?;\n]+[，、。！？；,!?;]*", s):
        chunk = chunk.strip()
        if not chunk:
            continue
        while len(chunk) > 25:
            i = chunk.rfind(" ", 10, 24)
            if i < 0:
                i = 16
            parts.append(chunk[:i])
            chunk = chunk[i:].strip()
        if (
            parts
            and len(parts[-1]) + len(chunk) <= 16
            and parts[-1][-1] not in "。！？"
        ):
            parts[-1] += chunk
        else:
            parts.append(chunk)
    return parts or [s]


def synthesize(scenes, temp):
    import win32com.client

    voice = win32com.client.Dispatch("SAPI.SpVoice")
    voices = [
        v
        for v in voice.GetVoices()
        if any(
            lang.strip().lstrip("0") == "804"
            for lang in v.GetAttribute("Language").split(";")
        )
    ]
    if not voices:
        raise RuntimeError(
            "请在 Windows 中安装简体中文的语音合成包（Microsoft Huihui Desktop）。"
        )
    voice.Voice = voices[0]
    voice.Rate = 2
    audio = []
    segments = []
    frame = 0
    samples = SR // FPS
    for i, scene in enumerate(scenes):
        begin = frame
        lines = []
        parts = speech_parts(scene["text"].strip())
        for j, txt in enumerate(parts):
            path = temp / f"voice-{i}-{j}.wav"
            stream = win32com.client.Dispatch("SAPI.SpFileStream")
            stream.Format.Type = 22
            stream.Open(str(path), 3)
            try:
                voice.AudioOutputStream = stream
                voice.Speak(re.sub(r"\bAI\b", "A I", txt), 16)
            finally:
                stream.Close()
            with wave.open(str(path)) as r:
                if (r.getnchannels(), r.getframerate(), r.getsampwidth()) != (1, SR, 2):
                    raise RuntimeError(
                        "SAPI 语音采样格式不符，请切换到简体中文慧慧语音。"
                    )
                a = np.frombuffer(r.readframes(r.getnframes()), "<i2").astype(
                    np.float32
                )
            nonzero = np.flatnonzero(np.abs(a) > 65)
            if not len(nonzero):
                raise RuntimeError("无有效旁白，请检查输入文本及中文语音。")
            a = a[max(0, nonzero[0] - 800) : nonzero[-1] + 950]
            gap = (
                0.35 if j == len(parts) - 1 else (0.22 if txt[-1] in "。？！" else 0.1)
            )
            if j == 0:
                a = np.pad(a, (int(0.1 * SR), 0))
            count = math.ceil((len(a) + gap * SR) / samples)
            audio.append(np.pad(a, (0, count * samples - len(a))))
            lines.append((frame, frame + count, txt))
            frame += count
        segments.append((begin, frame, lines))
    snd = np.concatenate(audio)
    snd *= 28500 / max(np.max(np.abs(snd)), 1)
    with wave.open(str(temp / "voice.wav"), "wb") as w:
        w.setparams((1, 2, SR, 0, "NONE", "not compressed"))
        w.writeframes(snd.astype("<i2").tobytes())
    return segments, voice.Voice.GetDescription()


def background():
    y, x = np.ogrid[:H, :W]
    elev = np.exp(-(((y - 610) / 410) ** 2) - ((x - 360) / 390) ** 2)
    grain = np.random.default_rng(5).normal(0, 1.6, (H, W))
    rgb = np.stack(
        [9 + 6 * elev + grain, 19 + 42 * elev + grain, 33 + 45 * elev + grain], axis=2
    )
    im = Image.fromarray(np.clip(rgb, 0, 255).astype("uint8"))
    d = ImageDraw.Draw(im)
    for y in range(340, 901, 32):
        for x in range(8, W, 32):
            d.point((x, y), "#56808A")
    return im


def smooth(t):
    t = min(1, max(0, t))
    return t * t * (3 - 2 * t)


def oval(d, x, y, rx, ry, c, width):
    d.ellipse((x - rx, y - ry, x + rx, y + ry), outline=c, width=width)


def orbit(d, t):
    for i in range(3):
        r = 184 + i * 42
        oval(d, 360, 624, r, r, "#28515F", 1)
        th = 0.85 + i * 2.36 + t * (0.25 if i % 2 else -0.32)
        x = 360 + r * math.cos(th)
        y = 624 + r * math.sin(th)
        d.ellipse((x - 5, y - 5, x + 5, y + 5), fill=[CYAN, LIME, AMBER][i])


@functools.lru_cache(4)
def token(symbol):
    # Bevelled medallion, hand-drawn at 2x for clean edges.
    im = Image.new("RGBA", (760, 760))
    d = ImageDraw.Draw(im)
    for y in range(60, 14, -3):
        d.ellipse((40, y, 720, y + 680), fill="#9A6716" if y % 6 == 0 else "#CE8B30")
    d.ellipse((40, 14, 720, 694), fill="#FCC451", outline="#FFEDAE", width=12)
    d.ellipse((82, 56, 678, 652), fill="#ECA03C", outline="#BA7722", width=10)
    d.ellipse((87, 72, 673, 655), fill="#FFD369", outline="#FFEA9F", width=8)
    for i in range(48):
        a = 2 * math.pi * i / 48
        d.line(
            [(380 + math.cos(a) * r, 363 + math.sin(a) * r) for r in [260, 274]],
            fill="#CE8A32",
            width=5,
        )
    write(d, 380, 354, symbol, 324, "#FFF1A8", "num", 480)
    write(d, 380, 343, symbol, 324, "#422F19", "num", 480)
    return im.resize((380, 380), Image.Resampling.LANCZOS)


def basketball(d, x, y, r, t):
    d.ellipse((x - r, y - r, x + r, y + r), fill="#F6A843", outline=AMBER, width=3)
    w = max(2, int(r / 16))
    oval(d, x, y, r * (0.23 + 0.12 * math.sin(5 * t)), r - 2, DARK, w)
    oval(d, x, y, r - 2, r * (0.45 + 0.08 * math.sin(3 * t)), DARK, w)
    d.line((x - r + 1, y, x + r - 1, y), DARK, w)


def sport(d, style, p, t):
    if style == "score":
        for x in range(95, 650, 24):
            d.ellipse((x, 476, x + 6, 482), fill=AMBER)
            d.ellipse((x, 772, x + 6, 778), fill=AMBER)
        write(d, 360, 418, "00:08", 52, AMBER, "num")
        write(d, 220, 545, "主队", 34, CYAN)
        write(d, 500, 545, "客队", 34, LIME)
        write(d, 220, 662, "102", 110, WHITE, "num")
        write(d, 360, 658, ":", 74, MUTED, "num")
        write(d, 500, 662, "99", 110, WHITE, "num")
        basketball(d, 360, 805 + int(15 * math.cos(t * 4)), 61, t)
    elif style == "shoot":
        # Parabolic trajectory, no footage from a real game.
        q = min(1, p * 1.55)

        def shot(u):
            return (116 + 512 * u, 740 - 1080 * u + 1150 * u * u - 125 * u)

        for h in range(19):
            x, y = shot(h * 0.049)
            d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=MUTED)
        d.rounded_rectangle((627, 462, 639, 664), 4, WHITE)
        for i in range(7):
            d.line((524 + i * 16, 623, 560 + i * 8, 718), fill=MUTED, width=3)
            d.line((620 - i * 16, 623, 588 - i * 8, 718), fill=MUTED, width=3)
        d.line((558, 718, 608, 718), fill=MUTED, width=3)
        x, y = shot(q)
        if q >= 0.89:
            x = 572
        if q > 0.9:
            y += 85 * (q - 0.90) / 0.1
        if q < 1:
            basketball(d, x, y, 34, t)
        d.rounded_rectangle((514, 610, 634, 626), 5, "#FF7957")
        write(
            d, 360, 826, "99 + 3 = 102" if q >= 0.90 else "99 + 3 = ?", 58, LIME, "num"
        )
    elif style == "possession":
        d.rounded_rectangle(
            (125, 409, 595, 837), 20, fill="#143443", outline=MUTED, width=3
        )
        d.rectangle((276, 410, 444, 546), outline=MUTED, width=3)
        oval(d, 360, 547, 82, 82, MUTED, 3)
        d.arc((163, 246, 557, 720), 0, 180, fill=MUTED, width=3)
        d.line((163, 410, 163, 486), MUTED, 3)
        d.line((557, 410, 557, 486), MUTED, 3)
        d.line((315, 431, 405, 431), AMBER, 6)
        oval(d, 360, 451, 17, 17, AMBER, 5)
        for a, b, c, name in [(292, 706, CYAN, "主"), (420, 608, LIME, "客")]:
            d.ellipse((a - 38, b - 38, a + 38, b + 38), fill=c)
            write(d, a, b - 3, name, 36, DARK)
        basketball(d, 214, 665 + abs(math.sin(t * 4)) * 83, 30, t)
    elif style == "clock":
        oval(d, 360, 618, 213, 213, "#274859", 23)
        d.arc((147, 405, 573, 831), -90, 270 - 195 * p, fill=AMBER, width=23)
        for i in range(60):
            a = i * math.pi / 30
            d.line(
                [(360 + r * math.cos(a), 618 + r * math.sin(a)) for r in (168, 179)],
                fill=WHITE if i % 5 == 0 else MUTED,
                width=2,
            )
        write(d, 360, 588, f"{8.0 - 4.4 * p:04.1f}", 106, WHITE, "num")
        write(d, 360, 705, "秒", 31, MUTED)
    else:
        for i, (q, a) in enumerate(
            [("差几分", "3 分"), ("谁持球", "主队 / 客队"), ("剩多久", "8 秒")]
        ):
            y = 486 + i * 141
            write(d, 127, y, q, 42, WHITE, "cn", 204, "lm")
            write(d, 596, y, a, 38, LIME if p > i * 0.2 else MUTED, "cn", 270, "rm")
            d.line((125, y + 69, 595, y + 69), "#36566A", 3)
            d.line((125, y + 69, 125 + int(470 * smooth(p * 4 - i)), y + 69), CYAN, 3)


def face(d, x, y, direction, t):
    col = CYAN if direction == 1 else AMBER
    d.rounded_rectangle((x - 78, y + 64, x + 78, y + 103), 17, col)
    d.ellipse((x - 67, y - 68, x + 67, y + 68), fill=col)
    for pos in (-23, 23):
        xx = x + direction * 13 + pos
        d.ellipse((xx - 17, y - 17, xx + 17, y + 17), fill=WHITE)
        xx += direction * round(7 + 1.8 * math.sin(t * 3))
        d.ellipse((xx - 8, y - 9, xx + 8, y + 10), fill=DARK)
    d.arc(
        (x + direction * 18 - 21, y + 17, x + direction * 18 + 21, y + 34),
        13,
        167,
        fill=DARK,
        width=4,
    )


def cinema(d, style, p, t):
    if style == "clapper":
        orbit(d, t)
        d.rounded_rectangle((153, 537, 566, 793), 18, fill=WHITE)
        d.rounded_rectangle((164, 599, 555, 782), 12, fill=DARK)
        for i in range(5):
            x = 205 + i * 74
            d.polygon([(x, 548), (x + 38, 548), (x + 7, 586), (x - 31, 586)], fill=DARK)
        slope = -0.13 - 0.16 * math.cos(t * 3)

        def xy(x, y):
            return 155 + x * math.cos(slope) - y * math.sin(slope), 526 + x * math.sin(
                slope
            ) + y * math.cos(slope)

        d.polygon([xy(0, 0), xy(408, 0), xy(408, -58), xy(0, -58)], fill=LIME)
        for i in range(5):
            x = 18 + i * 75
            d.polygon(
                [xy(x, -50), xy(x + 36, -50), xy(x + 69, -8), xy(x + 33, -8)], fill=DARK
            )
        d.polygon([(321, 632), (321, 751), (422, 690)], fill=WHITE)
    elif style in ("eyes", "split", "together"):
        united = style == "together"
        if united:
            d.rounded_rectangle(
                (86, 445, 634, 771), 24, fill="#133548", outline=WHITE, width=5
            )
            d.line((104, 712, 616, 712), fill=MUTED, width=3)
        for i, x in enumerate((218, 502)):
            active = united or i == int(p > 0.525) or style == "split"
            col = [CYAN, AMBER][i]
            if not united:
                d.rounded_rectangle(
                    (x - 126, 448, x + 126, 766),
                    18,
                    fill="#132C3A" if not i or style == "eyes" else "#44362F",
                    outline=col if active else "#426374",
                    width=5,
                )
                if style == "split":
                    if i == 0:
                        d.ellipse((x - 96, 481, x - 51, 526), fill=AMBER)
                    else:
                        d.ellipse((x + 48, 481, x + 95, 526), fill=WHITE)
                        d.ellipse((x + 39, 474, x + 83, 516), fill="#44362F")
            if not united or p > 0.12 + i * 0.14:
                face(d, x, 609 + math.sin(t * 2 + i) * 2, 1 - 2 * i, t)
            if not united:
                names = (
                    ("镜头 A", "镜头 B") if style == "eyes" else ("场景 A", "场景 B")
                )
                write(d, x, 826, names[i], 31, col if active else MUTED)
            if style == "eyes" and active:
                a = 1 - 2 * i
                for k in range(4):
                    q = 60 + 15 * k + int(t * 35) % 15
                    d.line((x + a * q, 610, x + a * (q + 8), 610), fill=WHITE, width=3)
        if united:
            write(d, 360, 835, "同一个镜头", 35, LIME)
    else:
        for i, (q, a) in enumerate(
            [("看见了", "两个特写"), ("能断定吗", "两人见过面")]
        ):
            y = 494 + i * 224
            write(d, 360, y - 51, q, 34, MUTED)
            write(
                d, 360, y + 39, a if i == 0 else a + "？", 56, CYAN if i == 0 else AMBER
            )
        d.line((158, 613, 158 + 404 * smooth(p * 3), 613), fill=MUTED, width=3)


def phone_demo(d, style, p, t):
    # All graphics here are drawn from primitives rather than app screenshots.
    def loading(x, y, r, col):
        ang = int(t * 230)
        oval(d, x, y, r, r, "#355467", max(5, r // 5))
        d.arc(
            (x - r, y - r, x + r, y + r), ang, ang + 240, fill=col, width=max(5, r // 5)
        )

    def wifi(x, y, s):
        for n in (1, 2, 3):
            r = n * s
            on = t * 2.4 % 4 > n - 0.9 or p > 0.78
            d.arc(
                (x - r, y - r, x + r, y + r),
                222,
                318,
                CYAN if on else "#486A7B",
                width=max(5, int(0.5 * s)),
            )
        d.ellipse((x - s * 0.32, y - s * 0.32, x + s * 0.32, y + s * 0.32), fill=CYAN)

    if style == "phone_screen":
        orbit(d, t)
        d.rounded_rectangle((231, 399, 489, 850), 43, fill=DARK, outline=WHITE, width=8)
        d.rounded_rectangle((250, 418, 470, 831), 29, fill="#184454")
        d.rounded_rectangle((320, 431, 400, 448), 8, fill=DARK)
        d.ellipse((283, 541, 437, 695), fill=DARK)
        loading(360, 618, 68, AMBER)
        d.polygon([(344, 586), (344, 651), (395, 618)], fill=WHITE)
        d.line((275, 765, 445, 765), "#386375", 7)
        d.line((275, 765, 275 + int(18 + math.floor(p * 4) * 16), 765), AMBER, 7)
        d.rounded_rectangle((319, 804, 401, 810), 3, WHITE)
    elif style == "phone_album":
        for i in (2, 1, 0):
            x = 114 + i * 28
            y = 494 - i * 33
            d.rounded_rectangle(
                (x, y, x + 436, y + 289),
                22,
                fill=[DARK, CYAN, LIME][i],
                outline=WHITE if i == 0 else DARK,
                width=5,
            )
        d.rounded_rectangle((129, 510, 535, 719), 13, fill="#2C718E")
        sx = 186 + int(259 * p)
        sy = 591 - int(35 * math.sin(p * math.pi))
        d.ellipse((sx - 32, sy - 32, sx + 32, sy + 32), fill=AMBER)
        d.polygon(
            [
                (129, 663),
                (238, 592),
                (313, 643),
                (402, 583),
                (535, 668),
                (535, 709),
                (129, 709),
            ],
            fill="#429B94",
        )
        d.polygon(
            [(129, 688), (274, 640), (430, 667), (535, 632), (535, 710), (129, 710)],
            fill="#235969",
        )
        d.polygon([(145, 735), (145, 762), (167, 749)], fill=WHITE)
        d.line((191, 749, 523, 749), "#355467", 6)
        x = 191 + int(332 * p)
        d.line((191, 749, x, 749), CYAN, 6)
        d.ellipse((x - 8, 741, x + 8, 757), fill=WHITE)
        write(d, 360, 845, "本地视频", 32, CYAN)
    elif style == "phone_wifi":
        loading(207, 584, 77, AMBER)
        wifi(505, 642, 47)
        for i in range(3):
            x = 334 + i * 25
            d.ellipse((x, 587, x + 9, 596), fill=CYAN if int(t * 3) % 3 == i else MUTED)
        write(d, 207, 734, "在线加载", 36, WHITE)
        write(d, 505, 734, "切换网络", 36, WHITE)
    elif style == "phone_apps":
        for i, (x, c) in enumerate([(177, AMBER), (360, CYAN), (543, LIME)]):
            y = 565 - round(10 * math.sin(t * 3 - i * 1.4))
            d.rounded_rectangle((x - 72, y - 72, x + 72, y + 72), 35, fill=c)
            if i == 0:
                d.polygon([(x - 18, y - 35), (x - 18, y + 35), (x + 38, y)], fill=DARK)
                loading(x, 712, 25, AMBER)
            else:
                if i == 1:
                    d.rounded_rectangle((x - 39, y - 29, x + 39, y + 23), 12, fill=DARK)
                    d.polygon(
                        [(x - 21, y + 16), (x - 21, y + 38), (x + 4, y + 16)], fill=DARK
                    )
                    for a in (-19, 0, 19):
                        d.ellipse((x + a - 4, y - 7, x + a + 4, y + 1), fill=c)
                else:
                    oval(d, x, y, 39, 39, DARK, 7)
                    oval(d, x, y, 17, 39, DARK, 5)
                    d.line((x - 38, y, x + 38, y), DARK, 5)
                d.line(
                    [(x - 22, 713), (x - 5, 730), (x + 23, 696)],
                    fill=c,
                    width=9,
                    joint="curve",
                )
        write(d, 360, 829, "检查更新" if p > 0.52 else "对比播放情况", 36, WHITE)
    else:
        for i, (term, action) in enumerate(
            [("网络", "换个网络"), ("应用", "检查更新"), ("整机", "对比多个应用")]
        ):
            y = 473 + i * 146
            activated = p > i * 0.19
            col = [CYAN, LIME, AMBER][i] if activated else MUTED
            d.ellipse((113, y - 29, 171, y + 29), fill=col)
            write(d, 142, y, str(i + 1), 30, DARK, "num")
            write(d, 244, y, term, 39, col)
            write(d, 608, y, action, 33, WHITE if activated else MUTED, "cn", 264, "rm")
            d.line((112, y + 68, 608, y + 68), "#3E6374", 3)
            d.line((112, y + 68, 112 + int(496 * smooth(p * 5 - i)), y + 68), col, 4)


def camera_lesson(d, style, p, t):
    """Five entirely synthetic diagrams. The player itself stays at 25 fps."""
    if style == "fps_camera":
        orbit(d, t)
        dy = round(8 * math.sin(t * 2))
        d.rounded_rectangle(
            (105, 478 + dy, 615, 772 + dy), 42, fill=DARK, outline=WHITE, width=8
        )
        d.rounded_rectangle((126, 499 + dy, 594, 751 + dy), 26, fill="#184454")
        for i in range(2):
            x = 263 + i * 202
            r = 71 + round(7 * math.sin(3 * t + math.pi * i))
            d.ellipse((x - r, 623 + dy - r, x + r, 623 + dy + r), fill=(CYAN, LIME)[i])
            write(d, x, 620 + dy, 30 + 30 * i, 70, DARK, "num")
        d.ellipse(
            (154, 521 + dy, 172, 539 + dy), fill="#FF7957" if t % 1 < 0.6 else "#784649"
        )
        write(d, 208, 529 + dy, "REC", 20, WHITE, "num")
        write(d, 360, 720 + dy, "FPS", 24, MUTED, "num")
        d.rounded_rectangle((577, 587 + dy, 585, 663 + dy), 4, DARK)
    elif style == "fps_samples":
        count = smooth(p * 1.72)
        for i, (y, col, n) in enumerate([(432, CYAN, 30), (650, LIME, 60)]):
            write(d, 120, y, f"{n} 帧 / 秒", 34, col, "cn", 250, "lm")
            write(d, 603, y, f"{round(n * count)} 张", 34, WHITE, "cn", 250, "rm")
            for j in range(n):
                x = 120 + (j % (15 * (1 + i))) * (32 // (1 + i))
                top = y + 50 + 63 * (j // (15 * (1 + i)))
                d.rounded_rectangle(
                    (x, top, x + 32 // (1 + i) - 5, top + 54),
                    4,
                    col if j < round(n * count) else "#294C59",
                )
    elif style == "fps_speech":
        for i in range(22):
            x = 105 + i * 24
            length = 10 + round(
                65 * abs(math.sin(i * 0.6 + t * 3)) * abs(math.cos(i * 0.2 - t * 1.74))
            )
            d.rounded_rectangle((x, 587 - length, x + 10, 587 + length), 5, CYAN)
        d.rounded_rectangle((257, 452, 463, 725), 87, DARK)
        d.rounded_rectangle((303, 452, 417, 638), 53, AMBER)
        for i in range(4):
            y = 500 + i * 23
            d.rounded_rectangle((333, y, 387, y + 7), 4, DARK)
        d.arc((277, 507, 443, 673), 0, 180, fill=WHITE, width=10)
        d.line((360, 667, 360, 724), WHITE, 10)
        d.rounded_rectangle((302, 719, 418, 729), 5, WHITE)
        write(d, 360, 823, "30 FPS", 58, CYAN, "num")
    elif style == "fps_motion":

        def point(u):
            return (115 + u * 464, 772 - 960 * u + 824 * u * u)

        for k in range(16):
            x, y = point(k / 15)
            oval(d, x, y, 14, 14, "#456775", 3)
        d.rounded_rectangle((630, 484, 642, 668), 5, WHITE)
        for i in range(6):
            d.line((531 + 18 * i, 647, 553 + 11 * i, 733), MUTED, 3)
            d.line((621 - 18 * i, 647, 603 - 11 * i, 733), MUTED, 3)
        u = p * 1.24
        x, y = point(min(1, u))
        if u > 1:
            y += min(136, 620 * (u - 1))
        basketball(d, x, y, 37, t)
        d.rounded_rectangle((520, 640, 637, 653), 5, "#FF7957")
        write(d, 360, 841, "动作采样示意", 30, MUTED)
    else:
        for i, (y, caption, col, n) in enumerate(
            [(455, "拍摄 · 60 帧 / 秒", CYAN, 1), (663, "播放 · 30 帧 / 秒", LIME, 2)]
        ):
            x = 114
            write(d, x, y, caption, 34, col, "cn", 367, "lm")
            write(d, 603, y, f"{n} 秒", 34, WHITE, "cn", 120, "rm")
            for k in range(60):
                left = x + 4 * n * k
                d.rounded_rectangle(
                    (left, y + 58, left + 4 * n - 2, y + 132),
                    1,
                    col if k < 60 * min(1, p * 2.6 / n) else "#355566",
                )
            d.line((x + 240, y + 42, x + 240, y + 150), WHITE, 3)
        write(d, 360, 874, "逐帧播放 · 0.5 倍速", 31, MUTED)


def shooting_lesson(d, style, p, t):
    if style == "fg_intro":
        for i, (x, col, tag) in enumerate([(206, CYAN, "甲"), (514, AMBER, "乙")]):
            y = 585 - round(88 * abs(math.cos(2 * t + 1.5 * i)))
            oval(d, x, 691, 75 - (585 - y) * 0.31, 8, "#3A5869", 5)
            basketball(d, x, y, 98, t + 1.5 * i)
            write(d, x, 766, tag + " · 5 / 10", 39, col)
        write(d, 360, 569, "?", 72, WHITE, "num")
    elif style == "fg_rate":
        for j in range(10):
            x, y = 137 + j % 5 * 111, 474 + j // 5 * 120
            if j < 5 and p * 13 > j:
                basketball(d, x, y, 43, t + j)
            else:
                oval(d, x, y, 43, 43, MUTED, 4)
        write(d, 360, 709, "5 ÷ 10", 48, WHITE, "num")
        write(d, 360, 808, "50%", 89, LIME, "num")
    elif style in ("fg_two", "fg_three"):
        three = style == "fg_three"
        n = 3 if three else 2
        col = AMBER if three else CYAN
        d.rounded_rectangle((111, 387, 609, 724), 13, "#1C3348", outline=MUTED, width=4)
        d.arc((178, 229, 542, 617), 0, 180, fill=WHITE, width=4)
        for x in (178, 542):
            d.line((x, 389, x, 423), WHITE, 4)
        d.rectangle((280, 389, 440, 503), outline=MUTED, width=3)
        oval(d, 360, 503, 64, 64, MUTED, 3)
        d.line((320, 411, 400, 411), AMBER, 6)
        oval(d, 360, 431, 15, 15, AMBER, 4)
        spots = (
            [(145, 481), (215, 615), (360, 668), (505, 615), (575, 481)]
            if three
            else [(227, 461), (281, 543), (360, 571), (439, 543), (493, 461)]
        )
        k = min(5, 1 + int(6 * p))
        for i, (x, y) in enumerate(spots):
            active = i < k
            d.ellipse((x - 22, y - 22, x + 22, y + 22), fill=col if active else DARK)
            write(d, x, y, "+" + str(n), 23, DARK if active else MUTED, "num")
        write(d, 360, 803, f"{k} × {n} = {k * n} 分", 61, col)
        write(d, 360, 873, "投篮位置示意", 24, MUTED)
    else:
        for i, (y, col, name, n) in enumerate(
            [(504, CYAN, "甲", 10), (676, AMBER, "乙", 15)]
        ):
            write(d, 119, y, name, 42, col)
            write(d, 178, y, f"{n} 分", 42, WHITE, "cn", 200, "lm")
            cutoff = int(n * smooth(2.8 * p - i * 0.34))
            for j in range(15):
                x = 100 + 35 * j
                d.rounded_rectangle(
                    (x, y + 50, x + 29, y + 108), 4, col if j < cutoff else "#34495D"
                )
        write(d, 360, 856, "15 − 10 = 5 分", 46, LIME)


def split_lecture(d, style, p, t):
    """Demonstrate the offset of the two edits with an animated playhead."""

    def waveform(x, y, length, col):
        for i in range(0, length, 11):
            h = round(
                4 + 21 * abs(math.sin(0.7 * i + t * 4) * math.cos(i * 0.18 + t * 1.7))
            )
            d.rounded_rectangle((x + i, y - h, x + i + 5, y + h), 2, col)

    def small_track(top, j, xp):
        x1, x2 = 130, 621
        video = 379
        audio = 268 if j else 494
        for i, pivot in enumerate((video, audio)):
            y = top + i * 87
            write(d, 90, y + 40, "画" if i == 0 else "声", 23, MUTED)
            d.rounded_rectangle((x1, y, pivot - 4, y + 81), 7, AMBER)
            d.rounded_rectangle((pivot + 4, y, x2, y + 81), 7, CYAN)
            for a, b, label in [
                (x1, pivot, "卧室" if i == 0 else "人声"),
                (pivot, x2, "海边" if i == 0 else "浪声"),
            ]:
                write(d, (a + b) / 2, y + 39, label, 29, DARK)
        pos = round(x1 + xp * (x2 - x1))
        d.line((pos, top - 24, pos, top + 185), WHITE, 5)
        d.polygon(
            [(pos - 15, top - 28), (pos + 15, top - 28), (pos, top - 6)], fill=WHITE
        )

    if style in ("cut_room", "cut_coast"):
        sea = style == "cut_coast"
        d.rectangle((109, 403, 611, 696), fill="#214D65" if sea else "#31435D")
        if sea:
            sx = 418 + math.sin(t * 0.6) * 38
            d.ellipse((sx - 55, 454, sx + 55, 564), fill=AMBER)
            for i, c in enumerate(["#35748C", "#48AABC", CYAN, "#247D93"]):
                coords = [
                    (
                        110 + x,
                        535
                        + i * 39
                        + int((7 + i * 2) * math.sin(x * 0.035 + t * 1.6 + i)),
                    )
                    for x in range(501)
                ]
                d.polygon(coords + [(610, 695), (110, 695)], fill=c)
                d.line(coords, fill=WHITE, width=2)
        else:
            d.rectangle((145, 443, 359, 582), fill="#133146", outline=WHITE, width=6)
            d.ellipse((176, 455, 217, 495), fill=AMBER)
            for i in range(10):
                x = 159 + i * 19
                d.rectangle(
                    (x, 502 + round(25 * math.cos(i * 3.7)), x + 15, 571), "#305066"
                )
            d.line((250, 446, 250, 577), fill=WHITE, width=5)
            d.rectangle((424, 536, 576, 685), fill="#8D553A")
            d.rounded_rectangle((459, 492, 541, 520), 8, AMBER)
            d.line((500, 492, 500, 465), WHITE, width=4)
            d.rectangle((482, 519, 519, 535), fill="#CF9454")
            d.rounded_rectangle((131, 604, 454, 697), 24, fill=CYAN)
            d.rounded_rectangle((164, 577, 275, 644), 21, fill=WHITE)
            d.rounded_rectangle((281, 604, 451, 697), 19, fill="#479EAE")
        d.rectangle((108, 401, 612, 696), outline=WHITE, width=5)
        waveform(128, 762, 461, AMBER if sea else CYAN)
        write(
            d,
            360,
            845,
            "卧室人声 · 示意" if sea else "海浪声 · 示意",
            36,
            AMBER if sea else CYAN,
        )
    elif style in ("cut_j", "cut_l"):
        j = style == "cut_j"
        write(d, 360, 443, "J-cut" if j else "L-cut", 78, CYAN if j else AMBER, "num")
        small_track(555, j, smooth(p * 0.94 + 0.04))
        write(d, 360, 832, "先听见海浪" if j else "先看见海边", 39, WHITE)
    else:
        for i, (tag, label, col) in enumerate(
            [("J", "声音先换", CYAN), ("L", "画面先换", AMBER)]
        ):
            y = 506 + i * 218
            write(d, 192, y, tag, 124, col, "num")
            write(d, 438, y, label, 47)
            d.line((130, y + 98, 590, y + 98), fill="#3D5569", width=4)
            d.line(
                (130, y + 98, 130 + int(460 * smooth(p * 2 - i)), y + 98),
                fill=col,
                width=5,
            )


def editorial_graphic(d, style, p, t):
    """Topic-neutral drawings for the five beats emitted by the script writer."""
    if style == "lens":
        orbit(d, t)
        for j in range(7):
            y = 505 + 35 * j
            d.rounded_rectangle(
                (211, y, 211 + [226, 287, 220, 170, 269, 216, 245][j], y + 12),
                5,
                fill="#6492A1",
            )
        x = round(340 + 85 * math.sin(t * 1.6))
        y = round(568 + 40 * math.cos(t * 1.6))
        d.line((x + 65, y + 65, x + 164, y + 164), AMBER, width=30)
        d.ellipse(
            (x - 120, y - 120, x + 120, y + 120), fill="#15354A", outline=CYAN, width=13
        )
        for i in range(3):
            left = x - 76 + i * 54
            h = round(73 + 32 * math.cos(t * 2 + i))
            d.rounded_rectangle(
                (left, y + 45 - h, left + 39, y + 45), 7, fill=(CYAN, WHITE, LIME)[i]
            )
    elif style == "example":
        y = int(608 + 10 * math.sin(2 * t))
        for k in (2, 1, 0):
            left = 163 - k * 21
            top = y - 157 + k * 26
            d.rounded_rectangle(
                (left, top, left + 431, top + 295),
                22,
                fill=[DARK, "#2D5A6C", "#133445"][k],
                outline=[WHITE, CYAN, LIME][k],
                width=5,
            )
        for i, c in enumerate([CYAN, AMBER, LIME]):
            d.ellipse((194 + i * 27, y - 125, 207 + i * 27, y - 112), fill=c)
        d.line((195, y - 88, 557, y - 88), fill="#496F79", width=3)
        face(d, 292, y + 12, 1, t)
        for i in range(4):
            x = 383 + int(163 * smooth(5 * p - i * 0.74))
            d.rounded_rectangle(
                (383, y - 42 + 36 * i, max(389, x - 17 * (i % 2)), y - 26 + 36 * i),
                7,
                fill=WHITE if i % 2 else CYAN,
            )
    elif style == "compare":
        orbit(d, t)
        d.polygon([(360, 554), (286, 778), (434, 778)], fill="#507280")
        d.rounded_rectangle((250, 772, 470, 793), 8, fill=WHITE)
        slope = 0.35 * math.cos(t * 2) * (1 - smooth(p))
        d.line((140, 553 - slope * 220, 580, 553 + slope * 220), WHITE, 10)
        for sign, col in [(-1, CYAN), (1, AMBER)]:
            x = 360 + sign * 180
            y = 553 + sign * 180 * slope
            d.line((x - 81, y + 135, x, y, x + 81, y + 135), MUTED, width=4)
            d.chord((x - 84, y + 79, x + 84, y + 191), 0, 180, fill=col)
        d.ellipse((337, 530, 383, 576), fill=DARK, outline=LIME, width=7)
    elif style == "summary":
        orbit(d, t)
        d.rounded_rectangle((194, 435, 526, 810), 25, fill=DARK, outline=WHITE, width=6)
        d.rounded_rectangle((278, 411, 442, 460), 12, fill=AMBER)
        for i in range(3):
            y = 533 + i * 98
            c = CYAN if p * 3.8 > i + 0.2 else "#406B7A"
            oval(d, 266, y, 30, 30, c, 5)
            if p * 3.8 > i + 0.2:
                d.line(
                    [(251, y), (263, y + 12), (283, y - 13)],
                    fill=c,
                    width=7,
                    joint="curve",
                )
            d.rounded_rectangle((319, y - 14, 475, y - 1), 6, WHITE)
            d.rounded_rectangle((319, y + 9, 406 + i * 15, y + 17), 4, MUTED)


def graphic(im, sc, p, t, cat, idx=0):
    d = ImageDraw.Draw(im)
    style = sc.get("visual")
    if style in ("score", "shoot", "possession", "clock", "recap"):
        sport(d, style, p, t)
    elif style in ("clapper", "eyes", "split", "together", "endcut"):
        cinema(d, style, p, t)
    elif style in (
        "phone_screen",
        "phone_album",
        "phone_wifi",
        "phone_apps",
        "phone_recap",
    ):
        phone_demo(d, style, p, t)
    elif style in ("fps_camera", "fps_samples", "fps_speech", "fps_motion", "fps_slow"):
        camera_lesson(d, style, p, t)
    elif style in ("fg_intro", "fg_rate", "fg_two", "fg_three", "fg_compare"):
        shooting_lesson(d, style, p, t)
    elif style in ("cut_room", "cut_coast", "cut_j", "cut_l", "cut_pair"):
        split_lecture(d, style, p, t)
    elif style == "coin":
        orbit(d, t)
        a = token("¥6").rotate(
            -11 + 5 * math.sin(t * 1.3), resample=Image.Resampling.BICUBIC, expand=True
        )
        im.paste(
            a, (360 - a.width // 2, round(615 + 12 * math.sin(t * 2) - a.height / 2)), a
        )
        for x, y, z in [(174, 448, 22), (559, 696, 14), (535, 471, 9), (158, 695, 11)]:
            z = z * (1 + 0.22 * math.sin(x + t * 4))
            d.polygon(
                [
                    (x, y - z),
                    (x + 0.22 * z, y - z * 0.22),
                    (x + z, y),
                    (x + 0.22 * z, y + 0.22 * z),
                    (x, y + z),
                    (x - 0.22 * z, y + 0.22 * z),
                    (x - z, y),
                    (x - 0.22 * z, y - 0.22 * z),
                ],
                fill=WHITE,
            )
    elif style == "income":
        n = int(100 * smooth(p * 1.95))
        for i in range(100):
            x = 103 + i % 20 * 26
            y = 451 + i // 20 * 26
            d.rounded_rectangle(
                (x, y, x + 18, y + 18), 5, fill=CYAN if i < n else "#315263"
            )
        write(d, 360, 639, f"{n * 10:,} 次有效播放", 38)
        write(d, 360, 780, "¥2", 145, AMBER, "num")
    elif style == "chart":
        write(d, 360, 444, "3,000", 104, LIME, "num")
        write(d, 360, 540, "次有效播放", 32)
        for i in range(3):
            x = 103 + i * 184
            steps = smooth(p * 3.35 - i * 0.78)
            y = 812 - int(steps * 64 * (i + 1))
            c = [MUTED, CYAN, LIME][i]
            d.rounded_rectangle((x, y, x + 146, 820), 6, c)
            if steps > 0.65:
                write(d, x + 73, y + 27, "¥" + str(2 * (i + 1)), 28, DARK, "num")
            write(d, x + 73, 851, f"{i + 1},000", 26, MUTED, "num")
        for x in range(88, 644, 18):
            d.line((x, 610, x + 9, 610), fill=LIME, width=2)
    elif style == "zero":
        orbit(d, t)
        for i in range(24):
            a = math.pi * i / 12 + t * 0.16
            d.line(
                [
                    (360 + math.cos(a) * r, 624 + math.sin(a) * r)
                    for r in [190, 205 + 7 * math.sin(i + t * 4)]
                ],
                fill="#63949F",
                width=4,
            )
        write(d, 360, 578, "¥0", 150, AMBER, "num")
        write(d, 360, 716, "未开通收益时", 33)
    elif style == "formula":
        write(d, 360, 467, "单条总成本", 47)
        d.line((115, 531, 115 + int(490 * smooth(p * 5)), 531), fill=CYAN, width=4)
        write(d, 360, 591, "每千次有效播放收入", 40)
        write(d, 360, 715, "× 1,000", 80, LIME, "num")
        write(d, 360, 823, "每千次收入需大于 0", 28, MUTED)
    elif style in ("lens", "example", "compare", "summary") or idx % 5:
        if style not in ("lens", "example", "compare", "summary"):
            style = ("", "lens", "example", "compare", "summary")[idx % 5]
        editorial_graphic(d, style, p, t)
    else:
        orbit(d, t)
        angle = math.sin(t * 1.85)
        if "体育" in cat:
            x, y = 360, round(634 - 44 * abs(angle))
            d.ellipse((x - 133, y - 133, x + 133, y + 133), fill=AMBER)
            oval(d, x, y, 48 + 28 * angle, 133, DARK, 7)
            oval(d, x, y, 133, 50 - 18 * angle, DARK, 7)
            d.line((x - 133, y, x + 133, y), DARK, 6)
            d.line((x, y - 133, x, y + 133), DARK, 6)
        elif "娱乐" in cat:
            for k in range(3):
                shift = round((k - 1) * (22 + 6 * angle))
                d.rounded_rectangle(
                    (212 + shift, 533 + shift, 508 + shift, 715 + shift),
                    21,
                    [LIME, CYAN, WHITE][k],
                )
            d.polygon([(346, 594), (346, 696), (429, 645)], fill=DARK)
        else:
            for i in range(7):
                s = 270 + i * 30
                h = round(39 + 14 * math.sin(i + t * 3))
                for sign in [-1, 1]:
                    d.line(
                        (360 + sign * 110, s + 264, 360 + sign * (110 + h), s + 264),
                        fill=CYAN,
                        width=4,
                    )
                    d.line(
                        (s, 624 + sign * 110, s, 624 + sign * (110 + h)),
                        fill=CYAN,
                        width=4,
                    )
            d.rounded_rectangle(
                (244, 508, 476, 740), 24, fill=DARK, outline=LIME, width=6
            )
            d.rounded_rectangle((277, 541, 443, 707), 14, fill="#204154")
            write(d, 360, 623, "?", 96, WHITE, "num")


def static(bg, job, sc, idx, n):
    im = bg.copy()
    d = ImageDraw.Draw(im)
    for i in range(3):
        x = 57 + 12 * i
        d.polygon(
            [(x, 92), (x + 9, 92), (x + 19, 66), (x + 10, 66)],
            fill=[CYAN, LIME, WHITE][i],
        )
    write(
        d,
        115,
        77,
        job["category"] + "  /  " + job.get("label", "快讯"),
        24,
        MUTED,
        "cn",
        410,
        "lm",
    )
    write(d, 654, 77, f"{idx + 1:02}  /  {n:02}", 24, WHITE, "num", 135, "rm")
    write(d, 360, 195, sc["headline"], 62, WHITE, limit=592)
    write(d, 360, 282, sc.get("highlight", ""), 68, LIME, limit=592)
    return im


def frame_img(bg, job, sc, i, seg, num, tc):
    begin, end, lines = seg
    im = bg.copy()
    t = (num - begin) / FPS
    graphic(im, sc, (num - begin) / (end - begin), t, job["category"], idx=i)
    d = ImageDraw.Draw(im)
    caption = next(txt for a, b, txt in lines if a <= num < b)
    caption = caption.rstrip("。？！,，；、")
    if len(caption) > 14:
        mid = len(caption) // 2
        split = [
            j + 1
            for j, ch in enumerate(caption)
            if ch in "， ,、" and abs(j - mid) <= 4
        ]
        if split:
            mid = split[0]
        write(d, 360, 967, caption[:mid], 39, limit=585)
        write(d, 360, 1024, caption[mid:], 39, limit=585)
    else:
        write(d, 360, 989, caption, 42, limit=587)
    count = len(job["scenes"])
    width = 604 / count
    for j in range(count):
        a = 58 + int(j * width)
        b = 58 + int((j + 1) * width) - 6
        d.line((a, 1107, b, 1107), "#37515E", 5)
        if j <= i:
            cutoff = b if j < i else a + int((b - a) * (num - begin) / (end - begin))
            d.line((a, 1107, cutoff, 1107), LIME, 5)
    write(d, 58, 1151, "AI 合成配音", 22, MUTED, "regular", 340, "lm")

    def clock(value):
        return f"{value // 60:02d}:{value % 60:02d}"

    write(
        d,
        656,
        1151,
        clock(num // FPS) + " / " + clock(round(tc / FPS)),
        22,
        MUTED,
        "num",
        280,
        "rm",
    )
    return im


def ts(f):
    ms = round(f / FPS * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _check_captions(path, duration, pcm):
    stamp = r"(\d{2}):([0-5]\d):([0-5]\d),(\d{3})"

    def seconds(parts):
        h, m, s, ms = map(int, parts)
        return 3600 * h + 60 * m + s + ms / 1000

    blocks = path.read_text(encoding="utf-8-sig").strip().split("\n\n")
    prev = 0.0
    for number, block in enumerate(blocks, 1):
        lines = block.splitlines()
        if len(lines) < 3 or lines[0] != str(number) or not "".join(lines[2:]).strip():
            raise ValueError(f"第 {number} 条字幕缺少正文或序号有误。")
        match = re.fullmatch(stamp + " --> " + stamp, lines[1])
        if match is None:
            raise ValueError(f"第 {number} 条字幕时间码不合法。")
        a, b = seconds(match.groups()[:4]), seconds(match.groups()[4:])
        if a < prev or a - prev > 0.08 or b <= a or b > duration + 0.08:
            raise ValueError(f"第 {number} 条字幕重叠、间隔过长或超出影片范围。")
        clip = pcm[round(a * 16000) : round(b * 16000)]
        if not len(clip) or max(int(clip.max()), -int(clip.min())) < 100:
            raise ValueError(f"第 {number} 条字幕没有可检测的旁白。")
        prev = b
    if abs(prev - duration) > 0.08:
        raise ValueError("字幕终点与影片时长不符。")
    return len(blocks)


def verify(outdir):
    """Decode both streams to EOF. Fail closed on broken video, silent audio or invalid cues."""
    root = Path(outdir).resolve()
    target = root / "video.mp4"
    for path in (target, root / "cover.jpg", root / "captions.srt"):
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"成品文件缺失或为空：{path.name}")
    with Image.open(root / "cover.jpg") as cover:
        if cover.format != "JPEG" or cover.size != (W, H):
            raise ValueError("封面格式或尺寸不符。")
        cover.load()
    # The imageio-ffmpeg wheel ships ffmpeg but does not require ffprobe.
    # showinfo describes each decoded frame. stdout contains the mono PCM track.
    cmd = [
        get_ffmpeg(),
        "-hide_banner",
        "-nostdin",
        "-nostats",
        "-xerror",
        "-y",
        "-err_detect",
        "explode",
        "-i",
        str(target),
        "-map",
        "0:v:0",
        "-vf",
        "showinfo=checksum=0",
        "-f",
        "null",
        os.devnull,
        "-map",
        "0:a:0",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "s16le",
        "pipe:1",
    ]
    check = subprocess.run(cmd, capture_output=True, timeout=180)
    report = check.stderr.decode("utf-8", errors="replace")
    if check.returncode:
        raise ValueError("音视频完整解码失败。" + report[-580:])
    times = re.findall(
        r"\bn:\s*(\d+)\s+pts:\s*-?\d+\s+pts_time:([0-9eE+.\-]+).*?\bs:(\d+x\d+)\b",
        report,
    )
    if not times:
        raise ValueError("没有解码出视频帧，请检查 FFmpeg 版本。")
    for i, (idx, pts, size) in enumerate(times):
        if size != f"{W}x{H}" or int(idx) != i or abs(float(pts) - i / FPS) > 0.01:
            raise ValueError(f"第 {i + 1} 帧的视频尺寸或时间戳不符。")
    duration = len(times) / FPS
    pcm = np.frombuffer(check.stdout, dtype="<i2")
    audio_duration = len(pcm) / 16000
    if not len(pcm) or abs(audio_duration - duration) > 0.16:
        raise ValueError(
            f"音视频时长不匹配，视频 {duration:.2f} 秒，音频 {audio_duration:.2f} 秒。"
        )
    signal = pcm.astype(np.float32) / 32768
    peak = float(np.max(np.abs(signal)))
    rms = float(np.sqrt(np.mean(signal * signal)))
    if peak < 0.01 or rms < 0.001:
        raise ValueError("音频全静音或音量过低。")
    cues = _check_captions(root / "captions.srt", duration, pcm)
    return {
        "ok": True,
        "duration": duration,
        "audio_duration": round(audio_duration, 3),
        "resolution": f"{W}x{H}",
        "fps": FPS,
        "frames": len(times),
        "audio_peak_db": round(20 * math.log10(peak), 2),
        "audio_rms_db": round(20 * math.log10(rms), 2),
        "cues": cues,
        "bytes": target.stat().st_size,
    }


def validate_job(job):
    """Local renderer contract. Upstream editorial policy may be more restrictive."""

    def check(obj, key, limit, required=True):
        if not isinstance(obj, dict):
            raise ValueError("任务和分镜须为 JSON 对象。")
        value = obj.get(key, "")
        if (
            not isinstance(value, str)
            or len(value) > limit
            or (required and not value.strip())
            or any(ord(c) < 32 and c not in "\n\r\t" for c in value)
        ):
            raise ValueError(f"{key} 须为可读文本，最多 {limit} 个字符。")

    check(job, "title", 100)
    check(job, "category", 32)
    check(job, "label", 64, False)
    scenes = job.get("scenes")
    if not isinstance(scenes, list) or not 1 <= len(scenes) <= 24:
        raise ValueError("请提供 1–24 个分镜")
    for sc in scenes:
        check(sc, "headline", 40)
        check(sc, "highlight", 40, False)
        check(sc, "visual", 64, False)
        check(sc, "text", 250)
        if not re.search(r"\w", sc["text"]):
            raise ValueError("旁白不能只有标点。")


def render(job_path, outdir):
    job = json.loads(Path(job_path).read_text(encoding="utf-8-sig"))
    validate_job(job)
    scenes = job["scenes"]
    out = Path(outdir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    exe = get_ffmpeg()
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        temp = Path(scratch)
        import pythoncom

        pythoncom.CoInitialize()
        try:
            segments, voice = synthesize(scenes, temp)
        finally:
            pythoncom.CoUninitialize()
        total = segments[-1][1]
        cues = [line for _, _, lines in segments for line in lines]
        (temp / "captions.srt").write_text(
            "".join(
                f"{i + 1}\n{ts(a)} --> {ts(b)}\n{txt}\n\n"
                for i, (a, b, txt) in enumerate(cues)
            ),
            encoding="utf8",
        )
        base = background()
        cmd = [
            exe,
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{W}x{H}",
            "-r",
            str(FPS),
            "-i",
            "pipe:0",
            "-i",
            str(temp / "voice.wav"),
            "-c:v",
            "libx264",
            "-threads",
            "4",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-af",
            "loudnorm=I=-17:TP=-1.5:LRA=8",
            "-ar",
            "44100",
            "-movflags",
            "+faststart",
            str(temp / "video.mp4"),
        ]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
            try:
                for i, (sc, seg) in enumerate(zip(scenes, segments)):
                    plate = static(base, job, sc, i, len(scenes))
                    if i == 0:
                        cover = plate.copy()
                        graphic(cover, sc, 1, 0.3, job["category"])
                        draw = ImageDraw.Draw(cover)
                        write(draw, 360, 996, job["title"], 36, WHITE, "cn", 590)
                        write(draw, 360, 1079, "AI 合成配音", 23, MUTED, "regular")
                        cover.save(temp / "cover.jpg", quality=95)
                    for f in range(seg[0], seg[1]):
                        proc.stdin.write(
                            frame_img(plate, job, sc, i, seg, f, total).tobytes()
                        )
            finally:
                proc.stdin.close()
            if proc.wait() != 0:
                raise RuntimeError("FFmpeg 视频编码失败")
        checks = verify(temp)
        if checks["frames"] != total or checks["cues"] != len(cues):
            raise ValueError("解码后的帧数或字幕数量与分镜计划不匹配。")
        for name in ("captions.srt", "cover.jpg", "video.mp4"):
            os.replace(temp / name, out / name)
        return {
            "duration": total / FPS,
            "voice": voice,
            "resolution": f"{W}x{H}",
            "fps": FPS,
            "scenes": len(scenes),
            "verification": checks,
        }


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("python renderer.py <job.json> <outdir>")
    result = (
        verify(sys.argv[2])
        if sys.argv[1] == "--verify"
        else render(sys.argv[1], sys.argv[2])
    )
    print(json.dumps(result))
