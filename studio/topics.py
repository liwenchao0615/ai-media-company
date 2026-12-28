"""Topic pool: collect, de-duplicate, rank. Arithmetic only, no model calls.

Three ranks are kept apart because they answer different questions:
  recency     how new it is
  popularity  how big it is in total, compared only with the same kind of number
  growth      how fast it is rising now. Needs two snapshots. With one snapshot it is value / age, labelled an estimate.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from . import config, db, events, facts, sources

STOP = set("a an the of to in on for and or with at by from as is are was were be been it its this that his her their our your after before over into than then out up "
           "new how why what who will can not no you we he she they says said about has have had more most first".split())
WEIGHTS = ("recency", "popularity", "growth", "outlets")


def tokens(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]{2}", title.lower()) if w not in STOP and len(w) > 1}


def hits(text: str, words: list[str]) -> list[str]:
    """Whole-word matches. YAML may turn a bare number into int, so words are compared as text."""
    low = text.lower().replace("\u2019", "'")
    t = " " + re.sub(r"[^a-z0-9$%&.'\-\u4e00-\u9fff]+", " ", low).replace(". ", " ") + " "
    return [w for w in map(str, words) if (w in low if re.search(r"[\u4e00-\u9fff]", w) else f" {w} " in t)]


def canonical(url: str) -> str:
    u = urlsplit(url)
    host = (u.hostname or "").removeprefix("www.").removeprefix("m.")
    if host == "youtu.be":
        return f"youtube:{u.path.strip('/')}"
    if host == "youtube.com":
        return f"youtube:{(parse_qs(u.query).get('v') or [u.path.rsplit('/', 1)[-1]])[0]}"
    return f"{host}{u.path.rstrip('/')}".lower()


def _rules(c: dict) -> dict:
    return {**config._yaml("creators")["defaults"], **{k: c[k] for k in ("weights", "max_age_hours") if k in c}}


def weights(cid: str) -> dict:
    return db.setting(f"weights:{cid}") or dict(_rules(config.creator(cid))["weights"])


def assign(item: dict) -> str | None:
    """Shared sources go to the creator whose keywords match best. A tie or no match means nobody takes it."""
    text = " ".join([item["title"], item["summary"], *(f"{x['title']} {x['source']}" for x in item["links"])])
    score = {c["id"]: len(hits(text, c["keywords"])) for c in config.creators()}
    top = max(score.values())
    best = [k for k, v in score.items() if v == top]
    return best[0] if top and len(best) == 1 else None


def cluster(items: list[dict]) -> None:
    """Same story from several outlets, or on several platforms, becomes one group."""
    groups: list[tuple[set, list]] = []
    for it in items:
        tk = tokens(it["title"])
        for gk, members in groups:
            both = len(tk & gk)
            if both >= 3 and both / max(1, min(len(tk), len(gk))) >= .5:
                members.append(it)
                break
        else:
            groups.append((tk, [it]))
    for _, members in groups:
        key = hashlib.sha1(members[0]["title"].lower().encode()).hexdigest()[:12]
        n = len({m["source_label"] for m in members} | {x["source"] for m in members for x in m["links"] if x["source"]})
        for m in members:
            m["cluster"], m["outlets"] = key, max(1, n)


def collect(creator_id: str | None = None) -> dict:
    todo = [(c["id"], s) for c in config.creators() if creator_id in (None, c["id"]) for s in c["sources"]] + [(None, s) for s in config._yaml("creators")["shared_sources"]]
    with events.task("scout", "采集公开热点") as out:
        items, report = sources.collect(todo)
        db.set_setting("source_report", report)
        kept, seen, dup, nobody = [], set(), 0, 0
        for it in items:
            it["creator"] = it["creator"] or assign(it)
            if not it["creator"] or creator_id not in (None, it["creator"]):
                nobody += 1
                continue
            it["uid"] = f"{it['creator']}:{hashlib.sha1(canonical(it['url']).encode()).hexdigest()[:16]}"
            if it["uid"] in seen:
                dup += 1
                continue
            seen.add(it["uid"])
            kept.append(it)
        new = store(kept)
        out.update(sources_ok=sum(r["status"] == "ok" for r in report), sources_failed=[r["label"] for r in report if r["status"] == "error"],
                   collected=len(items), duplicates=dup, not_ours=nobody, kept=len(kept), new=new)
    for r in report:
        if r["status"] == "error":
            events.emit("scout", f"来源暂时读不到：{r['label']}", level="warning", status="failed", detail={"message": r["note"]})
    for c in config.creators():
        if creator_id in (None, c["id"]):
            rank(c["id"])
    return dict(out)


def store(items: list[dict]) -> int:
    ts, new = db.now(), 0
    for cid in {it["creator"] for it in items}:
        cluster([it for it in items if it["creator"] == cid])
    with db.tx() as c:
        for it in items:
            row = c.execute("SELECT id FROM topics WHERE uid=?", (it["uid"],)).fetchone()
            if row:
                tid = row[0]
                c.execute("UPDATE topics SET last_seen_at=?, outlets=MAX(outlets,?) WHERE id=?", (ts, it["outlets"], tid))
            else:
                new += 1
                tid = db.insert("topics", c, uid=it["uid"], creator_id=it["creator"], scope=it["scope"], platform=it["platform"], source_id=it["source_id"],
                                source_label=it["source_label"], title=it["title"], url=it["url"], summary=it["summary"], links=it["links"], metric_name=it["metric_name"],
                                published_at=it["published_at"], first_seen_at=ts, last_seen_at=ts, cluster=it["cluster"], outlets=it["outlets"])
            if it["value"] is not None:
                c.execute("INSERT INTO topic_snapshots(topic_id,collected_at,value) SELECT ?,?,? WHERE NOT EXISTS(SELECT 1 FROM topic_snapshots WHERE topic_id=? AND collected_at=?)",
                          (tid, ts, it["value"], tid, ts))
    return new


def add_manual(creator_id: str, title: str, url: str, note: str = "") -> int:
    """A link the operator chose. Ranked first, but it still goes through every fact check."""
    config.creator(creator_id)
    if not sources.public_url(url):
        raise ValueError("请填写可以公开访问的 http 或 https 链接")
    title = sources.clean(title, 220)
    if not title:
        raise ValueError("请写一句标题")
    uid = f"{creator_id}:{hashlib.sha1(canonical(url).encode()).hexdigest()[:16]}"
    old = db.one("SELECT id FROM topics WHERE uid=?", uid)
    if old:
        db.update("topics", old["id"], scope="manual", status="new", reason=None, last_seen_at=db.now())
        rank(creator_id)
        return old["id"]
    tid = db.insert("topics", uid=uid, creator_id=creator_id, scope="manual", platform="web", source_id="manual", source_label="你添加的", title=title, url=url, summary=sources.clean(note, 600),
                    links=[], published_at=None, first_seen_at=db.now(), last_seen_at=db.now(), cluster=uid[-12:], outlets=1)
    rank(creator_id)
    return tid


def _hours(ts: str) -> float:
    return max(.25, (datetime.now(timezone.utc) - db.when(ts)).total_seconds() / 3600)


def _big(n: float) -> str:
    return f"{n / 1e8:.1f} 亿" if n >= 1e8 else f"{n / 1e4:.1f} 万" if n >= 1e4 else f"{n:,.0f}"


def growth_of(t: dict) -> tuple[float | None, str, str]:
    """(per hour, kind, explanation)."""
    snaps = db.q("SELECT collected_at at, value v FROM topic_snapshots WHERE topic_id=? ORDER BY collected_at", t["id"])
    if not snaps:
        return None, "none", "这个来源不提供播放量，不参与增速排名"
    last = snaps[-1]
    base = next((s for s in snaps[:-1] if .5 <= (db.when(last["at"]) - db.when(s["at"])).total_seconds() / 3600 <= 48), None)
    if base:
        h = (db.when(last["at"]) - db.when(base["at"])).total_seconds() / 3600
        rate = max(0.0, last["v"] - base["v"]) / h
        return rate, "measured", f"实测：{h:.1f} 小时内 {t['metric_name']}增加 {_big(max(0, last['v'] - base['v']))}，每小时 {_big(rate)}"
    if not t["published_at"]:
        return None, "none", "没有发布时间，也只有一次快照，算不出增速"
    rate = last["v"] / _hours(t["published_at"])
    return rate, "estimated", f"估算：只有一次快照，用总{t['metric_name']}除以发布时长，每小时约 {_big(rate)}"


def _pct(x: float, xs: list[float]) -> tuple[float, int]:
    place = 1 + sum(v > x for v in xs)
    return 1 - (place - 1) / max(1, len(xs)), place


def rank(cid: str) -> int:
    c, r, w = config.creator(cid), _rules(config.creator(cid)), weights(cid)
    with events.task("analyst", f"给「{c['name']}」的选题排名") as out:
        events.need("write_topics")
        db.ex("UPDATE topics SET status='expired', reason='超过保留时间' WHERE creator_id=? AND status IN ('new','ranked') AND scope!='manual' AND COALESCE(published_at,first_seen_at)<?",
              cid, db.ago(hours=r["max_age_hours"]))
        rows = db.q("SELECT t.*, (SELECT value FROM topic_snapshots s WHERE s.topic_id=t.id ORDER BY collected_at DESC LIMIT 1) val FROM topics t WHERE creator_id=? AND status IN ('new','ranked')", cid)
        for t in rows:
            t["age"] = _hours(t["published_at"] or t["first_seen_at"])
            t["rate"], t["kind"], t["why"] = growth_of(t)
        ages, blocked, done = [-t["age"] for t in rows], 0, []
        for t in rows:
            text = f"{t['title']} {t['summary']}"
            bad = hits(text, r["block"])
            if facts.injected(text):
                bad = ["疑似夹带指令"]
            if bad:
                blocked += 1
                db.update("topics", t["id"], status="rejected", score=0, reason=f"不适合做：{'、'.join(bad[:3])}")
                continue
            rec, place = _pct(-t["age"], ages)
            exp = {"recency": f"发布 {t['age']:.0f} 小时，新鲜度第 {place}/{len(rows)}"}
            same = [x["val"] for x in rows if x["val"] is not None and x["metric_name"] == t["metric_name"]]
            pop = None
            if t["val"] is not None:
                pop, place = _pct(t["val"], same)
                exp["popularity"] = f"{t['metric_name']} {_big(t['val'])}，同类第 {place}/{len(same)}"
            else:
                exp["popularity"] = "来源没有公开数字，按中位计"
            peers = [x["rate"] for x in rows if x["rate"] is not None and x["metric_name"] == t["metric_name"] and x["kind"] == t["kind"]]
            gro = _pct(t["rate"], peers)[0] if t["rate"] is not None else None
            exp["growth"] = t["why"] + (f"，同类第 {_pct(t['rate'], peers)[1]}/{len(peers)}" if gro is not None else "")
            exp["outlets"] = f"{t['outlets']} 个来源提到"
            parts = {"recency": rec, "popularity": .5 if pop is None else pop, "growth": .5 if gro is None else gro * (1 if t["kind"] == "measured" else .85), "outlets": min(1, (t["outlets"] - 1) / 3)}
            score = 100 * sum(w[k] * parts[k] for k in WEIGHTS) / sum(w.values())
            minus = []
            if care := hits(text, r["caution"]):
                score -= 10 * min(3, len(care))
                minus.append(f"敏感词 {'、'.join(care[:3])}")
            if hits(t["title"], r["low_value"]) or re.search(r"\(\d+-\d+.*\(\d+-\d+", t["title"]):
                score *= .5
                minus.append("信息量低，分数减半")
            if not hits(text, c["keywords"]) and t["scope"] != "manual":
                score *= .7
                minus.append("和创作者定位关系不大")
            if t["scope"] == "manual":
                score = 100
                exp["manual"] = "你指定的选题，排在最前"
            if minus:
                exp["minus"] = "；".join(minus)
            done.append((round(rec, 3), pop and round(pop, 3), gro and round(gro, 3), t["rate"], t["kind"], round(max(0, score), 1), db.enc(exp), t["id"]))
        with db.tx() as k:
            k.executemany("UPDATE topics SET recency=?, popularity=?, growth=?, growth_per_hour=?, growth_kind=?, score=?, explain=?, status='ranked' WHERE id=?", done)
        out.update(ranked=len(done), blocked=blocked, measured_growth=sum(d[4] == "measured" for d in done))
    return len(done)


def candidates(cid: str, n: int = 12, skip: tuple[int, ...] = ()) -> list[dict]:
    """Best topics not covered in the last 30 days, one per story."""
    used = [tokens(x["title"]) for x in db.q("SELECT t.title FROM productions p JOIN topics t ON t.id=p.topic_id WHERE p.creator_id=? AND p.created_at>? AND p.status!='cancelled'", cid, db.ago(days=30))]
    out, groups = [], set()
    for t in db.q("SELECT * FROM topics WHERE creator_id=? AND status='ranked' ORDER BY score DESC, id LIMIT 80", cid):
        tk = tokens(t["title"])
        if t["id"] in skip or t["cluster"] in groups:
            continue
        if t["scope"] != "manual" and any(len(tk & u) >= max(3, (len(tk) + 1) // 2) for u in used):
            db.update("topics", t["id"], status="rejected", reason="30 天内做过类似的题")
            continue
        groups.add(t["cluster"])
        out.append(t)
        if len(out) >= n:
            break
    return out
