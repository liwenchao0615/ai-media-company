"""Production graph. SQLite is the source of truth between graph invocations."""

from typing import TypedDict
from filelock import FileLock
import os, sys, subprocess, uuid, json, time, re, hashlib
import ledger as db
import writer, publish
from langgraph.graph import StateGraph, START, END

EXAMPLES = {"科技": "tech", "体育": "sports", "娱乐": "arts"}
MODES = {"YouTube": "private", "TikTok": "inbox", "X": "public"}
MAX_REWRITES = 2


class State(TypedDict):
    uid: str
    step: str


def empty(title, category):
    return dict(
        title=title,
        category=category,
        source="",
        rights="",
        evidence="",
        references=[],
        scenes=[],
        note="",
        checks=[],
        rewrites=0,
        demo=False,
    )


def structural(j):
    db.profile(j["category"])
    db.need(
        isinstance(j["title"], str) and 0 < len(j["title"].strip()) <= 120,
        "标题不能为空或超过 120 字",
    )
    db.need(
        isinstance(j["scenes"], list) and 1 <= len(j["scenes"]) <= 12,
        "需要 1 至 12 个分镜",
    )
    for s in j["scenes"]:
        db.need(isinstance(s, dict), "分镜格式错误")
        for k in ["headline", "highlight", "text"]:
            v = s.get(k, "")
            db.need(
                isinstance(v, str)
                and 0 < len(v.strip()) <= (100 if k == "text" else 40)
                and not re.search("[<>]", v),
                "分镜标题、关键词或旁白为空、过长或含标签",
            )
        db.need(isinstance(s.get("visual", ""), str), "图形类型必须为文本")
    db.need(
        all(
            isinstance(j.get(k, ""), str)
            for k in ("rights", "source", "evidence", "label")
        ),
        "资料格式无效",
    )
    db.need(not j.get("source") or db.https(j["source"]), "来源请填写 https 原始链接")
    db.need(
        isinstance(j.get("references", []), list)
        and all(db.https(x) for x in j.get("references", [])),
        "参考链接格式有误",
    )


def check(j):
    structural(j)
    errors = []
    for k, label in [("rights", "素材授权"), ("evidence", "事实依据")]:
        v = j.get(k, "").strip()
        if len(v) < 8 or re.search("待核|未核|不明|未授权|无授权|待查", v):
            errors.append("请补充" + label)
    if not j.get("source"):
        errors.append("缺少来源链接")
    lines = [s["text"].strip() for s in j["scenes"]]
    if len(lines) != len(set(lines)):
        errors.append("旁白重复，请改写")
    if any(re.search(r"保证盈利|稳赚不赔|100%赚钱", s) for s in lines):
        errors.append("禁止无依据的获利保证")
    return errors


def captions(j):
    t = j["title"]
    h = db.profile(j["category"])["tags"]
    line = j["scenes"][-1]["text"]
    return {
        "YouTube": t + "\n" + line + "\n#Shorts #" + h,
        "TikTok": t + " 说说你会怎么选？ #" + h,
        "X": t + "\n" + line + " #" + h,
    }


def uidgen():
    return "clip-" + uuid.uuid4().hex[:12]


def lease(uid):
    return FileLock(str(db.DATA / ("." + db.safe_id(uid) + ".lock")), timeout=0)


def start(
    topic, angle="", evidence="", rights="", uid=None, enqueue=False, allow_cloud=False
):
    uid = uid or uidgen()
    j = empty(topic["title"][:100], topic["category"])
    j.update(
        topic=topic,
        source=topic["url"],
        angle=angle,
        evidence=evidence,
        rights=rights,
        allowCloud=allow_cloud,
    )
    db.create(uid, j["category"], "planning", j)
    db.log("研究", topic["source"] + " · " + topic["title"], uid)
    db.log("分析", topic.get("reason", "人工选题") + " · " + angle, uid)
    if not enqueue:
        run(uid)
    return uid


def sample(category, uid=None):
    db.need(category in EXAMPLES, "这个分类没有内置样例，请新建作品")
    uid = uid or uidgen()
    j = empty("教学示例", category)
    j.update(db.load(db.BASE / "examples" / (EXAMPLES[category] + ".json")))
    j["demo"] = True
    structural(j)
    db.create(uid, category, "checking", j)
    db.snapshot(
        uid, j, "checking", "主编", "内置原创示例，复用已审分镜，未调用语言模型", True
    )
    return run(uid)


def check_version(row, expected):
    if expected is not None:
        db.need(
            row is not None and int(expected) == row["revision"],
            "稿件已有新版本，请重新核对",
        )


