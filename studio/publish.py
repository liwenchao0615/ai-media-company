"""Distribution: one row per content version, account, platform and slot. Offline rehearsal is the default.

  queued -> uploading -> rehearsed                              (rehearsal, local stand-in)
                      -> uploaded | draft | private | public    (live)
                      -> failed    nothing was created, safe to retry
                      -> unknown   receipt lost: must be reconciled before anything else
"""
from __future__ import annotations

from . import accounts, config, db, events, money, platforms, produce

DONE = ("rehearsed", "uploaded", "draft", "private", "public")
WORDS = {"queued": "排队中", "uploading": "上传中", "rehearsed": "已排练", "uploaded": "已上传，处理中", "draft": "草稿箱", "private": "私密", "public": "已公开", "failed": "失败", "unknown": "结果不明",
         "cancelled": "已取消"}


def plan(p: dict, mode: str, only: str | None = None, visibility: str | None = None) -> list[dict]:
    """Creates the rows for the current version. Calling it twice gives the same rows, so a double click cannot post twice."""
    v, c = produce.current(p["id"]), config.creator(p["creator_id"])
    slot = db.one("SELECT * FROM slots WHERE production_id=?", p["id"])
    out = []
    for t in c["targets"]:
        if only and t["platform"] != only:
            continue
        key = f"{v['sha256'][:20]}|{t['account']}|{t['platform']}|{slot['key'] if slot else 'now'}|{mode}"
        see = visibility or t.get("visibility") or platforms.DEFAULT_VISIBILITY[t["platform"]]
        if see not in platforms.VISIBILITY[t["platform"]]:
            raise ValueError(f"{t['platform']} 不支持可见范围 {see}")
        db.ex("INSERT OR IGNORE INTO distributions(key,production_id,version,creator_id,account,platform,mode,visibility,scheduled_at,state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,'queued',?,?)",
              key, p["id"], v["version"], c["id"], t["account"], t["platform"], mode, see, slot["due_at"] if slot and mode == "live" else db.now(), db.now(), db.now())
        out.append(db.one("SELECT * FROM distributions WHERE key=?", key))
    return out


def _job(d: dict) -> platforms.Job:
    r = db.one("SELECT * FROM renders WHERE production_id=? AND version=?", d["production_id"], d["version"])
    f = config.data_dir() / r["folder"]
    return platforms.Job(d, f / "video.mp4", f / "cover.jpg", db.dec(r["posts"])[d["platform"]], d["creator_id"], r["duration"])


def allowed(d: dict) -> str:
    """Why a live upload may not start, or an empty string."""
    if not config.live_enabled():
        return "真实上传没有打开。需要在 .env 里把 PUBLISH_MODE 设为 live"
    ok = db.one("SELECT decision FROM approvals WHERE production_id=? AND version=? AND scope=? ORDER BY id DESC LIMIT 1", d["production_id"], d["version"], f"publish:{d['platform']}:{d['visibility']}")
    if not ok or ok["decision"] != "approve":
        return "这条视频还没有得到你对这个平台和可见范围的批准"
    if not accounts.connected(d["platform"], d["account"]):
        return f"还没有授权 {d['platform']} 账号“{d['account']}”"
    return ""


def submit(did: int, **kw) -> dict:
    """Runs one attempt. Only one caller can claim a row, and a finished or uncertain row can never be claimed."""
    d = db.one("SELECT * FROM distributions WHERE id=?", did)
    if d["mode"] == "live" and (why := allowed(d)):
        raise events.Fatal(why)
    if not db.ex("UPDATE distributions SET state='uploading', attempts=attempts+1, error=NULL, updated_at=? WHERE id=? AND state IN ('queued','failed')", db.now(), did):
        return db.one("SELECT * FROM distributions WHERE id=?", did)
    d = db.one("SELECT * FROM distributions WHERE id=?", did)
    return _settle(d, lambda j: platforms.adapter(j, **kw).submit(), "排练" if d["mode"] == "rehearsal" else "上传")


def reconcile(did: int, **kw) -> dict:
    """Asks the platform what really happened. Never uploads a second copy."""
    d = db.one("SELECT * FROM distributions WHERE id=?", did)
    if d["state"] not in ("unknown", "uploaded"):
        return d
    return _settle(d, lambda j: platforms.adapter(j, **kw).reconcile(), "对账")


