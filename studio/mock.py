"""A stand-in for the three upload APIs on 127.0.0.1. It checks request shape and counts bytes; nothing leaves this PC.

Tests push faults: {"path": regex, "do": "status", "code": 503} answers with an error, {"do": "swallow"} performs the action and then
drops the connection, which is exactly what a lost receipt looks like, {"do": "hang", "seconds": 2} performs it and answers too late.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

_server: ThreadingHTTPServer | None = None
_lock = threading.Lock()
uploads: dict[str, dict] = {}
posts: list[dict] = []
faults: list[dict] = []


def reset() -> None:
    uploads.clear()
    posts.clear()
    faults.clear()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code: int, obj=None, headers=None):
        if self.swallow:
            self.close_connection = True
            return
        time.sleep(self.hang)
        raw = json.dumps(obj or {}).encode()
        self.send_response(code)
        for k, v in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **(headers or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self):
        body, u = self.rfile.read(int(self.headers.get("Content-Length") or 0)), urlsplit(self.path)
        q, self.swallow, self.hang = {k: v[0] for k, v in parse_qs(u.query).items()}, False, 0
        f = next((f for f in faults if re.search(f["path"], f"{self.command} {u.path}")), None)
        if f:
            faults.remove(f)
            if f["do"] == "status":
                return self._send(f["code"], {"error": "injected"})
            self.swallow, self.hang = f["do"] == "swallow", f.get("seconds", 0)
        if not u.path.startswith("/put/") and self.headers.get("Authorization") != "Bearer rehearsal-token":
            return self._send(401, {"error": "unauthorized"})
        js = json.loads(body) if "json" in (self.headers.get("Content-Type") or "") and body else {}
        base, new, p, m = f"http://127.0.0.1:{self.server.server_port}", secrets.token_hex(6), u.path, self.command
        # ---- YouTube
        if p == "/upload/youtube/v3/videos":
            s = js.get("snippet", {})
            if not s.get("title") or len(s["title"]) > 100 or len(s["description"]) > 5000 or re.search("[<>]", s["title"] + s["description"]) or "privacyStatus" not in js.get("status", {}):
                return self._send(400, {"error": "bad snippet or missing privacyStatus"})
            uploads[new] = {"size": int(self.headers["X-Upload-Content-Length"]), "got": 0, "platform": "youtube", "meta": js}
            return self._send(200, {}, {"Location": f"{base}/put/{new}"})
        if p == "/upload/youtube/v3/thumbnails/set":
            return self._send(200, {"items": [{}]}) if q.get("videoId") in uploads else self._send(404)
        if p == "/youtube/v3/channels":
            return self._send(200, {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU"}}}]})
        if p == "/youtube/v3/playlistItems":
            return self._send(200, {"items": [{"snippet": {"title": x["meta"]["snippet"]["title"], "resourceId": {"videoId": k}}} for k, x in uploads.items() if x["platform"] == "youtube" and x["got"] == x["size"]]})
        if p == "/youtube/v3/videos":
            return self._send(200, {"items": [{"id": q["id"], "status": uploads.get(q["id"], {}).get("meta", {}).get("status", {}), "statistics": {}}]})
        # ---- shared upload target
        if p.startswith("/put/"):
            up = uploads.get(p[5:])
            if not up:
                return self._send(404)
            r = re.fullmatch(r"bytes (\*|(\d+)-\d+)/(\d+)", self.headers.get("Content-Range") or "")
            if r and r[2] and int(r[2]) != up["got"]:
                return self._send(400, {"error": f"expected offset {up['got']}"})
            up["got"] += len(body)
            if up["got"] > up["size"]:
                return self._send(400, {"error": "too many bytes"})
            if up["got"] == up["size"]:
                return self._send(201, {"id": p[5:], "status": {**up["meta"].get("status", {}), "uploadStatus": "uploaded"}})
            return self._send(308 if up["platform"] == "youtube" else 206, {}, {"Range": f"bytes=0-{up['got'] - 1}"} if up["got"] else {})
        # ---- TikTok
        if p == "/v2/post/publish/creator_info/query/":
            return self._send(200, {"data": {"creator_nickname": "排练账号", "privacy_level_options": ["SELF_ONLY"], "max_video_post_duration_sec": 600}, "error": {"code": "ok"}})
        if p in ("/v2/post/publish/video/init/", "/v2/post/publish/inbox/video/init/"):
            si, pi, draft = js.get("source_info", {}), js.get("post_info", {}), "inbox" in p
            if si.get("source") != "FILE_UPLOAD" or (not draft and ("privacy_level" not in pi or not pi.get("is_aigc"))):
                return self._send(400, {"error": {"code": "invalid_params", "message": "bad post_info/source_info"}})
            uploads[new] = {"size": si["video_size"], "got": 0, "platform": "tiktok", "meta": js, "draft": draft}
            return self._send(200, {"data": {"publish_id": new, "upload_url": f"{base}/put/{new}"}, "error": {"code": "ok", "message": ""}})
        if p == "/v2/post/publish/status/fetch/":
            up = uploads.get(js.get("publish_id"), {})
            done = up.get("got") == up.get("size")
            return self._send(200, {"data": {"status": ("SEND_TO_USER_INBOX" if up.get("draft") else "PUBLISH_COMPLETE") if done else "PROCESSING_UPLOAD"}, "error": {"code": "ok"}})
        # ---- X
        if p == "/2/media/upload/initialize":
            uploads[new] = {"size": js["total_bytes"], "got": 0, "platform": "x", "meta": js}
            return self._send(200, {"data": {"id": new}})
        if mm := re.fullmatch(r"/2/media/upload/(\w+)/(append|finalize)", p):
            up = uploads.get(mm[1])
            if not up:
                return self._send(404)
            if mm[2] == "append":
                b = body.split(b"application/octet-stream\r\n\r\n", 1)[1]
                up["got"] += len(b[:b.rfind(b"\r\n--")])
                return self._send(200)
            return self._send(200, {"data": {"id": mm[1], "processing_info": {"state": "pending", "check_after_secs": 1} if up["got"] == up["size"] else {"state": "failed"}}})
        if p == "/2/media/upload" and m == "GET":
            return self._send(200, {"data": {"processing_info": {"state": "succeeded"}}})
        if p == "/2/tweets" and m == "POST":
            if not js.get("text") or not all(i in uploads for i in js.get("media", {}).get("media_ids", [])):
                return self._send(400)
            posts.append({"id": new, "text": js["text"]})
            return self._send(201, {"data": {"id": new, "text": js["text"]}})
        if re.fullmatch(r"/2/users/\w+/tweets", p):
            return self._send(200, {"data": posts[::-1][:10]})
        self._send(404, {"error": p})

    do_GET = do_POST = do_PUT = _handle


def base_url() -> str:
    global _server
    with _lock:
        if _server is None:
            _server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            threading.Thread(target=_server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{_server.server_port}"
