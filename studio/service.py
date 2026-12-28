"""The one place that changes anything. The dashboard and the command line both call these functions and nothing else."""
from __future__ import annotations

import os
import secrets
import shutil
import sys
import threading
from datetime import datetime, timezone

from . import accounts, config, db, desk, events, facts, flow, growth, llm, media, metrics, money, platforms, produce, publish, roles, rollback, schedule, topics
from .vault import names as vault_names

ABBR = {"technology": "tech", "sports": "sport", "entertainment": "film"}


class Refused(ValueError):
    """The request makes no sense in the current state. Shown to the operator as is."""


def _p(pid: str) -> dict:
    p = flow.prod(pid)
    if not p:
        raise Refused(f"没有这条视频：{pid}")
    return p


def _ours(pid: str) -> dict:
    """Videos from the first edition skipped the fact checks. They can be watched here, not reworked or published."""
    p = _p(pid)
    if p["origin"] == "legacy":
        raise Refused("这是旧版视频，没有经过现在的事实核查，只能查看")
    return p


def _human(title: str, pid: str | None = None, **detail) -> None:
    events.emit("operator", title, how="human", pid=pid, detail={**detail, "by": events.actor.get()})


# ------------------------------------------------------------------ topics and direction
def collect(creator_id: str | None = None) -> dict:
    if creator_id:
        config.creator(creator_id)
    return topics.collect(creator_id)


def add_topic(creator_id: str, title: str, url: str, note: str = "") -> int:
    tid = topics.add_manual(creator_id, title, url, note)
    _human(f"加了一个选题：{title[:60]}", creator=creator_id)
    return tid


def set_direction(creator_id: str, text: str) -> int:
    if creator_id != "all":
        config.creator(creator_id)
    text = text.strip()
    if not 2 <= len(text) <= 300:
        raise Refused("方向请写 2 到 300 个字")
    old = db.one("SELECT id FROM directions WHERE creator_id=? AND text=? AND active=1", creator_id, text)
    if old:
        return old["id"]
    _human(f"定方向：{text[:80]}", creator=creator_id)
    return db.insert("directions", creator_id=creator_id, text=text, actor=events.actor.get(), created_at=db.now())


def drop_direction(did: int) -> None:
    db.update("directions", did, active=0)


# ------------------------------------------------------------------ productions
def start(creator_id: str, topic_id: int | None = None, slot: dict | None = None, token: str | None = None) -> dict:
    """Opens one production. `token` comes from the button that was pressed, so pressing it twice opens one."""
    c = config.creator(creator_id)
    key = slot["key"] if slot else f"click|{token}" if token else None
    with db.tx() as k:
        if key and (old := k.execute("SELECT id FROM productions WHERE slot_key=?", (key,)).fetchone()):
            return _p(old[0])
        if topic_id:
            t = k.execute("SELECT creator_id, status FROM topics WHERE id=?", (topic_id,)).fetchone()
            if not t or t[0] != creator_id:
                raise Refused("这个选题不属于这位创作者")
            old = k.execute("SELECT id FROM productions WHERE topic_id=? AND status IN ('queued','running','waiting','done') ORDER BY created_at DESC LIMIT 1", (topic_id,)).fetchone()
            if old:
                return _p(old[0])
        else:
            old = k.execute("SELECT id FROM productions WHERE creator_id=? AND topic_id IS NULL AND status IN ('queued','running','waiting')", (creator_id,)).fetchone()
            if old and not slot:
                return _p(old[0])
        pid = f"ams-{datetime.now(timezone.utc):%Y%m%d}-{ABBR.get(creator_id, creator_id[:6].lower())}-{secrets.token_hex(2)}"
        db.insert("productions", k, id=pid, creator_id=creator_id, topic_id=topic_id, slot_key=key, status="queued", stage="select", created_at=db.now(), updated_at=db.now(), run_id=events.run_id.get())
        if slot:
            db.insert("slots", k, **{x: slot[x] for x in ("key", "creator_id", "due_at", "local", "tz")}, state="open", production_id=pid)
    events.emit("system" if slot else "operator", f"开工：「{c['name']}」" + (f"，档期 {slot['local']}" if slot else ""), how="code" if slot else "human", to="editor", pid=pid)
    return _p(pid)