def save(doc, uid=None, note="编辑修订", expected=None):
    uid = uid or uidgen()
    with lease(uid):
        current = None
        with db.db() as c:
            if c.execute("SELECT 1 FROM works WHERE id=?", (uid,)).fetchone():
                current = db.get(uid, c)
        check_version(current, expected)
        if current:
            db.need(
                current["stage"] in ("review", "blocked", "draft", "failed")
                and not current["paused"],
                "此作品不可直接覆盖，请另建版本",
            )
            db.need(not (db.DATA / uid / "video.mp4").exists(), "不能覆盖成片")
            db.need(current["brand"] == doc["category"], "已有作品不能切换博主")
            j = db.content(current)
        else:
            j = empty(doc["title"], doc["category"])
        fields = (
            "title",
            "category",
            "source",
            "evidence",
            "rights",
            "references",
            "label",
            "scenes",
        )
        j.update({k: doc[k] for k in fields if k in doc})
        structural(j)
        j.update(
            demo=False, note=note, approval=None, checks=check(j), allowCloud=False
        )
        if not current:
            db.create(uid, j["category"], "review", j)
        db.snapshot(uid, j, "review", "审校", note, True)
        db.write(db.DATA / uid / "job.json", j)
    return uid


def approve(uid, confirm, expected=None):
    db.need(confirm is True, "须确认事实、素材和分镜已复核")
    with lease(uid):
        row = db.get(uid)
        check_version(row, expected)
        db.need(row["stage"] == "review" and not row["paused"], "仅允许批准待审作品")
        j = db.content(row)
        errors = check(j)
        db.need(not errors, "；".join(errors))
        j.update(
            approval={"at": db.now(), "revision": row["revision"], "mode": "编辑确认"},
            checks=[],
        )
        db.snapshot(
            uid,
            j,
            "approved",
            "审校",
            "编辑已确认来源、分镜与素材权限",
            expect=row["revision"],
        )
    return run(uid)


def reject(uid, note, rewrite=False, expected=None):
    db.need(isinstance(note, str) and note.strip(), "退稿需说明原因")
    with lease(uid):
        r = db.get(uid)
        check_version(r, expected)
        db.need(
            r["stage"] in ("review", "draft") and not r["paused"], "只有待审稿可以退回"
        )
        j = db.content(r)
        j.update(note=note[:400], approval=None, demo=False, allowCloud=False)
        if rewrite and j.get("topic") and j["rewrites"] < MAX_REWRITES:
            j["rewrites"] += 1
            stage = "writing" if j.get("plan") else "planning"
        else:
            stage = "blocked" if rewrite else "draft"
            if rewrite:
                j["checks"] = ["缺少选题上下文或重写已达上限，转人工修订"]
        db.snapshot(uid, j, stage, "审校", "退回 · " + note[:160])
    return run(uid) if stage in ("planning", "writing") else uid


def preview(uid, platform, text=None):
    db.need(platform in MODES, "未知平台")
    db.need(db.get(uid)["stage"] in ("ready", "rehearsal"), "未生成合格成片")
    folder = db.DATA / uid
    if text is not None:
        db.need(0 < len(text.strip()) <= 2000, "文案为空或过长")
        posts = db.load(folder / "posts.json")
        posts[platform] = text
        db.write(folder / "posts.json", posts)
    result = publish.run(
        ["--id", uid, "--platform", platform, "--visibility", MODES[platform]]
    )
    result["time"] = db.now()
    db.write(folder / ("preview-" + platform + ".json"), result)
    db.log("分发", platform + " · " + result["mode"], uid, "预演")
    return result


def pause(uid):
    with db.db(True) as c:
        r = db.get(uid, c)
        db.need(r["stage"] != "ready", "成片已完成")
        c.execute("UPDATE works SET paused=1 WHERE id=?", (uid,))
        db.log("主编", "在下一阶段边界暂停", uid, "暂停", c)


def resume(uid, retry=False):
    with lease(uid), db.db(True) as c:
        r = db.get(uid, c)
        if retry:
            db.need(
                r["stage"] == "failed" and r["attempts"] < 3,
                "只能对失败任务重试，最多三次",
            )
            c.execute(
                "UPDATE works SET stage=?,attempts=attempts+1,error='',paused=0 WHERE id=?",
                (db.content(r)["resumeAt"], uid),
            )
        else:
            db.need(r["stage"] != "failed", "失败任务请点重试")
            c.execute("UPDATE works SET paused=0 WHERE id=?", (uid,))
        # An individual request for a paid draft never authorizes a second call.
        doc = db.content(r)
        if retry:
            doc.pop("resumeAt", None)
        if doc.get("allowCloud") and r["stage"] in ("planning", "writing", "failed"):
            doc["allowCloud"] = False
        c.execute("UPDATE works SET payload=? WHERE id=?", (db.dumps(doc), uid))
        db.log("主编", "恢复检查点，只使用本地模型", uid, "恢复", c)
    return run(uid)


