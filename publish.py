"""Single-video publisher. No network by default. See docs/PLATFORMS.md."""

import argparse
import base64
import http.client
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from filelock import FileLock


BASE = Path(__file__).resolve().parent
DATA = (
    Path((os.environ.get("STUDIO_DATA") or "").strip() or str(BASE / "data"))
    .expanduser()
    .resolve()
)
TOKENS = {
    "YouTube": "YOUTUBE_ACCESS_TOKEN",
    "TikTok": "TIKTOK_ACCESS_TOKEN",
    "X": "X_USER_ACCESS_TOKEN",
}
VISIBILITY = {
    "YouTube": ("private", "public", "scheduled"),
    "TikTok": ("inbox",),
    "X": ("public",),
}


def now():
    return datetime.now(timezone.utc)


def request(
    method, url, token=None, body=None, headers=None, expected=(200, 201), binary=False
):
    """Never follow redirects or include signed URLs, tokens or remote bodies in errors."""
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.port not in (None, 443):
        raise ValueError("无效的上传地址")
    h = dict(headers or {})
    if token:
        h["Authorization"] = "Bearer " + token
    if isinstance(body, dict):
        body = json.dumps(body).encode()
        h["Content-Type"] = "application/json; charset=UTF-8"
    conn = http.client.HTTPSConnection(u.hostname, timeout=120)
    try:
        conn.request(method, u.path + ("?" + u.query if u.query else ""), body, h)
        r = conn.getresponse()
        if r.status == 401:
            raise RuntimeError("HTTP 401，令牌无效或已过期，请重新授权并核查平台记录")
        if r.status not in expected:
            raise RuntimeError(
                f"平台返回 HTTP {r.status}，请在平台后台核查状态、授权和额度"
            )
        raw = r.read()
        return ({} if binary or not raw else json.loads(raw)), r.getheader("Location")
    finally:
        conn.close()


def upload_host(url, domain):
    host = urlsplit(url or "").hostname or ""
    if not host.endswith("." + domain):
        raise ValueError("平台未返回预期的上传域名，已中止")


def youtube(video, job, text, a, token):
    category = {
        "娱乐": "24",
        "体育": "17",
        "科技": "28",
        "entertainment": "24",
        "sports": "17",
        "tech": "28",
        "technology": "28",
    }
    snippet = {
        "title": job["title"],
        "description": text,
        "categoryId": category.get(str(job.get("category", "")).lower(), "22"),
    }
    status = {"privacyStatus": "public" if a.visibility == "public" else "private"}
    if a.at:
        status["publishAt"] = a.at
    if a.synthetic:
        status["containsSyntheticMedia"] = True
    if a.kids:
        status["selfDeclaredMadeForKids"] = a.kids == "yes"
    n = str(video.stat().st_size)
    _, location = request(
        "POST",
        "https://www.googleapis.com/upload/youtube/v3/videos"
        "?uploadType=resumable&part=snippet%2Cstatus&notifySubscribers=false",
        token,
        {"snippet": snippet, "status": status},
        {"X-Upload-Content-Length": n, "X-Upload-Content-Type": "video/mp4"},
    )
    upload_host(location, "googleapis.com")
    with video.open("rb") as src:
        data, _ = request(
            "PUT",
            location,
            token,
            src,
            {"Content-Type": "video/mp4", "Content-Length": n},
        )
    result = data.get("status", {})
    state = {
        "private": "已上传 · 私享",
        "public": "已上传 · 公开",
        "unlisted": "已上传 · 不公开列出",
    }.get(result.get("privacyStatus"), "已上传 · 可见性待核实")
    if result.get("publishAt"):
        state = "已定时 · " + result["publishAt"]
    if result.get("uploadStatus") in ("failed", "rejected", "deleted"):
        state = "平台未接受 · 请核查"
    return data["id"], state, "https://youtu.be/" + data["id"]