def decide(pid: str, scope: str, decision: str, note: str = "", version: int | None = None) -> dict:
    """The operator's ruling on a draft ("script") or on the finished video ("final"). One ruling per version; a repeat click changes nothing."""
    p = _p(pid)
    if scope not in ("script", "final") or decision not in ("approve", "revise", "reject"):
        raise Refused("只能选择通过、退回或否决")
    now = desk.latest(pid)["n"] if scope == "script" and desk.latest(pid) else (produce.current(pid) or {}).get("version") if scope == "final" else None
    if not now:
        raise Refused("还没有可以审的内容")
    if version and version != now:
        raise Refused(f"内容已经更新到第 {now} 版，请刷新后再看")
    if decision == "revise" and not note.strip():
        raise Refused("退回时请写一句要改什么")
    if scope == "script" and decision == "approve":
        stuck = [f"{c['name']}：{c['detail']}" for c in db.dec(desk.latest(pid)["checks"], {}).get("checks", []) if c["status"] == "fail"]
        if stuck:  # a person may overrule the reviewer's taste, not a failed fact check
            raise Refused("还有没通过的检查，不能放行。请改稿或退回。" + "；".join(stuck))
    with db.tx() as c:
        if c.execute("SELECT 1 FROM approvals WHERE production_id=? AND scope=? AND version=?", (pid, scope, now)).fetchone():
            return _p(pid)
        if p["status"] != "waiting" or p["wait_kind"] != scope:
            raise Refused("这条视频现在不需要你审")
        db.insert("approvals", c, production_id=pid, version=now, scope=scope, decision=decision, actor=events.actor.get(), note=note.strip()[:1000], created_at=db.now())
    _human({"approve": "通过", "revise": "退回修改", "reject": "否决"}[decision] + (f"：{note[:120]}" if note else ""), pid, scope=scope, version=now)
    return _p(pid)


def edit_script(pid: str, script: dict, note: str = "") -> int:
    """Saves the operator's own wording as a new revision. It goes through the same checks as any other draft."""
    p, last = _ours(pid), desk.latest(pid)
    if not last or p["status"] not in ("waiting", "failed", "done"):
        raise Refused("现在不能改稿，请等当前步骤结束")
    bad = llm.problems(script, desk.SCRIPT, "稿件")
    if bad:
        raise Refused("；".join(bad[:5]))
    if script == db.dec(last["script"]):
        raise Refused("稿子没有变化")
    n = desk.add_revision(pid, events.actor.get(), script, note)
    _human(f"亲自改了第 {n} 稿", pid)
    if p["status"] in ("failed", "done"):
        reopen(pid)
    return n


def reopen(pid: str) -> None:
    """Sends a finished or failed video back to review, keeping its history."""
    g, cfg = flow.graph(), {"configurable": {"thread_id": pid}}
    if g.get_state(cfg).created_at:
        g.update_state(cfg, {"route": "check", "notes": [], "rewrites": 0}, as_node="write")
    db.update("productions", pid, status="queued", error=None)


def rerender(pid: str) -> dict:
    p = _ours(pid)
    if not desk.latest(pid) or p["status"] not in ("waiting", "done", "failed"):
        raise Refused("现在不能重新出片")
    db.set_setting(f"rerender:{pid}", True)
    _human("要求重新出片", pid)
    if p["status"] in ("done", "failed"):
        reopen(pid)
    return _p(pid)


def pause(pid: str) -> dict:
    p = _p(pid)
    if p["status"] not in flow.ACTIVE:
        raise Refused("这条视频已经结束，不用暂停")
    db.set_setting(f"pause:{pid}", True)
    if p["status"] == "queued":
        db.update("productions", pid, status="waiting", wait_kind="paused", wait_detail={"message": "你暂停了这条视频"})
    _human("暂停", pid)
    return _p(pid)


