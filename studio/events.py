"""Activity log, role permissions, alerts and bounded retries.

`how` says what kind of work a row records, so nothing deterministic is ever passed off as a model's judgement:
  model  a model inference      code  ordinary code      human  the operator
  mock   a local stand-in for a platform                 live   a real platform answered
"""
from __future__ import annotations

import contextvars
import os
import random
import time
from contextlib import contextmanager

from . import config, db

run_id: contextvars.ContextVar = contextvars.ContextVar("run_id", default=None)
actor: contextvars.ContextVar[str] = contextvars.ContextVar("actor", default=os.environ.get("STUDIO_ACTOR") or "你")  # who is pressing the buttons
role_now: contextvars.ContextVar = contextvars.ContextVar("role_now", default=None)


class Waiting(RuntimeError):
    """A normal pause (for the operator, the assistant or the budget), not a failure."""

    def __init__(self, kind: str, message: str, **detail):
        super().__init__(message)
        self.kind, self.detail = kind, {"message": message, **detail}


class Fatal(RuntimeError):
    """Retrying cannot help: bad credentials, a refusal, a policy problem."""


class NotAllowed(Fatal):
    pass


def emit(role: str, title: str, *, to: str | None = None, how: str = "code", level: str = "info", detail=None,
         pid: str | None = None, status: str = "done", ms: int | None = None) -> int:
    detail = config.scrub(detail)
    if isinstance(detail, dict) and "message" in detail:
        detail["message"] = str(detail["message"])[:1500]
    return db.insert("events", ts=db.now(), run_id=run_id.get(), production_id=pid, role=role, to_role=to, how=how, level=level,
                     title=config.redact(title)[:300], detail=detail, status=status, ms=ms)


@contextmanager
def acting(role: str):
    """Code inside runs with this role's permissions."""
    tok = role_now.set(role)
    try:
        yield
    finally:
        role_now.reset(tok)


def need(tool: str) -> None:
    """Stops a role from using a tool it was not given. Code running outside any role (CLI, tests) is not restricted."""
    from . import roles
    r = role_now.get()
    if r and tool not in roles.get(r)["tools"]:
        emit(r, f"越权被拦截：{roles.get(r)['name']}没有“{tool}”权限", level="error", status="failed")
        raise NotAllowed(f"{roles.get(r)['name']}没有使用 {tool} 的权限")


@contextmanager
def task(role: str, title: str, *, pid: str | None = None, how: str = "code"):
    """Logs a running task and closes it as done, waiting or failed, with its duration."""
    t0, out = time.perf_counter(), {}
    eid = emit(role, title, pid=pid, how=how, status="running")
    ms = lambda: int((time.perf_counter() - t0) * 1000)
    try:
        with acting(role):
            yield out
    except Waiting as e:
        db.update("events", eid, status="waiting", detail=config.scrub(e.detail), ms=ms())
        raise
    except BaseException as e:
        if type(e).__name__ in ("GraphInterrupt", "GraphBubbleUp"):
            db.update("events", eid, status="waiting", ms=ms())
        else:
            db.update("events", eid, status="failed", level="error", detail={"message": config.redact(f"{type(e).__name__}: {e}")[:1500]}, ms=ms())
        raise
    db.update("events", eid, status="done", how=out.pop("_how", how), detail=config.scrub(out) or None, ms=ms())


def retry(fn, *, role: str, what: str, tries: int = 3, base: float = 1.0, pid: str | None = None):
    """Exponential backoff with jitter. Pauses and fatal errors pass straight through."""
    for i in range(1, tries + 1):
        try:
            return fn()
        except (Waiting, Fatal):
            raise
        except Exception as e:
            if i == tries:
                raise
            delay = base * 2 ** (i - 1) * random.uniform(.8, 1.2)
            emit(role, f"{what}第 {i} 次失败，{delay:.1f} 秒后重试", level="warning", status="retry", pid=pid,
                 detail={"message": f"{type(e).__name__}: {e}"})
            time.sleep(delay)


def alert(key: str, title: str, *, level: str = "warning", detail: str = "", pid: str | None = None) -> None:
    """One open alert per key. Raising it again refreshes it instead of piling up."""
    db.ex("INSERT INTO alerts(key,ts,level,title,detail,production_id) VALUES(?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
          "ts=excluded.ts, level=excluded.level, title=excluded.title, detail=excluded.detail, closed_at=NULL",
          key, db.now(), level, title, config.redact(detail)[:1000], pid)


def clear(key: str) -> None:
    db.ex("UPDATE alerts SET closed_at=? WHERE key=? AND closed_at IS NULL", db.now(), key)
