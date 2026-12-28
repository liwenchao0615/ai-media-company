"""Producer: assets, voice, picture, captions, cover, then a technical check of the finished file. No model calls."""
from __future__ import annotations

import csv
import hashlib
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import assets, config, db, desk, events, facts, media, money, render

LABELS = {"youtube": "YouTube Shorts", "tiktok": "TikTok", "x": "X"}


def folder(pid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]{6,60}", pid):
        raise ValueError("视频编号不对")
    return config.data_dir() / "productions" / pid


def current(pid: str) -> dict | None:
    return db.one("SELECT * FROM renders WHERE production_id=? ORDER BY version DESC LIMIT 1", pid)


def make(p: dict, force: bool = False) -> dict:
    """Renders the latest revision. A version that is already rendered and intact is reused, so a restart never renders twice."""
    rev, have = desk.latest(p["id"]), current(p["id"])
    if have and have["revision"] == rev["n"] and not force and (config.data_dir() / have["folder"] / "video.mp4").exists():
        return have
    c, script = config.creator(p["creator_id"]), db.dec(rev["script"])
    version = (have["version"] if have else 0) + 1
    out_dir = folder(p["id"]) / f"v{version}"
    if out_dir.exists():  # left behind by an interrupted render of this same version
        shutil.rmtree(out_dir)
    with events.task("producer", "找有授权的图片", pid=p["id"]) as out:
        photos = assets.collect(p["id"], script, rev["n"], out_dir)
        rows = db.q("SELECT * FROM assets WHERE production_id=? AND revision=?", p["id"], rev["n"])
        out.update(photos=len(photos), fallback=[a["note"] for a in rows if a["status"] == "missing"])
        bad = assets.problems(p["id"], rev["n"])
        if bad:
            raise events.Fatal("素材授权不清楚：" + "；".join(bad))
    claims, credit = {x["n"]: x for x in desk.claims_of(p["id"])}, {a["scene"]: a for a in rows if a["kind"] == "image" and a["status"] == "ok"}
    lines = []
    for i, s in enumerate(script["scenes"], 1):
        names = list(dict.fromkeys(n for k in s["claims"] if k in claims for n in claims[k]["note"].split("、")))
        bits = ["来源：" + "、".join(re.sub(r"（.*?）|YouTube · ", "", n) for n in names[:2])] if names else []
        bits += [f"示意图：{credit[i]['author'][:26]} / {credit[i]['license']}"] if i in credit else []
        lines.append("　".join(bits))
    t0 = time.perf_counter()
    with events.task("producer", f"配音和渲染第 {version} 版", pid=p["id"]) as out:
        events.need("render")
        res = render.render(script, c, lines, photos, out_dir)
        sec = time.perf_counter() - t0
        out.update(seconds=round(sec, 1), duration=round(res["duration"], 2), frames=res["frames"])
    money.electricity(sec, role="producer", pid=p["id"], creator_id=c["id"])
    qc = check(res["path"], res["srt"], script, assets.problems(p["id"], rev["n"]), p["id"])
    posts = captions(p, script, rows, list(claims.values()))
    package(out_dir, posts, rows)
    rid = db.insert("renders", production_id=p["id"], version=version, revision=rev["n"], folder=out_dir.relative_to(config.data_dir()).as_posix(), posts=posts, qc=qc,
                    sha256=hashlib.sha256(res["path"].read_bytes()).hexdigest(), duration=round(res["duration"], 2), seconds=round(sec, 1), created_at=db.now())
    db.update("productions", p["id"], version=version)
    return db.one("SELECT * FROM renders WHERE id=?", rid)


# ------------------------------------------------------------------ technical check
def cues(srt: str) -> list[tuple[float, float, str]]:
    sec = lambda s: int(s[:2]) * 3600 + int(s[3:5]) * 60 + int(s[6:8]) + int(s[9:12]) / 1000
    return [(sec(a), sec(b), t.strip()) for a, b, t in re.findall(r"(\d\d:\d\d:\d\d,\d{3}) --> (\d\d:\d\d:\d\d,\d{3})\n(.+?)(?:\n\n|\n*\Z)", srt, re.S)]


