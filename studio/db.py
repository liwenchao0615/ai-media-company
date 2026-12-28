"""SQLite storage with numbered migrations. One file, no server to install."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
_ready: set[str] = set()
_lock = threading.Lock()


def now() -> str:
    return iso(datetime.now(timezone.utc))


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def when(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def ago(**kw) -> str:
    return iso(datetime.now(timezone.utc) - timedelta(**kw))


def path() -> Path:
    return config.data_dir() / "studio.db"


def migrations() -> list[tuple[int, Path]]:
    return sorted((int(re.match(r"\d+", p.name)[0]), p) for p in MIGRATIONS.glob("*.sql"))


def migrate(c: sqlite3.Connection, upto: int | None = None) -> list[int]:
    """Applies missing migrations, each in one transaction. An existing database is copied first, so it can be rolled back."""
    have = c.execute("PRAGMA user_version").fetchone()[0]
    todo = [(n, p) for n, p in migrations() if n > have and (upto is None or n <= upto)]
    newest = migrations()[-1][0]
    if have > newest:
        raise RuntimeError(f"数据库版本是 {have}，比这个程序（{newest}）新。请升级程序，或用 mc.py restore 还原旧备份")
    if todo and have:
        backup(c, f"before-v{todo[-1][0]}")
    for n, p in todo:
        c.executescript(f"BEGIN IMMEDIATE;\n{p.read_text(encoding='utf-8')}\nPRAGMA user_version={n};\nCOMMIT;")
    return [n for n, _ in todo]


def backup(c: sqlite3.Connection, label: str) -> Path:
    d = config.data_dir() / "backups"
    d.mkdir(exist_ok=True)
    stem, n = f"studio-{datetime.now():%Y%m%d-%H%M%S}-{label}", 1
    out = d / f"{stem}.db"
    while out.exists():  # two backups in one second must not overwrite each other
        n += 1
        out = d / f"{stem}-{n}.db"
    with closing(sqlite3.connect(out)) as dst:
        c.backup(dst)
    return out


def reopen() -> None:
    """Forget that this database was checked, so an older restored file is upgraded on the next use."""
    with _lock:
        _ready.discard(str(path()))


def connect() -> sqlite3.Connection:
    p = str(path())
    c = sqlite3.connect(p, timeout=30)
    c.row_factory = sqlite3.Row
    if p not in _ready:
        with _lock:
            if p not in _ready:
                c.execute("PRAGMA journal_mode=WAL")
                migrate(c)
                _ready.add(p)
    return c


@contextmanager
def tx():
    """One write transaction. IMMEDIATE takes the write lock first, so a check followed by an insert cannot race."""
    with closing(connect()) as c:
        c.isolation_level = None
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise


def q(sql: str, *args) -> list[dict]:
    with closing(connect()) as c:
        return [dict(r) for r in c.execute(sql, args)]


def one(sql: str, *args) -> dict | None:
    rows = q(sql, *args)
    return rows[0] if rows else None


def val(sql: str, *args):
    r = one(sql, *args)
    return next(iter(r.values())) if r else None


def ex(sql: str, *args) -> int:
    """Runs a write. Returns the number of changed rows."""
    with closing(connect()) as c:
        cur = c.execute(sql, args)
        c.commit()
        return cur.rowcount


def insert(table: str, c: sqlite3.Connection | None = None, **kw) -> int:
    sql = f"INSERT INTO {table}({','.join(kw)}) VALUES({','.join('?' * len(kw))})"
    args = [enc(v) for v in kw.values()]
    if c is not None:
        return c.execute(sql, args).lastrowid
    with closing(connect()) as k:
        rid = k.execute(sql, args).lastrowid
        k.commit()
        return rid


def update(table: str, rid, **kw) -> int:
    if table in ("productions", "distributions"):
        kw.setdefault("updated_at", now())
    return ex(f"UPDATE {table} SET {','.join(k + '=?' for k in kw)} WHERE id=?", *map(enc, kw.values()), rid)


def enc(v):
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v


def dec(v, default=None):
    if v in (None, ""):
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def setting(key: str, default=None):
    r = one("SELECT value FROM settings WHERE key=?", key)
    return dec(r["value"], default) if r else default


def set_setting(key: str, value) -> None:
    ex("INSERT INTO settings(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
       key, json.dumps(value, ensure_ascii=False), now())
