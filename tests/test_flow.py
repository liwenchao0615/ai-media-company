"""The LangGraph workflow: hand-offs, bounded rework, pauses, double clicks, retries."""
import sqlite3

import pytest
from langgraph.graph.state import CompiledStateGraph
from studio import config, db, desk, flow, service


def titles(pid, like="%"):
    return [e["title"] for e in db.q("SELECT title FROM events WHERE production_id=? AND title LIKE ? ORDER BY id", pid, like)]


def test_one_topic_goes_through_every_role(made):
    d = service.production(made)
    assert [r["verdict"] for r in d["revisions"]] == ["pass"] and len(d["claims"]) == 7 and d["renders"][0]["qc"]["verdict"] in ("pass", "warn")
    assert {x["platform"]: x["state"] for x in d["distributions"]} == dict.fromkeys(("youtube", "tiktok", "x"), "rehearsed")
    assert {"editor", "researcher", "writer", "reviewer", "producer", "publisher", "finance", "operator"} <= {e["role"] for e in d["events"]}
    how = {e["title"][:4]: e["how"] for e in d["events"]}
    assert how["逐镜审核"] == "model" and how["程序核查"] == "code" and how["通过"] == "human" and how["X：排练"] == "mock"  # each kind of work is labelled as what it is


def test_langgraph_really_holds_the_state(quick, desk_):
    pid = desk_.begin()
    desk_.run(pid)
    g = flow.graph()
    st = g.get_state({"configurable": {"thread_id": pid}})
    assert isinstance(g, CompiledStateGraph) and st.next == ("approve",) and st.interrupts[0].value["kind"] == "final"
    with sqlite3.connect(config.data_dir() / "workflow.db") as c:
        assert c.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id=?", (pid,)).fetchone()[0] >= 6
    seen = [s.next for s in g.get_state_history({"configurable": {"thread_id": pid}})]
    assert [n for n in ("select", "research", "write", "check", "produce", "approve") if (n,) in seen] == ["select", "research", "write", "check", "produce", "approve"]


def test_resuming_a_step_does_not_repeat_finished_work(quick, desk_):
    """LangGraph re-runs a step from its first line after a pause, so every step has to notice what is already done."""
    pid = desk_.finish()
    assert len(titles(pid, "交第%稿%")) == 1 and len(titles(pid, "配音和渲染%")) == 1 and len(titles(pid, "定题%")) == 1
    assert db.val("SELECT COUNT(*) FROM renders") == 1 and db.val("SELECT COUNT(*) FROM revisions") == 1


# ------------------------------------------------------------------ double clicks
def test_double_clicks_change_nothing(quick, desk_):
    assert service.start("sports", token="a")["id"] == service.start("sports", token="a")["id"]
    pid = desk_.begin()
    assert service.start("technology", db.val("SELECT topic_id FROM productions WHERE id=?", pid))["id"] == pid
    desk_.run(pid)
    for _ in range(2):
        service.decide(pid, "final", "approve", version=1)
    assert db.val("SELECT COUNT(*) FROM approvals WHERE production_id=?", pid) == 1
    desk_.run(pid)
    service.rehearse(pid)
    assert db.val("SELECT COUNT(*) FROM distributions") == 3 and db.val("SELECT MAX(attempts) FROM distributions") == 1


def test_only_one_process_moves_videos(quick, desk_):
    pid = desk_.begin()
    with flow.engine_lock() as mine:
        assert mine and service.tick(scheduled=False)["busy_elsewhere"] and flow.prod(pid)["status"] == "queued"
    assert not service.tick(scheduled=False)["busy_elsewhere"]


# ------------------------------------------------------------------ people
def test_pause_resume_cancel(quick, desk_):
    pid = desk_.begin()
    service.pause(pid)
    assert desk_.run(pid)["wait_kind"] == "paused" and not titles(pid, "%写稿%")
    service.resume(pid)
    assert desk_.run(pid)["wait_kind"] == "final"
    service.cancel(pid)
    service.tick(scheduled=False)
    assert flow.prod(pid)["status"] == "cancelled" and not db.q("SELECT 1 FROM distributions")


def test_sending_a_finished_cut_back_makes_a_new_version(quick, desk_):
    pid = desk_.begin()
    desk_.run(pid)
    with pytest.raises(service.Refused):
        service.decide(pid, "final", "revise", "")
    service.decide(pid, "final", "revise", "开头再快一点")
    assert desk_.run(pid)["wait_kind"] == "final"
    assert db.val("SELECT COUNT(*) FROM revisions") == 2 and flow.prod(pid)["version"] == 2 and "开头再快一点" in desk.latest(pid)["request"]
    with pytest.raises(service.Refused, match="已经更新"):
        service.decide(pid, "final", "approve", version=1)  # a page left open cannot approve a version it never showed


def test_reject_ends_it(quick, desk_):
    pid = desk_.begin()
    desk_.run(pid)
    service.decide(pid, "final", "reject", "不合适")
    assert desk_.run(pid)["status"] == "rejected" and not db.q("SELECT 1 FROM distributions")


def test_the_operator_can_rewrite_and_it_is_checked_again(quick, desk_):
    pid = desk_.begin()
    desk_.run(pid)
    s = db.dec(desk.latest(pid)["script"])
    s["scenes"][5]["narration"] = "说白了，毫安时像水杯的个数，瓦时才是水有多少。杯子大小不一样，数杯子没有意义。"
    service.edit_script(pid, s)
    assert desk_.run(pid)["wait_kind"] == "final" and flow.prod(pid)["version"] == 2
    s["scenes"][3]["narration"] += "它能用九万小时。"
    service.edit_script(pid, s)
    p = desk_.run(pid)
    assert p["wait_kind"] == "script" or p["version"] == 3 and "九万" not in desk.latest(pid)["script"]  # sent back, never rendered as written
