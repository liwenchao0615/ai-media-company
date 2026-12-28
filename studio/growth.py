"""What to change next, and whether the last change helped.

Videos are compared at the same age (24 h, 72 h or 7 days after publishing) on the same platform. With too few videos or views the
answer is "not enough data", and nothing is changed. Every suggestion is written down before it is applied and checked afterwards.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import timedelta

from . import config, db, desk, events, metrics, money, topics


def at_age(d: dict, hours: int) -> dict | None:
    """Cumulative totals when the post was `hours` old. The nearest snapshot must fall within 20 percent of that age."""
    t0 = db.when(d["published_at"])
    lo, hi = db.iso(t0 + timedelta(hours=hours * .8)), db.iso(t0 + timedelta(hours=hours * 1.2))
    snap = db.one("SELECT collected_at FROM metric_snapshots WHERE distribution_id=? AND kind='measured' AND collected_at BETWEEN ? AND ? ORDER BY ABS(julianday(collected_at)-julianday(?)) LIMIT 1",
                  d["id"], lo, hi, db.iso(t0 + timedelta(hours=hours)))
    return metrics.merged(d["id"], until=snap["collected_at"]) if snap else None


def traits(pid: str) -> dict:
    r, v = desk.latest(pid), db.one("SELECT duration FROM renders WHERE production_id=? ORDER BY version DESC LIMIT 1", pid)
    s, t = db.dec(r["script"]), db.one("SELECT t.scope FROM topics t JOIN productions p ON p.topic_id=t.id WHERE p.id=?", pid)
    return {"开头": "真实照片" if s["scenes"][0]["image"]["query"] else "大字图形", "时长": "40 秒以内" if (v["duration"] or 0) <= 40 else "40 秒以上", "有没有算账": "有算式" if s["derivations"] else "没有算式",
            "题目来源": {"channel": "频道样本", "trend": "大盘热点", "news": "媒体", "community": "社区", "manual": "你指定", "account": "自有账号"}.get(t["scope"] if t else "", "其他")}


def rows(creator_id: str, platform: str, hours: int) -> list[dict]:
    out = []
    for d in db.q("SELECT * FROM distributions WHERE creator_id=? AND platform=? AND mode='live' AND state IN ('private','public') AND published_at IS NOT NULL ORDER BY published_at", creator_id, platform):
        m = at_age(d, hours)
        views = m and (m["qualified_views"] if m["qualified_views"] is not None else m["plays"])
        if views is not None:
            e = metrics.of_production(d["production_id"])
            out.append({"pid": d["production_id"], "at": d["published_at"], "views": views, "basis": "合格播放" if m["qualified_views"] is not None else "播放", "completion": m["completion"], "profit": e["profit"], **traits(d["production_id"])})
    basis = {r["basis"] for r in out}
    return out if len(basis) < 2 else [r for r in out if r["basis"] == "播放"]  # never mix two definitions of a view


def study(creator_id: str) -> dict:
    g = {**config.company()["growth"], **(db.setting("growth") or {})}
    name, best = config.creator(creator_id)["name"], None
    with events.task("growth", f"复盘「{name}」", how="code") as out:
        need = []
        for p in {t["platform"] for t in config.creator(creator_id)["targets"]}:
            for h in g["windows_hours"]:
                data = rows(creator_id, p, h)
                if len(data) < 2 * g["min_videos"]:
                    need.append((2 * g["min_videos"] - len(data), p, h, len(data)))
                    continue
                for dim in ("开头", "时长", "有没有算账", "题目来源"):
                    groups = defaultdict(list)
                    for r in data:
                        groups[r[dim]].append(r)
                    ok = {k: v for k, v in groups.items() if len(v) >= g["min_videos"] and sum(r["views"] for r in v) >= g["min_views"]}
                    if len(ok) < 2:
                        continue
                    mid = {k: statistics.median(r["views"] for r in v) for k, v in ok.items()}
                    hi, lo = max(mid, key=mid.get), min(mid, key=mid.get)
                    wins = sum(a["views"] > b["views"] for a in ok[hi] for b in ok[lo]) / (len(ok[hi]) * len(ok[lo]))  # chance that a random one from hi beats one from lo
                    done = lambda v: [r["completion"] for r in v if r["completion"] is not None]
                    if wins >= .75 and (not (done(ok[hi]) and done(ok[lo])) or statistics.mean(done(ok[hi])) >= statistics.mean(done(ok[lo])) - 5):
                        cand = (wins, p, h, dim, hi, lo, mid, {k: len(v) for k, v in ok.items()}, data[0]["basis"])
                        best = max(best, cand, key=lambda x: x[0]) if best else cand
        if not best:
            gap = min(need) if need else None
            msg = f"样本不够，还不能下结论。最接近的是 {gap[1]} 发布 {gap[2]} 小时的数据：有 {gap[3]} 条，还差 {gap[0]} 条" if gap else "各组之间没有稳定的差别，先保持现在的做法"
            out.update(result=msg)
            return {"creator": creator_id, "decision": None, "message": msg}
        wins, p, h, dim, hi, lo, mid, n, basis = best
        title = f"「{name}」接下来多做“{hi}”"
        out.update(result=title)
    text = f"{dim}优先选“{hi}”，少用“{lo}”"
    have = db.one("SELECT id FROM decisions WHERE creator_id=? AND title=? AND state IN ('proposed','applied')", creator_id, title)
    did = have["id"] if have else db.insert("decisions", ts=db.now(), creator_id=creator_id, kind="direction", title=title, state="proposed", after={"text": text}, basis={
        "platform": p, "window_hours": h, "dimension": dim, "median": mid, "samples": n, "metric": basis, "win_rate": round(wins, 2)}, before={"directions": [d["text"] for d in db.q("SELECT text FROM directions WHERE creator_id=? AND active=1", creator_id)]})
    return {"creator": creator_id, "decision": did, "message": f"{title}。依据：{p} 发布 {h} 小时后，{basis}中位数 {mid[hi]:.0f} 对 {mid[lo]:.0f}，样本 {n[hi]} 对 {n[lo]}"}


def apply(did: int, accept: bool, actor: str = "operator") -> dict:
    d = db.one("SELECT * FROM decisions WHERE id=?", did)
    if d["state"] != "proposed":
        return d
    if accept:
        after = db.dec(d["after"])
        if d["kind"] == "weights":
            db.set_setting(f"weights:{d['creator_id']}", after)
            topics.rank(d["creator_id"])
        else:
            after["direction_id"] = db.insert("directions", creator_id=d["creator_id"], text=after["text"], actor="增长建议", created_at=db.now())
            db.update("decisions", did, after=after)
    db.update("decisions", did, state="applied" if accept else "declined", applied_at=db.now())
    events.emit("operator", f"{'采纳' if accept else '没有采纳'}建议：{d['title']}", how="human", detail={"by": events.actor.get()})
    return db.one("SELECT * FROM decisions WHERE id=?", did)


def propose_weights(creator_id: str, new: dict, why: str) -> int:
    old = topics.weights(creator_id)
    if set(new) != set(old) or any(not 0 <= float(v) <= 1 for v in new.values()) or sum(new.values()) <= 0:
        raise ValueError("四项权重都要填，范围 0 到 1")
    return db.insert("decisions", ts=db.now(), creator_id=creator_id, kind="weights", title=f"调整「{config.creator(creator_id)['name']}」的选题权重", basis={"why": why}, before=old, after={k: float(v) for k, v in new.items()}, state="proposed")


def verify() -> list[dict]:
    """Did an applied change help? Compares equal numbers of videos before and after it, at the same age."""
    out = []
    for d in db.q("SELECT * FROM decisions WHERE state='applied' AND outcome IS NULL AND kind='direction'"):
        b = db.dec(d["basis"], {})
        if "platform" not in b:
            continue
        n = config.company()["growth"]["min_videos"]
        data = rows(d["creator_id"], b["platform"], b["window_hours"])
        before, after = [r["views"] for r in data if r["at"] < d["applied_at"]][-n:], [r["views"] for r in data if r["at"] >= d["applied_at"]][:n]
        if len(before) < n or len(after) < n:
            continue
        wins = sum(x > y for x in after for y in before) / (n * n)
        verdict = "有效" if wins >= .7 else "变差" if wins <= .3 else "看不出差别"
        db.update("decisions", d["id"], outcome={"verdict": verdict, "before": statistics.median(before), "after": statistics.median(after), "samples": n}, checked_at=db.now())
        if verdict == "变差":
            db.update("directions", db.dec(d["after"])["direction_id"], active=0)
        events.emit("growth", f"检验“{d['title']}”：{verdict}", detail={"before": statistics.median(before), "after": statistics.median(after)})
        out.append(db.one("SELECT * FROM decisions WHERE id=?", d["id"]))
    return out


__all__ = ["study", "apply", "verify", "propose_weights", "at_age", "money"]