def tiktok(video, job, text, a, token):
    # Inbox uploads contain video only. The user adds captions inside TikTok.
    size = video.stat().st_size
    chunk = min(size, 10_000_000)
    count = size // chunk
    info = {
        "source": "FILE_UPLOAD",
        "video_size": size,
        "chunk_size": chunk,
        "total_chunk_count": count,
    }
    root = "https://open.tiktokapis.com/v2/post/publish/"
    res, _ = request("POST", root + "inbox/video/init/", token, {"source_info": info})
    if res.get("error", {}).get("code", "ok") != "ok":
        raise RuntimeError("TikTok 初始化失败，请核查账号权限和草稿数量")
    location = res["data"]["upload_url"]
    upload_host(location, "tiktokapis.com")
    key = res["data"]["publish_id"]
    with video.open("rb") as src:
        for i in range(count):
            last = i == count - 1
            start = i * chunk
            end = size if last else start + chunk
            request(
                "PUT",
                location,
                body=src.read(end - start),
                headers={
                    "Content-Range": f"bytes {start}-{end - 1}/{size}",
                    "Content-Type": "video/mp4",
                },
                expected=(201,) if last else (206,),
                binary=True,
            )
    state = "已上传 · 等待 TikTok 处理"
    try:
        result, _ = request("POST", root + "status/fetch/", token, {"publish_id": key})
        state = {
            "SEND_TO_USER_INBOX": "已送达收件箱 · 待手动发布",
            "PUBLISH_COMPLETE": "已由用户发布",
            "FAILED": "平台处理失败",
        }.get(result["data"]["status"], state)
    except (OSError, RuntimeError, ValueError, KeyError, http.client.HTTPException):
        pass  # Preserve the upload ID even when this optional status query is unavailable.
    return key, state, ""


def x_post(video, job, text, a, token):
    url = "https://api.x.com/2/media/upload"
    start, _ = request(
        "POST",
        url + "/initialize",
        token,
        {
            "media_type": "video/mp4",
            "media_category": "tweet_video",
            "total_bytes": video.stat().st_size,
        },
        expected=(200, 201, 202),
    )
    key = str(start["data"]["id"])
    with video.open("rb") as src:
        for i, block in enumerate(iter(lambda: src.read(3_000_000), b"")):
            request(
                "POST",
                f"{url}/{key}/append",
                token,
                {"media": base64.b64encode(block).decode("ascii"), "segment_index": i},
                expected=(200, 201, 202, 204),
            )
    data, _ = request("POST", f"{url}/{key}/finalize", token, expected=(200, 201, 202))
    info = data["data"].get("processing_info")
    deadline = time.monotonic() + 180
    while info and info.get("state") != "succeeded":
        wait = max(1, int(info.get("check_after_secs", 3)))
        if (
            info.get("state") not in ("pending", "in_progress")
            or time.monotonic() + wait > deadline
        ):
            raise RuntimeError("X 媒体处理失败或超时，未执行发帖")
        time.sleep(wait)
        data, _ = request("GET", url + "?command=STATUS&media_id=" + key, token)
        info = data["data"]["processing_info"]
    result, _ = request(
        "POST",
        "https://api.x.com/2/tweets",
        token,
        {"text": text, "media": {"media_ids": [key]}},
    )
    post = str(result["data"]["id"])
    return post, "已发帖 · 可见范围随账号", "https://x.com/i/status/" + post


def account_id(platform, token):
    """Confirm that the authenticated account is the one named in the reviewed plan."""
    if platform == "YouTube":
        response, _ = request(
            "GET",
            "https://youtube.googleapis.com/youtube/v3/channels?part=id&mine=true",
            token,
        )
        rows = response.get("items") or []
        if len(rows) != 1:
            raise ValueError("无法确认唯一的 YouTube 频道，请选择对应频道并重新授权")
        return rows[0].get("id")
    if platform == "TikTok":
        response, _ = request(
            "GET", "https://open.tiktokapis.com/v2/user/info/?fields=open_id", token
        )
        return ((response.get("data") or {}).get("user") or {}).get("open_id")
    response, _ = request("GET", "https://api.x.com/2/users/me", token)
    return (response.get("data") or {}).get("id")


