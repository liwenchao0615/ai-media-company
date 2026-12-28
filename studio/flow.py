"""The production line, as a LangGraph state graph with a durable SQLite checkpoint per video.

  select -> research -> write -> check -> produce -> approve -> distribute -> close
              |  ^________________|  |        ^________|
              v (thin sources)       v (rejected, or rewrites used up: the operator decides)

Rules that keep a restart safe:
  * The checkpoint only stores where a video is. Facts, scripts, decisions and money live in studio.db.
  * A node that must wait raises Waiting; the wrapper turns it into interrupt(). When resumed, the node starts again from its first
    line and re-reads studio.db, so the resume value itself carries no information and a stale one can do no harm.
  * Model answers are cached by content and side effects are keyed, so running a node twice changes nothing.
  * One operating-system lock per data folder: two processes never drive the same video.
"""
from __future__ import annotations

import functools
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import TypedDict

from . import config, db, desk, events, llm, money, produce, publish, topics  # config sets the tracing switches before langgraph loads

import requests  # noqa: E402
from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: E402
from langgraph.graph import END, START, StateGraph  # noqa: E402
from langgraph.types import Command, RetryPolicy, interrupt  # noqa: E402

STAGES = {"select": "选题", "research": "查证", "write": "写稿", "check": "审核", "produce": "制作", "approve": "待你看片", "distribute": "分发", "close": "入账"}
ACTIVE = ("queued", "running", "waiting")


class State(TypedDict, total=False):
    pid: str
    route: str
    rewrites: int
    swaps: int
    notes: list[str]


def prod(pid: str) -> dict:
    return db.one("SELECT * FROM productions WHERE id=?", pid)


def transient(e: BaseException) -> bool:
    """Only failures that can heal by themselves. LangGraph's default list skips network timeouts and retries HTTP 4xx, the reverse of what is needed here."""
    if isinstance(e, (events.Fatal, events.Waiting)):
        return False
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return e.response.status_code >= 500 or e.response.status_code == 429
    return isinstance(e, (llm.LLMError, ConnectionError, TimeoutError, requests.RequestException)) or (isinstance(e, sqlite3.OperationalError) and "locked" in str(e))


def step(fn):
    """Marks the stage, honours pause and cancel, and turns Waiting into a durable interrupt."""
    @functools.wraps(fn)
    def node(s: State) -> State:
        name = fn.__name__.strip("_")
        while True:
            p = prod(s["pid"])
            try:
                if p["status"] == "cancelled":
                    raise events.Fatal("已取消")
                if db.setting(f"pause:{p['id']}"):
                    raise events.Waiting("paused", "你暂停了这条视频")
                db.update("productions", p["id"], status="running", stage=name, wait_kind=None, wait_detail=None, error=None)
                return {"route": "", **(fn(s, prod(p["id"])) or {})}
            except events.Waiting as w:
                db.update("productions", p["id"], status="waiting", stage=name, wait_kind=w.kind, wait_detail=w.detail)
                interrupt({"kind": w.kind, **w.detail})
    return node


def decision(pid: str, scope: str, version: int) -> dict | None:
    return db.one("SELECT * FROM approvals WHERE production_id=? AND scope=? AND version=? ORDER BY id DESC LIMIT 1", pid, scope, version)


# ------------------------------------------------------------------ nodes
@step
def _select(s: State, p: dict):
    if p["topic_id"] and p["angle"]:  # chosen before a restart
        return {"route": "research"}
    desk.choose(p)
    return {"route": "research"}


@step
def _research(s: State, p: dict):
    r = desk.research(p)
    if r["enough"]:
        return {"route": "write", "rewrites": 0, "notes": []}
    return _swap(s, p, r["reason"])