def planning(uid, j):
    j["plan"] = writer.plan(uid, j)
    db.snapshot(uid, j, "writing", "选题编辑", j["plan"]["title"][:100])


def writing(uid, j):
    j.update(title=j["plan"]["title"][:80], scenes=writer.draft(uid, j))
    j["allowCloud"] = False
    structural(j)
    db.snapshot(uid, j, "checking", "编剧", "完成分镜，等待审校", True)
    db.write(db.DATA / uid / "job.json", j)


def checking(uid, j):
    j["checks"] = check(j)
    if j.get("demo") and not j["checks"]:
        j["approval"] = {"at": db.now(), "mode": "仅限随包发布的离线教学分镜"}
        db.snapshot(uid, j, "approved", "审校", "教学分镜结构和资料检查通过")
    else:
        db.snapshot(
            uid,
            j,
            "review",
            "审校",
            "；".join(j["checks"]) or "结构合格，等待事实和版权确认",
        )


def approved(uid, j):
    db.need(j.get("approval") and not check(j), "未完成审校")
    folder = db.DATA / uid
    db.need(not (folder / "video.mp4").exists(), "发现未绑定版本的成片，停止制作")
    db.write(folder / "job.json", j)
    db.write(folder / "posts.json", captions(j))
    db.snapshot(uid, j, "rendering", "制片", "生成本地配音、字幕与原创图形")


def rendering(uid, j):
    d = db.DATA / uid
    db.need(db.load(d / "job.json") == j, "磁盘分镜与审校版本不一致")
    binding = hashlib.sha256(db.dumps(j).encode()).hexdigest()
    saved = db.load(d / "render.json", {})
    media = ("video.mp4", "cover.jpg", "captions.srt")

    def hashes():
        return {key: publish.fingerprint(d / key) for key in media}

    if (
        not all((d / f).exists() for f in media)
        or saved.get("script_sha256") != binding
        or saved.get("files") != hashes()
    ):
        start = time.monotonic()
        proc = subprocess.run(
            [sys.executable, str(db.BASE / "renderer.py"), str(d / "job.json"), str(d)],
            env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf8"),
            capture_output=True,
            encoding="utf8",
            errors="replace",
            timeout=420,
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip()[-350:] or "合成器失败")
        info = json.loads(proc.stdout)
        info["wall_seconds"] = round(time.monotonic() - start, 3)
    else:
        from renderer import verify

        verification = verify(d)
        info = db.load(d / "render.json", {"duration": verification["duration"]})
        info["verification"] = verification
    db.need(info.get("verification", {}).get("ok"), "解码检查未通过")
    info.update(script_sha256=binding, files=hashes())
    db.write(d / "render.json", info)
    db.snapshot(
        uid,
        j,
        "rehearsal",
        "质检",
        f"{info['duration']:.2f} 秒 · 解码、音轨与字幕检查通过",
    )


def rehearsal(uid, j):
    for p in db.profile(j["category"])["targets"]:
        preview(uid, p)
    with db.db() as c:
        cost = sum(
            float(r[0]) for r in c.execute("SELECT cost FROM usage WHERE uid=?", (uid,))
        )
    db.snapshot(
        uid,
        j,
        "ready",
        "财务",
        f"已记录合成用量。工作流模型 API 计费估算 ¥{cost:.6f}，完整成本请核对账单",
    )


def route(uid):
    r = db.get(uid)
    return END if r["paused"] or r["stage"] not in NODES else r["stage"]


NODES = {
    f.__name__: f for f in (planning, writing, checking, approved, rendering, rehearsal)
}


def wrap(stage, fn):
    def node(state):
        uid = state["uid"]
        r = db.get(uid)
        if not r["paused"]:
            db.log("LangGraph", stage + " · v" + str(r["revision"]), uid, "执行")
            fn(uid, db.content(r))
        return {"step": route(uid)}

    return node


def graph():
    builder = StateGraph(State)
    options = {s: s for s in [*NODES, END]}
    builder.add_conditional_edges(START, lambda state: route(state["uid"]), options)
    for name, fn in NODES.items():
        builder.add_node(name, wrap(name, fn))
        builder.add_conditional_edges(name, lambda s: s["step"], options)
    return builder.compile()


GRAPH = graph()


def run(uid):
    with lease(uid):
        try:
            GRAPH.invoke({"uid": uid, "step": route(uid)})
        except Exception as err:
            r = db.get(uid)
            j = db.content(r)
            j["resumeAt"] = r["stage"]
            msg = db.clean_error(err)
            with db.db(True) as c:
                c.execute(
                    "UPDATE works SET stage='failed',payload=?,error=?,updated=? WHERE id=?",
                    (db.dumps(j), msg, db.now(), uid),
                )
                db.log("系统", msg, uid, "失败", c)
            raise
    return uid
