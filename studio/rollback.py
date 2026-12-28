"""Backup and restore.

A restore rolls back our own work. It must not forget what already happened outside this computer: a video that was really uploaded
could be uploaded twice, and money that was really spent would vanish from the books. Those records are carried over.
"""
from __future__ import annotations

import shutil
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from . import db, events, flow

OUTSIDE = ("uploading", "uploaded", "draft", "private", "public", "unknown")


def backup(label: str = "manual") -> Path:
    # Opened directly: this must also work when the database is newer than the program.
    with closing(sqlite3.connect(db.path(), timeout=30)) as c:
        return db.backup(c, label)


def _check(src: Path) -> None:
    if not src.is_file():
        raise FileNotFoundError(f"找不到 {src}")
    with closing(sqlite3.connect(f"file:{src.resolve().as_posix()}?mode=ro", uri=True)) as c:
        try:
            good = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and c.execute("SELECT 1 FROM sqlite_master WHERE name='productions'").fetchone()
            version = c.execute("PRAGMA user_version").fetchone()[0]
        except sqlite3.DatabaseError:
            good = False
    if not good:
        raise ValueError("这个文件不是完整的备份")
    if version > db.migrations()[-1][0]:
        raise ValueError("这个备份来自更新的版本，当前程序打不开它")


def restore(src: Path) -> dict:
    src = Path(src)
    _check(src)
    with flow.engine_lock() as mine:
        if not mine:
            raise ValueError("看板正在运行，请先关掉再还原")
        kept = backup("before-restore")
        with closing(sqlite3.connect(src)) as a, closing(sqlite3.connect(db.path(), timeout=30)) as b:
            a.backup(b)  # replaces the content through SQLite, so no half-written file and no stale WAL
        db.reopen()
        carried = _carry(kept)
        flow.realign()
    events.emit("operator", f"还原了数据库：{src.name}", how="human", level="warning", detail={"previous": str(kept), **carried})
    return {"restored": str(src), "previous": str(kept), **carried}


def _rows(c, table: str) -> list[dict]:
    return [dict(r) for r in c.execute(f"SELECT * FROM {table} ORDER BY id")]


def _carry(kept: Path) -> dict:
    out = {"uploads": 0, "payments": 0, "orphans": 0}
    with closing(sqlite3.connect(kept)) as old, db.tx() as c:
        old.row_factory = sqlite3.Row
        known = {r["id"] for r in c.execute("SELECT id FROM productions")}
        for d in _rows(old, "distributions"):
            if d["mode"] != "live" or d["state"] not in OUTSIDE:
                continue
            if d["production_id"] not in known:  # the video itself is not in the backup, so it cannot be uploaded again from here
                out["orphans"] += 1
                continue
            was, state = d.pop("id"), "unknown" if d["state"] == "uploading" else d["state"]
            here = c.execute("SELECT id, state, external_id FROM distributions WHERE key=?", (d["key"],)).fetchone()
            if not here:
                now = db.insert("distributions", c, **{**d, "state": state})
            else:
                now = here["id"]
                c.execute("UPDATE distributions SET state=?, external_id=?, url=?, error=?, attempts=?, published_at=?, updated_at=? WHERE id=?",
                          (state, d["external_id"], d["url"], d["error"], d["attempts"], d["published_at"], d["updated_at"], now))
            out["uploads"] += not here or here["state"] != state
            for table, same in (("receipts", ("attempt", "stage", "ts")), ("metric_snapshots", ("collected_at", "kind", "source"))):
                have = {tuple(r[k] for k in same) for r in c.execute(f"SELECT * FROM {table} WHERE distribution_id=?", (now,))}
                for r in old.execute(f"SELECT * FROM {table} WHERE distribution_id=? ORDER BY id", (was,)).fetchall():
                    if tuple(r[k] for k in same) not in have:
                        db.insert(table, c, **{**{k: r[k] for k in r.keys() if k != "id"}, "distribution_id": now})
        # Money that left the account, and calls whose bill is still open. Compared by content because ids can repeat after a restore.
        for table, where, skip in (("ledger", "cash=1", ("id", "reservation_id", "distribution_id")), ("reservations", "state='held'", ("id",))):
            face = lambda r: tuple(r[k] for k in r.keys() if k not in skip)
            have = Counter(face(r) for r in c.execute(f"SELECT * FROM {table}"))
            for r in old.execute(f"SELECT * FROM {table} WHERE {where} ORDER BY id").fetchall():
                if have[face(r)]:
                    have[face(r)] -= 1
                    continue
                db.insert(table, c, **{k: r[k] for k in r.keys() if k not in skip})
                out["payments"] += 1
    return out
