"""Suggestions need enough comparable videos, and are checked afterwards."""
import copy
from datetime import timedelta

import pytest
from studio import db, demo, growth, metrics, service


@pytest.fixture
def history(production):
    """Live posts, each with one snapshot 24 hours after publishing. `sums` = the script contains a calculation."""
    n = [0]

    def make(days_ago, views, sums=True, hours=24, completion=60, platform="youtube", basis="qualified_views"):
        n[0] += 1
        pid = production(f"ams-20261201-test-{n[0]:04}")["id"]
        s = copy.deepcopy(demo.story()["answers"]["writer"])
        s["derivations"] = s["derivations"] if sums else []
        db.ex("UPDATE revisions SET script=? WHERE production_id=?", db.enc(s), pid)
        at = db.when(db.ago(days=days_ago))
        d = db.insert("distributions", key=pid, production_id=pid, version=1, creator_id="technology", account="算点科技", platform=platform, mode="live", state="public", published_at=db.iso(at), created_at=db.iso(at), updated_at=db.iso(at))
        metrics.add(d, kind="measured", source="t", at=db.iso(at + timedelta(hours=hours)), completion=completion, **{basis: views})
    return make


def test_too_few_videos_gives_no_advice(history):
    for i in range(4):
        history(20 - i, 9000, True)
    r = growth.study("technology")
    assert r["decision"] is None and "样本不够" in r["message"] and not db.q("SELECT 1 FROM decisions")


def test_no_stable_difference_gives_no_advice(history):
    for i in range(12):
        history(20 - i, 1000 + 37 * (i * 7 % 12), bool(i % 2))
    assert growth.study("technology")["decision"] is None


def test_a_clear_difference_is_proposed_applied_and_checked(history):
    for i in range(12):
        history(30 - i, 9000 + i if i % 2 else 1000 + i, bool(i % 2))
    r = growth.study("technology")
    d = db.one("SELECT * FROM decisions WHERE id=?", r["decision"])
    b = db.dec(d["basis"])
    assert d["state"] == "proposed" and "有算式" in d["title"] and b["window_hours"] == 24 and b["samples"] == {"有算式": 6, "没有算式": 6}
    assert growth.study("technology")["decision"] == d["id"]  # asking twice does not pile up
    growth.apply(d["id"], True)
    assert "有算式" in service.creators()[0 if service.creators()[0]["id"] == "technology" else 1 if service.creators()[1]["id"] == "technology" else 2]["directions"][0]["text"]
    assert growth.verify() == []  # nothing newer to compare yet
    db.update("decisions", d["id"], applied_at=db.ago(days=10))
    for i in range(5):
        history(8 - i, 300)
    out = growth.verify()
    assert db.dec(out[0]["outcome"])["verdict"] == "变差" and not db.q("SELECT 1 FROM directions WHERE active=1")  # a change that hurt is withdrawn


def test_videos_are_compared_at_the_same_age(history):
    for i in range(12):
        history(30 - i, 9000 if i % 2 else 1000, bool(i % 2), hours=24 if i % 2 else 50)
    assert growth.rows("technology", "youtube", 24) and len(growth.rows("technology", "youtube", 24)) == 6 and growth.study("technology")["decision"] is None


def test_two_kinds_of_views_are_not_mixed(history):
    history(9, 100)
    history(8, 5000, basis="plays")
    assert {r["basis"] for r in growth.rows("technology", "youtube", 24)} == {"播放"}


def test_low_completion_blocks_a_views_only_win(history):
    for i in range(12):
        history(30 - i, 9000 + i if i % 2 else 1000 + i, bool(i % 2), completion=20 if i % 2 else 70)
    assert growth.study("technology")["decision"] is None