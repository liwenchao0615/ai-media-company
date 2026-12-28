"""Read old AI-Media-Studio snapshots. Dry run by default. See docs/MIGRATION.md."""

import argparse
from contextlib import closing
from datetime import datetime
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
from zoneinfo import ZoneInfo

import ledger as db


FILES = {
    "job.json",
    "first-draft.json",
    "cost.json",
    "history.json",
    "metrics.json",
    "posts.json",
    "render.json",
    "video.mp4",
    "cover.jpg",
    "captions.srt",
}
for platform in db.PLAT:
    FILES.update(
        {f"preview-{platform}.json", f"receipt-{platform}.json", f".pending-{platform}"}
    )
TOP = {"topics.json", "activity.json", "usage.json", "settings.json"}
RESERVED = {
    "cache",
    "con",
    "prn",
    "aux",
    "nul",
    *(f"{x}{i}" for x in ("com", "lpt") for i in range(10)),
}
FIELDS = {
    "category",
    "source",
    "scenes",
    "topic",
    "title",
    "angle",
    "origin",
    "created",
    "rights",
    "evidence",
    "label",
    "references",
}
need = db.need


def plain(path):
    """Check each path component before resolving it, including dangling links."""
    p = Path(path).expanduser()
    need(not (os.name == "nt" and str(p).startswith("\\\\")), "仅接受本机磁盘目录")
    p = p.absolute()
    for item in (*reversed(p.parents), p):
        try:
            meta = item.lstat()
        except FileNotFoundError:
            continue
        attrs = getattr(meta, "st_file_attributes", 0)
        need(
            not stat.S_ISLNK(meta.st_mode)
            and not attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            f"拒绝链接、联接或其他重解析点：{item.name}",
        )
    return p.resolve()


def uid_for(value):
    need(
        isinstance(value, str)
        and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", value)
        and value.casefold() not in RESERVED,
        "不安全的旧版作品编号",
    )
    return value


def regular(p):
    plain(p)
    meta = p.lstat()
    need(
        stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1,
        "只接受单链接普通文件：" + p.name,
    )
    return meta


def inputs(folder, names):
    found = {}
    for item in folder.iterdir():
        plain(item)
        if item.name in names:
            found[item.name] = regular(item)
        elif item.name.casefold() in {x.casefold() for x in names}:
            raise ValueError("旧版文件名大小写异常：" + item.name)
        elif item.name.startswith(("receipt-", ".pending-", ".tmp-")):
            raise ValueError("有未识别的平台回执或提交标记，请先核对平台状态")
    return found


def source_file(path, expected):
    st = regular(path)
    need(
        os.path.samestat(expected, st)
        and (st.st_size, st.st_mtime_ns) == (expected.st_size, expected.st_mtime_ns),
        "迁移期间旧文件发生变化，请停止旧版后重试",
    )
    handle = path.open("rb")
    if not os.path.samestat(st, os.fstat(handle.fileno())):
        handle.close()
        raise ValueError("旧文件发生变化，请重新检查")
    return handle


def read_json(folder, found, name, default):
    if name not in found:
        return default
    need(found[name].st_size <= 64 * 1024 * 1024, f"{name} 超过 64 MiB，请人工核对")
    with source_file(folder / name, found[name]) as stream:
        data = json.loads(stream.read().decode("utf-8-sig"))
    db.dumps(data)  # Reject NaN, Infinity and invalid JSON extensions.
    need(isinstance(data, type(default)), f"文件格式有误：{folder.name}/{name}")
    return data


def timestamp(value, zone):
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=zone)


def check_link(link):
    if link:
        need(
            isinstance(link, str) and db.https(link),
            "旧数据含有无效链接，请核对原始资料",
        )


def check_empty(target):
    plain(target)
    if target.exists():
        need(
            target.is_dir() and not any(target.iterdir()),
            "目标目录非空或已有数据库，拒绝覆盖",
        )