def resume(pid: str) -> dict:
    p = _p(pid)
    db.set_setting(f"pause:{pid}", False)
    if p["status"] == "waiting" and p["wait_kind"] == "paused":
        db.update("productions", pid, status="queued", wait_kind=None, wait_detail=None)
    _human("继续", pid)
    return _p(pid)


def retry(pid: str) -> dict:
    """Continues a failed video from the step that failed. Finished steps are not repeated."""
    p = _p(pid)
    if p["status"] != "failed":
        return p
    db.update("productions", pid, status="queued", error=None)
    events.clear(f"prod:{pid}")
    _human("重试", pid)
    return _p(pid)


def cancel(pid: str) -> dict:
    p = _p(pid)
    if p["status"] in ("done", "rejected", "cancelled"):
        return p
    db.update("productions", pid, status="cancelled", wait_kind=None, wait_detail=None)
    db.ex("UPDATE slots SET state='cancelled' WHERE production_id=?", pid)
    events.clear(f"prod:{pid}")
    _human("取消", pid)
    return _p(pid)


def add_source(pid: str, url: str) -> dict:
    """Gives the researcher one more page to read, then sends the video back to research."""
    from .sources import public_url
    p = _p(pid)
    if p["status"] not in ("failed", "waiting") or not p["topic_id"]:
        raise Refused("只能给停下来的视频补充资料")
    if not public_url(url):
        raise Refused("请填写可以公开访问的链接")
    key = f"extra:{pid}"
    db.set_setting(key, list(dict.fromkeys([*(db.setting(key) or []), url]))[:5])
    db.ex("DELETE FROM evidence WHERE production_id=?", pid)
    db.update("topics", p["topic_id"], status="used", reason=None)
    g, cfg = flow.graph(), {"configurable": {"thread_id": pid}}
    if g.get_state(cfg).created_at:
        g.update_state(cfg, {"route": "research", "swaps": 0, "rewrites": 0, "notes": []}, as_node="select")
    db.update("productions", pid, status="queued", wait_kind=None, wait_detail=None, error=None)
    events.clear(f"prod:{pid}")
    _human(f"补充资料：{url[:100]}", pid)
    return _p(pid)


# ------------------------------------------------------------------ distribution
def rehearse(pid: str) -> list[dict]:
    p = _ours(pid)
    if not produce.current(pid):
        raise Refused("还没有成片")
    return [publish.submit(d["id"]) if d["state"] in ("queued", "failed") else d for d in publish.plan(p, "rehearsal")]


def approve_live(pid: str, platform: str, visibility: str) -> dict:
    """Permission for one version, one platform, one visibility. It does not switch live mode on and uploads nothing by itself."""
    p, v = _ours(pid), produce.current(pid)
    if not v or p["status"] != "done":
        raise Refused("要先通过成片审核")
    if visibility not in platforms.VISIBILITY.get(platform, []):
        raise Refused(f"{platform} 不支持可见范围 {visibility}")
    scope = f"publish:{platform}:{visibility}"
    if not flow.decision(pid, scope, v["version"]):
        db.insert("approvals", production_id=pid, version=v["version"], scope=scope, decision="approve", actor=events.actor.get(), note="", created_at=db.now())
        _human(f"批准发布到 {produce.LABELS[platform]}（{visibility}）", pid, version=v["version"])
    d = publish.plan(p, "live", platform, visibility)[0]
    return {"distribution": d, "blocked": publish.allowed(d)}


def go_live(did: int) -> dict:
    d = db.one("SELECT * FROM distributions WHERE id=?", did)
    if not d or d["mode"] != "live":
        raise Refused("没有这条真实发布任务")
    if why := publish.allowed(d):
        raise Refused(why)
    return publish.submit(did)


# ------------------------------------------------------------------ money and settings
def set_budget(daily=None, monthly=None, per_video=None, creators: dict | None = None) -> dict:
    b = db.setting("budget") or {}
    for k, v in {"daily": daily, "monthly": monthly, "per_video": per_video}.items():
        if v is not None:
            if not 0 <= float(v) <= 1e6:
                raise Refused("预算要在 0 到 1000000 之间")
            b[k] = float(v)
    for k, v in (creators or {}).items():
        config.creator(k)
        b.setdefault("creators", {})[k] = float(v)
    db.set_setting("budget", b)
    for a in db.q("SELECT key FROM alerts WHERE key LIKE 'budget:%' AND closed_at IS NULL"):
        events.clear(a["key"])
    _human("调整预算", None, budget=b)
    return money.limits()