def digest(value):
    raw = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def fingerprint(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for part in iter(lambda: src.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def record(path, value, *, exclusive=False):
    """Reserve before sending any bytes. A crashed worker must leave a durable marker."""
    target = path if exclusive else path.with_suffix(".replacing")
    with target.open("x" if exclusive else "w", encoding="utf-8") as fp:
        json.dump(value, fp, ensure_ascii=False, indent=2)
        fp.flush()
        os.fsync(fp.fileno())
    if not exclusive:
        target.replace(path)


def run(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--id", required=True)
    p.add_argument("--platform", required=True, choices=TOKENS)
    p.add_argument(
        "--visibility",
        required=True,
        choices=("private", "public", "scheduled", "inbox"),
    )
    p.add_argument("--at", help="YouTube 定时公开，必须含时区")
    p.add_argument("--kids", choices=("yes", "no"), help="YouTube 是否面向儿童")
    p.add_argument("--synthetic", action="store_true", help="YouTube 标记逼真合成内容")
    p.add_argument("--account", help="授权账号的频道 ID、open_id 或 X 数字用户 ID")
    p.add_argument("--plan", help="带 --account 预演后生成的本次计划摘要")
    p.add_argument("--accept-x-cost", action="store_true")
    p.add_argument(
        "--confirm", action="store_true", help="确认仅向自己授权的账号提交此作品一次"
    )
    a = p.parse_args(argv)
    platform = a.platform
    if not re.fullmatch(r"[A-Za-z0-9_-]+", a.id):
        raise ValueError("作品 ID 仅接受英文字母、数字、下划线和连字符")
    if a.visibility not in VISIBILITY[platform]:
        raise ValueError("此平台可选 " + ", ".join(VISIBILITY[platform]))
    if (a.at is not None) != (a.visibility == "scheduled"):
        raise ValueError("仅定时发布使用 --at，且必须设置时间")
    if a.at is not None:
        when = datetime.fromisoformat(a.at.replace("Z", "+00:00"))
        if not when.tzinfo or when <= now():
            raise ValueError("定时公开须指定含时区的未来时间")
        a.at = when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if platform != "YouTube" and (a.kids or a.synthetic):
        raise ValueError("--kids 和 --synthetic 仅适用于 YouTube")
    folder = DATA / a.id
    video = folder / "video.mp4"
    if video.resolve() != video or not video.is_file() or not video.stat().st_size:
        raise ValueError("请检查作品目录及 video.mp4")
    if a.account and not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", a.account):
        raise ValueError("账号请使用平台返回的 ID")
    job = json.loads((folder / "job.json").read_text(encoding="utf-8-sig"))
    posts = folder / "posts.json"
    captions = (
        json.loads(posts.read_text(encoding="utf-8-sig")) if posts.exists() else {}
    )
    text = (captions.get(platform) or job["title"]).strip()
    receipt = folder / f"receipt-{platform}.json"
    public = folder / f"public-{platform}.json"
    public_id = None
    if public.is_file():
        try:
            verified = json.loads(public.read_text(encoding="utf-8-sig"))
            if (
                verified.get("platform") == platform
                and verified.get("public_verified") is True
            ):
                public_id = str(verified.get("public_id") or "") or None
        except (ValueError, AttributeError):
            pass  # A broken record still blocks upload until manually reconciled.
    lock = folder / f".pending-{platform}"
    version = fingerprint(video)
    intent = {
        "platform": platform,
        "account": a.account,
        "version": version,
        "item": a.id,
        "scheduled_at": a.at,
        "visibility": a.visibility,
        "synthetic": a.synthetic,
        "kids": a.kids,
    }
    plan = digest(
        {
            **intent,
            "caption": text,
            "title": job["title"],
            "category": job.get("category"),
        }
    )
    # Do not let a caption, schedule, or folder change bypass duplicate prevention.
    key = digest([platform, a.account, version])
    ledger = DATA / ".submissions" / (key + ".json")
    state = None
    if ledger.is_file():
        try:
            state = (
                json.loads(ledger.read_text(encoding="utf-8")).get("state") or "unknown"
            )
        except (ValueError, AttributeError):
            state = "unknown"
    submitted = bool(public_id) or receipt.exists() or state == "acknowledged"
    pending = (
        lock.exists()
        or state in ("submitting", "unknown")
        or (public.exists() and not public_id)
    )
    preview = {
        "id": a.id,
        "platform": platform,
        "visibility": a.visibility,
        "at": a.at,
        "title": job["title"],
        "caption": text,
        "bytes": video.stat().st_size,
        "scenes": len(job.get("scenes", [])),
        "submitted": submitted,
        "pending": pending,
        "public_id": public_id,
        "account": a.account,
        "version": version,
        "plan": plan,
        "synthetic": a.synthetic,
        "kids": a.kids,
    }
    if platform == "TikTok":
        preview["note"] = "仅投递收件箱，文案需在 App 粘贴。"
    if not a.confirm:
        return {"mode": "离线预演 · 无网络请求", **preview}
    if os.getenv("STUDIO_ALLOW_PUBLISH") != "1":
        raise ValueError("平台提交默认关闭，请先核对授权并设置 STUDIO_ALLOW_PUBLISH=1")
    if not a.account or a.plan != plan:
        raise ValueError(
            "请先指定 --account 预演，检查作品、账号、文案、可见性和时间，再提供匹配的 --plan"
        )
    if submitted or pending or ledger.exists():
        raise ValueError("已提交或上次状态不明，已阻止重发。请核对回执和平台后台")
    if platform == "X" and not a.accept_x_cost:
        raise ValueError("X 接口可能扣费，需另加 --accept-x-cost")
    token = os.getenv(TOKENS[platform], "").strip()
    if not token:
        raise ValueError("缺少环境变量 " + TOKENS[platform])
    upload = {"YouTube": youtube, "TikTok": tiktok, "X": x_post}[platform]
    # Serialize with operations.public_record and the studio's edit/approval lease.
    with (
        FileLock(str(DATA / f".{a.id}.lock"), timeout=0),
        tempfile.TemporaryDirectory(prefix=".upload-", dir=folder) as scratch,
    ):
        if public.exists() or receipt.exists() or lock.exists() or ledger.exists():
            raise ValueError("已有公开核验、回执或在途任务，已阻止重发")
        if account_id(platform, token) != a.account:
            raise ValueError("授权账号与预演不一致，已停止上传")
        # The approved file must be the exact byte stream we transmit.
        snapshot = Path(scratch) / "video.mp4"
        shutil.copyfile(video, snapshot)
        if fingerprint(snapshot) != version:
            raise ValueError("预演后的成片已变动，请重新核对")
        if a.at and datetime.fromisoformat(a.at.replace("Z", "+00:00")) <= now():
            raise ValueError("预定时间已过，请重新预演")
        ledger.parent.mkdir(exist_ok=True)
        intent.update(plan=plan, state="submitting", at=now().isoformat())
        record(lock, intent, exclusive=True)
        if receipt.exists() or public.exists():
            lock.unlink()
            raise ValueError("检测到已有回执，已阻止重发")
        try:
            record(ledger, intent, exclusive=True)
        except FileExistsError:
            lock.unlink()
            raise ValueError("该账号的相同成片已有任务，已阻止重发") from None
        try:
            remote, status, url = upload(snapshot, job, text, a, token)
            if not remote:
                raise RuntimeError("未收到平台回执编号")
        except Exception as exc:
            unknown = {
                **intent,
                "state": "unknown",
                "status": "结果不明，请在平台核查",
                "failure": type(exc).__name__,
            }
            record(ledger, unknown)
            record(lock, unknown)
            raise RuntimeError(
                "平台尚未确认结果，已禁止重试。先人工核查后台和 .pending 记录"
            ) from None
        result = {
            **intent,
            "state": "acknowledged",
            "status": status,
            "url": url,
            "at": now().isoformat(),
            "id": remote,
        }
        record(ledger, result)
        record(receipt, result)
        lock.unlink()
        return result


if __name__ == "__main__":
    try:
        print(json.dumps(run(), ensure_ascii=False, indent=2))
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        sys.exit(str(exc))
    except Exception as exc:
        sys.exit(
            f"提交中断 ({type(exc).__name__})。请查看平台后台和 .pending 文件，避免重复提交。"
        )
