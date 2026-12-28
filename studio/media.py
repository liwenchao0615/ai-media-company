"""Voice, music and sound effects. Everything is synthesised locally, so there is nothing to license per video."""
from __future__ import annotations

import functools
import hashlib
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

from . import config

SR = 24000
MODEL = "kokoro-int8-multi-lang-v1_1"


def ffmpeg_exe() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


# ---------------------------------------------------------------- text to speech
def tts_engine() -> str:
    if (config.models_dir() / MODEL / "model.int8.onnx").exists():
        return "kokoro"
    return "sapi" if sys.platform == "win32" else "none"


@functools.lru_cache(maxsize=1)
def _kokoro():
    import sherpa_onnx as so

    m = config.models_dir() / MODEL
    cfg = so.OfflineTtsConfig(
        model=so.OfflineTtsModelConfig(num_threads=2, kokoro=so.OfflineTtsKokoroModelConfig(
            model=str(m / "model.int8.onnx"), voices=str(m / "voices.bin"), tokens=str(m / "tokens.txt"),
            lexicon=f"{m / 'lexicon-us-en.txt'},{m / 'lexicon-zh.txt'}")),
        rule_fsts=",".join(str(m / f"{n}-zh.fst") for n in ("date", "phone", "number")), max_num_sentences=1)
    if not cfg.validate():
        raise RuntimeError("语音模型文件不完整，请重新运行 python install.py")
    return so.OfflineTts(cfg)


def _sapi(text: str, speed: float) -> np.ndarray:
    """Windows built-in voice: lower quality, needs no download."""
    with tempfile.TemporaryDirectory() as d:
        txt, wav = Path(d) / "t.txt", Path(d) / "o.wav"
        txt.write_text(text, encoding="utf-8")
        ps = ("param($t,$o,$r) Add-Type -AssemblyName System.Speech;"
              "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
              "$v=$s.GetInstalledVoices()|?{$_.VoiceInfo.Culture.Name -eq 'zh-CN'}|select -First 1;"
              "if($v){$s.SelectVoice($v.VoiceInfo.Name)};$s.Rate=[int]$r;"
              "$f=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(24000,'Sixteen','Mono');"
              "$s.SetOutputToWaveFile($o,$f);$s.Speak([IO.File]::ReadAllText($t));$s.Dispose()")
        script = Path(d) / "s.ps1"
        script.write_text(ps, encoding="ascii")
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(txt), str(wav),
                        str(round((speed - 1) * 10))], check=True, capture_output=True, timeout=90)
        with wave.open(str(wav)) as w:
            return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768


# ---- what the engine can pronounce. It silently skips anything missing from its dictionary, so nothing may reach it unchecked.
UNITS = {"%": "百分之", "℃": "摄氏度", "°C": "摄氏度", "°": "度", "×": "乘", "÷": "除以", "≈": "约等于", "=": "等于", "+": "加", "&": "和", "～": "到", "~": "到", "km/h": "公里每小时"}


@functools.lru_cache(maxsize=1)
def _lexicon() -> tuple[set, set] | None:
    m = config.models_dir() / MODEL
    if tts_engine() != "kokoro":
        return None
    words = lambda f: {line.split(" ", 1)[0].lower() for line in (m / f).read_text(encoding="utf-8").splitlines() if line}
    return words("lexicon-us-en.txt"), {c for w in words("lexicon-zh.txt") for c in w}


def _latin(word: str) -> str:
    """A known word stays. MacBook becomes Mac Book. Capitals such as GPU are spelled out. Anything else is left for unpronounceable() to report."""
    lex = _lexicon()
    if not lex or word.lower() in lex[0]:
        return word
    parts = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", word)
    if len(parts) > 1:
        return " ".join(_latin(p) for p in parts)
    return " ".join(word) if word.isupper() or len(word) == 1 else word


def spoken(text: str) -> str:
    """The same sentence written the way it is read aloud. Captions keep the original."""
    t = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    t = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"百分之\1", t)
    t = re.sub(r"[$＄]\s*(\d+(?:\.\d+)?)(\s*[万亿]+)?", r"\1\2美元", t)
    t = re.sub(r"[¥￥]\s*(\d+(?:\.\d+)?)(\s*[万亿]+)?", r"\1\2元", t)
    for k, v in UNITS.items():
        t = t.replace(k, v)
    return re.sub(r"[A-Za-z]+", lambda m: _latin(m[0]), t)


