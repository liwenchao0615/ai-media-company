"""The real renderer and the real voice: the bundled example from an empty folder to three rehearsals. Takes about a minute."""
import re
import subprocess

import pytest
from studio import config, db, flow, media


def seconds(t: str) -> float:
    h, m, s = t.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def test_the_bundled_example_end_to_end(desk_):
    if media.tts_engine() != "kokoro":
        pytest.skip("needs the Kokoro voice files: python install.py")
    pid = desk_.finish()
    r = db.one("SELECT * FROM renders WHERE production_id=?", pid)
    d = config.data_dir() / r["folder"]
    qc = db.dec(r["qc"])
    assert qc["verdict"] == "pass", qc
    probe = subprocess.run([media.ffmpeg_exe(), "-hide_banner", "-i", str(d / "video.mp4")], capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    assert "1080x1920" in probe and "h264" in probe and "aac" in probe and 25 < r["duration"] < 100
    blocks = [b.split("\n", 2) for b in (d / "captions.srt").read_text(encoding="utf-8").strip().split("\n\n")]
    times = [tuple(map(seconds, b[1].split(" --> "))) for b in blocks]
    assert all(a < b for a, b in times) and all(x[1] <= y[0] + .02 for x, y in zip(times, times[1:])) and times[-1][1] <= r["duration"]
    plain = lambda s: re.sub(r"\W", "", s)
    assert plain("".join(b[2] for b in blocks)) == plain("".join(s["narration"] for s in desk_.story["answers"]["writer"]["scenes"]))
    assert (d / "cover.jpg").stat().st_size > 20_000 and flow.prod(pid)["status"] == "done"
    assert db.val("SELECT COUNT(*) FROM distributions WHERE state='rehearsed'") == 3 and db.val("SELECT COUNT(*) FROM ledger WHERE cash=1") == 0
