"""Topic collectors. Official feeds and APIs only: nothing behind a login, nothing that needs a bot check.

Every item keeps its scope, so a sample of six channels is never presented as "what is trending on YouTube".
"""
from __future__ import annotations

import contextvars
import html
import ipaddress
import re
import socket
import urllib.robotparser
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import requests

from . import config, db, events, money

UA = "Mozilla/5.0 (compatible; FeedReader/1.0)"
TIMEOUT = 15
NS = {"a": "http://www.w3.org/2005/Atom", "m": "http://search.yahoo.com/mrss/", "ht": "https://trends.google.com/trending/rss"}
X_READ_USD = 0.005  # per post returned; docs.x.com/x-api/getting-started/pricing


def _get(url: str, **kw) -> requests.Response:
    events.need("fetch_web")
    r = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": UA, **kw.pop("headers", {})}, **kw)
    r.raise_for_status()
    return r


def clean(s: str | None, limit: int = 400) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()[:limit]


def _iso(s: str | None) -> str | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            d = parsedate_to_datetime(s)
        except (TypeError, ValueError):
            return None
    return db.iso(d if d.tzinfo else d.replace(tzinfo=timezone.utc))


def _item(title, url, *, summary="", metric=None, value=None, published=None, platform="web", links=None) -> dict:
    return {"title": clean(title, 220), "url": url or "", "summary": clean(summary, 1500), "metric_name": metric, "value": value,
            "published_at": _iso(published), "platform": platform, "links": links or []}


def google_trends(src):
    out = []
    for it in ET.fromstring(_get(f"https://trends.google.com/trending/rss?geo={src['geo']}").content).iter("item"):
        news = [{"title": n.findtext("ht:news_item_title", "", NS), "url": n.findtext("ht:news_item_url", "", NS), "source": n.findtext("ht:news_item_source", "", NS)}
                for n in it.findall("ht:news_item", NS)]
        if news:  # the query alone is often just a name; the top headline carries the story
            out.append(_item(news[0]["title"], news[0]["url"], summary=f"热搜词：{it.findtext('title')}", metric="搜索量", platform="google", links=news,
                             value=int(re.sub(r"\D", "", it.findtext("ht:approx_traffic", "0", NS)) or 0), published=it.findtext("pubDate")))
    return out


def hackernews(src):
    hits = _get("https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=40").json()["hits"]
    return [_item(h["title"], h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}", summary=f"{h.get('num_comments') or 0} 条讨论",
                  metric="热度分", value=h.get("points") or 0, published=h.get("created_at"), platform="hackernews") for h in hits]


def rss(src):
    root = ET.fromstring(_get(src["url"]).content)
    out = [_item(it.findtext("title"), it.findtext("link"), summary=it.findtext("description"), published=it.findtext("pubDate"), platform="news") for it in root.iter("item")]
    for e in root.findall("a:entry", NS):
        link = e.find("a:link", NS)
        out.append(_item(e.findtext("a:title", "", NS), link.get("href") if link is not None else "", platform="news",
                         summary=e.findtext("a:summary", "", NS) or e.findtext("a:content", "", NS), published=e.findtext("a:published", None, NS)))
    return out[:30]


def youtube_rss(src):
    out = []
    for e in ET.fromstring(_get(f"https://www.youtube.com/feeds/videos.xml?channel_id={src['channel']}").content).findall("a:entry", NS):
        stat = e.find(".//m:statistics", NS)
        out.append(_item(e.findtext("a:title", "", NS), e.find("a:link", NS).get("href"), summary=e.findtext(".//m:description", "", NS), metric="播放量",
                         value=int(stat.get("views")) if stat is not None else None, published=e.findtext("a:published", None, NS), platform="youtube"))
    return out


