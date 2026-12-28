"""The bundled example: one original story, run through the whole company in its own data folder.

It answers the writing tasks with prepared text, so it needs no model, no account and no network. Everything else is the real
code: evidence numbering, fact checks, voice, rendering, quality check, rehearsals and ledger. Your own data is not touched.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import config, db, facts, flow, llm, money, service

WHO = "演示程序"


def story() -> dict:
    d = config.ROOT / "examples" / "demo"
    return {**json.loads((d / "story.json").read_text(encoding="utf-8")), "page": (d / "page.txt").read_text(encoding="utf-8")}


def begin(s: dict) -> str:
    """Opens the production with its evidence already in place, so nothing is downloaded."""
    t = s["topic"]
    uid = f"demo:{db.val('SELECT COUNT(*) FROM topics')}"
    tid = db.insert("topics", uid=uid, creator_id=s["creator"], scope="manual", platform="web", source_id="demo", source_label=t["source"], title=t["title"], url=t["url"], summary="", links=[],
                    first_seen_at=db.now(), last_seen_at=db.now(), cluster=uid, outlets=1, status="ranked", score=100, explain={"manual": "随包示例"})
    pid = service.start(s["creator"], tid)["id"]
    good, bad = facts.guard(facts.split_sentences(s["page"]))
    db.insert("evidence", production_id=pid, n=1, url=t["url"], source=t["source"], fetched_at=db.now(), ok=1, error="", sentences=good, removed=bad)
    return pid


def reply(s: dict, task: dict) -> dict:
    a = s["answers"][task["role"]]
    return {**a, "pick": int(re.search(r"^\[(\d+)\]", task["prompt"], re.M)[1])} if task["role"] == "editor" else a


def run(folder: Path) -> dict:
    os.environ["STUDIO_DATA"] = str(folder)
    if db.val("SELECT COUNT(*) FROM productions WHERE origin='pipeline' AND topic_id NOT IN (SELECT id FROM topics WHERE source_id='demo')"):
        raise ValueError(f"{folder} 里已经有正式数据，请给演示换一个空文件夹")
    db.set_setting("providers", {k: "host" for k in config.models()["tiers"]})
    db.set_setting("approval", {"script": "auto", "final": "human"})
    s = story()
    s["answers"]["writer"]["title"] += "" if not (n := db.val("SELECT COUNT(*) FROM productions")) else f"（{n + 1}）"
    pid = begin(s)
    for _ in range(12):
        service.tick(scheduled=False)
        p = flow.prod(pid)
        if p["status"] != "waiting":
            break
        if p["wait_kind"] == "final":
            service.decide(pid, "final", "approve", "演示程序自动通过")
        for t in llm.host_pending():
            print(f"  {t['purpose']}", flush=True)
            llm.host_answer(t["id"], reply(s, t), "随包示例文字，不是模型写的")
    d = service.production(pid)
    if p["status"] != "done":
        raise RuntimeError(f"演示没有跑完：{p['error'] or p['wait_detail'] or p['status']}")
    r = d["renders"][-1]
    return {"id": pid, "video": str(folder / r["folder"] / "video.mp4"), "duration": r["duration"], "quality": r["qc"]["verdict"], "rehearsals": {x["platform"]: x["state"] for x in d["distributions"]},
            "cost": money.units(money.spent(pid=pid)), "paid": money.units(money.spent(pid=pid, cash=True)), "currency": money.home()}