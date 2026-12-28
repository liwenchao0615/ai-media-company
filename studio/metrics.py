"""Platform numbers and profit.

Snapshots are cumulative totals at one moment. They are merged field by field (latest value that was actually reported), never added
together. A later snapshot without revenue therefore leaves earlier revenue untouched, and missing revenue stays "pending".

Four view counts are kept apart: impressions (shown), plays (started), qualified views (counted for eligibility or pay by the
platform's own rule) and monetizable views. On YouTube, public view counts start at the first frame, so pay follows engaged views.
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import requests

from . import accounts, config, db, events, money

COUNTS = ("impressions", "plays", "qualified_views", "monetizable_views", "likes", "comments", "shares", "followers")
LIVE_STATES = ("uploaded", "draft", "private", "public")


def add(did: int, *, kind: str, source: str, at: str | None = None, revenue=None, currency: str | None = None, revenue_status: str | None = None, completion=None, **counts) -> int:
    d = db.one("SELECT * FROM distributions WHERE id=?", did)
    if not d:
        raise ValueError("没有这条分发记录")
    if d["mode"] == "rehearsal" and kind != "simulated":
        raise ValueError("排练没有真实数据，不能记入播放量或收入")
    row = {k: counts.pop(k, None) for k in COUNTS}
    if counts:
        raise ValueError(f"不认识的指标：{'、'.join(counts)}")
    for k, v in row.items():
        if v is not None and (int(v) != float(v) or int(v) < 0):
            raise ValueError(f"{k} 必须是不小于 0 的整数")
    if completion is not None and not 0 <= float(completion) <= 200:
        raise ValueError("完播率应该是百分数，例如 63.5")
    if revenue is not None:
        if float(revenue) < 0:
            raise ValueError("收入不能是负数")
        money.fx(currency or "")
        if revenue_status not in ("pending", "estimated", "settled"):
            raise ValueError("请说明收入是平台预估（estimated）还是已结算（settled）")
    if all(v is None for v in row.values()) and completion is None and revenue is None:
        raise ValueError("至少填写一项数据")
    return db.insert("metric_snapshots", distribution_id=did, collected_at=at or db.now(), kind=kind, source=source, **{k: None if v is None else int(v) for k, v in row.items()}, completion=completion,
                     revenue_micros=None if revenue is None else money.micros(revenue), currency=currency if revenue is not None else None, revenue_status=revenue_status if revenue is not None else None)


def merged(did: int, kind: str = "measured", until: str | None = None) -> dict:
    """Latest reported value of each field. Revenue travels with its own currency and status."""
    out: dict = {k: None for k in (*COUNTS, "completion", "revenue_micros", "currency", "revenue_status", "at")}
    for s in db.q("SELECT * FROM metric_snapshots WHERE distribution_id=? AND kind=? AND collected_at<=? ORDER BY collected_at, id", did, kind, until or "9999"):
        out.update({k: s[k] for k in (*COUNTS, "completion") if s[k] is not None})
        if s["revenue_micros"] is not None:
            out.update(revenue_micros=s["revenue_micros"], currency=s["currency"], revenue_status=s["revenue_status"])
        out["at"] = s["collected_at"]
    return out


def rate(platform: str) -> int:
    """Assumed pay per 1,000 qualified views, in report micros. Zero means "do not estimate"."""
    r = {**config.company()["rate_per_1000"], **(db.setting("rate_per_1000") or {})}[platform]
    return money.convert(money.micros(r["rate"]), r["currency"])


def _local_day(ts: str) -> str:
    return config.local(db.when(ts)).date().isoformat()


def overhead_share(pid: str) -> int:
    """This video's part of the company costs of the day it was made. A view only: the ledger holds each cost once."""
    first = db.val("SELECT MIN(created_at) FROM renders WHERE production_id=?", pid)
    if not first:
        return 0
    day = _local_day(first)
    made = {r["production_id"] for r in db.q("SELECT production_id, MIN(created_at) at FROM renders GROUP BY production_id") if _local_day(r["at"]) == day}
    total = sum(r["report_micros"] for r in db.q("SELECT ts, report_micros FROM ledger WHERE production_id IS NULL AND kind!='simulated'") if _local_day(r["ts"]) == day)
    return round(total / len(made)) if made else 0


