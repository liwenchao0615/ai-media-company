"""Slots in each creator's own time zone, once each."""
from datetime import date, datetime, timedelta, timezone

import pytest
from studio import config, db, schedule, service, topics


@pytest.fixture
def ny(monkeypatch):
    c = {**config.creator("technology"), "timezone": "America/New_York"}
    monkeypatch.setattr(config, "creators", lambda: [c])
    monkeypatch.setattr(config, "creator", lambda cid: c)
    return c


def test_local_time_follows_daylight_saving(ny):
    db.set_setting("schedule:technology", ["08:30"])
    at = lambda d: schedule.slots(ny, d)[0]["due_at"]
    assert at(date(2026, 1, 15)) == "2026-01-15T13:30:00Z" and at(date(2026, 7, 15)) == "2026-07-15T12:30:00Z"
    db.set_setting("schedule:technology", ["02:30"])
    assert at(date(2026, 3, 8)).startswith("2026-03-08T0")  # a time that does not exist that night still gives one slot
    assert len({s["key"] for s in schedule.slots(ny, date(2026, 11, 1))}) == 1


def test_early_due_and_missed(ny):
    db.set_setting("schedule:technology", ["12:00"])
    t = datetime(2026, 6, 10, 16, 0, tzinfo=timezone.utc)  # noon in New York
    assert not schedule.due(t - timedelta(hours=4)) and len(schedule.due(t - timedelta(hours=2))) == 1
    assert len(schedule.due(t + timedelta(hours=5))) == 1  # the PC was off: made up for
    assert not schedule.due(t + timedelta(hours=8)) and db.val("SELECT state FROM slots") == "missed"


def test_a_slot_opens_one_video_even_after_a_restart(monkeypatch):
    slot = {"key": "technology|2026-12-28|08:30", "creator_id": "technology", "due_at": db.now(), "local": "2026-12-28 08:30", "tz": "Asia/Shanghai"}
    assert service.start("technology", slot=slot)["id"] == service.start("technology", slot=slot)["id"]
    assert db.val("SELECT COUNT(*) FROM productions") == 1 == db.val("SELECT COUNT(*) FROM slots")


def test_the_daily_cap_and_the_switch(monkeypatch):
    base = {"creator_id": "technology", "due_at": db.now(), "tz": "Asia/Shanghai"}
    monkeypatch.setattr(schedule, "due", lambda now=None: [s for s in ({**base, "key": f"k{i}", "local": f"2026-12-28 0{i}:00"} for i in (1, 2)) if not db.one("SELECT 1 FROM slots WHERE key=?", s["key"])])
    monkeypatch.setattr(service, "collect", lambda *a: {})
    topics.add_manual("technology", "题目", "https://example.com/t")
    assert service.tick()["opened"] == []  # automatic start is off by default
    service.set_setting("auto", True)
    assert len(service.tick()["opened"]) == 1 and service.tick()["opened"] == []


def test_times_are_validated():
    service.set_schedule("sports", ["9:05", "21:30", "09:05"])
    assert db.setting("schedule:sports") == ["09:05", "21:30"]
    with pytest.raises(service.Refused):
        service.set_schedule("sports", ["25:00"])