SETTINGS = {"approval", "providers", "fx", "rate_per_1000", "subscriptions", "auto", "growth"}


def set_setting(key: str, value) -> None:
    if key not in SETTINGS:
        raise Refused(f"不能修改这项设置：{key}")
    if key == "approval" and not (set(value) <= {"script", "final"} and all(v in ("auto", "human") for v in value.values())):
        raise Refused("审批方式只能是 auto 或 human")
    if key == "providers" and not all(k in config.models()["tiers"] and v in ("auto", *llm.PROVIDERS) for k, v in value.items()):
        raise Refused("没有这种模型接入方式")
    if key in ("fx", "rate_per_1000") and any(float(v["rate"]) < 0 or (key == "fx" and float(v["rate"]) == 0) for v in value.values()):
        raise Refused("数值不能是负数")
    if key == "subscriptions" and any(not s.get("name") or float(s["monthly"]) < 0 for s in value):
        raise Refused("每项订阅都要有名称和月费")
    db.set_setting(key, value)
    if key == "subscriptions":
        metrics.accrue()
    _human(f"修改设置：{key}")


def set_schedule(creator_id: str, times: list[str]) -> None:
    config.creator(creator_id)
    try:
        ok = sorted({datetime.strptime(t.strip(), "%H:%M").strftime("%H:%M") for t in times})
    except ValueError as e:
        raise Refused("时间请写成 08:30 这样的格式") from e
    db.set_setting(f"schedule:{creator_id}", ok[:6])
    _human(f"调整档期：{'、'.join(ok) or '不排'}", creator=creator_id)


def expense(category: str, amount, currency: str, note: str, pid: str | None = None) -> int:
    """A bill the operator enters by hand."""
    if pid:
        _p(pid)
    if not category.strip() or float(amount) <= 0:
        raise Refused("请填写名称和大于 0 的金额")
    lid = money.record(category.strip()[:30], amount, currency=currency, kind="measured", role="operator", provider="手动记账", item=note[:80], qty=1, unit="笔", pid=pid, creator_id=_p(pid)["creator_id"] if pid else None, note=note[:300])
    _human(f"记了一笔支出：{category}", pid)
    return lid


def fx_update() -> dict:
    """Reference rates from the European Central Bank. Free, no key."""
    import re
    from .sources import _get
    t = _get("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml").text
    day, per_eur = re.search(r"time='([\d-]+)'", t)[1], {k: float(v) for k, v in re.findall(r"currency='(\w+)' rate='([\d.]+)'", t)} | {"EUR": 1.0}
    home = money.home()
    new = {k: {"rate": round(per_eur[home] / per_eur[k], 6), "as_of": day, "source": "欧洲央行参考汇率"} for k in ("USD", "EUR", "GBP", "JPY", "HKD", "CNY") if k in per_eur and k != home}
    db.set_setting("fx", new)
    return new


def release_hold(rid: int) -> None:
    """The operator confirms that a call which lost its receipt was not billed."""
    money.release(rid)
    _human("确认没有扣费，释放预留", None, reservation=rid)


def backup():
    return rollback.backup()


def restore(file) -> dict:
    return rollback.restore(file)


# ------------------------------------------------------------------ the worker
def tick(scheduled: bool = True) -> dict:
    """One round: open productions for due slots, then move everything that can move."""
    metrics.accrue()
    opened = []
    if scheduled and auto():
        cap = config.company()["run"]["max_per_creator_per_day"]
        for s in schedule.due():
            made = db.val("SELECT COUNT(*) FROM slots WHERE creator_id=? AND production_id IS NOT NULL AND local LIKE ?", s["creator_id"], s["local"][:10] + "%")
            if made < cap:
                if not topics.candidates(s["creator_id"], 1):
                    collect(s["creator_id"])
                opened.append(start(s["creator_id"], slot=s)["id"])
    moved = flow.drive()
    return {"opened": opened, "busy_elsewhere": moved is None, "moved": [{"id": p["id"], "status": p["status"], "stage": p["stage"], "wait": p["wait_kind"]} for p in moved or []]}


