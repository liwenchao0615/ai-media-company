"""Bounded rework, errors, brand separation and role permissions."""
import pytest
import requests
from studio import config, db, desk, events, flow, llm, produce, render, service


# ------------------------------------------------------------------ bounded rework
def test_the_reviewer_can_send_it_back_only_so_often(quick, desk_):
    desk_.story["answers"]["reviewer"] = {**desk_.story["answers"]["reviewer"], "verdict": "revise", "issues": [{"scene": 2, "problem": "太绕", "fix": "说短一点"}]}
    pid = desk_.begin()
    p = desk_.run(pid)
    assert p["wait_kind"] == "script" and db.val("SELECT COUNT(*) FROM revisions") == 1 + config.company()["run"]["max_rewrites"]
    assert "太绕" in desk.latest(pid)["request"] and not db.q("SELECT 1 FROM renders")
    service.decide(pid, "script", "approve")  # taste can be overruled by a person
    assert desk_.run(pid)["wait_kind"] == "final"


def test_a_failed_fact_check_cannot_be_waved_through(quick, desk_):
    desk_.story["answers"]["writer"]["scenes"][3]["narration"] += "它能连续工作九万小时。"
    pid = desk_.begin()
    assert desk_.run(pid)["wait_kind"] == "script"
    with pytest.raises(service.Refused, match="没通过"):
        service.decide(pid, "script", "approve")
    assert not db.q("SELECT 1 FROM model_calls WHERE role='reviewer'")  # free checks run first, so no review was paid for


def test_a_topic_without_evidence_is_dropped_not_padded(quick, desk_):
    desk_.story["answers"]["researcher"] = {"enough": False, "reason": "只有一句传闻", "conflict": "", "claims": []}
    p = desk_.run(desk_.begin())
    assert p["status"] == "failed" and "只有一句传闻" in p["error"]
    assert db.one("SELECT 1 FROM alerts WHERE key=? AND closed_at IS NULL", f"prod:{p['id']}")


def test_a_quote_the_model_made_up_never_becomes_a_claim(quick, desk_):
    c = desk_.story["answers"]["researcher"]["claims"]
    c += [{"fact": "编的", "refs": ["9.9"]}, {"fact": "充电宝有 500 瓦时", "refs": ["1.2"]}]
    pid = desk_.begin()
    desk_.run(pid)
    assert db.val("SELECT COUNT(*) FROM claims WHERE production_id=?", pid) == 7


# ------------------------------------------------------------------ errors
def test_a_passing_glitch_is_retried(quick, desk_, monkeypatch):
    n, real = [], render.render

    def flaky(*a, **k):
        n.append(1)
        if len(n) == 1:
            raise requests.ConnectionError("blip")
        return real(*a, **k)
    monkeypatch.setattr(render, "render", flaky)
    assert desk_.run(desk_.begin())["wait_kind"] == "final" and len(n) == 2


def test_a_real_error_stops_with_an_alert_and_retry_continues_from_there(quick, desk_, monkeypatch):
    real = render.render
    monkeypatch.setattr(render, "render", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("磁盘满了")))
    pid = desk_.begin()
    p = desk_.run(pid)
    assert p["status"] == "failed" and "磁盘满了" in p["error"] and db.val("SELECT COUNT(*) FROM alerts WHERE closed_at IS NULL") == 1
    monkeypatch.setattr(render, "render", real)
    service.retry(pid)
    assert desk_.run(pid)["wait_kind"] == "final" and db.val("SELECT COUNT(*) FROM revisions") == 1 and db.val("SELECT COUNT(*) FROM alerts WHERE closed_at IS NULL") == 0


def test_a_bad_file_never_reaches_the_operator(quick, desk_, monkeypatch):
    def silent(*a, **k):
        r = render_ok(*a, **k)
        r["srt"].write_text("1\n00:00:00,000 --> 00:00:02,000\n别的字\n", encoding="utf-8")
        return r
    render_ok = render.render
    monkeypatch.setattr(render, "render", silent)
    p = desk_.run(desk_.begin())
    assert p["status"] == "failed" and "字幕和旁白文字不一致" in p["error"] and produce.current(p["id"])


# ------------------------------------------------------------------ brands
def test_each_creator_is_a_separate_brand(desk_):
    cs = config.creators()
    for k in ("name", "persona", "audience", "rules", "signature", "color", "theme", "voice"):
        assert len({str(c[k]) for c in cs}) == 3, k
    assert len({t["account"] for c in cs for t in c["targets"]}) == 3 and len({s["id"] for c in cs for s in c["sources"]}) == sum(len(c["sources"]) for c in cs)
    pid = desk_.begin()
    with pytest.raises(service.Refused, match="不属于"):
        service.start("sports", db.val("SELECT topic_id FROM productions WHERE id=?", pid))
    service.set_direction("sports", "多讲防守")
    service.tick(scheduled=False)
    prompt = llm.host_pending()[0]
    assert "多讲防守" not in prompt["prompt"] and "算点科技" in prompt["system"] and "最后一攻" not in prompt["system"]


def test_roles_only_have_their_own_tools(monkeypatch):
    from studio import roles
    r = roles.all_roles()
    model = [x for x in r.values() if x["kind"] == "model"]
    assert len(model) == 4 and len({x["instructions"] for x in model}) == 4 and all(x["handoff"] and x["duty"] for x in r.values() if x["kind"] != "human" and x["id"] != "system")
    for role, tool in (("writer", "fetch_web"), ("reviewer", "render"), ("writer", "upload"), ("researcher", "upload")):
        with events.acting(role), pytest.raises(events.NotAllowed):
            events.need(tool)