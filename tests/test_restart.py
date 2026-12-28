"""Kills the program in the middle of a step, starts it again, and checks that nothing is lost, bought or posted twice."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from studio import config, db, flow, mock, publish, service

CHILD = r'''
import os, sys
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
import conftest as t
from studio import desk, llm, platforms, produce, render, service, demo
render.render = t.small_video
def dies_after(mod, name):
    real = getattr(mod, name)
    def f(*a, **k):
        real(*a, **k)
        os._exit(9)
    setattr(mod, name, f)
where = sys.argv[1]
if where == "write": dies_after(desk, "add_revision")
if where == "render": dies_after(render, "render")
if where == "rendered": dies_after(produce, "make")
if where == "model": dies_after(llm, "call")
if where == "upload": dies_after(platforms.X, "submit")
d = t.Desk()
pid = d.begin(); print(pid, flush=True)
p = d.run(pid)
if p["wait_kind"] == "final":
    service.decide(pid, "final", "approve")
    d.run(pid)
'''


@pytest.mark.parametrize("where", ["model", "write", "render", "rendered", "upload"])
def test_killed_and_restarted(where, quick, desk_):
    root = str(Path(__file__).resolve().parent.parent)
    r = subprocess.run([sys.executable, "-c", CHILD.replace("ROOT", repr(root)), where], capture_output=True, text=True, encoding="utf-8", timeout=100, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 9, r.stderr[-1500:]
    pid = r.stdout.split()[0]
    assert flow.prod(pid)["status"] == "running"  # it died with work in hand
    flow._open.clear()
    with flow.engine_lock() as mine:  # the dead process no longer holds the lock
        assert mine
        publish.recover()
    p = desk_.run(pid)
    if p["wait_kind"] == "final":
        service.decide(pid, "final", "approve")
        p = desk_.run(pid)
    assert p["status"] == "done", p["error"]
    one = lambda sql: db.val(sql, pid)
    assert one("SELECT COUNT(*) FROM revisions WHERE production_id=?") == 1
    assert one("SELECT COUNT(*) FROM renders WHERE production_id=?") == 1 and len(list((config.data_dir() / "productions" / pid).iterdir())) == 1
    assert one("SELECT COUNT(*) FROM approvals WHERE production_id=?") == 1
    ds = db.q("SELECT * FROM distributions WHERE production_id=?", pid)
    assert len(ds) == 3 and {d["state"] for d in ds} == {"rehearsed"}
    assert mock.posts and db.val("SELECT COUNT(*) FROM ledger WHERE cash=1") == 0