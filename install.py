"""One-step installer. Needs only 64-bit Python 3.12 to 3.15; everything it adds stays inside this folder.

python install.py                 install or repair
python install.py --as-skill      copy into ~/.claude/skills and install there
python install.py --mirror        use the Tsinghua PyPI mirror (faster in mainland China)
python install.py --model-file F  use a voice model archive you already downloaded
python install.py --no-voice      skip the voice model (Windows falls back to its built-in voice)
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "ai-media-studio"
MODEL = "kokoro-int8-multi-lang-v1_1"
MODEL_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{MODEL}.tar.bz2"
# The publisher replaced this file on 2026-12-26 (newer model and Chinese lexicon). Both were compared file by file and tested here.
MODEL_SHA256 = ("6ea79a9e7384721688b715d0fd4075a057559ca98e82b17760ead993918c777c",
                "259c9c8bc906d6078e4e0570421885dabb68b539c2f970fcbb890a58eeaf3e9c")
MODEL_API = "https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/tags/tts-models"
FONT_URL = ("https://raw.githubusercontent.com/notofonts/noto-cjk/165c01b46ea533872e002e0785ff17e44f6d97d8/"
            "Sans/Variable/TTF/Subset/NotoSansSC-VF.ttf")
FONT_BLOB_SHA1 = "5371a543be5fc670c7cdee9760c03554ee3e9b8e"  # git blob id at that commit
MIRROR = "https://pypi.tuna.tsinghua.edu.cn/simple"
SKIP = {".venv", "data", "data-demo", "models", "dist", "assets", ".env", ".git", ".claude", ".pytest_cache", "__pycache__"}


def package_files(root=ROOT):
    """Everything that belongs to the product: no credentials, no personal data, no downloads."""
    return sorted(p for p in root.rglob("*") if p.is_file() and not SKIP & set(p.relative_to(root).parts) and p.suffix != ".pyc")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def published_digest():
    """What the publisher says the voice file should be today, or None. Only used to explain a mismatch, or when the user accepts an update."""
    def ask(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "python-urllib"}), timeout=30) as r:
            return json.load(r)
    try:
        assets = ask(MODEL_API)["assets_url"]
        for page in range(1, 12):
            found = ask(f"{assets}?per_page=100&page={page}")
            for a in found:
                if a["name"] == f"{MODEL}.tar.bz2":
                    return (a.get("digest") or "").removeprefix("sha256:") or None
            if len(found) < 100:
                break
    except (OSError, ValueError, KeyError):
        pass
    return None


def check_voice(got, accept):
    """Unknown content is refused. A file the publisher itself has replaced is used only if the user says so."""
    if got in MODEL_SHA256:
        return
    if got != published_digest():
        raise RuntimeError("语音模型校验没有通过，可能是下载不完整。请再运行一次安装")
    if not accept:
        raise RuntimeError("语音模型的发布者更换了文件，和这个版本测试过的不一样。\n"
                           "想用新文件：python install.py --accept-new-voice\n先不装语音：python install.py --no-voice")
    print("  注意：正在使用发布者更换过的语音模型，它没有和这个版本一起测试过")


def git_blob(path):
    data = Path(path).read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def download(url, dest, label, check):
    """Downloads next to the target and moves it into place only after `check` accepts it."""
    part = Path(str(dest) + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:
            total, got, shown = int(r.headers.get("Content-Length") or 0), 0, -1
            for b in iter(lambda: r.read(1 << 18), b""):
                f.write(b)
                got += len(b)
                pct = got * 10 // total if total else 0
                if pct != shown:
                    shown = pct
                    print(f"  {label} {got / 1e6:.0f} / {total / 1e6:.0f} MB", flush=True)
        check(part)
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)


def venv_python(root):
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def install_packages(mirror):
    py = venv_python(ROOT)
    if not py.exists():
        subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], check=True)
    cmd = [str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", "--require-hashes", "--only-binary", ":all:", "-r", str(ROOT / "requirements.lock")]
    subprocess.run(cmd + (["-i", MIRROR] if mirror else []), check=True)


def install_voice(model_file, accept=False):
    home = ROOT / "models"
    if (home / MODEL / "model.int8.onnx").exists():
        return "已经装好"
    archive = Path(model_file).resolve() if model_file else home / f"{MODEL}.tar.bz2"
    if not archive.exists():
        if model_file:
            raise RuntimeError(f"找不到文件：{archive}")
        download(MODEL_URL, archive, "语音模型", lambda f: check_voice(sha256(f), accept))
    else:
        check_voice(sha256(archive), accept)
    tmp = home / "unpacking"  # unpack aside, so an interrupted install is never mistaken for a finished one
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with tarfile.open(archive) as t:
        t.extractall(tmp, filter="data")
    shutil.rmtree(home / MODEL, ignore_errors=True)
    (tmp / MODEL).rename(home / MODEL)
    shutil.rmtree(tmp, ignore_errors=True)
    if not model_file:
        archive.unlink()
    return "已安装"


def install_font():
    code = "import sys; sys.path.insert(0, sys.argv[1]); from studio import render; render.font_path()"
    if subprocess.run([str(venv_python(ROOT)), "-c", code, str(ROOT)], capture_output=True).returncode == 0:
        return "系统已有 Noto Sans SC"
    def check(f):
        if git_blob(f) != FONT_BLOB_SHA1:
            raise RuntimeError("字体校验没有通过，可能是下载不完整。请再运行一次安装")
    download(FONT_URL, ROOT / "assets" / "NotoSansSC-VF.ttf", "中文字体", check)
    return "已下载 Noto Sans SC"


def copy_as_skill(options):
    """Copies the program into the personal skills folder. Existing settings, credentials and videos there are kept."""
    dest = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "skills" / NAME
    if dest.resolve() == ROOT:
        return None
    for src in package_files():
        out = dest / src.relative_to(ROOT)
        if out.exists() and out.parent.name == "config":
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out)
    ours, theirs = ROOT / "models" / MODEL, dest / "models" / MODEL
    if (ours / "model.int8.onnx").exists() and not theirs.exists():
        shutil.copytree(ours, theirs)
    print(f"程序已复制到 {dest}\n", flush=True)
    return subprocess.call([sys.executable, str(dest / "install.py"), *options])


def main(argv):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    if not (3, 12) <= sys.version_info[:2] <= (3, 15):
        print(f"需要 Python 3.12 到 3.15，当前是 {sys.version.split()[0]}。\n请到 https://www.python.org/downloads/ 安装，Windows 安装时勾选 Add python.exe to PATH。")
        return 1
    p = argparse.ArgumentParser(description="安装一人片场")
    p.add_argument("--as-skill", action="store_true", help="安装到 ~/.claude/skills，让 Claude Code 随处可用")
    p.add_argument("--mirror", action="store_true", help="使用清华 PyPI 镜像")
    p.add_argument("--model-file", help="使用已经下载好的语音模型压缩包")
    p.add_argument("--no-voice", action="store_true", help="不下载语音模型（约 147 MB）")
    p.add_argument("--accept-new-voice", action="store_true", help="发布者更换语音模型后，仍然使用新文件")
    a = p.parse_args(argv)
    if a.as_skill:
        code = copy_as_skill((["--mirror"] if a.mirror else []) + (["--no-voice"] if a.no_voice else []) + (["--accept-new-voice"] if a.accept_new_voice else [])
                             + (["--model-file", str(Path(a.model_file).resolve())] if a.model_file else []))
        if code is not None:
            return code
    try:
        print("1/5 安装 Python 依赖……（看网速，要几分钟，中途没有输出是正常的）", flush=True)
        install_packages(a.mirror)
        print("2/5 准备语音模型……", flush=True)
        print("  " + ("已跳过" if a.no_voice else install_voice(a.model_file, a.accept_new_voice)))
        print("3/5 检查中文字体……", flush=True)
        print("  " + install_font())
        print("4/5 准备配置文件……", flush=True)
        env = ROOT / ".env"
        if not env.exists():
            shutil.copyfile(ROOT / ".env.example", env)
        print("  .env 已就绪，不填任何内容也能运行")
        print("5/5 检查环境……\n", flush=True)
    except (subprocess.CalledProcessError, RuntimeError, OSError) as e:
        print(f"\n安装没有完成：{e}\n常见原因和解决办法见 docs/troubleshooting.md。修好后重新运行即可，已完成的步骤不会重做。")
        return 1
    code = subprocess.call([str(venv_python(ROOT)), str(ROOT / "mc.py"), "doctor"])
    if code == 0:
        print("\n先看效果：python mc.py demo\n启动看板：python mc.py serve --open   （Windows 也可以双击 start.cmd）")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