def auto() -> bool:
    v = db.setting("auto")
    return bool(config.company()["run"]["auto"] if v is None else v)


class Worker(threading.Thread):
    """Runs inside the dashboard. Wakes on demand and every 20 seconds."""

    def __init__(self):
        super().__init__(daemon=True, name="worker")
        self.wake, self.busy, self.last_collect = threading.Event(), False, 0.0

    def run(self):
        with flow.engine_lock() as mine:
            if mine:
                publish.recover()
        while True:
            self.wake.wait(20)
            self.wake.clear()
            try:
                self.busy = True
                tick()
            except Exception as e:
                events.emit("system", f"后台任务出错：{e}", level="error", status="failed", detail={"message": f"{type(e).__name__}: {e}"})
            finally:
                self.busy = False


# ------------------------------------------------------------------ reading
def _card(p: dict) -> dict:
    v = produce.current(p["id"])
    d = db.dec(p["wait_detail"], {})
    return {**{k: p[k] for k in ("id", "creator_id", "status", "stage", "title", "angle", "wait_kind", "error", "version", "origin", "created_at", "updated_at")}, "wait_message": d.get("message"),
            "duration": v and v["duration"], "folder": v and v["folder"], "cost": money.units(money.spent(pid=p["id"])),
            "dist": [{"platform": x["platform"], "mode": x["mode"], "state": x["state"]} for x in db.q("SELECT platform, mode, state FROM distributions WHERE production_id=? AND version=? ORDER BY id", p["id"], p["version"])]}


def productions(creator_id: str | None = None, limit: int = 60) -> list[dict]:
    return [_card(p) for p in db.q("SELECT * FROM productions WHERE (? IS NULL OR creator_id=?) ORDER BY created_at DESC LIMIT ?", creator_id, creator_id, limit)]


def production(pid: str) -> dict:
    p = _p(pid)
    t = db.one("SELECT * FROM topics WHERE id=?", p["topic_id"]) if p["topic_id"] else None
    J = lambda row, *ks: {**row, **{k: db.dec(row[k]) for k in ks}}
    return {**_card(p), "topic": t and J(t, "explain", "links"), "evidence": [J(e, "sentences", "removed") for e in db.q("SELECT * FROM evidence WHERE production_id=? ORDER BY n", pid)],
            "claims": [J(c, "refs") for c in db.q("SELECT * FROM claims WHERE production_id=? ORDER BY n", pid)],
            "revisions": [J(r, "script", "checks", "review") for r in db.q("SELECT * FROM revisions WHERE production_id=? ORDER BY n", pid)],
            "assets": db.q("SELECT * FROM assets WHERE production_id=? ORDER BY revision, id", pid), "renders": [J(r, "qc", "posts") for r in db.q("SELECT * FROM renders WHERE production_id=? ORDER BY version", pid)],
            "approvals": db.q("SELECT * FROM approvals WHERE production_id=? ORDER BY id", pid),
            "distributions": [{**d, "word": publish.WORDS[d["state"]], "receipts": [J(r, "detail") for r in db.q("SELECT * FROM receipts WHERE distribution_id=? ORDER BY id", d["id"])],
                               "metrics": metrics.merged(d["id"])} for d in db.q("SELECT * FROM distributions WHERE production_id=? ORDER BY id", pid)],
            "ledger": db.q("SELECT * FROM ledger WHERE production_id=? ORDER BY id", pid), "calls": db.q("SELECT * FROM model_calls WHERE production_id=? ORDER BY id", pid),
            "economics": metrics.of_production(pid), "events": [J(e, "detail") for e in db.q("SELECT * FROM events WHERE production_id=? ORDER BY id", pid)]}