def _swap(s: State, p: dict, reason: str):
    """This topic does not hold up: record why, clear it, and let the editor pick another. Bounded."""
    t = db.one("SELECT * FROM topics WHERE id=?", p["topic_id"])
    db.update("topics", t["id"], status="rejected", reason=reason[:300])
    swaps = s.get("swaps", 0) + 1
    if t["scope"] == "manual" or swaps >= config.company()["run"]["max_topics"]:
        raise events.Fatal(f"资料撑不起这个选题：{reason}")
    events.emit("editor", f"换题：{reason[:80]}", pid=p["id"], level="warning", detail={"topic_id": t["id"], "title": t["title"]})
    with db.tx() as c:
        for table in ("evidence", "claims", "revisions"):
            c.execute(f"DELETE FROM {table} WHERE production_id=?", (p["id"],))
        c.execute("UPDATE productions SET topic_id=NULL, angle=NULL, title=NULL WHERE id=?", (p["id"],))
    return {"route": "select", "swaps": swaps, "rewrites": 0, "notes": []}


@step
def _write(s: State, p: dict):
    last = desk.latest(p["id"])
    if last and not last["verdict"] and not last["checks"]:  # written, then interrupted before review
        return {"route": "check"}
    desk.write(p, s.get("notes") or [])
    return {"route": "check"}


@step
def _check(s: State, p: dict):
    rev = desk.latest(p["id"])
    said = decision(p["id"], "script", rev["n"])
    if said:  # the operator has ruled on exactly this draft
        return _ruled(said, "produce")
    r = desk.review(p) if not rev["verdict"] else {"verdict": rev["verdict"], "notes": s.get("notes") or _notes(rev)}
    used, limit = s.get("rewrites", 0), config.company()["run"]["max_rewrites"]
    if r["verdict"] == "pass" and _mode("script") == "auto":
        return {"route": "produce", "notes": []}
    if r["verdict"] == "revise" and used < limit:
        return {"route": "write", "rewrites": used + 1, "notes": r["notes"]}
    why = {"pass": "稿子通过了审核，等你看一眼", "revise": f"改了 {used} 次还有问题，需要你决定", "reject": "审核员建议放弃这个选题"}[r["verdict"]]
    raise events.Waiting("script", why, notes=r["notes"], revision=rev["n"])


def _notes(rev: dict) -> list[str]:
    checks, review = db.dec(rev["checks"], {}), db.dec(rev["review"], {})
    return [f"{c['name']}：{c['detail']}" for c in checks.get("checks", []) if c["status"] == "fail"] + [f"分镜 {i['scene']}：{i['problem']}。改法：{i['fix']}" for i in review.get("issues", [])]


def _ruled(said: dict, onward: str):
    if said["decision"] == "approve":
        return {"route": onward, "notes": []}
    if said["decision"] == "revise":
        return {"route": "write", "rewrites": 0, "notes": [said["note"] or "请重写"]}
    raise events.Fatal(f"你否决了这条视频{('：' + said['note']) if said['note'] else ''}")


def _mode(what: str) -> str:
    return {**config.company()["approval"], **(db.setting("approval") or {})}[what]


@step
def _produce(s: State, p: dict):
    v = produce.make(p, force=bool(db.setting(f"rerender:{p['id']}")))
    db.set_setting(f"rerender:{p['id']}", False)
    qc = db.dec(v["qc"])
    if qc["verdict"] == "fail":
        raise events.Fatal("成片质检没过：" + "；".join(c["detail"] for c in qc["checks"] if c["status"] == "fail"))
    events.emit("producer", f"第 {v['version']} 版成片完成，{v['duration']:.0f} 秒", to="operator", pid=p["id"])
    return {"route": "approve"}


@step
def _approve(s: State, p: dict):
    v = produce.current(p["id"])
    said = decision(p["id"], "final", v["version"])
    if db.setting(f"rerender:{p['id']}") or desk.latest(p["id"])["n"] != v["revision"]:  # edited after the render
        return {"route": "check"}
    if said:
        return _ruled(said, "distribute")
    if _mode("final") == "auto" and not [c for c in db.dec(v["qc"])["checks"] if c["status"] != "pass"]:
        return {"route": "distribute"}
    raise events.Waiting("final", "成片好了，请你看一遍再决定", version=v["version"])


@step
def _distribute(s: State, p: dict):
    for d in publish.plan(p, "rehearsal"):
        if d["state"] in ("queued", "failed"):
            publish.submit(d["id"])
    return {"route": "close"}