def _settle(d: dict, fn, word: str) -> dict:
    label, how = produce.LABELS[d["platform"]], "live" if d["mode"] == "live" else "mock"
    try:
        with events.task("publisher", f"{label}：{word}", pid=d["production_id"], how=how) as out:
            events.need("upload" if d["mode"] == "live" else "rehearse")
            res = fn(_job(d))
            if res is None:
                res = {"state": d["state"], "error": "平台上暂时查不到。请到主页看一眼，再告诉系统有没有发出去"}
            out.update(state=res["state"], id=res.get("external_id"), note=res.get("error"))
    except platforms.Uncertain as e:
        res = {"state": "unknown", "error": str(e)}
    except events.Waiting as e:  # budget ran out before anything was created
        res = {"state": "failed", "error": str(e)}
    except (events.Fatal, ConnectionError) as e:
        res = {"state": "failed" if d["state"] != "unknown" else "unknown", "error": str(e)}
    except Exception as e:
        res = {"state": "unknown", "error": f"{type(e).__name__}: {e}"}
    if d["mode"] == "rehearsal" and res["state"] in DONE:
        res = {**res, "state": "rehearsed", "url": None}
    now = db.now()
    db.update("distributions", d["id"], state=res["state"], error=config.redact(res["error"]) if res.get("error") else None, external_id=res.get("external_id") or d["external_id"], url=res.get("url") or d["url"],
              visibility=res.get("visibility") or d["visibility"], published_at=d["published_at"] or (now if res["state"] in DONE else None))
    if res["state"] in DONE + ("failed",):
        accounts.remember(f"session:{d['id']}", None) if res["state"] != "uploaded" else None
        events.clear(f"dist:{d['id']}")
    if res["state"] in ("failed", "unknown"):
        events.alert(f"dist:{d['id']}", f"{label} {WORDS[res['state']]}", level="error" if res["state"] == "unknown" else "warning", detail=res["error"], pid=d["production_id"])
    return db.one("SELECT * FROM distributions WHERE id=?", d["id"])


def resolve(did: int, posted: bool, url: str = "") -> dict:
    """The operator looked at the account and settles an unknown result."""
    d = db.one("SELECT * FROM distributions WHERE id=?", did)
    if d["state"] != "unknown":
        raise ValueError("只有“结果不明”的记录需要人工确认")
    if posted and not url.startswith("https://"):
        raise ValueError("请填写视频或帖子的链接")
    db.insert("receipts", distribution_id=did, attempt=d["attempts"], stage="人工确认", ok=1, ref=url, detail=db.enc({"posted": posted}), ts=db.now())
    db.update("distributions", did, state="public" if posted else "failed", url=url or None, published_at=db.now() if posted else None, error=None if posted else "你确认没有发出，可以重试")
    for r in db.q("SELECT id FROM reservations WHERE production_id=? AND purpose='X 发帖' AND state='held'", d["production_id"]) if d["platform"] == "x" else []:
        if posted:
            money.settle(r["id"], [dict(category="平台接口", amount=platforms.X.CREATE_USD, kind="measured", role="publisher", provider="x", item="发布帖子", qty=1, unit="条", pid=d["production_id"], creator_id=d["creator_id"],
                                        distribution_id=did, note="官方单价每条 0.015 美元，人工确认已发出")])
        else:
            money.release(r["id"])
    events.clear(f"dist:{did}")
    events.emit("operator", f"人工确认：{'已经发出' if posted else '没有发出'}", how="human", pid=d["production_id"], detail={"by": events.actor.get()})
    return db.one("SELECT * FROM distributions WHERE id=?", did)


def manual(pid: str, platform: str, url: str) -> dict:
    """The operator published by hand. Records it so metrics and revenue have somewhere to go."""
    if not url.startswith("https://"):
        raise ValueError("请填写 https 开头的链接")
    p, v = db.one("SELECT * FROM productions WHERE id=?", pid), produce.current(pid)
    if not v:
        raise ValueError("这条视频还没有成片")
    acc = next(t["account"] for t in config.creator(p["creator_id"])["targets"] if t["platform"] == platform)
    key = f"{v['sha256'][:20]}|{acc}|{platform}|manual|live"
    db.ex("INSERT OR IGNORE INTO distributions(key,production_id,version,creator_id,account,platform,mode,visibility,published_at,state,url,created_at,updated_at) VALUES(?,?,?,?,?,?,'live','public',?,'public',?,?,?)",
          key, pid, v["version"], p["creator_id"], acc, platform, db.now(), url, db.now(), db.now())
    d = db.one("SELECT * FROM distributions WHERE key=?", key)
    db.insert("receipts", distribution_id=d["id"], attempt=0, stage="人工发布", ok=1, ref=url, ts=db.now())
    events.emit("operator", f"登记了手动发布：{produce.LABELS[platform]}", how="human", pid=pid, detail={"by": events.actor.get()})
    return d


def recover() -> int:
    """After a crash, an upload in progress has an unknown result. It is marked so, never silently restarted."""
    db.ex("UPDATE distributions SET state='queued', updated_at=? WHERE state='uploading' AND mode='rehearsal'", db.now())  # nothing left this PC
    n = db.ex("UPDATE distributions SET state='unknown', error='上传途中程序退出，结果需要核对', updated_at=? WHERE state='uploading'", db.now())
    for d in db.q("SELECT id, production_id, platform FROM distributions WHERE state='unknown' AND error LIKE '上传途中%'"):
        events.alert(f"dist:{d['id']}", f"{produce.LABELS[d['platform']]} 结果不明", level="error", detail="上传途中程序退出，请先对账", pid=d["production_id"])
    return n
