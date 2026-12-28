"""Shortcut for every command: `python mc.py <command>`. Uses this project's own Python, so nothing needs activating."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

if not PY.exists():
    sys.exit("还没有安装。请先运行：python install.py")
args = sys.argv[1:] or ["--help"]
if args == ["help"]:
    args = ["--help"]
# -P: never load code from the folder the command happens to be run in.
cmd = [str(PY), str(ROOT / "run_tests.py"), *args[1:]] if args[:1] == ["test"] else [str(PY), "-P", "-m", "studio", *args]
try:
    sys.exit(subprocess.call(cmd, env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1"}))
except KeyboardInterrupt:
    sys.exit(0)
