"""Install in the project directory only. Windows x64 CPython 3.12."""

from pathlib import Path
import sys, os, subprocess, platform, venv

base = Path(__file__).resolve().parent
env = base / ".venv"
py = env / "Scripts" / "python.exe"


def main():
    os.chdir(base)
    if (
        platform.system() != "Windows"
        or sys.version_info[:2] != (3, 12)
        or sys.maxsize < 2**32
    ):
        raise SystemExit("Install 64-bit CPython 3.12 on Windows, then try again.")
    if not py.is_file():
        venv.create(env, with_pip=True, system_site_packages=False)

    def run(*args):
        subprocess.run([str(py), *args], check=True)

    run(
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--require-hashes",
        "--only-binary=:all:",
        "-r",
        "requirements.lock",
    )
    run("-m", "pip", "check")
    run("selftest.py")
    if "--model" in sys.argv:
        run("setup_model.py")
    if "--open" in sys.argv:
        run("studio.py", "--open")


if __name__ == "__main__":
    main()