def of_production(pid: str, kind: str = "measured") -> dict:
    """Profit of one video. Production cost appears once however many platforms carry it; fees of one platform belong to that platform."""
    ds = db.q("SELECT * FROM distributions WHERE production_id=? AND mode='live' AND state IN ('uploaded','draft','private','public')", pid) if kind != "simulated" else \
        db.q("SELECT * FROM distributions WHERE production_id=?", pid)
    direct, share = money.spent(pid=pid), overhead_share(pid)
    if kind == "simulated":
        direct = db.val("SELECT COALESCE(SUM(report_micros),0) FROM ledger WHERE production_id=? AND kind='simulated'", pid)
        share = 0
    rows, rev, known, status, tot = [], 0, False, set(), defaultdict(lambda: None)
    assumed = 0
    for d in ds:
        m = merged(d["id"], kind)
        for k in COUNTS:
            if m[k] is not None:
                tot[k] = (tot[k] or 0) + m[k]
        if m["revenue_micros"] is not None:
            known = True
            rev += money.convert(m["revenue_micros"], m["currency"])
            status.add(m["revenue_status"])
        else:
            status.add("pending")
            if m["qualified_views"] and rate(d["platform"]):
                assumed += round(m["qualified_views"] * rate(d["platform"]) / 1000)
        fee = db.val("SELECT COALESCE(SUM(report_micros),0) FROM ledger WHERE distribution_id=? AND kind!='simulated'", d["id"])
        rows.append({"id": d["id"], "platform": d["platform"], "account": d["account"], "state": d["state"], "url": d["url"], "published_at": d["published_at"], "fee": money.units(fee), **m,
                     "revenue": money.units(money.convert(m["revenue_micros"], m["currency"])) if m["revenue_micros"] is not None else None})
    qv = tot["qualified_views"]
    per_1000 = round(rev * 1000 / qv) if known and qv else next((rate(d["platform"]) for d in ds if rate(d["platform"])), 0)
    cost = direct + share
    e = money.economics(cost, rev if known else None, qv if qv is not None else tot["plays"], per_1000 or None)
    return {**e, "currency": money.home(), "direct": money.units(direct), "share": money.units(share), "revenue_status": "none" if not ds else "pending" if not known else "partial" if "pending" in status else
            "settled" if status == {"settled"} else "platform_estimate", "assumed_revenue": money.units(assumed) if assumed else None, "totals": {k: tot[k] for k in COUNTS}, "platforms": rows}


