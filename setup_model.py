"""Optional local Qwen package. No global installations or credential use."""

import hashlib, sys, subprocess, os, requests
from pathlib import Path

here = Path(__file__).resolve().parent
root = (
    Path((os.environ.get("STUDIO_MODELS") or "").strip() or str(here / "models"))
    .expanduser()
    .resolve()
)
name = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
DIGEST = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"


def weights():
    path = root / name
    if path.exists():
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != DIGEST:
                raise ValueError("模型文件校验失败。请把原文件移至备份位置，再重试。")
        return
    print("Downloading Qwen (1.12 GB) ...", flush=True)
    with requests.get(
        "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/" + name,
        stream=True,
        timeout=120,
    ) as r:
        if r.status_code != 200:
            raise RuntimeError("model HTTP " + str(r.status_code))
        sha = hashlib.sha256()
        with (root / "download.part").open("wb") as fp:
            for block in r.iter_content(1024 * 512):
                fp.write(block)
                sha.update(block)
        if sha.hexdigest() != DIGEST:
            raise RuntimeError("下载不完整，请重试")
        (root / "download.part").replace(path)


def install():
    if not (root / "lib" / "llama_cpp").exists():
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--no-deps",
                "--require-hashes",
                "--target",
                str(root / "lib"),
                "-r",
                str(here / "model.lock"),
            ],
            check=True,
        )
    sys.path.insert(0, str(root / "lib"))
    import llama_cpp

    if llama_cpp.__version__ != "0.3.2":
        raise ValueError("可选模型库版本不匹配")


if __name__ == "__main__":
    if sys.version_info[:2] != (3, 12) or sys.platform != "win32":
        raise SystemExit("仅支持 64 位 Windows Python 3.12")
    root.mkdir(exist_ok=True, parents=True)
    install()
    weights()
    print("Qwen 2.5 ready")
