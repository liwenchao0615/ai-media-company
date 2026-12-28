"""Refresh one published video's public metrics. No network or file writes without --confirm."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

import requests
from filelock import FileLock


BASE = Path(__file__).resolve().parent
DATA = (
    Path((os.environ.get("STUDIO_DATA") or "").strip() or str(BASE / "data"))
    .expanduser()
    .resolve()
)
KEYS = {
    "YouTube": "YOUTUBE_API_KEY",
    "X": "X_BEARER_TOKEN",
    "TikTok": "TIKTOK_ACCESS_TOKEN",
}
FIELDS = (
    "views",
    "likes",
    "comments",
    "shares",
    "completion",
    "followers",
    "revenue",
    "url",
    "monetizable",
    "qualified",
    "impressions",
)


def read(path, default):
    return (
        json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else default
    )


def request(method, url, **kw):
    try:
        response = requests.request(
            method, url, timeout=(8, 25), allow_redirects=False, **kw
        )
        if response.status_code == 401:
            raise RuntimeError("HTTP 401，令牌过期或无效，请重新授权后再查询")
        if response.status_code != 200:
            raise RuntimeError(
                f"平台返回 HTTP {response.status_code}，请检查授权、可见性与额度"
            )
        return response.json()
    except (requests.RequestException, ValueError):
        # The original exception might contain a URL with a secret query parameter.
        raise RuntimeError("网络请求或解析失败，请检查连接及平台状态") from None


def matched(rows, video_id):
    for row in rows:
        if str(row.get("id", "")) == video_id:
            return row
    raise RuntimeError("没有该视频的可读数据，请核对发布状态、账号、ID 和权限")


def fetch(platform, vid, key):
    if platform == "YouTube":
        body = request(
            "GET",
            "https://youtube.googleapis.com/youtube/v3/videos",
            params={"part": "statistics", "id": vid, "key": key},
        )
        counts = matched(body.get("items", []), vid).get("statistics", {})
        metrics = {
            "views": counts.get("viewCount"),
            "likes": counts.get("likeCount"),
            "comments": counts.get("commentCount"),
        }
        url = "https://youtu.be/" + vid
    elif platform == "X":
        body = request(
            "GET",
            "https://api.x.com/2/tweets/" + vid,
            headers={"Authorization": "Bearer " + key},
            params={
                "tweet.fields": "public_metrics,attachments",
                "expansions": "attachments.media_keys",
                "media.fields": "media_key,type,public_metrics",
            },
        )
        post = matched([body.get("data") or {}], vid)
        counts = post.get("public_metrics", {})
        metrics = {
            "likes": counts.get("like_count"),
            "comments": counts.get("reply_count"),
            "shares": counts.get("retweet_count"),
            "impressions": counts.get("impression_count"),
        }
        keys = post.get("attachments", {}).get("media_keys", [])
        videos = [
            m
            for m in body.get("includes", {}).get("media", [])
            if m.get("type") == "video" and m.get("media_key") in keys
        ]
        if len(videos) == 1:
            metrics["views"] = videos[0].get("public_metrics", {}).get("view_count")
        url = "https://x.com/i/status/" + vid
    else:
        body = request(
            "POST",
            "https://open.tiktokapis.com/v2/video/query/",
            headers={"Authorization": "Bearer " + key},
            params={
                "fields": "id,share_url,view_count,like_count,comment_count,share_count"
            },
            json={"filters": {"video_ids": [vid]}},
        )
        if body.get("error", {}).get("code", "ok") != "ok":
            raise RuntimeError(
                "TikTok 未返回可用数据，请检查 video.list 权限及视频归属"
            )
        item = matched(body.get("data", {}).get("videos", []), vid)
        metrics = {
            "views": item.get("view_count"),
            "likes": item.get("like_count"),
            "comments": item.get("comment_count"),
            "shares": item.get("share_count"),
        }
        url = item.get("share_url") or ""
        parts = urlsplit(url)
        if parts.scheme != "https" or not (parts.hostname or "").endswith(
            ".tiktok.com"
        ):
            url = ""
    changes = {
        field: int(value) for field, value in metrics.items() if str(value).isdecimal()
    }
    if not changes:
        raise RuntimeError("没有新的计数，保留已有记录")
    if url:
        changes["url"] = url
    return changes


def save(folder, platform, changes):
    metrics_path, history_path = folder / "metrics.json", folder / "history.json"
    metrics, history = read(metrics_path, {}), read(history_path, [])
    if not isinstance(metrics, dict) or not isinstance(history, list):
        raise ValueError("本地指标或历史格式异常，已停止写入")
    row = dict.fromkeys(FIELDS)
    row.update(metrics.get(platform) or {})
    # Bind snapshots to their platform ID whenever it is known. The ID by itself
    # is not evidence of a public release; only the verified record supplies that.
    verified = verified_id(folder, platform)
    identities = {
        str(x) for x in (verified, changes.get("public_id"), row.get("public_id")) if x
    }
    if len(identities) > 1:
        raise ValueError("本地指标与公开记录的作品 ID 不符，已停止写入")
    if identities:
        row["public_id"] = identities.pop()
    fresh = {
        k: v for k, v in changes.items() if k in FIELDS and v is not None and v != ""
    }
    row.update(fresh)
    # Carry old values for display, never treat them as a new joint observation.
    row["observed_fields"] = sorted(fresh)
    row.pop("observed_at", None)
    if changes.get("observed_at"):
        row["observed_at"] = changes["observed_at"]
    row["updated"] = datetime.now(timezone.utc).isoformat()
    metrics[platform] = row
    history.append({**row, "platform": platform})
    pending = []
    for path, value in ((metrics_path, metrics), (history_path, history)):
        tmp = path.with_suffix(".sync-tmp")
        tmp.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        pending.append((tmp, path))
    for tmp, path in pending:
        tmp.replace(path)
    return row


def verified_id(folder, platform):
    path = folder / f"public-{platform}.json"
    if not path.exists():
        return ""
    record = read(path, {})
    if (
        not isinstance(record, dict)
        or record.get("platform") != platform
        or record.get("public_verified") is not True
        or not record.get("public_id")
    ):
        raise ValueError("公开核验文件不完整，请先人工核对")
    return str(record["public_id"])


def resolve_id(folder, platform, requested):
    receipt = read(folder / f"receipt-{platform}.json", {})
    if receipt.get("platform", platform) != platform or receipt.get("state") in (
        "unknown",
        "submitting",
    ):
        raise ValueError("回执平台或状态有疑问，先核对后台")
    rid = str(receipt.get("id") or "")
    public_id = verified_id(folder, platform)
    if platform == "TikTok" and (not requested or requested == rid):
        raise ValueError(
            "TikTok 需要 --video-id 指定发布后的视频数字 ID，不接受收件箱任务 ID"
        )
    vid = requested or public_id or rid
    if not vid:
        raise ValueError("未找到发布回执，请用 --video-id 提供平台上的真实作品 ID")
    if not re.fullmatch("[A-Za-z0-9_-]+" if platform == "YouTube" else "[0-9]+", vid):
        raise ValueError("--video-id 请只填视频或帖子的 ID，勿填链接")
    if platform != "TikTok" and rid and vid != rid:
        raise ValueError("视频 ID 与发布回执不符，已停止以免混入其他作品的数据")
    known = read(folder / "metrics.json", {}).get(platform, {}).get("public_id")
    if (public_id and vid != public_id) or (known and str(known) != vid):
        raise ValueError("视频 ID 与公开核验或原有指标记录不符，已停止查询")
    return vid


def run(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--id", required=True, help="本地作品目录名")
    parser.add_argument("--platform", choices=KEYS, required=True)
    parser.add_argument("--video-id", help="已发布视频或帖子的 ID，TikTok 必填")
    parser.add_argument(
        "--confirm", action="store_true", help="允许查询平台并更新本地指标"
    )
    parser.add_argument(
        "--accept-x-cost", action="store_true", help="明确同意 X 可能收取的查询费用"
    )
    args = parser.parse_args(argv)
    platform = args.platform
    folder = DATA / args.id
    if (
        not re.fullmatch("[A-Za-z0-9_-]+", args.id)
        or not folder.is_dir()
        or folder.resolve().parent != DATA.resolve()
    ):
        raise ValueError("未找到对应的本地作品目录")
    vid = resolve_id(folder, platform, args.video_id)
    summary = {"id": args.id, "platform": platform, "video_id": vid}
    if not args.confirm:
        return {
            **summary,
            "mode": "离线预演 · 无联网或写入",
            "credential": KEYS[platform],
            "note": "X 查询可能扣费"
            if platform == "X"
            else "仅查询可访问的公开视频指标",
        }
    if platform == "X" and not args.accept_x_cost:
        raise ValueError("X 查询可能扣费，需另加 --accept-x-cost")
    key = os.getenv(KEYS[platform]) or (
        os.getenv("X_USER_ACCESS_TOKEN") if platform == "X" else None
    )
    if not key or not key.strip():
        raise ValueError("未配置环境变量 " + KEYS[platform])
    guard = folder / ".metrics-sync.lock"
    try:
        guard.touch(exist_ok=False)
    except FileExistsError:
        raise RuntimeError("另一个指标任务运行中或上次异常中断，已跳过") from None
    try:
        with FileLock(str(DATA / f".{args.id}.lock"), timeout=0):
            resolve_id(folder, platform, vid)
            changes = fetch(platform, vid, key.strip())
            row = save(folder, platform, {**changes, "public_id": vid})
        return {**summary, "refreshed": list(changes), "metrics": row}
    finally:
        guard.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        print(json.dumps(run(), ensure_ascii=False, indent=2))
    except (RuntimeError, ValueError, OSError) as exc:
        sys.exit(str(exc))
    except (TypeError, KeyError, AttributeError):
        sys.exit("数据格式异常，请核查平台响应和本地文件")
