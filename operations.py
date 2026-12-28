"""Shared application service for the dashboard and command line."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from importlib.metadata import version
from analysis_growth import signals
import re
from statistics import median
import math, json, time
import agents, writer, feeds, ledger as db, sync_metrics
from filelock import FileLock


def topics():
    return db.load(
        db.DATA / "topics.json", {"checked": None, "rows": [], "warnings": []}
    )


def refresh():
    with FileLock(str(db.DATA / ".refresh.lock"), timeout=0):
        result = feeds.update()
        db.log(
            "研究",
            f"读取 {len(result['rows'])} 条样本 · {len(result['warnings'])} 个警告",
        )
        db.log(
            "分析",
            "已计算增量的样本 "
            + str(sum(r.get("growth") is not None for r in result["rows"]))
            + " 条",
        )


def metrics(uid, platform, body):
    db.need(platform in db.PLAT, "未知平台")
    db.need(db.get(uid)["stage"] == "ready", "请先完成制作")
    db.need(body.get("currency", "CNY") == "CNY", "请按实际结算汇率换算为人民币")
    values = {}
    for k in sync_metrics.FIELDS:
        v = body.get(k)
        if v in (None, ""):
            continue
        if k == "url":
            db.need(isinstance(v, str) and db.https(v), "请输入有效 HTTPS 链接")
            values[k] = v
        elif k == "revenue":
            values[k] = float(db.money(v))
        else:
            n = float(v)
            db.need(
                math.isfinite(n) and 0 <= n <= 10**13, "不支持负数、无限或过大的数值"
            )
            db.need(
                n <= 100 if k == "completion" else n.is_integer(),
                "完播率为 0–100，计数必须为整数",
            )
            values[k] = n if k == "completion" else int(n)
    db.need(values, "请至少填一项指标，空项保留原值")
    if body.get("observed_at"):
        when = datetime.fromisoformat(body["observed_at"])
        db.need(
            when.tzinfo and when.timestamp() <= time.time(),
            "取数时间需带时区且不能晚于现在",
        )
        values["observed_at"] = when.isoformat()
    d = db.DATA / uid
    if body.get("url") and (d / ("public-" + platform + ".json")).exists():
        db.need(
            feeds._link(platform, body["url"])
            == db.load(d / ("public-" + platform + ".json"))["url"],
            "链接与已核实记录不符",
        )
    guard = d / ".metrics-sync.lock"
    try:
        guard.touch(exist_ok=False)
    except FileExistsError:
        raise ValueError("指标正在同步，请稍后重试") from None
    try:
        combined = {**db.load(d / "metrics.json", {}).get(platform, {}), **values}
        if combined.get("views") is not None:
            for k in ("monetizable", "qualified"):
                db.need(
                    (combined.get(k) or 0) <= combined["views"],
                    "有效或可变现播放不能高于总播放",
                )
        sync_metrics.save(d, platform, values)
    finally:
        guard.unlink(missing_ok=True)
    db.log("增长", "手动更新 " + platform + " · " + ", ".join(values), uid, "已记录")


def public_record(uid, platform, public_id, published_at, url):
    db.need(platform in db.PLAT and db.get(uid)["stage"] == "ready", "只能登记成片")
    when = datetime.fromisoformat(published_at)
    db.need(
        when.tzinfo is not None and when.timestamp() <= time.time(),
        "需要含时区的实际公开时间",
    )
    link = feeds._link(platform, url)
    db.need(
        public_id and public_id == link.split("?v=")[-1].rstrip("/").split("/")[-1],
        "平台 ID 与链接不一致",
    )
    if platform == "YouTube":
        db.need(
            link == "https://www.youtube.com/watch?v=" + public_id
            and re.fullmatch(r"[a-zA-Z0-9_-]{11}", public_id),
            "需要有效的 YouTube 视频地址",
        )
    else:
        db.need(re.fullmatch("[1-9][0-9]{0,31}", public_id), "请输入平台数字 ID")
        if platform == "X":
            db.need(
                link == "https://x.com/i/status/" + public_id, "需要 X 帖子原始链接"
            )
        else:
            db.need(
                re.fullmatch(
                    r"https://(?:www\.)?tiktok\.com/@[a-zA-Z0-9._-]+/video/"
                    + public_id
                    + "/?",
                    link,
                ),
                "需要 TikTok 作品原始链接",
            )
    d = db.DATA / uid
    with agents.lease(uid), FileLock(str(db.DATA / ".register.lock"), timeout=0):
        target = d / ("public-" + platform + ".json")
        for path in db.DATA.glob("*/public-" + platform + ".json"):
            if path != target:
                db.need(
                    db.load(path).get("public_id") != public_id,
                    "相同公开作品已绑定到其他稿件",
                )
        prior = db.load(d / "metrics.json", {}).get(platform, {})
        db.need(
            not prior.get("public_id") or str(prior["public_id"]) == public_id,
            "与已同步的作品 ID 冲突",
        )
        existing = db.load(target, {})
        db.need(
            existing.get("public_id", public_id) == public_id, "该作品已有不同的公开 ID"
        )
        receipt = db.load(d / ("receipt-" + platform + ".json"), {})
        if platform != "TikTok" and receipt.get("id"):
            db.need(receipt["id"] == public_id, "公开 ID 与平台回执冲突")
        record = dict(
            platform=platform,
            public_verified=True,
            public_id=public_id,
            published_at=published_at,
            url=link,
            at=db.now(),
            status="已公开 · 人工核对",
            verification="manual",
        )
        db.write(target, record)
        db.log("增长", platform + " · 人工核对 " + public_id, uid, "人工核对")
        return record


def view(row, conn, usage):
    j = db.content(row)
    uid = row["id"]
    d = db.DATA / uid
    j.update(
        id=uid,
        revision=row["revision"],
        created=row["created"],
        updated=row["updated"],
        status="paused" if row["paused"] else row["stage"],
        error=row["error"],
        attempts=row["attempts"],
        ready=row["stage"] == "ready" and (d / "video.mp4").is_file(),
        info=db.load(d / "render.json", {}),
        posts=db.load(d / "posts.json", {}),
        previews={
            p: db.load(d / ("preview-" + p + ".json"))
            for p in db.PLAT
            if (d / ("preview-" + p + ".json")).exists()
        },
        receipts=[db.load(f) for f in d.glob("receipt-*.json")],
        metrics=db.load(d / "metrics.json", {}),
        history=db.load(d / "history.json", [])[-250:],
        cost=db.charges(uid, conn),
        versions=[
            dict(
                revision=r["revision"],
                title=json.loads(r["document"])["title"],
                note=r["note"],
                created=r["created"],
            )
            for r in conn.execute(
                "SELECT * FROM versions WHERE uid=? ORDER BY revision DESC", (uid,)
            )
        ],
    )
    records = {r["platform"]: r for r in j["receipts"]}
    for p in db.PLAT:
        if (d / ("public-" + p + ".json")).exists():
            records[p] = {
                **records.get(p, {}),
                **db.load(d / ("public-" + p + ".json")),
            }
        elif (d / (".pending-" + p)).exists() and p not in records:
            records[p] = dict(
                platform=p, status="结果未知 · 先对账", state="unknown", url="", at=None
            )
    j["receipts"] = list(records.values())
    j["tokens"] = sum(x["input"] + x["output"] for x in usage if x["uid"] == uid)
    j["finance"] = db.finance(j["cost"], j["metrics"], j["receipts"])
    return j


def jobs_data():
    with db.db() as c:
        usage = [dict(r) for r in c.execute("SELECT * FROM usage ORDER BY time DESC")]
        return [
            view(dict(r), c, usage)
            for r in c.execute("SELECT * FROM works ORDER BY created DESC,rowid DESC")
        ], usage


def advice(jobs):
    out = []
    for p in db.profiles:
        cat = p["category"]
        groups = signals(jobs, cat)
        if not groups:
            out.append(
                cat
                + " · 同平台、来源与时段的可比样本不足 3 条。暂保留 "
                + p["schedule"]
                + "，不追加预算。"
            )
        for r in groups:
            act = (
                "小批复测"
                if r["adjustment"] > 0
                else ("减少同类试投" if r["adjustment"] < 0 else "继续观察")
            )
            out.append(
                f"{cat} · {r['platform']} {r['window']}h 窗口，{r['source']} {r['hour']:02d} 时段，{r['samples']} 条。有效播放中位数 {r['qualified']}，完播率 {r['completion']}%，利润 ¥{r['profit']}。建议{act}，下轮与相同窗口比较。"
            )
    return out


def recommend(cat):
    db.profile(cat)
    jobs, _ = jobs_data()
    used = {
        j.get("topic", {}).get("url") or j.get("source")
        for j in jobs
        if not j.get("demo")
    }
    rows = [
        x
        for x in topics()["rows"]
        if x["url"] not in used
        and x["category"] == cat
        and 0
        <= time.time() - datetime.fromisoformat(x["published"]).timestamp()
        <= 14 * 86400
    ]
    if not rows:
        return {"row": None, "reason": "两周内没有未用线索，请刷新或导入"}
    signals_now = signals(jobs, cat)

    def factor(r):
        weights = [s["adjustment"] for s in signals_now if s["source"] == r["source"]]
        return median(weights) if weights else 0

    def score(r):
        return r["score"] * (1 + factor(r))

    row = max(rows, key=score)
    reason = (
        row.get("reason", "")
        + f"。可比表现调权 {factor(row):+.0%}，综合 {score(row):.1f}。"
    )
    db.log("增长", cat + " · " + row["title"] + " · " + reason)
    return dict(row=row, reason=reason)


def state(task):
    jobs, usage = jobs_data()
    with db.db() as c:
        logs = [
            dict(r)
            for r in c.execute(
                "SELECT time,uid,role,flag,detail AS text FROM events ORDER BY seq DESC LIMIT 400"
            )
        ]
    return dict(
        time=db.now(),
        profiles=db.profiles,
        topics=topics(),
        jobs=jobs,
        usage=usage,
        config=db.config(),
        costKeys=db.COST,
        model=writer.available(),
        engine="LangGraph " + version("langgraph"),
        task=task,
        logs=logs,
        advice=advice(jobs),
    )


def act(op, b):
    uid = b.get("id")
    if uid:
        db.safe_id(uid)
    if op == "demo":
        return agents.sample(b["category"])
    if op == "refresh":
        refresh()
        return ""
    if op == "config":
        return db.save_config(b)
    if op == "recommend":
        return recommend(b["category"])
    if op == "lead":
        p = b["platform"]
        item = feeds.entry(
            b["category"],
            p,
            "手动导入",
            b["title"],
            b["url"],
            b["published"],
            b.get("views"),
            "import",
        )
        if p == "X":
            item.update(impressions=item["views"], views=None)
        with FileLock(str(db.DATA / ".refresh.lock"), timeout=0):
            feeds.add([item])
        db.log("研究", "手动线索 · " + item["title"])
        return ""
    if op == "ai":
        item = next((q for q in topics()["rows"] if q["url"] == b["url"]), None)
        db.need(item, "选题不存在，请重新选择")
        return agents.start(
            item, b.get("angle", ""), b.get("evidence", ""), b.get("rights", "")
        )
    if uid and op in ("save", "approve", "reject"):
        db.need(type(b.get("revision")) is int, "请指定本次审核的版本号 revision")
    if op == "save":
        return agents.save(b["job"], uid, b.get("note", "编辑修订"), b.get("revision"))
    db.need(uid, "需指定作品编号")
    if op == "reject":
        return agents.reject(uid, b["note"], b.get("rewrite") is True, b["revision"])
    if op == "approve":
        return agents.approve(uid, b.get("confirm"), b["revision"])
    if op == "pause":
        agents.pause(uid)
    elif op in ("resume", "retry"):
        return agents.resume(uid, op == "retry")
    elif op == "preview":
        with agents.lease(uid):
            return agents.preview(uid, b["platform"], b.get("text"))
    elif op == "metrics":
        metrics(uid, b["platform"], b)
    elif op == "cost":
        db.expenses(uid, b)
    else:
        raise ValueError("未知操作")
    return uid


def schedule_once(moment=None):
    moment = moment or datetime.now(timezone.utc)
    conf = db.config()
    pending = []
    if conf["refresh"]:
        pending.append(("feed-" + moment.strftime("%Y%m%d%H"), None))
    if conf["drafts"] and writer.available():
        for p in db.profiles:
            local = moment.astimezone(ZoneInfo(p["timezone"]))
            if local.strftime("%H:%M") >= p["schedule"]:
                pending.append(
                    (p["category"] + local.date().isoformat(), p["category"])
                )
    for slot, cat in pending:
        uid = agents.uidgen() if cat else ""
        with db.db(True) as c:
            if not c.execute(
                "INSERT OR IGNORE INTO schedules VALUES(?,?,'claimed',?)",
                (slot, db.now(), uid),
            ).rowcount:
                continue
        try:
            if not cat:
                refresh()
            else:
                item = recommend(cat)["row"]
                db.need(item, "没有合适的新线索")
                agents.start(item, uid=uid)
                if conf["render"]:
                    db.log("审校", "定时任务仍需人工批准，批准后自动合成", uid, "待审")
            status = "complete"
        except Exception as e:
            status = "failed"
            db.log("调度", slot + " · " + db.clean_error(e), uid, "失败")
        with db.db(True) as c:
            c.execute("UPDATE schedules SET status=? WHERE slot=?", (status, slot))
        return uid
    return None