def unpronounceable(text: str) -> list[str]:
    """Pieces of narration the voice would drop without a sound."""
    lex, t = _lexicon(), spoken(text)
    odd = [w for w in re.findall(r"[A-Za-z]+", t) if lex and w.lower() not in lex[0]]
    odd += [c for c in re.findall(r"[\u3400-\u9fff]", t) if lex and c not in lex[1]]
    odd += re.findall(r"[^\w\s，。！？；：、,.!?;:“”‘’'\"（）()《》〈〉【】…—·-]", t)
    return list(dict.fromkeys(odd + re.findall(r"\d+-\d+", t)))  # 114-109: is it a score, a range or a subtraction? The writer has to say


def _model_size(eng: str) -> str:
    """Part of the cache key, so sentences spoken by an older voice model are not mixed into a new video."""
    f = config.models_dir() / MODEL / "model.int8.onnx"
    return f":{f.stat().st_size}" if eng == "kokoro" and f.exists() else ""


def speak(text: str, voice: int, speed: float) -> np.ndarray:
    """Returns mono float32 at SR, trimmed and levelled. Cached on disk by content, so a re-render never re-speaks an unchanged line."""
    eng = tts_engine()
    if eng == "none":
        raise RuntimeError("没有可用的语音引擎，请运行 python install.py 下载语音模型")
    key = hashlib.sha1(f"{eng}{_model_size(eng)}|{voice}|{speed}|{text}".encode()).hexdigest()
    f = config.data_dir() / "cache" / "tts" / f"{key}.npy"
    if f.exists():
        return np.load(f)
    if eng == "kokoro":
        a = _kokoro().generate(text, sid=voice, speed=speed)
        x = np.array(a.samples, dtype=np.float32)
    else:
        x = _sapi(text, speed)
    if not len(x):
        raise RuntimeError(f"语音合成没有输出：{text[:20]}")
    loud = np.where(np.abs(x) > 0.01)[0]
    if len(loud):
        x = x[max(0, loud[0] - int(.03 * SR)):loud[-1] + int(.06 * SR)]
    voiced = x[np.abs(x) > 0.02]
    x = x * (0.13 / max(1e-4, float(np.sqrt((voiced ** 2).mean())) if len(voiced) else 0.13))
    x = np.tanh(x * 1.15) / 1.05
    f.parent.mkdir(parents=True, exist_ok=True)
    np.save(f, x.astype(np.float32))
    return x


def warm(text: str, voice: int, speed: float) -> None:
    speak(spoken(text), voice, speed)


def pace_to_speed(voice: int, pace: float) -> float:
    """Voices differ a lot in natural speed. Measure each voice once, then hit the configured characters per second."""
    ref = "今天用一条短视频讲清楚一件事。它发生在上周，影响却会持续很久。"
    rate = len(re.sub(r"[^\w]", "", ref)) / (len(speak(ref, voice, 1.0)) / SR)
    return round(min(1.6, max(.8, pace / rate)), 2)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？!?])", text) if s.strip()]


def clauses(text: str, limit: int = 20) -> list[str]:
    """Split a sentence into caption-sized pieces at punctuation."""
    parts = [p for p in re.split(r"(?<=[，。！？；：、,!?])(?![^《》]*》)", text) if p.strip()]  # never inside a 《title》
    out: list[str] = []
    for p in parts:
        if out and len(out[-1]) + len(p) <= limit and not re.search(r"[。！？!?]$", out[-1]):
            out[-1] += p
        else:
            out.append(p)
    final = []
    for p in out:
        while len(p) > limit + 6:
            cut = p.rfind(" ", 6, limit) + 1 or limit
            if (a := p.rfind("《", 0, cut)) > p.rfind("》", 0, cut) and "》" in p[cut:]:  # keep a title in one caption
                cut = a if a >= 4 else p.index("》", cut) + 1
            final.append(p[:cut])
            p = p[cut:]
        final.append(p)
    return final