def youtube_chart(src):
    r = _get("https://www.googleapis.com/youtube/v3/videos", params={"part": "snippet,statistics", "chart": "mostPopular", "regionCode": src["region"],
             "videoCategoryId": src["category"], "maxResults": 25}, headers={"X-goog-api-key": config.secret("YOUTUBE_API_KEY")})
    return [_item(v["snippet"]["title"], f"https://www.youtube.com/watch?v={v['id']}", summary=v["snippet"].get("description"), metric="播放量", platform="youtube",
                  value=int(v["statistics"].get("viewCount", 0)), published=v["snippet"]["publishedAt"]) for v in r.json().get("items", [])]


def x_search(src):
    events.need("paid_api")
    n = max(10, min(100, src.get("max_results", 10)))
    rid = money.reserve(n * X_READ_USD, purpose="X 搜索")
    try:
        r = _get("https://api.x.com/2/tweets/search/recent", headers={"Authorization": f"Bearer {config.secret('X_BEARER_TOKEN')}"},
                 params={"query": src["query"], "max_results": n, "sort_order": "relevancy", "tweet.fields": "public_metrics,created_at"})
    except requests.HTTPError as e:  # refused requests return no posts, so nothing is billed
        money.release(rid)
        raise events.Fatal(f"X 接口返回 {e.response.status_code}") from e
    data = r.json().get("data", [])  # a timeout leaves the reservation open on purpose: we cannot know whether it was billed
    money.settle(rid, [dict(category="平台接口", amount=len(data) * X_READ_USD, kind="measured", role="scout", provider="x", item="读取帖子", qty=len(data), unit="条",
                            note="返回条数乘官方单价")])
    return [_item(t["text"], f"https://x.com/i/status/{t['id']}", metric="互动量", published=t["created_at"], platform="x",
                  value=sum(t["public_metrics"].get(k, 0) for k in ("like_count", "retweet_count", "reply_count"))) for t in data]


def tiktok_oembed(src):
    """TikTok has no trend feed licensed for commercial use, so links are picked by hand and only their public title is read."""
    f = config.ROOT / "config" / "tiktok_watchlist.txt"
    out = []
    for line in f.read_text(encoding="utf-8").splitlines() if f.exists() else []:
        p = line.split()
        if p and not p[0].startswith("#") and urlsplit(p[0]).hostname in ("www.tiktok.com", "tiktok.com"):
            d = _get("https://www.tiktok.com/oembed", params={"url": p[0]}).json()
            out.append({**_item(d.get("title") or p[0], p[0], summary=f"作者：{d.get('author_name', '')}", platform="tiktok"), "creator": p[1] if len(p) > 1 else None})
    return out


KINDS = {f.__name__: f for f in (google_trends, hackernews, rss, youtube_rss, youtube_chart, x_search, tiktok_oembed)}


def collect(todo: list[tuple[str | None, dict]]) -> tuple[list[dict], list[dict]]:
    """Fetches sources in parallel. One broken source never stops the others. Returns (items, report)."""
    def run(cid, s):
        rep = {"id": s["id"], "label": s["label"], "scope": s["scope"], "creator": cid, "at": db.now(), "count": 0}
        if s.get("enabled") is False:
            return [], {**rep, "status": "off", "note": "默认关闭：这个接口按量收费"}
        if s.get("needs") and not config.secret(s["needs"]):
            return [], {**rep, "status": "no_key", "note": f"缺少 {s['needs']}"}
        try:
            rows = events.retry(lambda: KINDS[s["kind"]](s), role="scout", what=f"采集 {s['label']}", tries=2)
        except Exception as e:
            return [], {**rep, "status": "error", "note": config.redact(f"{type(e).__name__}: {e}")[:200]}
        rows = [{"creator": cid, **r, "source_id": s["id"], "source_label": s["label"], "scope": s["scope"]} for r in rows if r["title"] and r["url"]]
        for r in rows:
            r["creator"] = r["creator"] or cid
        return rows, {**rep, "status": "ok", "count": len(rows)}

    items, report = [], []
    with ThreadPoolExecutor(8) as pool:
        for f in [pool.submit(contextvars.copy_context().run, run, cid, s) for cid, s in todo]:
            rows, rep = f.result()
            items += rows
            report.append(rep)
    return items, report


