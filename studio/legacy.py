"""One-way import from the first 一人片场 edition. The old folder is only ever read; undo with `mc.py restore <backup>`.

Old videos were made without the fact checks used here, so they arrive marked as legacy: visible, playable, never publishable.
Old topic samples arrive as expired rows. Their view counts are kept as earlier snapshots, which is what they are.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import config, db, events, topics

CREATOR = {"科技": "technology", "体育": "sports", "娱乐": "entertainment"}
UNCHECKED = {"verdict": "warn", "checks": [{"name": "旧版导入", "status": "warn", "detail": "旧版成片，没有经过现在的事实核查和质检，不能发布"}]}


def _read(f: Path, default):
    try:
        return json.loads(f.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def _at(s: str | None) -> str:
    try:
        return db.iso(datetime.fromisoformat(s))
    except (TypeError, ValueError):
        return db.now()


def _script(job: dict, posts: dict) -> dict:
    scenes = [{"narration": s.get("text", ""), "headline": s.get("headline", ""), "claims": [], "opinion": True, "icon": "film", "image": {"query": "", "must": ""},
               "visual": {"type": "point", "value": "", "label": s.get("highlight", ""), "items": []}} for s in job.get("scenes", [])]
    return {"title": job["title"], "cover": job["title"][:10], "youtube_description": posts.get("YouTube", ""), "x_text": posts.get("X", ""), "tiktok_caption": posts.get("TikTok", ""),
            "hashtags": [], "scenes": scenes, "derivations": []}


def _topic(t: dict) -> tuple[int, bool]:
    cid = CREATOR[t["category"]]
    uid, at = f"{cid}:{hashlib.sha1(topics.canonical(t['url']).encode()).hexdigest()[:16]}", _at(t.get("collected"))
    row = db.one("SELECT id FROM topics WHERE uid=?", uid)
    tid = row["id"] if row else db.insert("topics", uid=uid, creator_id=cid, scope="channel", platform=str(t.get("platform", "")).lower(), source_id="legacy", source_label=f"旧版样本 · {t.get('source', '')}", title=t["title"][:220], url=t["url"],
                                          summary="", links=[], metric_name="播放量", published_at=_at(t.get("published")), first_seen_at=at, last_seen_at=at, cluster=uid[-12:], status="expired", reason="旧版采集的样本，只作记录", legacy_ref=t["url"])
    if t.get("views") is not None and not db.one("SELECT 1 FROM topic_snapshots WHERE topic_id=? AND collected_at=?", tid, at):
        db.insert("topic_snapshots", topic_id=tid, collected_at=at, value=t["views"])
    return tid, not row


def _video(d: Path) -> bool:
    job, posts, shot = _read(d / "job.json", None), _read(d / "posts.json", {}), _read(d / "render.json", {})
    if not job or not (d / "video.mp4").exists() or db.one("SELECT 1 FROM productions WHERE legacy_ref=?", d.name):
        return False
    cid, at = CREATOR[job["category"]], _at(job.get("created"))
    pid = f"old-{at[:10].replace('-', '')}-{hashlib.sha1(d.name.encode()).hexdigest()[:6]}"
    out = config.data_dir() / "productions" / pid / "v1"
    out.mkdir(parents=True, exist_ok=True)
    for name in ("video.mp4", "cover.jpg", "captions.srt"):
        if (d / name).exists():
            shutil.copyfile(d / name, out / name)
    tid = _topic(job["topic"])[0] if (job.get("topic") or {}).get("url") else None
    sha = hashlib.sha256((out / "video.mp4").read_bytes()).hexdigest()
    with db.tx() as c:
        db.insert("productions", c, id=pid, creator_id=cid, topic_id=tid, origin="legacy", status="done", stage="close", title=job["title"], angle=job.get("angle") or job.get("label"), version=1, created_at=at, updated_at=at, legacy_ref=d.name)
        db.insert("revisions", c, production_id=pid, n=1, author=job.get("origin", "旧版"), script=_script(job, posts), checks=UNCHECKED, created_at=at)
        db.insert("assets", c, production_id=pid, revision=1, kind="voice", name=shot.get("voice", "旧版配音"), license="Windows 自带语音，再分发条款没有核实", status="unclear")
        db.insert("renders", c, production_id=pid, version=1, revision=1, folder=out.relative_to(config.data_dir()).as_posix(), sha256=sha, duration=shot.get("duration"), qc=UNCHECKED, created_at=at,
                  posts={k: {"title": job["title"] if k == "youtube" else "", "text": posts.get(v, ""), "hashtags": []} for k, v in {"youtube": "YouTube", "tiktok": "TikTok", "x": "X"}.items()})
        for f in sorted(d.glob("preview-*.json")):
            p = _read(f, {})
            did = db.insert("distributions", c, key=f"legacy|{d.name}|{f.stem}", production_id=pid, version=1, creator_id=cid, account="旧版", platform=str(p.get("platform", "")).lower(), mode="rehearsal", visibility=p.get("visibility"),
                            state="rehearsed", attempts=1, created_at=_at(p.get("time")), updated_at=_at(p.get("time")), published_at=_at(p.get("time")))
            db.insert("receipts", c, distribution_id=did, attempt=1, stage="旧版离线预演", ok=1, detail={"mode": p.get("mode"), "submitted": p.get("submitted")}, ts=_at(p.get("time")))
    for u in _read(d.parent / "usage.json", []):
        if u.get("uid") == d.name:
            db.insert("model_calls", ts=_at(u.get("time")), production_id=pid, role={"编剧": "writer"}.get(u.get("role"), "editor"), tier="filter", provider="local", model="qwen2.5-1.5b（旧版）", input_tokens=u.get("input", 0),
                      output_tokens=u.get("output", 0), tokens_kind="measured", status="ok", api_equivalent_micros=0)
    return True


def run(folder: Path) -> dict:
    data = folder / "data" if (folder / "data").is_dir() else folder
    if not (data / "topics.json").exists():
        raise FileNotFoundError(f"{folder} 里没有旧版的 data/topics.json")
    if data.resolve() == config.data_dir().resolve():
        raise ValueError("旧目录和现在的数据目录是同一个")
    with closing(db.connect()) as c:
        saved = db.backup(c, "before-legacy")
    new = sum(_topic(t)[1] for t in _read(data / "topics.json", {}).get("rows", []) if t.get("category") in CREATOR and t.get("url"))
    vids = [d.name for d in sorted(data.iterdir()) if d.is_dir() and _video(d)]
    events.emit("operator", f"导入旧版数据：{new} 条旧样本，{len(vids)} 条旧视频", how="human", detail={"from": folder.name, "by": events.actor.get()})
    return {"topics": new, "videos": vids, "backup": str(saved), "undo": f"python mc.py restore \"{saved}\""}