@step
def _close(s: State, p: dict):
    with events.task("finance", "结算这条视频的制作成本", pid=p["id"]) as out:
        cost, cash = money.spent(pid=p["id"]), money.spent(pid=p["id"], cash=True)
        out.update(currency=money.home(), paid=money.units(cash), electricity=money.units(cost - cash))
    states = {d["platform"]: d["state"] for d in db.q("SELECT platform, state FROM distributions WHERE production_id=? AND version=?", p["id"], p["version"])}
    bad = [k for k, v in states.items() if v not in publish.DONE]
    events.emit("system", "制作和排练完成" if not bad else f"制作完成，{'、'.join(produce.LABELS[b] for b in bad)} 还要处理", pid=p["id"], level="warning" if bad else "info", detail=states)
    return {"route": "end"}


# ------------------------------------------------------------------ graph
def _graph(saver):
    g = StateGraph(State)
    retry = RetryPolicy(max_attempts=3, initial_interval=2.0, backoff_factor=2.0, max_interval=30.0, retry_on=transient)
    for n, fn in {"select": _select, "research": _research, "write": _write, "check": _check, "produce": _produce, "approve": _approve, "distribute": _distribute, "close": _close}.items():
        g.add_node(n, fn, retry_policy=retry)
    g.add_edge(START, "select")
    go = lambda s: s["route"]
    g.add_conditional_edges("select", go, {"research": "research"})
    g.add_conditional_edges("research", go, {"write": "write", "select": "select"})
    g.add_conditional_edges("write", go, {"check": "check"})
    g.add_conditional_edges("check", go, {"produce": "produce", "write": "write"})
    g.add_conditional_edges("produce", go, {"approve": "approve"})
    g.add_conditional_edges("approve", go, {"distribute": "distribute", "write": "write", "check": "check"})
    g.add_conditional_edges("distribute", go, {"close": "close"})
    g.add_conditional_edges("close", go, {"end": END})
    return g.compile(checkpointer=saver)


_open: dict[str, tuple] = {}
_guard = threading.Lock()


def graph():
    path = str(config.data_dir() / "workflow.db")
    with _guard:
        if path not in _open:
            conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
            conn.execute("PRAGMA journal_mode=WAL")
            saver = SqliteSaver(conn)
            saver.setup()
            _open[path] = (_graph(saver), saver)
        return _open[path][0]


def realign() -> int:
    """After the database was restored: put every video's workflow back where the restored records say it was.

    The checkpoints live in another file and may be ahead (it would call an unapproved video finished) or behind (it would write twice)."""
    g = graph()
    saver, todo = _open[str(config.data_dir() / "workflow.db")][1], db.q("SELECT * FROM productions WHERE origin<>'legacy'")
    for (tid,) in saver.conn.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall():
        saver.delete_thread(tid)
    for p in todo:
        pid, rev = p["id"], desk.latest(p["id"])
        v = produce.current(pid) if p["version"] else None
        at = ("close", "end") if p["status"] in ("done", "rejected", "cancelled") else ("produce", "approve") if v and rev and v["revision"] == rev["n"] else ("write", "check") if rev else ("select", "research") if p["topic_id"] and p["angle"] else None
        if at:
            g.update_state({"configurable": {"thread_id": pid}}, {"pid": pid, "rewrites": 0, "swaps": 0, "notes": [], "route": at[1]}, as_node=at[0])
        if p["status"] in ("waiting", "running"):  # look again at once instead of waiting for an answer that may already be in the restored records
            db.update("productions", pid, status="queued", wait_kind=None, wait_detail=None)
    return len(todo)


@contextmanager
def engine_lock(wait: float = 0):
    """Held by whoever drives videos. The operating system drops it when the process dies, so a crash never leaves it stuck."""
    f = open(config.data_dir() / "engine.lock", "a+b")
    end, held = time.monotonic() + wait, False
    try:
        while not held:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = True
            except OSError:
                if time.monotonic() >= end:
                    break
                time.sleep(.2)
        yield held
    finally:
        if held and os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        f.close()


