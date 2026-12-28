"""Upload adapters for YouTube, TikTok and X, written from the official API documentation (checked 2026-12-28).

  YouTube  developers.google.com/youtube/v3/guides/using_resumable_upload_protocol, /v3/docs/videos, /v3/revision_history
  TikTok   developers.tiktok.com/doc/content-posting-api-reference-upload-video, -direct-post, -get-video-status, content-sharing-guidelines
  X        docs.x.com/x-api/media/quickstart/media-upload-chunked, /x-api/posts/create-post, /x-api/getting-started/pricing

A rehearsal runs this same code against a stand-in server on 127.0.0.1 (mock.py). Live uploads have never been run: they need the
owner's own accounts and approval.

The rule that prevents double posts: an error is either "nothing was created" (safe to retry) or Uncertain (reconcile first).
"""
from __future__ import annotations

import time
from pathlib import Path

import requests

from . import accounts, db, events, money


class Uncertain(RuntimeError):
    """The platform may or may not have accepted it. Never retried without reconciling."""


class Job:
    """One attempt at one distribution. Every step leaves a receipt."""

    def __init__(self, dist: dict, video: Path, thumb: Path, post: dict, category: str, duration: float):
        self.d, self.video, self.thumb, self.post, self.category, self.duration = dist, video, thumb, post, category, duration
        self.live = dist["mode"] == "live"

    def receipt(self, stage: str, ok: bool = True, ref: str = "", **detail) -> None:
        db.insert("receipts", distribution_id=self.d["id"], attempt=self.d["attempts"], stage=stage, ok=int(ok), ref=ref, detail=events.config.scrub(detail) or None, ts=db.now())

    def ref(self, stage: str) -> str | None:
        return db.val("SELECT ref FROM receipts WHERE distribution_id=? AND stage=? AND ok=1 ORDER BY id DESC LIMIT 1", self.d["id"], stage)


class Adapter:
    name, live_base = "", ""

    def __init__(self, job: Job, base: str | None = None, timeout: float = 60, patience: float = 3):
        self.job, self.base, self.timeout, self.patience = job, base or self.live_base, timeout, patience

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {accounts.token(self.name, self.job.d['account']) if self.job.live else 'rehearsal-token'}"}

    def call(self, method: str, url: str, what: str, *, uncertain: bool = False, ok=(200, 201), **kw) -> requests.Response:
        """uncertain=True marks the one request per platform after which a post may exist."""
        kw.setdefault("timeout", self.timeout)
        try:
            r = requests.request(method, url if url.startswith("http") else self.base + url, allow_redirects=False, **kw)
        except requests.RequestException as e:
            self.job.receipt(what, False, error=type(e).__name__)
            raise (Uncertain if uncertain else ConnectionError)(f"{what}时网络中断（{type(e).__name__}）") from e
        if r.status_code in ok:
            return r
        self.job.receipt(what, False, status=r.status_code, body=r.text[:300])
        if r.status_code == 401:
            raise events.Fatal(f"{what}被拒绝：授权已过期或被撤销，请重新授权账号")
        if r.status_code == 429:
            raise ConnectionError(f"{what}触发限流，稍后再试（retry-after {r.headers.get('retry-after', '未知')}）")
        if r.status_code >= 500:
            raise (Uncertain if uncertain else ConnectionError)(f"{what}时平台出错（{r.status_code}）")
        raise events.Fatal(f"{what}被拒绝（{r.status_code}）：{events.config.redact(r.text[:200])}")

    def submit(self) -> dict: ...
    def reconcile(self) -> dict | None: ...