def topic_list(creator_id: str | None = None, scope: str | None = None, platform: str | None = None, status: str = "ranked", sort: str = "score", limit: int = 120) -> list[dict]:
    if sort not in ("score", "recency", "popularity", "growth"):
        raise Refused("不支持这种排序")
    rows = db.q(f"SELECT t.*, (SELECT value FROM topic_snapshots s WHERE s.topic_id=t.id ORDER BY collected_at DESC LIMIT 1) value, (SELECT COUNT(*) FROM topic_snapshots s WHERE s.topic_id=t.id) snapshots "
                f"FROM topics t WHERE (? IS NULL OR creator_id=?) AND (? IS NULL OR scope=?) AND (? IS NULL OR platform=?) AND (?='all' OR status=?) ORDER BY {sort} IS NULL, {sort} DESC, score DESC LIMIT ?",
                creator_id, creator_id, scope, scope, platform, platform, status, status, limit)
    return [{**r, "explain": db.dec(r["explain"], {})} for r in rows]


def overview() -> dict:
    waiting = [p for p in productions(limit=200) if p["status"] in ("waiting", "failed")]
    return {"company": config.company()["company"], "money": metrics.company(), "budget": money.budget_state(), "todo": [p for p in waiting if p["wait_kind"] in ("script", "final") or p["status"] == "failed"], "blocked": [p for p in waiting if p["wait_kind"] in ("host", "budget", "paused")],
            "recent": productions(limit=12), "alerts": db.q("SELECT * FROM alerts WHERE closed_at IS NULL ORDER BY ts DESC"), "upcoming": schedule.upcoming(36), "auto": auto(), "live": config.live_enabled(),
            "counts": {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM productions GROUP BY status")}, "roles": list(roles.all_roles().values()),
            "working": db.q("SELECT id, ts, role, title, production_id FROM events WHERE status='running' AND ts>? ORDER BY id DESC LIMIT 5", db.ago(minutes=20)),
            "holds": db.q("SELECT * FROM reservations WHERE state='held' ORDER BY id")}


def creators() -> list[dict]:
    m = metrics.company()["creators"]
    return [{**{k: c[k] for k in ("id", "name", "role", "tagline", "persona", "audience", "rules", "signature", "timezone", "color", "targets")}, "schedule": db.setting(f"schedule:{c['id']}") or c["schedule"],
             "sources": [{"label": s["label"], "scope": s["scope"]} for s in c["sources"]], "weights": topics.weights(c["id"]), "budget": money.budget_state()["creators"][c["id"]],
             "directions": db.q("SELECT id, text, actor, created_at FROM directions WHERE creator_id IN (?, 'all') AND active=1 ORDER BY id DESC", c["id"]),
             "videos": db.val("SELECT COUNT(*) FROM productions WHERE creator_id=?", c["id"]), "finished": db.val("SELECT COUNT(*) FROM productions WHERE creator_id=? AND status='done'", c["id"]),
             "cost": money.units(money.spent(creator_id=c["id"])), "numbers": m.get(c["id"]), "connected": [f"{t['platform']}" for t in c["targets"] if accounts.connected(t["platform"], t["account"])]} for c in config.creators()]


def settings() -> dict:
    return {"approval": {**config.company()["approval"], **(db.setting("approval") or {})}, "tiers": {k: {**v, "current": llm.provider(k), "chosen": (db.setting("providers") or {}).get(k, v["provider"]), "model": llm.route(k)["model"]} for k, v in config.models()["tiers"].items()},
            "budget": money.limits(), "creator_budget": {c["id"]: money.limits(c["id"])["creator"] for c in config.creators()}, "currency": money.home(), "fx": db.setting("fx") or config.company()["currency"]["rates"],
            "rate_per_1000": {**config.company()["rate_per_1000"], **(db.setting("rate_per_1000") or {})}, "subscriptions": config.company()["subscriptions"] if db.setting("subscriptions") is None else db.setting("subscriptions"),
            "auto": auto(), "live": config.live_enabled(), "credentials": [{"name": k, "about": v, "set": bool(config.secret(k))} for k, v in config.CREDENTIALS.items()],
            "accounts": [{"creator": c["name"], **t, "connected": accounts.connected(t["platform"], t["account"])} for c in config.creators() for t in c["targets"]],
            "sources": db.setting("source_report") or [], "visibility": platforms.VISIBILITY, "growth": {**config.company()["growth"], **(db.setting("growth") or {})}}


def doctor() -> list[dict]:
    """What works on this computer, in plain words."""
    out = []

    def add(name, ok, detail, level="fail"):
        out.append({"name": name, "status": "pass" if ok else level, "detail": detail})
    add("Python", (3, 12) <= sys.version_info[:2] <= (3, 15), sys.version.split()[0])
    try:
        add("数据库", True, f"版本 {db.val('PRAGMA user_version')}，位置 {db.path()}")
    except Exception as e:
        add("数据库", False, str(e))
    try:
        add("视频编码器", os.path.exists(media.ffmpeg_exe()), "已随安装包提供")
    except Exception as e:
        add("视频编码器", False, str(e))
    try:
        from .render import font_path
        add("中文字体", True, font_path()[0])
    except Exception as e:
        add("中文字体", False, str(e))
    eng = media.tts_engine()
    add("配音", eng != "none", {"kokoro": "Kokoro 中文语音，本机合成", "sapi": "Windows 自带语音，音质一般。运行 install 可换成 Kokoro", "none": "没有语音引擎"}[eng], level="fail" if eng == "none" else "warn")
    add("磁盘空间", shutil.disk_usage(config.data_dir()).free > 2e9, f"剩余 {shutil.disk_usage(config.data_dir()).free / 1e9:.0f} GB", level="warn")
    p = {k: llm.provider(k) for k in config.models()["tiers"]}
    add("写稿模型", "template" not in p.values(), "、".join(f"{config.models()['tiers'][k]['about']}：{ {'host': 'AI 助手', 'anthropic': 'Claude API', 'openai_compat': '兼容接口', 'local': '本机模型', 'template': '测试'}[v]}" for k, v in p.items()))
    add("真实发布", True, "已打开，每条仍要单独批准" if config.live_enabled() else "关闭，只做离线排练")
    add("已授权账号", True, "、".join(n.split(":", 1)[1] for n in vault_names() if n.startswith("account:")) or "没有，不影响制作和排练")
    return out


def verify_ledger() -> dict:
    """The worked example from the documentation, computed by the real ledger code in a throwaway data folder. Never touches your own books."""
    import subprocess
    import tempfile
    code = ("import json\nfrom studio import db, metrics, money, service\n"
            "pid='synthetic-0001'\ndb.insert('productions', id=pid, creator_id='technology', status='done', created_at=db.now(), updated_at=db.now())\n"
            "money.record('合成示例成本', 6, currency='CNY', kind='simulated', role='finance', pid=pid)\n"
            "d=db.insert('distributions', key='synthetic', production_id=pid, version=1, creator_id='technology', account='synthetic', platform='youtube', mode='rehearsal', state='rehearsed', created_at=db.now(), updated_at=db.now())\n"
            "rev=money.revenue_from(4000, 2)\n"
            "metrics.add(d, kind='simulated', source='合成示例', qualified_views=4000, revenue=money.units(rev), currency='CNY', revenue_status='settled')\n"
            "print(json.dumps({'example': metrics.of_production(pid, 'simulated'), 'live_ledger_total': money.spent(), 'live_revenue': metrics.company()['revenue']}))")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        r = subprocess.run([sys.executable, "-P", "-c", code], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "STUDIO_DATA": t, "PYTHONPATH": str(config.ROOT), "PYTHONIOENCODING": "utf-8"})
    if r.returncode:
        raise RuntimeError(r.stderr[-500:])
    import json
    x = json.loads(r.stdout)
    want = {"cost": 6.0, "revenue": 8.0, "profit": 2.0, "roi": 0.333333, "break_even_views": 3000}
    got = {k: x["example"][k] for k in want}
    return {"ok": got == want and x["live_ledger_total"] == 0 and x["live_revenue"] is None, "expected": want, "got": got, "leaked_into_live": x["live_ledger_total"]}


__all__ = [n for n in dir() if not n.startswith("_")] + ["facts"]