def prepare(source, target):
    orig = plain(source)
    need(orig.is_dir(), "旧版目录不存在")
    child = plain(orig / "data")
    src = child if child.is_dir() and not plain(child / "job.json").is_file() else orig
    root = (
        src.parent
        if src.name.lower() == "data" and (src.parent / "studio.py").is_file()
        else orig
    )
    need(not plain(src / "studio.sqlite3").exists(), "来源已是新版数据库")
    configured = (
        target
        if target is not None
        else (os.getenv("STUDIO_DATA") or "").strip() or str(db.BASE / "data")
    )
    need(str(configured).strip(), "目标目录不能为空")
    dest = plain(configured)
    need(
        not dest.is_relative_to(root) and not root.is_relative_to(dest),
        "新旧目录不能重叠",
    )
    check_empty(dest)
    return src, dest


def normalize_job(old, created):
    from agents import structural, empty

    job = empty(old["title"], old["category"])
    job.update({k: old[k] for k in FIELDS if k in old})
    structural(job)
    if "topic" in job:
        need(isinstance(job["topic"], dict), "作品选题格式有误")
        check_link(job["topic"].get("url"))
    job["created"] = created
    job.update(
        legacy=True,
        demo="教学示例" in str(old.get("origin", "")),
        approval=None,
        note="从旧版导入，未授予新版审批或发布权限",
    )
    return job


def metric_check(values):
    need(isinstance(values, dict), "运营指标格式有误")
    check_link(values.get("url"))
    for k in (
        "views",
        "likes",
        "comments",
        "shares",
        "followers",
        "revenue",
        "qualified",
        "monetizable",
        "impressions",
        "completion",
    ):
        v = values.get(k)
        if v is not None:
            need(
                type(v) in (int, float)
                and math.isfinite(v)
                and 0 <= v <= (100 if k == "completion" else 10**13),
                "运营指标必须为有效数值",
            )


def work(folder, con, report, zone, verify_media):
    uid = uid_for(folder.name)
    found = inputs(folder, FILES)
    need("job.json" in found, "旧版作品缺失 job.json：" + uid)
    load = lambda name, default: read_json(folder, found, name, default)
    raw = load("job.json", {})
    created = timestamp(
        raw.get("created")
        or datetime.fromtimestamp(found["job.json"].st_mtime, zone).isoformat(
            timespec="seconds"
        ),
        zone,
    )
    job = normalize_job(raw, created.isoformat())
    category = job["category"]
    if "id" in raw:
        need(raw["id"] == uid, "作品目录与编号不匹配")
    ready = "video.mp4" in found
    if ready:
        need(found["video.mp4"].st_size > 0, f"{uid} 存在空成片")
    stage = "ready" if ready else "review"
    documents = []
    if "first-draft.json" in found:
        first = load("first-draft.json", {})
        need(first.get("category") == category, "初稿和定稿的博主不一致")
        first_at = timestamp(
            first.get("created") or created.isoformat(), zone
        ).isoformat()
        documents.append((normalize_job(first, first_at), "旧版初稿"))
    documents.append((job, "旧版成片" if ready else "导入待审稿"))
    for version, (document, note) in enumerate(documents, 1):
        con.execute(
            "INSERT INTO versions VALUES(?,?,?,?,?)",
            (uid, version, document["created"], note, db.dumps(document)),
        )
    con.execute(
        "INSERT INTO works(id,brand,created,updated,stage,revision,payload) VALUES(?,?,?,?,?,?,?)",
        (
            uid,
            category,
            created.isoformat(),
            db.now(),
            stage,
            len(documents),
            db.dumps(job),
        ),
    )
    costs = load("cost.json", {})
    for key, value in costs.items():
        need(key in db.COST, "存在未知费用项目，请先核对旧版 cost.json")
        amount = db.money(value)
        billed = created.astimezone(zone).date().isoformat()
        con.execute(
            "INSERT INTO expenses VALUES(?,?,?,?)", (uid, key, str(amount), billed)
        )
        report["cost_cny"] += amount
        report["expenses"] += 1
    metrics = load("metrics.json", {})
    history = load("history.json", [])
    for platform, row in metrics.items():
        need(platform in db.PLAT, "指标平台不正确")
        metric_check(row)
    for row in history:
        metric_check(row)
    report["history"] += len(history)
    posts = load("posts.json", {})
    need(
        all(p in db.PLAT and isinstance(v, str) for p, v in posts.items()),
        "发布文案格式有误",
    )
    for platform in db.PLAT:
        for prefix in ("preview", "receipt"):
            name = f"{prefix}-{platform}.json"
            if name not in found:
                continue
            item = load(name, {})
            need(item.get("platform") == platform, "平台预演或回执与文件名不符")
            check_link(item.get("url"))
            if prefix == "receipt":
                report["receipts"] += 1
        if f".pending-{platform}" in found:
            report["pending"] += 1
    info = load("render.json", {})
    # A v1 render manifest cannot certify a v2 verification.
    info.pop("verification", None)
    if verify_media and ready:
        from renderer import verify

        checks = verify(folder)
        info.update(verification=checks, duration=checks["duration"])
        report["verified"] += 1
    report["works"] += 1
    report["ready" if ready else "drafts"] += 1
    report["versions"] += len(documents)
    report["media_bytes"] += sum(
        meta.st_size
        for name, meta in found.items()
        if name in ("video.mp4", "cover.jpg", "captions.srt")
    )
    return dict(folder=folder, files=found, job=job, info=info)