class YouTube(Adapter):
    name, live_base = "youtube", "https://www.googleapis.com"
    CATEGORY = {"technology": "28", "sports": "17"}

    def _done(self, r: requests.Response) -> dict:
        v = r.json()
        st = v.get("status", {})
        shown = st.get("privacyStatus", self.job.d["visibility"])
        self.job.receipt("上传完成", ref=v["id"], privacy=shown, upload_status=st.get("uploadStatus"))
        try:  # a cover problem must not fail a video that is already up
            requests.post(f"{self.base}/upload/youtube/v3/thumbnails/set", params={"videoId": v["id"]}, headers={**self.headers(), "Content-Type": "image/jpeg"}, data=self.job.thumb.read_bytes(),
                          timeout=self.timeout).raise_for_status()
            self.job.receipt("设置封面", ref=v["id"])
        except requests.RequestException as e:
            self.job.receipt("设置封面", False, error=type(e).__name__)
        return {"state": "public" if shown == "public" else "private", "visibility": shown, "external_id": v["id"], "url": f"https://www.youtube.com/shorts/{v['id']}" if self.job.live else None}

    def submit(self) -> dict:
        j, clean = self.job, lambda s: s.replace("<", "〈").replace(">", "〉")
        size = j.video.stat().st_size
        # privacyStatus is always sent: since 2026-11 a request without it publishes publicly.
        r = self.call("POST", "/upload/youtube/v3/videos", "创建上传", params={"uploadType": "resumable", "part": "snippet,status"},
                      headers={**self.headers(), "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"},
                      json={"snippet": {"title": clean(j.post["title"]), "description": clean(j.post["text"]), "tags": j.post["hashtags"], "categoryId": self.CATEGORY.get(j.category, "24"), "defaultLanguage": "zh-CN"},
                            "status": {"privacyStatus": j.d["visibility"], "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}})
        accounts.remember(f"session:{j.d['id']}", r.headers["Location"])
        j.receipt("创建上传", size=size)
        return self._send(r.headers["Location"], 0)

    def _send(self, session: str, start: int) -> dict:
        size = self.job.video.stat().st_size
        for _ in range(5):
            if start < size:
                h = {**self.headers(), "Content-Type": "video/mp4"}
                if start:
                    h["Content-Range"] = f"bytes {start}-{size - 1}/{size}"
                with open(self.job.video, "rb") as f:
                    f.seek(start)
                    try:
                        r = self.call("PUT", session, "上传文件", uncertain=True, ok=(200, 201, 308), headers=h, data=f, timeout=max(self.timeout, 600) if self.job.live else self.timeout)
                        if r.status_code != 308:
                            return self._done(r)
                    except Uncertain:
                        pass
            r = self._ask(session)
            if r.status_code in (200, 201):
                return self._done(r)
            if r.status_code == 404:
                raise Uncertain("上传会话已失效，不确定视频是否已经建好")
            start = int(r.headers["Range"].rsplit("-", 1)[1]) + 1 if "Range" in r.headers else 0
            self.job.receipt("断点续传", received=start)
            time.sleep(self.patience)
        raise Uncertain("多次续传都没有完成")

    def _ask(self, session: str) -> requests.Response:
        size = self.job.video.stat().st_size
        return self.call("PUT", session, "查询上传进度", uncertain=True, ok=(200, 201, 308, 404), headers={**self.headers(), "Content-Length": "0", "Content-Range": f"bytes */{size}"}, data=b"")

    def reconcile(self) -> dict | None:
        session = accounts.recall(f"session:{self.job.d['id']}")
        if session:
            r = self._ask(session)
            if r.status_code in (200, 201):
                return self._done(r)
            if r.status_code == 308:
                return self._send(session, int(r.headers["Range"].rsplit("-", 1)[1]) + 1 if "Range" in r.headers else 0)
        ch = self.call("GET", "/youtube/v3/channels", "读取频道", params={"part": "contentDetails", "mine": "true"}, headers=self.headers()).json()["items"][0]
        up = self.call("GET", "/youtube/v3/playlistItems", "查找已上传视频", headers=self.headers(), params={"part": "snippet", "maxResults": 20, "playlistId": ch["contentDetails"]["relatedPlaylists"]["uploads"]}).json()
        hit = next((x for x in up.get("items", []) if x["snippet"]["title"] == self.job.post["title"].replace("<", "〈").replace(">", "〉")), None)
        if hit:
            vid = hit["snippet"]["resourceId"]["videoId"]
            v = self.call("GET", "/youtube/v3/videos", "读取视频状态", params={"part": "status", "id": vid}, headers=self.headers())
            self.job.receipt("对账找到视频", ref=vid)
            shown = (v.json().get("items") or [{}])[0].get("status", {}).get("privacyStatus", self.job.d["visibility"])
            return {"state": "public" if shown == "public" else "private", "visibility": shown, "external_id": vid, "url": f"https://www.youtube.com/shorts/{vid}" if self.job.live else None}
        return {"state": "failed", "error": "上传会话已失效，频道里也没有这条视频。确认没有发出，可以重试"}


class TikTok(Adapter):
    """visibility "draft" sends the video to the owner's TikTok inbox to finish there; anything else posts directly with that privacy level."""
    name, live_base = "tiktok", "https://open.tiktokapis.com"

    def _post(self, path: str, what: str, body: dict, **kw) -> dict:
        r = self.call("POST", path, what, headers={**self.headers(), "Content-Type": "application/json; charset=UTF-8"}, json=body, **kw).json()
        if r.get("error", {}).get("code", "ok") != "ok":
            self.job.receipt(what, False, error=r["error"])
            raise events.Fatal(f"{what}被拒绝：{r['error'].get('message') or r['error']['code']}")
        return r["data"]

    def submit(self) -> dict:
        j, size, want = self.job, self.job.video.stat().st_size, self.job.d["visibility"]
        chunk = size if size <= 64_000_000 else 32_000_000
        count = max(1, size // chunk)  # the last chunk absorbs the remainder
        body = {"source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}}
        if want != "draft":
            info = self._post("/v2/post/publish/creator_info/query/", "读取账号权限", {})
            if want not in info["privacy_level_options"]:
                raise events.Fatal(f"这个账号不支持可见范围 {want}，可选：{'、'.join(info['privacy_level_options'])}")
            if j.duration > info["max_video_post_duration_sec"]:
                raise events.Fatal("视频超过这个账号允许的时长")
            j.receipt("读取账号权限", nickname=info.get("creator_nickname"), options=info["privacy_level_options"])
            body["post_info"] = {"title": j.post["text"][:2200], "privacy_level": want, "disable_duet": True, "disable_stitch": True, "disable_comment": True, "brand_content_toggle": False,
                                 "brand_organic_toggle": False, "is_aigc": True}
        d = self._post("/v2/post/publish/inbox/video/init/" if want == "draft" else "/v2/post/publish/video/init/", "创建上传", body)
        j.receipt("创建上传", ref=d["publish_id"], chunks=count)
        with open(j.video, "rb") as f:
            for i in range(count):
                a = i * chunk
                part = f.read(chunk if i < count - 1 else size - a)
                self.call("PUT", d["upload_url"], "上传文件", uncertain=i == count - 1, ok=(200, 201, 206), data=part, headers={"Content-Type": "video/mp4", "Content-Range": f"bytes {a}-{a + len(part) - 1}/{size}"})
        j.receipt("上传完成", ref=d["publish_id"])
        return self._poll(d["publish_id"], 20)

    def _poll(self, publish_id: str, times: int) -> dict:
        s = {}
        for _ in range(times):
            s = self._post("/v2/post/publish/status/fetch/", "查询状态", {"publish_id": publish_id}, uncertain=True)
            if s["status"] in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX", "FAILED"):
                break
            time.sleep(self.patience)
        self.job.receipt("平台状态", ref=publish_id, status=s["status"], reason=s.get("fail_reason"))
        ids = s.get("publicaly_available_post_id") or []  # spelled this way by the API; only present after a public post passes moderation
        if s["status"] == "FAILED":
            return {"state": "failed", "error": f"TikTok 处理失败：{s.get('fail_reason')}", "external_id": publish_id}
        state = {"SEND_TO_USER_INBOX": "draft", "PUBLISH_COMPLETE": "private" if self.job.d["visibility"] == "SELF_ONLY" else "public"}.get(s["status"], "uploaded")
        return {"state": state, "external_id": str(ids[0]) if ids else publish_id, "url": None}

    def reconcile(self) -> dict | None:
        pid = self.job.ref("创建上传")
        if not pid:
            return {"state": "failed", "error": "还没建立上传任务，确认没有发出，可以重试"}
        r = self._poll(pid, 1)
        return None if r["state"] == "uploaded" else r


class X(Adapter):
    name, live_base = "x", "https://api.x.com"
    CREATE_USD, READ_USD = 0.015, 0.001

    def submit(self) -> dict:
        j, h, size = self.job, self.headers(), self.job.video.stat().st_size
        mid = self.call("POST", "/2/media/upload/initialize", "创建上传", headers=h, json={"media_type": "video/mp4", "total_bytes": size, "media_category": "tweet_video"}).json()["data"]["id"]
        j.receipt("创建上传", ref=mid, size=size)
        with open(j.video, "rb") as f:
            i = 0
            while part := f.read(4_000_000):
                self.call("POST", f"/2/media/upload/{mid}/append", "上传文件", ok=(200, 201, 204), headers=h, data={"segment_index": i}, files={"media": ("part", part, "application/octet-stream")})
                i += 1
        st = self.call("POST", f"/2/media/upload/{mid}/finalize", "完成上传", headers=h).json()["data"].get("processing_info")
        for _ in range(60):
            if not st or st["state"] == "succeeded":
                break
            if st["state"] == "failed":
                raise events.Fatal("X 没能处理这个视频")
            time.sleep(st.get("check_after_secs", 2) if j.live else self.patience)
            st = self.call("GET", "/2/media/upload", "查询处理状态", headers=h, params={"command": "STATUS", "media_id": mid}).json()["data"].get("processing_info")
        j.receipt("上传完成", ref=mid)
        # Until this point no post exists. The next request creates one, and costs money. No link in the text: a URL raises the price to $0.20.
        rid = money.reserve(self.CREATE_USD, purpose="X 发帖", pid=j.d["production_id"], creator_id=j.d["creator_id"]) if j.live else None
        try:
            tid = self.call("POST", "/2/tweets", "发布帖子", uncertain=True, headers={**h, "Idempotency-Key": j.d["key"][:64]},
                            json={"text": j.post["text"], "media": {"media_ids": [mid]}, "made_with_ai": True}).json()["data"]["id"]
        except Uncertain:
            raise  # the reservation stays open: we do not know whether it was billed
        except BaseException:
            money.release(rid)
            raise
        self._bill(rid)
        j.receipt("发布帖子", ref=tid)
        return self._ok(tid)

    def _ok(self, tid: str) -> dict:
        return {"state": "public", "external_id": tid, "url": f"https://x.com/i/status/{tid}" if self.job.live else None}

    def _bill(self, rid) -> None:
        if self.job.live:
            d = self.job.d
            money.settle(rid, [dict(category="平台接口", amount=self.CREATE_USD, kind="measured", role="publisher", provider="x", item="发布帖子", qty=1, unit="条", pid=d["production_id"], creator_id=d["creator_id"],
                                    distribution_id=d["id"], note="官方单价每条 0.015 美元")])

    def reconcile(self) -> dict | None:
        if not self.job.ref("上传完成"):
            return {"state": "failed", "error": "视频还没传完，帖子没有发出，可以重试"}
        uid = accounts.info("x", self.job.d["account"]).get("user_id", "me") if self.job.live else "me"
        since = db.val("SELECT MIN(ts) FROM receipts WHERE distribution_id=? AND stage='创建上传'", self.job.d["id"])
        rows = self.call("GET", f"/2/users/{uid}/tweets", "查找已发帖子", headers=self.headers(), params={"max_results": 10, "tweet.fields": "created_at", "start_time": since}).json().get("data", [])
        if self.job.live and rows:
            money.record("平台接口", len(rows) * self.READ_USD, kind="measured", role="publisher", provider="x", item="读取自己的帖子", qty=len(rows), unit="条", pid=self.job.d["production_id"],
                         creator_id=self.job.d["creator_id"], distribution_id=self.job.d["id"], note="官方单价每条 0.001 美元")
        head = self.job.post["text"][:40]
        hit = next((t for t in rows if t["text"].startswith(head)), None)
        if hit:
            self.job.receipt("对账找到帖子", ref=hit["id"])
            held = db.val("SELECT id FROM reservations WHERE production_id=? AND purpose='X 发帖' AND state='held' ORDER BY id DESC LIMIT 1", self.job.d["production_id"])
            self._bill(held)
            return self._ok(hit["id"])
        return None  # absence is not proof on X, so a person has to confirm


ADAPTERS = {a.name: a for a in (YouTube, TikTok, X)}
VISIBILITY = {"youtube": ["private", "unlisted", "public"], "tiktok": ["draft", "SELF_ONLY", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "PUBLIC_TO_EVERYONE"], "x": ["public"]}
DEFAULT_VISIBILITY = {"youtube": "private", "tiktok": "draft", "x": "public"}


def adapter(job: Job, **kw) -> Adapter:
    if job.live:
        return ADAPTERS[job.d["platform"]](job)
    from .mock import base_url
    return ADAPTERS[job.d["platform"]](job, base_url(), **{"timeout": 10, "patience": .05, **kw})