# ------------------------------------------------------------------ reading a page as evidence
class _Text(HTMLParser):
    SKIP = ("script", "style", "nav", "footer", "aside", "noscript", "svg", "form", "button")

    def __init__(self):
        super().__init__()
        self.skip, self.block, self.parts, self.meta, self.title, self.in_title = 0, 0, [], "", "", False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.SKIP:
            self.skip += 1
        elif tag in ("p", "h1", "h2", "h3", "li", "td"):
            self.block += 1
            self.parts.append("\n")
        elif tag == "title":
            self.in_title = True
        elif tag == "meta" and (a.get("property") or a.get("name")) in ("og:description", "description") and not self.meta:
            self.meta = a.get("content") or ""

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in ("p", "h1", "h2", "h3", "li", "td"):
            self.block = max(0, self.block - 1)
        elif tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif self.block and not self.skip:
            self.parts.append(data)


def public_url(url: str) -> bool:
    """Refuses local and private addresses, so a pasted or redirected link cannot reach devices on your network."""
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username:
        return False
    try:
        ips = {ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(u.hostname, u.port or 443, type=socket.SOCK_STREAM)}
    except (OSError, ValueError):
        return False
    proxy_range = ipaddress.ip_network("198.18.0.0/15")  # local proxy apps answer DNS from this range
    return all((ip.is_global or ip in proxy_range) and not ip.is_multicast for ip in ips)


def allowed_by_robots(url: str) -> bool:
    u = urlsplit(url)
    rp = urllib.robotparser.RobotFileParser()
    try:
        r = requests.get(f"{u.scheme}://{u.netloc}/robots.txt", timeout=8, headers={"User-Agent": UA})
        if r.status_code >= 400:
            return r.status_code == 404
        rp.parse(r.text.splitlines())
    except requests.RequestException:
        return False
    return rp.can_fetch(UA, url)


def drop_link_lists(lines: list[str]) -> list[str]:
    """Removes "more stories" blocks: six or more short lines in a row that do not end like sentences."""
    out, run = [], []
    for x in lines + [None]:
        if x is not None and len(x) < 140 and not re.search(r"[.!?:;)\]\"\u201d\u3002\uff01\uff1f]$", x):
            run.append(x)
            continue
        out += run if len(run) < 6 else []
        run = []
        if x is not None:
            out.append(x)
    return out


def fetch_page(url: str, source: str = "") -> dict:
    """Reads one page for fact-checking. The text stays in the local database and is never republished."""
    events.need("fetch_web")
    rec = {"url": url, "source": source or urlsplit(url).hostname or "", "ok": False, "text": "", "error": "", "fetched_at": db.now()}
    try:
        for _ in range(6):
            if not public_url(url):
                return {**rec, "error": "不是可以公开访问的链接"}
            if not allowed_by_robots(url):
                return {**rec, "error": "网站的 robots.txt 不允许读取"}
            r = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": UA}, stream=True, allow_redirects=False)
            if r.is_redirect:
                url = urljoin(url, r.headers["location"])
                r.close()
                continue
            break
        else:
            return {**rec, "error": "跳转次数太多"}
        with r:
            r.raise_for_status()
            if not re.search(r"html|text/plain", r.headers.get("content-type", "")):
                return {**rec, "error": "不是网页"}
            raw = r.raw.read(2_000_000, decode_content=True)
            enc = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else "utf-8"
    except requests.RequestException as e:
        return {**rec, "error": type(e).__name__ + (f" {e.response.status_code}" if getattr(e, "response", None) is not None else "")}
    p = _Text()
    p.feed(raw.decode(enc, "replace"))
    paras = [re.sub(r"\s+", " ", x).strip() for x in "".join(p.parts).split("\n")]
    body = "\n".join(drop_link_lists([x for x in paras if len(x) > (12 if re.search(r"[\u4e00-\u9fff]", x) else 40)]))
    text = (html.unescape(p.meta).strip() + "\n" + body).strip()[:9000]
    return {**rec, "url": url, "ok": len(text) > 200, "text": text, "error": "" if len(text) > 200 else "正文太少"}
