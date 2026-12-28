"""Every test gets an empty data folder, no credentials, and no way out to the internet."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["PUBLISH_MODE"] = ""  # before config loads .env, so a real .env can never switch a test to live

from studio import config, db, demo, events, flow, llm, mock, produce, render, service  # noqa: E402

_connect = socket.socket.connect
_made: dict[str, bytes] = {}


class Offline(OSError):
    pass


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_DATA", str(tmp_path / "data"))
    for k in [*config.CREDENTIALS, "PUBLISH_MODE", "LLM_BASE_URL", "LLM_MODEL", "LOCAL_MODEL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "STUDIO_CONFIG", "HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"]:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NO_PROXY", "*")

    def connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise Offline(f"tests may not reach {address[0]}")
        return _connect(self, address)
    monkeypatch.setattr(socket.socket, "connect", connect)
    names = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **kw: names(host if host in ("localhost", "127.0.0.1", "::1") or host.replace(".", "").isdigit() else "93.184.216.34", *a, **kw))
    mock.reset()
    yield


def small_video(script, creator, credits, photos, out_dir, workers=None):
    """A real 1080x1920 H.264/AAC file with matching subtitles. The real renderer has its own test."""
    from studio import media
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [c for s in script["scenes"] for c in media.clauses(s["narration"])]
    sec, t, srt = 31.0, 0.0, []
    for i, c in enumerate(lines, 1):
        a, t = t, t + sec / len(lines) - .02
        srt.append(f"{i}\n{render._ts(a)} --> {render._ts(t)}\n{c}\n")
    (out_dir / "captions.srt").write_text("\n".join(srt), encoding="utf-8")
    if "mp4" not in _made:  # encoded once per test process, then copied
        f = Path(tempfile.mkdtemp()) / "t.mp4"
        subprocess.run([media.ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s=1080x1920:r=2:d={sec}", "-f", "lavfi", "-i", f"sine=f=300:r=48000:d={sec}", "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
                        "-crf", "45", "-af", "volume=2", "-c:a", "aac", "-b:a", "48k", str(f)], check=True)
        _made["mp4"] = f.read_bytes()
        shutil.rmtree(f.parent)
    (out_dir / "video.mp4").write_bytes(_made["mp4"])
    (out_dir / "cover.jpg").write_bytes(b"\xff\xd8 cover")
    return {"path": out_dir / "video.mp4", "srt": out_dir / "captions.srt", "thumb": out_dir / "cover.jpg", "duration": sec, "frames": 62}


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(render, "render", small_video)


class Desk:
    """Plays the assistant: answers writing tasks from the bundled example until the video stops for a person, a budget or an error."""

    def __init__(self):
        self.story = demo.story()

    def begin(self) -> str:
        return demo.begin(self.story)

    def run(self, pid: str, until=("final", "script", "budget", "paused"), rounds=14) -> dict:
        for _ in range(rounds):
            service.tick(scheduled=False)
            p = flow.prod(pid)
            if p["status"] != "waiting" or p["wait_kind"] in until:
                return p
            for t in llm.host_pending():
                llm.host_answer(t["id"], demo.reply(self.story, t), "test")
        return flow.prod(pid)

    def finish(self) -> str:
        pid = self.begin()
        p = self.run(pid)
        assert p["wait_kind"] == "final", (p["status"], p["error"], p["wait_detail"])
        service.decide(pid, "final", "approve")
        assert self.run(pid)["status"] == "done", flow.prod(pid)["error"]
        return pid


@pytest.fixture
def desk_():
    return Desk()


@pytest.fixture
def made(quick, desk_):
    """One finished video with its three rehearsals."""
    return desk_.finish()


@pytest.fixture
def production(tmp_path):
    """A finished production written straight into the database, for tests that do not need the workflow."""
    def make(pid="ams-20261228-test-0001", creator="technology", posts=None):
        d = config.data_dir() / "productions" / pid / "v1"
        d.mkdir(parents=True)
        (d / "video.mp4").write_bytes(os.urandom(300_000))
        (d / "cover.jpg").write_bytes(b"cover")
        s = demo.story()["answers"]["writer"]
        db.insert("productions", id=pid, creator_id=creator, status="done", stage="close", title=f"{s['title']} {pid}", version=1, created_at=db.now(), updated_at=db.now())
        db.insert("revisions", production_id=pid, n=1, script=s, verdict="pass", created_at=db.now())
        import hashlib
        db.insert("renders", production_id=pid, version=1, revision=1, folder=f"productions/{pid}/v1", sha256=hashlib.sha256((d / "video.mp4").read_bytes()).hexdigest(), duration=40, created_at=db.now(),
                  posts=posts or produce.captions({}, s, [], []), qc={"verdict": "pass", "checks": []})
        return db.one("SELECT * FROM productions WHERE id=?", pid)
    return make


@pytest.fixture
def live(monkeypatch):
    """Live mode pointed at the stand-in server: the real upload code, the real accounting, no real platform."""
    from studio import accounts, platforms
    monkeypatch.setenv("PUBLISH_MODE", "live")
    base = mock.base_url()
    for a in platforms.ADAPTERS.values():
        monkeypatch.setattr(a, "live_base", base)
    monkeypatch.setattr(platforms, "adapter", lambda job, **kw: platforms.ADAPTERS[job.d["platform"]](job, base, timeout=5, patience=.02))
    for p in ("youtube", "tiktok", "x"):
        monkeypatch.setattr(accounts, "token", lambda *a: "rehearsal-token")
    for c in config.creators():
        for t in c["targets"]:
            accounts.remember(f"account:{t['platform']}:{t['account']}", {"refresh_token": "r" * 20, "user_id": "me"})

    def approve(p, platform, visibility):
        r = service.approve_live(p["id"], platform, visibility)
        assert not r["blocked"], r["blocked"]
        return r["distribution"]["id"]
    return approve


__all__ = ["events"]