def narrate(text: str, voice: int, speed: float, lead: float, gap: float = 0.10) -> tuple[np.ndarray, list[tuple[float, float, str]]]:
    """Speaks sentence by sentence so caption timing is anchored to real audio, not guessed for the whole scene."""
    audio, caps, t = [np.zeros(int(lead * SR), np.float32)], [], lead
    for s in sentences(text):
        x = speak(spoken(s), voice, speed)
        dur, cs = len(x) / SR, clauses(s)
        weight = [len(re.sub(r"[^\w]", "", spoken(c))) + 0.8 for c in cs]
        for c, w in zip(cs, weight):
            d = dur * w / sum(weight)
            caps.append((t, t + d, re.sub(r"[，。；：、,]+$", "", c.strip())))
            t += d
        audio += [x, np.zeros(int(gap * SR), np.float32)]
        t += gap
    return np.concatenate(audio), caps


# ---------------------------------------------------------------- effects and music
def thud() -> np.ndarray:
    """Short impact for headline slams."""
    t = np.arange(int(.22 * SR)) / SR
    body = np.sin(2 * np.pi * (130 * t - 260 * t ** 2)) * np.exp(-t * 22)
    click = np.random.default_rng(1).normal(0, 1, len(t)) * np.exp(-t * 190) * .35
    return (body + click).astype(np.float32) * .55


def tick() -> np.ndarray:
    t = np.arange(int(.05 * SR)) / SR
    return (np.sin(2 * np.pi * 1500 * t) * np.exp(-t * 95)).astype(np.float32) * .16


def whoosh() -> np.ndarray:
    n = int(.28 * SR)
    x = np.random.default_rng(2).normal(0, 1, n)
    x = np.convolve(x, np.ones(14) / 14, "same")
    return (x * np.sin(np.linspace(0, np.pi, n)) ** 2).astype(np.float32) * .22


def music(theme: str, samples: int) -> np.ndarray:
    """A quiet generated bed: soft chords plus a light pulse. Different tempo and key for each creator."""
    bpm, root, prog = {"circuit": (96, 45, (0, 5, 3, 7)), "stadium": (118, 43, (0, 0, 5, 7)),
                       "cinema": (84, 48, (0, 9, 5, 7))}.get(theme, (96, 45, (0, 5, 3, 7)))
    n, beat = samples + SR, 60 / bpm
    out = np.zeros(n, np.float32)
    bar = int(beat * 4 * SR)
    t = np.arange(bar) / SR
    env = np.minimum(1, t / .4) * np.minimum(1, (t[-1] - t) / .5).clip(0, 1)
    minor = theme == "circuit"
    for b in range(n // bar + 1):
        r = root + prog[b % len(prog)]
        chord = np.zeros(bar)
        for iv in (0, 7, 12, 15 if minor else 16):
            f = 440 * 2 ** ((r + iv - 69) / 12)
            chord += np.sin(2 * np.pi * f * t) + .35 * np.sin(2 * np.pi * f * 2.003 * t)
        seg = chord * env * .045
        for k in range(8):
            i = int(k * beat / 2 * SR)
            m = min(int(.09 * SR), bar - i)
            tt = np.arange(m) / SR
            hit = np.sin(2 * np.pi * (95 * tt - 300 * tt ** 2)) * np.exp(-tt * 32) * .20 if k % 4 == 0 else \
                np.random.default_rng(k).normal(0, 1, m) * np.exp(-tt * 120) * .025
            seg[i:i + m] += hit
        e = min(bar, n - b * bar)
        if e > 0:
            out[b * bar:b * bar + e] += seg[:e].astype(np.float32)
    return out[:samples]


def mix(voice: np.ndarray, sfx: list[tuple[float, str]], theme: str) -> np.ndarray:
    bed = music(theme, len(voice))
    win = int(.15 * SR)
    level = np.sqrt(np.convolve(voice ** 2, np.ones(win) / win, "same"))
    out = voice + bed * (1 - .55 * np.clip(level / .08, 0, 1)) * .85  # duck under speech
    fade = int(.8 * SR)
    out[-fade:] *= np.linspace(1, 0, fade) ** .6
    bank = {"thud": thud(), "tick": tick(), "whoosh": whoosh()}
    for at, name in sfx:
        s, i = bank[name], int(at * SR)
        m = min(len(s), len(out) - i)
        if m > 0:
            out[i:i + m] += s[:m]
    return np.clip(out, -.98, .98).astype(np.float32)


def write_wav(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype("<i2").tobytes())
