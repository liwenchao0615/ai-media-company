"""Runs every test file at the same time, each in its own process and its own empty data folder.

  python run_tests.py              everything, including one real video (about a minute)
  python run_tests.py --fast       skips the real video
  python run_tests.py money flow   only these files
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIRST = ["test_video", "test_flow", "test_growth", "test_review", "test_server", "test_restart"]  # the slow ones start first


def run(f: Path) -> tuple[str, int, str, float]:
    t = time.time()
    r = subprocess.run([sys.executable, "-m", "pytest", str(f), "-q", "-p", "no:cacheprovider", "--tb=short", "-rs"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
    return f.stem, r.returncode, r.stdout + r.stderr, time.time() - t


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    want = [a for a in sys.argv[1:] if not a.startswith("-")]
    files = [f for f in sorted((ROOT / "tests").glob("test_*.py")) if (not want or any(w in f.stem for w in want)) and not ("--fast" in sys.argv and f.stem == "test_video")]
    if not files:
        print("没有找到对应的测试文件")
        return 2
    files.sort(key=lambda f: FIRST.index(f.stem) if f.stem in FIRST else 9)
    t, total, bad = time.time(), {}, []
    with ThreadPoolExecutor(max(2, min(8, (os.cpu_count() or 4) // 3))) as pool:
        for name, code, out, sec in pool.map(run, files):
            last = next((x for x in reversed(out.strip().splitlines()) if " in " in x), "没有结果")
            print(f"{'通过' if code == 0 else '失败'}  {name:<16} {last.strip('= ')}", flush=True)
            for n, k in re.findall(r"(\d+) (passed|failed|error|skipped)", last):
                total[k] = total.get(k, 0) + int(n)
            for x in re.findall(r"SKIPPED.*", out):
                print("      ", x)
            if code:
                bad.append((name, out))
    for name, out in bad:
        print(f"\n===== {name}\n{out[-6000:]}")
    print(f"\n合计：通过 {total.get('passed', 0)}，失败 {total.get('failed', 0) + total.get('error', 0)}，跳过 {total.get('skipped', 0)}，用时 {time.time() - t:.0f} 秒")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
