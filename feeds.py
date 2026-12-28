"""Collect public YouTube samples and opt-in, authorized social data."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import threading
import time
import unicodedata
from urllib.parse import parse_qs, urlparse
import uuid
from xml.etree import ElementTree as ET

import requests

BASE = Path(__file__).resolve().parent
DATA = (
    Path((os.environ.get("STUDIO_DATA") or "").strip() or str(BASE / "data"))
    .expanduser()
    .resolve()
)
PLATFORMS = {
    "YouTube": ("youtube.com", "youtu.be"),
    "X": ("x.com", "twitter.com"),
    "TikTok": ("tiktok.com",),
}
_store_lock = threading.RLock()


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read(f, d=None):
    return json.loads(f.read_text(encoding="utf-8-sig")) if f.is_file() else d


def write(f, obj):
    f.parent.mkdir(parents=True, exist_ok=True)
    temp = f.with_suffix("." + uuid.uuid4().hex + ".tmp")
    try:
        temp.write_text(
            json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        temp.replace(f)
    finally:
        temp.unlink(missing_ok=True)


profiles = read(BASE / "profiles.json")


def _instant(date):
    stamp = datetime.fromisoformat(date.replace("Z", "+00:00"))
    return stamp if stamp.tzinfo else stamp.astimezone()


def _link(platform, url):
    """Identify the same item across short URLs and tracking parameters."""
    parts = urlparse(url)
    host = parts.hostname or ""
    if (
        parts.scheme != "https"
        or parts.username
        or parts.password
        or parts.port not in (None, 443)
        or not any(host == d or host.endswith("." + d) for d in PLATFORMS[platform])
    ):
        raise ValueError("请提供对应平台的 HTTPS 原始链接")
    if platform == "YouTube":
        video = parse_qs(parts.query).get("v", [""])[0]
        if host == "youtu.be" or parts.path.startswith(
            ("/shorts/", "/live/", "/embed/")
        ):
            video = parts.path.strip("/").split("/")[-1]
        if re.fullmatch("[A-Za-z0-9_-]+", video):
            return "https://www.youtube.com/watch?v=" + video
    if platform == "X":
        post = re.search(r"/status/([0-9]+)", parts.path)
        if post:
            return "https://x.com/i/status/" + post[1]
    # Keep TikTok handle and video ID. Retain the query for unknown YouTube formats.
    return parts._replace(
        fragment="", query=parts.query if platform == "YouTube" else ""
    ).geturl()


def entry(cat, service, source, title, url, date, views, group):
    if cat not in [p["category"] for p in profiles] or service not in PLATFORMS:
        raise ValueError("无效的分类或平台")
    if not all(
        isinstance(x, str) and x.strip() for x in (title, source, url, date, group)
    ):
        raise ValueError("缺少标题、日期、来源或链接")
    url = _link(service, url.strip())
    stamp = _instant(date)
    if stamp.timestamp() > time.time() + 300:
        raise ValueError("发布时间应早于采集时间")
    if views in (None, ""):
        views = None
    elif not re.fullmatch("[0-9]{1,18}", str(views)):
        raise ValueError("播放量应为非负整数，未知时留空")
    else:
        views = int(views)
    return dict(
        category=cat,
        platform=service,
        source=source.strip()[:80],
        title=title.strip()[:220],
        url=url,
        published=stamp.isoformat(timespec="seconds"),
        views=views,
        group=group,
        collected=now(),
        cached=False,
        impressions=None,
    )


def channel(pair):
    cat, cid = pair
    for attempt in range(2):
        try:
            r = requests.get(
                "https://www.youtube.com/feeds/videos.xml",
                params={"channel_id": cid},
                timeout=9,
            )
            r.raise_for_status()
            feed = ET.fromstring(r.content)
            out = []
            for e in feed.findall("{*}entry"):
                stat = e.find(".//{*}statistics")
                url = "https://www.youtube.com/watch?v=" + e.findtext("{*}videoId")
                out.append(
                    entry(
                        cat,
                        "YouTube",
                        feed.findtext("{*}title"),
                        e.findtext("{*}title"),
                        url,
                        e.findtext("{*}published"),
                        stat.get("views") if stat is not None else None,
                        cid,
                    )
                )
            if not out:
                raise ValueError("频道为空")
            return out, ""
        except (
            requests.RequestException,
            ET.ParseError,
            ValueError,
            TypeError,
            AttributeError,
        ) as exc:
            if attempt:
                return [], cid + " 读取异常 · " + type(exc).__name__
            time.sleep(0.8)


def _topic_key(title):
    clean = unicodedata.normalize("NFKC", title).casefold()
    clean = re.sub(r"https?://\S+|#(?:shorts|fyp|viral|tiktok)\b", "", clean)
    clean = re.sub(r"[\W_]+", "", clean)
    # Avoid collapsing short generic phrases or claiming semantic equivalence.
    return clean if len(clean) >= (6 if re.search("[一-鿿]", clean) else 12) else ""


def _score(record, previous):
    row = {k: v for k, v in record.items() if k != "duplicates"}
    row.setdefault("cached", False)
    row.setdefault("impressions", None)
    # Older X keyword samples used impressions as views. Correct only that known schema.
    if (
        row["source"] == "X · 关键词样本"
        and row["platform"] == "X"
        and row["impressions"] is None
    ):
        row["impressions"], row["views"] = row.get("views"), None
    latest = _instant(row["collected"])
    published = _instant(row["published"])
    elapsed = max(1, (latest - published).total_seconds()) / 3600
    age = max(0, (time.time() - published.timestamp()) / 3600)
    views = row.get("views")
    row.update(speed=None, growth=None, growth_delta=None, interval_hours=None)
    points = list(previous.get("samples") or row.get("samples") or [])
    if not points and previous.get("views") is not None:
        points.append({"at": previous["collected"], "views": previous["views"]})
    if views is not None:
        point = {"at": row["collected"], "views": views}
        if points and _instant(points[-1]["at"]) == latest:
            points[-1] = point
        elif not points or _instant(points[-1]["at"]) < latest:
            points.append(point)
        row["speed"] = round(views / elapsed, 2)
    row["samples"] = points[-48:]
    if len(points) >= 2 and views is not None:
        prior = points[-2]
        interval = (latest - _instant(prior["at"])).total_seconds() / 3600
        if interval > 0:
            delta = views - prior["views"]
            row.update(
                growth=round(delta / interval, 2),
                growth_delta=delta,
                interval_hours=round(interval, 6),
            )
    if row["growth"] is not None:
        basis = max(0, row["growth"])
        reason = f"两次采集间隔 {interval:.3f} 小时，播放计数变化 {delta:+d}，折算 {row['growth']:g} 次/小时"
        if delta < 0:
            reason += "，可能是平台校正或缓存差异，本项记零分"
        elif interval < 0.25:
            reason += "，短间隔外推需复查"
    elif views is not None:
        basis = views / max(3, elapsed)
        reason = f"单次快照，从发布到采集平均 {row['speed']:g} 次/小时，实时增长未知"
    else:
        basis = 0
        reason = (
            "仅有曝光，未计入播放"
            if row.get("impressions") is not None
            else "无播放数据，仅按新鲜度"
        )
    fresh = 25 / (1 + age / 24)
    traffic = min(75, 15 * math.log10(1 + basis))
    row["score"] = round(fresh + traffic, 1)
    row["reason"] = (
        ("缓存 · " if row["cached"] else "")
        + reason
        + f"。新鲜度 {fresh:.1f}，流量 {traffic:.1f}"
    )
    return row


def _expand(rows):
    for r in rows:
        yield r
        yield from r.get("duplicates", [])


def rank(rows, old=None):
    previous = {r["url"]: r for r in _expand(old or [])}
    latest = {}
    for r in _expand(rows):
        key = _link(r["platform"], r["url"])
        if key not in latest or _instant(r["collected"]) > _instant(
            latest[key]["collected"]
        ):
            latest[key] = dict(r, url=key)
    result, groups = [], {}
    scored = [_score(r, previous.get(key, {})) for key, r in latest.items()]
    for row in sorted(scored, key=lambda item: (item["cached"], -item["score"])):
        topic = _topic_key(row["title"])
        key = row["category"], topic
        if topic and key in groups:
            groups[key]["duplicates"].append(row)
        else:
            row["duplicates"] = []
            groups[key] = row
            result.append(row)
    for row in result:
        if row["duplicates"]:
            row["reason"] += (
                f"。同类标题归一化后相同，另有 {len(row['duplicates'])} 个来源，播放量不相加"
            )
    return sorted(result, key=lambda item: item["score"], reverse=True)


def save(out, notes, statuses=None):
    with _store_lock:
        old = read(DATA / "topics.json", {})
        result = dict(
            rows=rank(out, old.get("rows")),
            checked=now(),
            warnings=notes,
            source_status=statuses
            if statuses is not None
            else old.get("source_status", []),
        )
        write(DATA / "topics.json", result)
        return result


def update():
    pairs = [(p["category"], cid) for p in profiles for cid in p["feeds"]]
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(channel, pairs))
    with _store_lock:
        old = list(_expand(read(DATA / "topics.json", {}).get("rows", [])))
        groups = {cid for _, cid in pairs}
        out = [
            {k: v for k, v in r.items() if k != "duplicates"}
            for r in old
            if r["group"] not in groups
        ]
        notes, statuses = [], []
        for (category, cid), (items, err) in zip(pairs, results):
            if err:
                items = [
                    dict(i, cached=True, duplicates=[])
                    for i in old
                    if i["group"] == cid
                ]
                notes.append(
                    f"{err}，使用上次快照 {len(items)} 条"
                    if items
                    else f"{err}，暂无快照"
                )
            statuses.append(
                dict(
                    category=category,
                    channel=cid,
                    source=items[0]["source"] if items else cid,
                    count=len(items),
                    cached=bool(err and items),
                    error=err,
                    checked=now(),
                    collected=items[0]["collected"] if items else None,
                )
            )
            out.extend(items)
        return save(out, notes, statuses)


def add(rows):
    with _store_lock:
        old = read(DATA / "topics.json", {"rows": [], "warnings": []})
        return save(list(rows) + old["rows"], old["warnings"])


def offline():
    """Return the last measurement without pretending a new observation took place."""
    result = read(
        DATA / "topics.json",
        {"rows": [], "checked": None, "warnings": [], "source_status": []},
    )
    result["warnings"].append("离线模式，仅展示上次快照，未采集")
    for row in _expand(result["rows"]):
        row["cached"] = True
    for item in result.get("source_status", []):
        item["cached"] = True
    return result


def import_json(path):
    payload = read(Path(path), [])
    if not isinstance(payload, list) or not payload:
        raise ValueError("请提供非空 JSON 数组")
    rows = [
        entry(
            r["category"],
            r["platform"],
            r.get("source", "手动线索"),
            r["title"],
            r["url"],
            r["published"],
            r.get("views"),
            "import",
        )
        for r in payload
    ]
    return add(rows)


def external(channel_name, cat, *, accept_x_cost=False):
    if channel_name not in ("X", "TikTok") or cat not in [
        p["category"] for p in profiles
    ]:
        raise ValueError("请选择 X 或 TikTok 及已配置的分类")
    if channel_name == "X" and not accept_x_cost:
        raise ValueError("X 读取可能收费，需单独确认 --accept-x-cost")
    env = "X_BEARER_TOKEN" if channel_name == "X" else "TIKTOK_ACCESS_TOKEN"
    token = os.getenv(env, "").strip()
    if not token:
        raise ValueError("缺少环境变量 " + env)
    kw = {
        "headers": {"Authorization": "Bearer " + token},
        "timeout": 20,
        "allow_redirects": False,
    }
    if channel_name == "X":
        p = next(i for i in profiles if i["category"] == cat)
        response = requests.get(
            "https://api.x.com/2/tweets/search/recent",
            params={
                "query": p["query"],
                "tweet.fields": "created_at,public_metrics",
                "max_results": 10,
            },
            **kw,
        )
    else:
        response = requests.post(
            "https://open.tiktokapis.com/v2/video/list/",
            params={"fields": "id,share_url,title,create_time,view_count"},
            json={"max_count": 20},
            **kw,
        )
    if response.status_code == 401:
        raise ValueError("令牌过期或无效，请重新授权")
    if response.status_code != 200:
        raise ValueError(f"平台返回 HTTP {response.status_code}，请核查权限与额度")
    d = response.json()
    if channel_name == "X":
        rows = []
        for x in d.get("data", []):
            row = entry(
                cat,
                "X",
                "X · 关键词样本",
                x["text"],
                "https://x.com/i/status/" + x["id"],
                x["created_at"],
                None,
                "import",
            )
            row["impressions"] = x.get("public_metrics", {}).get("impression_count")
            rows.append(row)
    else:
        if d.get("error", {}).get("code") != "ok":
            raise ValueError("请检查授权 video.list")
        rows = [
            entry(
                cat,
                "TikTok",
                "TikTok · 授权账号",
                x.get("title") or x["id"],
                x["share_url"],
                datetime.fromtimestamp(x["create_time"], timezone.utc).isoformat(),
                x.get("view_count"),
                "import",
            )
            for x in d["data"]["videos"]
        ]
    return add(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--from-service", choices=["X", "TikTok"])
    target.add_argument("--import-json")
    target.add_argument("--offline", action="store_true")
    parser.add_argument("--category", choices=[p["category"] for p in profiles])
    parser.add_argument("--accept-x-cost", action="store_true")
    args = parser.parse_args()
    if args.from_service and not args.category:
        parser.error("请选择 --category")
    try:
        if args.offline:
            result = offline()
        elif args.import_json:
            result = import_json(args.import_json)
        elif args.from_service:
            result = external(
                args.from_service, args.category, accept_x_cost=args.accept_x_cost
            )
        else:
            result = update()
    except (ValueError, KeyError, requests.RequestException, OSError) as exc:
        parser.error(str(exc))
    print(len(result["rows"]), result["warnings"])
    for profile in profiles:
        print(profile["category"])
        for item in [r for r in result["rows"] if r["category"] == profile["category"]][
            :5
        ]:
            print(item["title"], item["views"], item["url"], item["reason"])