def check(path: Path, srt: Path, script: dict, unlicensed: list[str], pid: str | None = None) -> dict:
    checks = []

    def add(name, ok, detail, level="fail"):
        checks.append({"name": name, "status": "pass" if ok else level, "detail": detail})

    with events.task("producer", "成片质检", pid=pid) as out:
        r = subprocess.run([media.ffmpeg_exe(), "-hide_banner", "-nostats", "-i", str(path), "-vf", "blackdetect=d=0.4:pix_th=0.05", "-af", "ebur128=framelog=quiet,silencedetect=n=-45dB:d=2.5",
                            "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
        log = r.stderr
        add("可播放", r.returncode == 0, "完整解码，没有错误" if r.returncode == 0 else log[-200:])
        size = re.search(r"Video: h264.*?(\d{3,4})x(\d{3,4})", log)
        wh = tuple(map(int, size.groups())) if size else (0, 0)
        add("竖屏规格", wh == (1080, 1920), f"{wh[0]}×{wh[1]}，H.264")
        d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", log)
        dur = int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3]) if d else 0
        add("时长", 30 <= dur <= 60, f"{dur:.1f} 秒" + ("" if 30 <= dur <= 60 else "，目标是 30 到 60 秒"), level="warn" if 15 <= dur <= 90 else "fail")
        add("声音", "Audio: aac" in log, "有 AAC 音轨" if "Audio: aac" in log else "没有音轨")
        lufs = re.findall(r"I:\s+(-?[\d.]+) LUFS", log)
        loud = float(lufs[-1]) if lufs else -99
        add("响度", -18 <= loud <= -11, f"{loud:.1f} LUFS，目标 -14", level="warn")
        quiet, black = re.findall(r"silence_duration: ([\d.]+)", log), re.findall(r"black_duration:([\d.]+)", log)
        add("静音段", not quiet, "没有长时间静音" if not quiet else f"有 {len(quiet)} 段超过 2.5 秒的静音", level="warn")
        add("黑屏", not black, "没有黑屏" if not black else f"有 {len(black)} 段黑屏")
        cs = cues(srt.read_text(encoding="utf-8"))
        norm = lambda s: re.sub(r"[\W_]+", "", s)
        said, shown = norm("".join(s["narration"] for s in script["scenes"])), norm("".join(c[2] for c in cs))
        bad = [f"第 {i} 条时间倒退或重叠" for i, (a, b) in enumerate(zip(cs, cs[1:]), 2) if b[0] < a[1] - .02] + [f"第 {i} 条只有 {b - a:.2f} 秒" for i, (a, b, _) in enumerate(cs, 1) if b - a < .25]
        if not cs or cs[-1][1] > dur + .1:
            bad.append("字幕超出了视频长度")
        if said != shown:
            bad.append("字幕和旁白文字不一致")
        add("字幕", not bad, f"{len(cs)} 条，和旁白逐字一致，时间连续" if not bad else "；".join(bad[:4]))
        add("素材授权", not unlicensed, "每个素材都有授权记录" if not unlicensed else "；".join(unlicensed))
        res = {"verdict": facts.worst(checks), "checks": checks}
        out.update(res)
    return res


# ------------------------------------------------------------------ platform copy and hand-off package
def x_weight(s: str) -> int:
    """X counts most Latin characters as 1 and everything else, including Chinese, as 2. The limit is 280."""
    return sum(1 if ord(ch) <= 0x10FF or 0x2000 <= ord(ch) <= 0x200D or 0x2010 <= ord(ch) <= 0x201F or 0x2032 <= ord(ch) <= 0x2037 else 2 for ch in s)


def captions(p: dict, script: dict, rows: list[dict], claims: list[dict]) -> dict:
    tags = [re.sub(r"[#\s]", "", t) for t in script["hashtags"]][:6]
    src = list(dict.fromkeys(x["url"] for x in claims))
    photo = [f"{a['name']}：{a['attribution']}，{a['source_url']}" for a in rows if a["kind"] == "image" and a["status"] == "ok"]
    desc = script["youtube_description"] + "\n\n资料来源：\n" + "\n".join(src) + ("\n\n图片：\n" + "\n".join(photo) if photo else "") + "\n\n由 AI 辅助制作，配音为合成语音。\n" + " ".join("#" + t for t in tags)
    x = f"{script['x_text']}\n\nAI 辅助制作 #{tags[0]}"
    return {"youtube": {"title": script["title"][:100], "text": desc[:4900], "hashtags": tags}, "tiktok": {"title": "", "text": f"{script['tiktok_caption']} " + " ".join("#" + t for t in tags) + " #AI辅助制作", "hashtags": tags},
            "x": {"title": "", "text": x if x_weight(x) <= 280 else script["x_text"], "hashtags": tags[:1]}}


STEPS = {
    "youtube": "打开 studio.youtube.com，点“创建 → 上传视频”，选 video.mp4。标题和说明从 youtube.txt 复制，字幕上传 captions.srt。\n   “经过加工或合成的内容”按实际情况勾选。可见范围先选“不公开”，检查后再改。",
    "tiktok": "打开 tiktok.com/tiktokstudio/upload，选 video.mp4，文案从 tiktok.txt 复制。\n   打开“AI 生成内容”开关，自己选择谁可以看。TikTok 不接受只给自己账号用的上传工具，所以这一步默认手动。",
    "x": "打开 x.com 发帖框，添加 video.mp4，文案从 x.txt 复制。手动发帖不收接口费。"}


def package(d: Path, posts: dict, rows: list[dict]) -> None:
    """Everything needed to publish by hand, so no platform integration is ever a dead end."""
    for k, v in posts.items():
        (d / f"{k}.txt").write_text((v["title"] + "\n\n" if v["title"] else "") + v["text"] + "\n", encoding="utf-8")
    with open(d / "licenses.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["类型", "分镜", "名称", "作者", "授权", "授权链接", "来源", "SHA-256"])
        w.writerows([a["kind"], a["scene"] or "", a["name"], a["author"] or "", a["license"], a["license_url"] or "", a["source_url"] or "", a["sha256"] or ""] for a in rows if a["status"] == "ok")
    (d / "manual-steps.md").write_text("# 手动发布步骤\n\n" + "\n".join(f"{i}. **{LABELS[k]}**：{STEPS[k]}\n" for i, k in enumerate(posts, 1)) +
                                       "\n发完后回到看板，在这条视频的“分发”里点“我已手动发布”，填上链接，数据和收入才能记到它名下。\n", encoding="utf-8")