def shared(src, con, report, zone, ids):
    found = inputs(src, TOP)
    load = lambda name, default: read_json(src, found, name, default)
    topics = load("topics.json", {"checked": None, "rows": [], "warnings": []})
    need(isinstance(topics.get("rows"), list), "选题库缺少 rows 数组")
    for row in topics["rows"]:
        need(isinstance(row, dict) and row.get("url"), "选题快照缺少链接")
        check_link(row["url"])
        # V1's X keyword fetch labeled impressions as views.
        if (
            row.get("platform") == "X"
            and row.get("source") == "X · 关键词样本"
            and row.get("impressions") is None
        ):
            row.update(
                legacy_speed=row.get("speed"),
                legacy_score=row.get("score"),
                impressions=row.get("views"),
                views=None,
                speed=None,
                score=0,
                reason="旧版仅有曝光量，播放量未知，待刷新",
            )
    report["topics"] = len(topics["rows"])
    settings = load("settings.json", {})
    cfg = {**db.DEFAULT}
    for key in ("daily", "per", "tokens"):
        if key in settings:
            cfg[key] = float(db.money(settings[key]))
    cfg["tokens"] = int(cfg["tokens"])
    need(cfg["per"] <= cfg["daily"], "旧版单条预算高于日预算")
    cfg.update(refresh=False, drafts=False, render=False)
    con.execute("INSERT INTO settings VALUES(?,?)", ("config", db.dumps(cfg)))
    for n, rec in enumerate(load("usage.json", []), 1):
        uid = uid_for(rec["uid"])
        dt = timestamp(rec["time"], zone)
        a, b = rec["input"], rec["output"]
        need(
            all(type(x) is int and 0 <= x <= 10**10 for x in (a, b)),
            "Token 用量必须为非负整数",
        )
        if uid not in ids:
            report["orphan_usage"] += 1
        con.execute(
            "INSERT INTO usage VALUES(?,?,?,?,?,?,?,?,?)",
            (
                f"legacy-{n}",
                dt.astimezone(zone).date().isoformat(),
                uid,
                dt.isoformat(),
                rec["role"],
                rec.get("model") or "旧版本地模型",
                a,
                b,
                str(db.money(rec.get("cost", 0))),
            ),
        )
        report["usage"] += 1
        report["tokens"] += a + b
    for event in reversed(load("activity.json", [])):
        uid = uid_for(event["uid"]) if event.get("uid") else ""
        con.execute(
            "INSERT INTO events(time,uid,role,flag,detail) VALUES(?,?,?,?,?)",
            (
                timestamp(event["time"], zone).isoformat(),
                uid,
                event["role"],
                event.get("flag", "完成"),
                event["text"],
            ),
        )
        report["events"] += 1
    return topics


