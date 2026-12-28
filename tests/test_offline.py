"""No internet: collection reports what failed, and everything after the evidence still works."""
import socket

import pytest
import requests
from studio import assets, db, flow, service, sources


def test_the_tests_themselves_cannot_reach_out():
    with pytest.raises(requests.ConnectionError):
        requests.get("https://example.com", timeout=3)
    with pytest.raises(OSError):
        socket.create_connection(("93.184.216.34", 80), timeout=2)


def test_collecting_offline_reports_every_source_and_does_not_crash(monkeypatch):
    from studio import events
    monkeypatch.setattr(events.time, "sleep", lambda s: None)
    r = service.collect()
    rep = db.setting("source_report")
    assert r["kept"] == 0 and rep and {x["status"] for x in rep} <= {"error", "no_key", "off", "ok"} and sum(x["status"] == "error" for x in rep) >= 5
    assert service.overview()["alerts"] is not None


def test_a_whole_video_without_internet(quick, desk_):
    """The writer asks for a photo. Offline there is none, so the scene falls back to graphics and the note says why."""
    desk_.story["answers"]["writer"]["scenes"][0]["image"] = {"query": "power bank", "must": "power"}
    pid = desk_.finish()
    a = db.q("SELECT * FROM assets WHERE production_id=? AND kind='image'", pid)
    assert flow.prod(pid)["status"] == "done" and a and a[0]["status"] == "missing" and a[0]["note"]
    assert not assets.problems(pid, 1)


def test_starting_without_topics_says_what_to_do(quick):
    pid = service.start("sports")["id"]
    service.tick(scheduled=False)
    p = flow.prod(pid)
    assert p["status"] == "failed" and "候选池" in p["error"]


def test_pages_that_cannot_be_read(monkeypatch):
    d = sources.fetch_page("https://example.com/story")
    assert not d["ok"] and d["error"]
    for bad in ("http://127.0.0.1/admin", "http://192.168.1.1/", "file:///etc/passwd", "http://user:pw@example.com/", "ftp://example.com"):
        assert not sources.public_url(bad), bad