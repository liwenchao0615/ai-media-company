"""Openly licensed photos from Wikimedia Commons, with a permission record for every file.

Only CC0, public domain and CC BY are accepted. ShareAlike is skipped because it could bind the whole video, and so is any file
Commons marks with extra restrictions (people shown, trademarks and so on). An empty restriction field does not prove a photo is
free of people's rights, so the operator still looks at each picture before approving.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from pathlib import Path

import requests
from PIL import Image

from . import config, db, events
from .sources import clean

API = "https://commons.wikimedia.org/w/api.php"
OK_LICENSE = re.compile(r"^(cc0( 1\.0)?|public domain|pd[- ].*|cc by \d\.\d( [a-z]{2,3})?)$", re.I)
PEOPLE = re.compile(r"\b(portrait|headshot|selfie|actor|actress|singer|politician|president|player|athlete|coach|ceo|founder|woman|man|girl|boy|people|crowd|fans?)\b", re.I)
OWN = {"voice": ("Kokoro-82M 中文语音（sherpa-onnx 本机合成）", "Apache-2.0", "https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh"),
       "music": ("背景音乐和音效", "本机代码生成", ""), "graphics": ("图形、图表和动画", "本机代码绘制", ""), "font": ("Noto Sans SC", "OFL-1.1", "https://github.com/notofonts/noto-cjk")}
ALLOWED = {"Apache-2.0", "OFL-1.1", "本机代码生成", "本机代码绘制", "Windows 自带语音"}
_last = [0.0]


def user_agent() -> str:
    """Wikimedia asks for contact details. Set HTTP_USER_AGENT in .env to add yours and get a higher rate limit; none are sent otherwise."""
    return os.environ.get("HTTP_USER_AGENT", "").strip() or "OpenMediaTool/1.0 (self-hosted script)"


def _get(url, **kw):
    events.need("fetch_assets")
    wait = 6.5 - (time.monotonic() - _last[0])  # 10 requests a minute is the limit without contact details
    if wait > 0 and not os.environ.get("HTTP_USER_AGENT"):
        time.sleep(wait)
    _last[0] = time.monotonic()
    r = requests.get(url, headers={"User-Agent": user_agent()}, timeout=30, **kw)
    r.raise_for_status()
    return r


def search(query: str, must: str) -> list[dict]:
    r = _get(API, params={"action": "query", "format": "json", "formatversion": 2, "generator": "search", "gsrnamespace": 6, "gsrsearch": f"filetype:bitmap {query}", "gsrlimit": 12,
                          "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1280,
                          "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist|Restrictions|ImageDescription|ObjectName"}).json()
    need = [w for w in re.findall(r"[\w-]+", must.lower()) if len(w) > 1]
    out = []
    for p in sorted(r.get("query", {}).get("pages", []), key=lambda p: p.get("index", 99)):
        i = (p.get("imageinfo") or [{}])[0]
        m = {k: clean(str(v.get("value", "")), 600) for k, v in (i.get("extmetadata") or {}).items()}
        name = p["title"].removeprefix("File:")
        text = f"{name} {m.get('ObjectName', '')} {m.get('ImageDescription', '')}".lower().replace("_", " ")
        lic = m.get("LicenseShortName", "")
        why = ("授权不在白名单" if not OK_LICENSE.match(lic) else f"有附加限制：{m['Restrictions']}" if m.get("Restrictions") else "可能是人物照" if PEOPLE.search(text) else
               "和要找的东西对不上" if not all(w in text for w in need) else "尺寸不合适" if i.get("width", 0) < 900 or not .5 <= i["width"] / max(1, i["height"]) <= 2.4 else
               "格式不支持" if i.get("mime") not in ("image/jpeg", "image/png") else "")
        out.append({"name": name, "page": i.get("descriptionurl"), "url": i.get("thumburl") or i.get("url"), "author": m.get("Artist") or "未署名", "license": lic,
                    "license_url": m.get("LicenseUrl", ""), "reject": why})
    return out


def collect(pid: str, script: dict, revision: int, folder: Path) -> dict[int, str]:
    """Finds a photo for every scene that asked for one. No match means the scene is drawn in code instead. Returns {scene index: file}."""
    from .media import tts_engine
    folder.mkdir(parents=True, exist_ok=True)
    db.ex("DELETE FROM assets WHERE production_id=? AND revision=?", pid, revision)
    found, used = {}, set()
    for i, s in enumerate(script["scenes"]):
        q = s["image"]["query"].strip()
        if not q or s["visual"]["type"] not in ("photo", "hook", "point"):
            continue
        base = dict(production_id=pid, revision=revision, scene=i + 1, kind="image")
        try:
            hits = events.retry(lambda: search(q, s["image"]["must"]), role="producer", what="搜索图片", pid=pid, base=2)
        except requests.RequestException as e:
            db.insert("assets", **base, name=q, status="missing", note=f"图库暂时连不上（{type(e).__name__}），改用图形")
            continue
        pick = next((h for h in hits if not h["reject"] and h["name"] not in used), None)
        if not pick:
            reasons = "、".join(sorted({h["reject"] for h in hits if h["reject"]})) or "没有搜到"
            db.insert("assets", **base, name=q, status="missing", note=f"{len(hits)} 张候选都不能用：{reasons}。改用图形")
            continue
        used.add(pick["name"])
        f = folder / f"photo{i + 1}.jpg"
        raw = events.retry(lambda: _get(pick["url"]).content, role="producer", what="下载图片", pid=pid, base=2)
        tmp = f.with_suffix(".part")
        tmp.write_bytes(raw)
        with Image.open(tmp) as im:
            im.convert("RGB").save(f, quality=92)
        tmp.unlink()
        db.insert("assets", **base, name=pick["name"], file=f.relative_to(config.data_dir()).as_posix(), source_url=pick["page"], author=pick["author"][:160], license=pick["license"],
                  license_url=pick["license_url"], attribution=f"{pick['author'][:60]} / {pick['license']}，来自 Wikimedia Commons，有裁剪", sha256=hashlib.sha256(raw).hexdigest(), status="ok")
        found[i] = str(f)
    for kind, (name, lic, url) in OWN.items():
        if kind == "voice" and tts_engine() == "sapi":
            name, lic, url = "Windows 自带中文语音", "Windows 自带语音", ""
        db.insert("assets", production_id=pid, revision=revision, kind=kind, name=name, license=lic, source_url=url, status="ok")
    return found


def problems(pid: str, revision: int) -> list[str]:
    """Assets that must block a release: anything on screen without a clear permission."""
    rows = db.q("SELECT * FROM assets WHERE production_id=? AND revision=? AND status='ok'", pid, revision)
    bad = [f"{a['name']}：授权“{a['license'] or '未知'}”不明" for a in rows if not (OK_LICENSE.match(a["license"] or "") if a["kind"] == "image" else a["license"] in ALLOWED)]
    bad += [f"{a['name']}：缺少来源或作者" for a in rows if a["kind"] == "image" and not (a["source_url"] and a["author"] and a["sha256"])]
    return bad if rows else ["没有素材记录"]