def install(dest, con, works, topics, report):
    # Build in a unique sibling, keep the final path untouched until all copying succeeds.
    check_empty(dest)
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(
        prefix=".studio-import-", dir=dest.parent
    ) as scratch:
        stage = Path(scratch) / "complete"
        stage.mkdir()
        for item in works:
            old = item["folder"]
            new = stage / old.name
            new.mkdir()
            for name, expected in item["files"].items():
                with source_file(old / name, expected) as stream:
                    if name in ("job.json", "render.json", "cost.json"):
                        continue
                    with (new / name).open("xb") as output:
                        shutil.copyfileobj(stream, output)
                    need(
                        (new / name).stat().st_size == expected.st_size,
                        "复制时文件长度发生变化",
                    )
            db.write(new / "job.json", item["job"])
            if item["info"]:
                db.write(new / "render.json", item["info"])
        db.write(stage / "topics.json", topics)
        db.write(stage / "migration-report.json", report)
        with closing(sqlite3.connect(stage / "studio.sqlite3")) as disk:
            con.backup(disk)
            need(
                disk.execute("PRAGMA integrity_check").fetchone()[0] == "ok",
                "新库完整性检查失败",
            )
        check_empty(dest)
        existed = dest.exists()
        if existed:
            dest.rmdir()  # Only the explicitly selected, still-empty directory.
        try:
            stage.rename(dest)
        except BaseException:
            if existed and not dest.exists():
                dest.mkdir()
            raise


def migrate(source, target=None, *, apply=False, verify_media=False):
    src, dest = prepare(source, target)
    zone = ZoneInfo((os.getenv("STUDIO_TZ") or "").strip() or "Asia/Shanghai")
    report = dict(
        mode="applied" if apply else "dry-run",
        works=0,
        ready=0,
        drafts=0,
        versions=0,
        events=0,
        topics=0,
        history=0,
        usage=0,
        orphan_usage=0,
        tokens=0,
        expenses=0,
        cost_cny=Decimal(0),
        receipts=0,
        pending=0,
        verified=0,
        media_bytes=0,
    )
    with closing(sqlite3.connect(":memory:")) as con:
        con.executescript((db.BASE / "migrations/001.sql").read_text(encoding="utf-8"))
        works, ids, folded = [], set(), set()
        for folder in sorted(src.iterdir()):
            plain(folder)
            if not folder.is_dir():
                continue
            if folder.name == "cache" and not plain(folder / "job.json").exists():
                continue
            uid = uid_for(folder.name)
            need(uid.casefold() not in folded, "作品编号大小写冲突")
            folded.add(uid.casefold())
            ids.add(uid)
            works.append(work(folder, con, report, zone, verify_media))
        topics = shared(src, con, report, zone, ids)
        need(
            works or report["topics"] or report["usage"] or report["events"],
            "没有发现旧版作品、选题或历史记录",
        )
        report["cost_cny"] = format(report["cost_cny"], "f")
        con.commit()
        if apply:
            install(dest, con, works, topics, report)
    return report


def main():
    parser = argparse.ArgumentParser(
        description="将旧版数据导入全新目录。默认只做检查。", allow_abbrev=False
    )
    parser.add_argument(
        "--source", required=True, help="旧版项目目录或其中的 data 目录"
    )
    parser.add_argument(
        "--target", help="默认读取 STUDIO_DATA，未设置则使用当前项目 data"
    )
    parser.add_argument(
        "--verify-media",
        action="store_true",
        help="对全部旧成片运行本地解码、音频与字幕检查",
    )
    parser.add_argument("--apply", action="store_true", help="确认将旧数据复制到空目录")
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                migrate(
                    args.source,
                    args.target,
                    apply=args.apply,
                    verify_media=args.verify_media,
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
    except Exception as e:
        sys.exit("迁移中止。" + db.clean_error(e))


if __name__ == "__main__":
    main()
