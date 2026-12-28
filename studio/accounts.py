"""Account sign-in and token refresh. The owner signs in on the platform's own page; this tool never sees a password.

Tokens live only in the local vault. TikTok and X replace the refresh token every time, so the new one is saved before it is used.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import requests

from . import config, events, vault

_lock = threading.Lock()
OAUTH = {
    "youtube": {"auth": "https://accounts.google.com/o/oauth2/v2/auth", "token": "https://oauth2.googleapis.com/token", "id": "YOUTUBE_CLIENT_ID", "secret": "YOUTUBE_CLIENT_SECRET", "id_field": "client_id",
                "scope": "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/yt-analytics.readonly "
                         "https://www.googleapis.com/auth/yt-analytics-monetary.readonly", "extra": {"access_type": "offline", "prompt": "consent"}},
    "tiktok": {"auth": "https://www.tiktok.com/v2/auth/authorize/", "token": "https://open.tiktokapis.com/v2/oauth/token/", "id": "TIKTOK_CLIENT_KEY", "secret": "TIKTOK_CLIENT_SECRET", "id_field": "client_key",
               "scope": "user.info.basic,video.upload,video.publish,video.list", "extra": {}},
    "x": {"auth": "https://x.com/i/oauth2/authorize", "token": "https://api.x.com/2/oauth2/token", "id": "X_CLIENT_ID", "secret": None, "id_field": "client_id",
          "scope": "tweet.read tweet.write users.read media offline.access", "extra": {}}}


def remember(key: str, value) -> None:
    vault.put(key, value)


def recall(key: str):
    return vault.get(key)


def info(platform: str, account: str) -> dict:
    return vault.get(f"account:{platform}:{account}") or {}


def connected(platform: str, account: str) -> bool:
    return bool(info(platform, account).get("refresh_token"))


def _app(platform: str) -> tuple[dict, dict]:
    o = OAUTH[platform]
    names = [n for n in (o["id"], o["secret"]) if n]
    missing = [n for n in names if not config.secret(n)]
    if missing:
        raise events.Fatal(f"还没有配置 {'、'.join(missing)}，申请方法见 docs/accounts.md")
    return o, {o["id_field"]: config.secret(o["id"]), **({"client_secret": config.secret(o["secret"])} if o["secret"] else {})}


def _save(platform: str, account: str, body: dict, old: dict) -> dict:
    a = {**old, "access_token": body["access_token"], "refresh_token": body.get("refresh_token") or old.get("refresh_token"), "expires_at": time.time() + int(body.get("expires_in") or 3600) - 120,
         "scope": body.get("scope", old.get("scope", "")), "user_id": body.get("open_id") or old.get("user_id"), "connected_at": old.get("connected_at") or time.time()}
    vault.put(f"account:{platform}:{account}", a)
    return a


def token(platform: str, account: str) -> str:
    with _lock:  # two threads refreshing at once would burn a one-time refresh token
        a = info(platform, account)
        if not a.get("refresh_token"):
            raise events.Fatal(f"还没有授权 {platform} 账号“{account}”")
        if a.get("access_token") and time.time() < a.get("expires_at", 0):
            return a["access_token"]
        o, app = _app(platform)
        r = requests.post(o["token"], data={**app, "grant_type": "refresh_token", "refresh_token": a["refresh_token"]}, timeout=30)
        if r.status_code >= 500:
            raise ConnectionError(f"{platform} 授权服务暂时不可用（{r.status_code}）")
        if r.status_code != 200 or "access_token" not in r.json():
            events.alert(f"auth:{platform}:{account}", f"{platform} 授权已失效", level="error", detail=f"账号“{account}”需要重新授权：python mc.py connect {platform} --account {account}")
            raise events.Fatal(f"{platform} 账号“{account}”的授权已过期或被撤销，请重新授权")
        events.clear(f"auth:{platform}:{account}")
        return _save(platform, account, r.json(), a)["access_token"]


def connect(platform: str, account: str, port: int = 8791) -> None:
    """Runs only when the owner starts it from their own terminal."""
    o, app = _app(platform)
    state, verifier, got = secrets.token_urlsafe(24), secrets.token_urlsafe(64)[:100], {}
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = digest.hex() if platform == "tiktok" else base64.urlsafe_b64encode(digest).rstrip(b"=").decode()  # TikTok desktop login expects hex
    redirect = f"http://127.0.0.1:{port}/callback/"

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            ok = secrets.compare_digest(q.get("state", ""), state) and "code" in q
            if ok or ("error" in q and q.get("state") == state):
                got.update(q)
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(("授权完成，可以关闭这个页面。" if ok else "授权没有完成。").encode())

    url = o["auth"] + "?" + urlencode({o["id_field"]: app[o["id_field"]], "redirect_uri": redirect, "response_type": "code", "scope": o["scope"], "state": state, "code_challenge": challenge,
                                       "code_challenge_method": "S256", **o["extra"]})
    print("请在打开的浏览器页面里登录并授权。如果没有自动打开，请复制这个地址：\n" + url)
    webbrowser.open(url)
    with HTTPServer(("127.0.0.1", port), H) as s:
        s.timeout = 5
        end = time.time() + 300
        while not got and time.time() < end:
            s.handle_request()
    if "code" not in got:
        raise events.Fatal("授权没有完成：被取消或等待超过 5 分钟")
    r = requests.post(o["token"], timeout=30, data={**app, "code": got["code"], "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": redirect})
    if r.status_code != 200 or "refresh_token" not in r.json():
        raise events.Fatal(f"换取令牌失败（{r.status_code}）")
    a = _save(platform, account, r.json(), {})
    if platform == "x":
        me = requests.get("https://api.x.com/2/users/me", headers={"Authorization": f"Bearer {a['access_token']}"}, timeout=30)
        if me.ok:
            vault.put(f"account:x:{account}", {**a, "user_id": me.json()["data"]["id"]})
    events.emit("operator", f"授权了 {platform} 账号“{account}”", how="human")


def disconnect(platform: str, account: str) -> None:
    vault.put(f"account:{platform}:{account}", None)