def company(days: int = 30) -> dict:
    """Totals and daily series. Revenue per day is the increase between cumulative totals, so nothing is counted twice."""
    today = config.local().date()
    span = [(today - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
    cost = {d: {"paid": 0, "other": 0} for d in span}
    by_cat: dict[str, int] = defaultdict(int)
    by_creator: dict[str, int] = defaultdict(int)
    total_cost = 0
    for r in db.q("SELECT * FROM ledger WHERE kind!='simulated'"):
        total_cost += r["report_micros"]
        by_cat[r["category"]] += r["report_micros"]
        by_creator[r["creator_id"] or "company"] += r["report_micros"]
        d = _local_day(r["ts"])
        if d in cost:
            cost[d]["paid" if r["cash"] else "other"] += r["report_micros"]
    rev = {d: 0 for d in span}
    plat: dict[str, dict] = {}
    creators: dict[str, dict] = defaultdict(lambda: {"revenue": 0, "known": False, "plays": 0, "qualified_views": 0, "live": 0})
    total_rev, any_rev, live = 0, False, 0
    for d in db.q("SELECT * FROM distributions WHERE mode='live' AND state IN ('uploaded','draft','private','public')"):
        live += 1
        m, p, c = merged(d["id"]), plat.setdefault(d["platform"], {"posts": 0, "impressions": None, "plays": None, "qualified_views": None, "revenue": None}), creators[d["creator_id"]]
        p["posts"] += 1
        c["live"] += 1
        for k in ("impressions", "plays", "qualified_views"):
            if m[k] is not None:
                p[k] = (p[k] or 0) + m[k]
                if k != "impressions":
                    c[k] += m[k]
        before = 0
        for s in db.q("SELECT * FROM metric_snapshots WHERE distribution_id=? AND kind='measured' AND revenue_micros IS NOT NULL ORDER BY collected_at, id", d["id"]):
            now, any_rev = money.convert(s["revenue_micros"], s["currency"]), True
            day = _local_day(s["collected_at"])
            if day in rev:
                rev[day] += now - before
            before = now
        if m["revenue_micros"] is not None:
            p["revenue"] = (p["revenue"] or 0) + before
            total_rev += before
            c["revenue"] += before
            c["known"] = True
    for p in plat.values():
        p["revenue"] = money.units(p["revenue"])
    month, run = [], 0
    for d in span:
        run += rev[d] - cost[d]["paid"] - cost[d]["other"]
        month.append({"day": d, "paid": money.units(cost[d]["paid"]), "other": money.units(cost[d]["other"]), "revenue": money.units(rev[d]) if any_rev else None, "net": money.units(run) if any_rev else None})
    return {"currency": money.home(), "cost": money.units(total_cost), "revenue": money.units(total_rev) if any_rev else None, "profit": money.units(total_rev - total_cost) if any_rev else None,
            "roi": round((total_rev - total_cost) / total_cost, 4) if any_rev and total_cost else None, "live_posts": live, "days": month, "by_category": {k: money.units(v) for k, v in sorted(by_cat.items(), key=lambda x: -x[1])},
            "by_creator": {k: money.units(v) for k, v in by_creator.items()}, "platforms": plat,
            "creators": {k: {**v, "revenue": money.units(v["revenue"]) if v["known"] else None} for k, v in creators.items()},
            "what_if_api": money.units(db.val("SELECT COALESCE(SUM(api_equivalent_micros),0) FROM model_calls WHERE provider='host'"))}


# ------------------------------------------------------------------ getting the numbers
FIELDS = {"链接": "url", "时间": "at", "展示": "impressions", "播放": "plays", "合格播放": "qualified_views", "可变现播放": "monetizable_views", "完播率": "completion", "点赞": "likes", "评论": "comments", "分享": "shares",
          "新增粉丝": "followers", "收入": "revenue", "币种": "currency", "收入状态": "revenue_status"}


def import_csv(text: str) -> dict:
    """Rows copied from a platform's own analytics page. Matched by link. Empty cells mean "not reported"."""
    ok, bad = 0, []
    for i, r in enumerate(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))), 2):
        x = {FIELDS.get(k.strip(), k.strip()): v.strip() for k, v in r.items() if k and v and v.strip()}
        try:
            d = db.one("SELECT id FROM distributions WHERE url=? AND mode='live'", x.pop("url", ""))
            if not d:
                raise ValueError("没有找到这个链接对应的视频，请先在视频页的“分发”里登记")
            status = {"已结算": "settled", "预估": "estimated"}.get(x.get("revenue_status", ""), x.get("revenue_status"))
            nums = {k: int(x[k].replace(",", "")) for k in COUNTS if k in x}
            at = db.iso(datetime.fromisoformat(x["at"]).astimezone(timezone.utc)) if "at" in x else None
            add(d["id"], kind="measured", source="手动导入", at=at, completion=float(x["completion"].rstrip("%")) if "completion" in x else None, revenue=x.get("revenue"), currency=x.get("currency"), revenue_status=status, **nums)
            ok += 1
        except (ValueError, KeyError) as e:
            bad.append(f"第 {i} 行：{e}")
    events.emit("finance", f"导入 {ok} 条平台数据" + (f"，{len(bad)} 行没有导入" if bad else ""), level="warning" if bad else "info", detail={"errors": bad})
    return {"imported": ok, "errors": bad}


def sync() -> dict:
    """Reads totals for live posts through the official read APIs. Fields a platform does not return stay empty."""
    done, failed = 0, []
    for d in db.q("SELECT * FROM distributions WHERE mode='live' AND state IN ('uploaded','private','public') AND external_id IS NOT NULL"):
        if not accounts.connected(d["platform"], d["account"]):
            failed.append(f"{d['platform']}：账号没有授权")
            continue
        try:
            with events.task("growth", f"读取 {d['platform']} 数据", pid=d["production_id"], how="live"):
                x = READ[d["platform"]](d)
            if any(v is not None for v in x.values()):
                add(d["id"], kind="measured", source="官方接口", **x)
                done += 1
        except Exception as e:
            failed.append(f"{d['platform']}：{config.redact(e)[:160]}")
    return {"updated": done, "failed": failed}


