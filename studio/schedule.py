"""Publishing slots in each creator's own time zone. A slot has one key, so it is produced once even across restarts and clock changes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import config, db, events


def slots(c: dict, day) -> list[dict]:
    """The creator's slots on a local date. During a daylight-saving gap, zoneinfo moves a missing time forward."""
    z, out = ZoneInfo(c["timezone"]), []
    for hm in (db.setting(f"schedule:{c['id']}") or c["schedule"]):
        h, m = map(int, hm.split(":"))
        due = datetime(day.year, day.month, day.day, h, m, tzinfo=z)
        out.append({"key": f"{c['id']}|{day.isoformat()}|{hm}", "creator_id": c["id"], "due_at": db.iso(due), "local": f"{day.isoformat()} {hm}", "tz": c["timezone"]})
    return out


def upcoming(hours: int = 48, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    out = []
    for c in config.creators():
        d = now.astimezone(ZoneInfo(c["timezone"])).date()
        out += [s for k in range(-1, hours // 24 + 2) for s in slots(c, d + timedelta(days=k)) if now <= db.when(s["due_at"]) <= now + timedelta(hours=hours)]
    return sorted(out, key=lambda s: s["due_at"])


def due(now: datetime | None = None) -> list[dict]:
    """Slots that should be in production now. Ones missed for too long are written off, with a note, instead of piling up."""
    run, now, out = config.company()["run"], now or datetime.now(timezone.utc), []
    for c in config.creators():
        d = now.astimezone(ZoneInfo(c["timezone"])).date()
        for s in [s for k in (-1, 0, 1) for s in slots(c, d + timedelta(days=k))]:
            t = db.when(s["due_at"])
            if now < t - timedelta(hours=run["lead_hours"]) or db.one("SELECT 1 FROM slots WHERE key=?", s["key"]):
                continue
            late = now > t + timedelta(hours=run["grace_hours"])
            if late and (now - t) > timedelta(hours=24):
                continue
            if late:
                db.ex("INSERT OR IGNORE INTO slots(key,creator_id,due_at,local,tz,state,note) VALUES(?,?,?,?,?,'missed','电脑当时没开机，超过补做时限')", *(s[k] for k in ("key", "creator_id", "due_at", "local", "tz")))
                events.emit("system", f"错过档期 {s['local']}：{c['name']}", level="warning")
            else:
                out.append(s)
    return sorted(out, key=lambda s: s["due_at"])
