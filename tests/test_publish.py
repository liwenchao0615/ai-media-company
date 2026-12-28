"""Distribution against the local stand-in: receipts, lost answers, double clicks, expired sign-in. Nothing leaves this PC."""
import threading

import pytest
from studio import db, events, mock, money, platforms, publish, service


def rows(pid):
    return {d["platform"]: d for d in db.q("SELECT * FROM distributions WHERE production_id=?", pid)}


def test_rehearsal_reaches_all_three_and_can_be_repeated(production):
    p = production()
    for _ in range(2):
        r = {d["platform"]: d for d in service.rehearse(p["id"])}
    assert {d["state"] for d in r.values()} == {"rehearsed"} and len(rows(p["id"])) == 3
    assert (r["youtube"]["visibility"], r["tiktok"]["visibility"]) == ("private", "draft")
    assert len(mock.uploads) == 3 and len(mock.posts) == 1 and all(u["got"] == u["size"] for u in mock.uploads.values())
    assert all(d["url"] is None and d["attempts"] == 1 for d in r.values())  # a rehearsal never claims a public link
    yt = next(u for u in mock.uploads.values() if u["platform"] == "youtube")["meta"]
    assert yt["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}


def test_a_new_version_is_a_new_post_and_the_same_version_is_not(production):
    p = production()
    a = publish.plan(p, "rehearsal")
    assert [d["id"] for d in publish.plan(p, "rehearsal")] == [d["id"] for d in a]
    db.insert("renders", production_id=p["id"], version=2, revision=1, folder=f"productions/{p['id']}/v1", sha256="f" * 64, duration=40, created_at=db.now(), posts={}, qc={})
    assert not {d["id"] for d in publish.plan(p, "rehearsal")} & {d["id"] for d in a}


def test_two_clicks_at_once_upload_once(production):
    d = publish.plan(production(), "rehearsal", "youtube")[0]
    gate = threading.Barrier(6)

    def go():
        gate.wait()
        publish.submit(d["id"])
    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(mock.uploads) == 1 and db.val("SELECT attempts FROM distributions WHERE id=?", d["id"]) == 1


# ------------------------------------------------------------------ gates before anything real
def test_live_needs_the_switch_the_approval_and_the_account(production, monkeypatch):
    p = production()
    r = service.approve_live(p["id"], "youtube", "private")
    assert "PUBLISH_MODE" in r["blocked"]
    with pytest.raises(service.Refused):
        service.go_live(r["distribution"]["id"])
    monkeypatch.setenv("PUBLISH_MODE", "live")
    assert "还没有授权" in publish.allowed(r["distribution"])
    other = publish.plan(p, "live", "tiktok", "SELF_ONLY")[0]
    assert "批准" in publish.allowed(other)
    with pytest.raises(events.Fatal):
        publish.submit(other["id"])
    assert not mock.uploads and not db.q("SELECT 1 FROM receipts")


def test_approval_covers_one_visibility_only(production, live):
    p = production()
    live(p, "youtube", "private")
    d = publish.plan(p, "live", "youtube", "private")[0]
    db.update("distributions", d["id"], visibility="public")
    assert "批准" in publish.allowed(db.one("SELECT * FROM distributions WHERE id=?", d["id"]))


# ------------------------------------------------------------------ YouTube
def test_youtube_refused_before_upload_is_safe_to_retry(production, live):
    did = live(production(), "youtube", "private")
    mock.faults.append({"path": "POST /upload/youtube", "do": "status", "code": 503})
    assert service.go_live(did)["state"] == "failed"
    d = service.go_live(did)
    assert (d["state"], d["attempts"], d["error"]) == ("private", 2, None) and len(mock.uploads) == 1


def test_youtube_lost_answer_is_settled_by_asking(production, live):
    did = live(production(), "youtube", "private")
    mock.faults.append({"path": "PUT /put/", "do": "swallow"})
    assert service.go_live(did)["state"] == "private" and len(mock.uploads) == 1


def test_youtube_unknown_is_never_uploaded_again(production, live):
    did = live(production(), "youtube", "private")
    mock.faults += [{"path": "PUT /put/", "do": "swallow"}] * 2
    assert service.go_live(did)["state"] == "unknown"
    assert db.one("SELECT level FROM alerts WHERE key=?", f"dist:{did}")["level"] == "error"
    assert publish.submit(did)["state"] == "unknown" and len(mock.uploads) == 1  # pressing again does nothing
    d = publish.reconcile(did)
    assert d["state"] == "private" and d["external_id"] in mock.uploads and len(mock.uploads) == 1
    assert not db.one("SELECT 1 FROM alerts WHERE key=? AND closed_at IS NULL", f"dist:{did}")


def test_youtube_reconcile_without_a_session_searches_the_channel(production, live):
    p = production()
    did = live(p, "youtube", "private")
    service.go_live(did)
    db.update("distributions", did, state="unknown", external_id=None)
    d = publish.reconcile(did)
    assert d["state"] == "private" and db.one("SELECT 1 FROM receipts WHERE distribution_id=? AND stage='对账找到视频'", did)
    mock.uploads.clear()
    db.update("distributions", did, state="unknown")
    assert publish.reconcile(did)["state"] == "failed"  # nothing there: safe to retry


def test_expired_sign_in_stops_with_a_clear_message(production, live):
    did = live(production(), "youtube", "private")
    mock.faults.append({"path": "POST /upload/youtube", "do": "status", "code": 401})
    d = service.go_live(did)
    assert d["state"] == "failed" and "重新授权" in d["error"]


# ------------------------------------------------------------------ TikTok
def test_tiktok_lost_answer_then_reconcile(production, live):
    did = live(production(), "tiktok", "draft")
    mock.faults.append({"path": "PUT /put/", "do": "swallow"})
    assert service.go_live(did)["state"] == "unknown"
    assert publish.reconcile(did)["state"] == "draft" and len(mock.uploads) == 1


def test_tiktok_only_offers_what_the_account_allows(production, live):
    did = live(production(), "tiktok", "PUBLIC_TO_EVERYONE")
    d = service.go_live(did)
    assert d["state"] == "failed" and "SELF_ONLY" in d["error"] and not mock.uploads


# ------------------------------------------------------------------ X, where creating a post costs money
FEE = lambda: money.convert(money.micros(platforms.X.CREATE_USD), "USD")


def test_x_is_billed_once(production, live):
    p = production()
    did = live(p, "x", "public")
    d = service.go_live(did)
    assert d["state"] == "public" and d["url"].startswith("https://x.com/") and money.spent(cash=True) == FEE()
    assert publish.submit(did)["id"] == did and len(mock.posts) == 1


def test_x_lost_answer_holds_the_money_and_is_billed_once_after_reconciling(production, live):
    did = live(production(), "x", "public")
    mock.faults.append({"path": "POST /2/tweets", "do": "swallow"})
    assert service.go_live(did)["state"] == "unknown" and money.budget_state()["held"] > 0 and money.spent(cash=True) == 0
    assert publish.reconcile(did)["state"] == "public" and len(mock.posts) == 1
    assert db.val("SELECT COUNT(*) FROM ledger WHERE item='发布帖子'") == 1 and money.budget_state()["held"] == 0


def test_a_receipt_that_comes_too_late_is_unknown_not_failed(production, live, monkeypatch):
    monkeypatch.setattr(platforms, "adapter", lambda job, **kw: platforms.X(job, mock.base_url(), timeout=.5, patience=.02))
    did = live(production(), "x", "public")
    mock.faults.append({"path": "POST /2/tweets", "do": "hang", "seconds": 1.5})
    assert service.go_live(did)["state"] == "unknown" and len(mock.posts) == 1
    assert publish.reconcile(did)["state"] == "public" and len(mock.posts) == 1


def test_x_absence_is_not_proof_so_a_person_decides(production, live):
    did = live(production(), "x", "public")
    mock.faults.append({"path": "POST /2/tweets", "do": "status", "code": 503})
    assert service.go_live(did)["state"] == "unknown"
    assert publish.reconcile(did)["state"] == "unknown"
    with pytest.raises(ValueError):
        publish.resolve(did, True, "not a link")
    assert publish.resolve(did, False)["state"] == "failed" and money.budget_state()["held"] == 0
    assert service.go_live(did)["state"] == "public" and len(mock.posts) == 1


def test_x_does_not_post_when_the_budget_is_gone(production, live):
    did = live(production(), "x", "public")
    service.set_budget(daily=0)
    d = service.go_live(did)
    assert d["state"] == "failed" and "预算" in d["error"] and not mock.posts
    service.set_budget(daily=5)
    assert service.go_live(did)["state"] == "public"


# ------------------------------------------------------------------ crashes and manual posting
def test_after_a_crash_real_uploads_become_unknown_and_rehearsals_restart(production, live):
    p = production()
    did = live(p, "youtube", "private")
    reh = publish.plan(p, "rehearsal", "youtube")[0]["id"]
    db.ex("UPDATE distributions SET state='uploading'")
    assert publish.recover() == 1
    assert [db.val("SELECT state FROM distributions WHERE id=?", i) for i in (did, reh)] == ["unknown", "queued"]


def test_publishing_by_hand_is_recorded_once(production):
    p = production()
    a, b = (publish.manual(p["id"], "tiktok", "https://www.tiktok.com/@a/video/1") for _ in range(2))
    assert a["id"] == b["id"] and a["state"] == "public"