def _json(d, method, url, **kw):
    r = requests.request(method, url, timeout=30, headers={"Authorization": f"Bearer {accounts.token(d['platform'], d['account'])}"}, **kw)
    r.raise_for_status()
    return r.json()


def _youtube(d) -> dict:
    s = (_json(d, "GET", "https://www.googleapis.com/youtube/v3/videos", params={"part": "statistics", "id": d["external_id"]}).get("items") or [{}])[0].get("statistics", {})
    out = {"plays": int(s["viewCount"]) if "viewCount" in s else None, "likes": int(s["likeCount"]) if "likeCount" in s else None, "comments": int(s["commentCount"]) if "commentCount" in s else None}
    base = {"ids": "channel==MINE", "startDate": d["published_at"][:10], "endDate": db.now()[:10], "filters": f"video=={d['external_id']}"}
    r = _json(d, "GET", "https://youtubeanalytics.googleapis.com/v2/reports", params={**base, "metrics": "engagedViews,averageViewPercentage"}).get("rows")  # two to three days behind
    if r:
        out.update(qualified_views=int(r[0][0]), completion=float(r[0][1]))
    try:
        r = _json(d, "GET", "https://youtubeanalytics.googleapis.com/v2/reports", params={**base, "metrics": "estimatedRevenue", "currency": "USD"}).get("rows")
        if r:
            out.update(revenue=r[0][0], currency="USD", revenue_status="estimated")
    except requests.HTTPError as e:
        if e.response.status_code not in (400, 403):  # not in the partner programme: revenue simply stays pending
            raise
    return out


def _tiktok(d) -> dict:
    v = _json(d, "POST", "https://open.tiktokapis.com/v2/video/query/", params={"fields": "id,view_count,like_count,comment_count,share_count"}, json={"filters": {"video_ids": [d["external_id"]]}})["data"]["videos"]
    return {"plays": v[0].get("view_count"), "likes": v[0].get("like_count"), "comments": v[0].get("comment_count"), "shares": v[0].get("share_count")} if v else {}


def _x(d) -> dict:
    rid = money.reserve(.005, purpose="X 读数据", pid=d["production_id"], creator_id=d["creator_id"])
    try:
        b = _json(d, "GET", f"https://api.x.com/2/tweets/{d['external_id']}", params={"tweet.fields": "public_metrics", "expansions": "attachments.media_keys", "media.fields": "public_metrics"})
    except requests.HTTPError:
        money.release(rid)
        raise
    money.settle(rid, [dict(category="平台接口", amount=.005, kind="measured", role="growth", provider="x", item="读取帖子", qty=1, unit="条", pid=d["production_id"], creator_id=d["creator_id"], distribution_id=d["id"],
                            note="按普通读取单价 0.005 美元记")])
    m, media = b["data"]["public_metrics"], (b.get("includes", {}).get("media") or [{}])[0].get("public_metrics", {})
    return {"impressions": m.get("impression_count"), "plays": media.get("view_count"), "likes": m.get("like_count"), "comments": m.get("reply_count"), "shares": m.get("retweet_count")}


READ = {"youtube": _youtube, "tiktok": _tiktok, "x": _x}


def accrue(today: str | None = None) -> int:
    """Books each subscription's share for every day since it was entered, once per day."""
    n = 0
    subs = db.setting("subscriptions")
    subs = config.company()["subscriptions"] if subs is None else subs
    day = datetime.fromisoformat(today).date() if today else config.local().date()
    for s in subs:
        done = db.setting(f"accrued:{s['name']}")
        at = datetime.fromisoformat(done).date() + timedelta(days=1) if done else day
        while at <= day:
            nxt = (at.replace(day=28) + timedelta(days=4)).replace(day=1)
            length = (nxt - at.replace(day=1)).days
            lid = money.record("订阅分摊", float(s["monthly"]) / length, currency=s["currency"], kind="estimated", cash=False, role="finance", provider=s["name"], item=at.isoformat(), qty=1, unit="天",
                               note=f"每月 {s['monthly']} {s['currency']}，按 {length} 天平摊")
            db.update("ledger", lid, ts=db.iso(config.midnight(at) + timedelta(hours=12)))
            db.set_setting(f"accrued:{s['name']}", at.isoformat())
            at, n = at + timedelta(days=1), n + 1
    return n