# ------------------------------------------------------------------ driving
def can_move(p: dict) -> bool:
    """Is there a reason to resume a waiting video? Keeps idle polling from touching the workflow at all."""
    k, d = p["wait_kind"], db.dec(p["wait_detail"], {})
    if db.setting(f"pause:{p['id']}"):
        return False
    if k == "host":
        return (llm.host_dir("answers") / f"{d.get('request')}.json").exists() or llm.provider("write") != "host"
    if k == "budget":
        lim, day, month = money.limits(p["creator_id"]), money.spent(since=money.day_start(), cash=True), money.spent(since=money.month_start(), cash=True)
        mine, one = money.spent(since=money.day_start(), creator_id=p["creator_id"], cash=True), money.spent(pid=p["id"], cash=True)
        return day < money.micros(lim["day"]) and month < money.micros(lim["month"]) and mine < money.micros(lim["creator"]) and one < money.micros(lim["item"]) and _settled_since(p)
    if k == "script":
        rev = desk.latest(p["id"])
        return bool(decision(p["id"], "script", rev["n"])) or rev["n"] != d.get("revision")
    if k == "final":
        v = produce.current(p["id"])
        return bool(decision(p["id"], "final", v["version"])) or bool(db.setting(f"rerender:{p['id']}")) or desk.latest(p["id"])["n"] != v["revision"]
    return k == "paused"


def _settled_since(p: dict) -> bool:
    """After a budget stop, try again only when something changed: a new limit, a new day, or money released."""
    mark = db.enc([money.limits(p["creator_id"]), money.today_local(), db.val("SELECT COUNT(*) FROM reservations WHERE state='held'")])
    if db.setting(f"budget_mark:{p['id']}") == mark:
        return False
    db.set_setting(f"budget_mark:{p['id']}", mark)
    return True


def advance(pid: str) -> dict:
    """Runs one video until it finishes, fails or has to wait. The caller holds the engine lock."""
    g, cfg = graph(), {"configurable": {"thread_id": pid}, "recursion_limit": 60}
    st = g.get_state(cfg)
    try:
        if not st.created_at:
            arg = {"pid": pid, "rewrites": 0, "swaps": 0, "notes": []}
        elif st.interrupts:  # answer exactly the interrupt that is pending, by id
            arg = Command(resume={i.id: "go" for i in st.interrupts})
        elif st.next:
            arg = None  # stopped by a crash or an error: continue from the last finished step
        else:
            return _finish(pid)
        out = g.invoke(arg, cfg, durability="sync")
    except Exception as e:
        return _failed(pid, e)
    return prod(pid) if out.get("__interrupt__") else _finish(pid)


def _finish(pid: str) -> dict:
    db.update("productions", pid, status="done", stage="close", wait_kind=None, wait_detail=None)
    events.clear(f"prod:{pid}")
    return prod(pid)


def _failed(pid: str, e: Exception) -> dict:
    p = prod(pid)
    if p["status"] == "cancelled":
        return p
    said = "你否决了" in str(e)
    db.update("productions", pid, status="rejected" if said else "failed", error=config.redact(str(e))[:600])
    if not said:
        events.alert(f"prod:{pid}", f"《{p['title'] or pid}》停在“{STAGES.get(p['stage'], '开头')}”", level="error", detail=str(e), pid=pid)
        events.emit("system", f"流程停下：{str(e)[:160]}", level="error", status="failed", pid=pid, detail={"message": f"{type(e).__name__}: {e}"})
    return prod(pid)


def drive(limit: int = 20) -> list[dict] | None:
    """Moves every video that can move, one at a time. Returns the ones it touched, or None when another process is doing it."""
    out = []
    with engine_lock() as mine:
        if not mine:
            return None
        for _ in range(limit):
            p = next((p for p in db.q("SELECT * FROM productions WHERE status IN ('queued','running','waiting') AND origin='pipeline' ORDER BY created_at") if p["status"] != "waiting" or can_move(p)), None)
            if not p:
                break
            out.append(advance(p["id"]))
    return out


__all__ = ["advance", "drive", "engine_lock", "forget", "topics"]
