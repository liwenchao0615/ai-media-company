"""Builds dist/ai-media-studio-<version>.zip. Credentials, videos, databases and downloads are never included."""
import hashlib
import re
import sys
import zipfile

from install import NAME, ROOT, package_files

sys.stdout.reconfigure(encoding="utf-8")
files = package_files()
version = re.search(r"^## (\d+\.\d+\.\d+)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)[1]
secret = re.compile(rb"(sk-ant-[\w-]{8,}|AIza[\w-]{30,}|GOCSPX-[A-Za-z0-9]{20,}|ghp_\w{20,}|1//0[\w-]{20,}|[\w.+-]+@(?!example\.)[\w-]+\.(?:com|cn|net|org|edu|io)\b|C:\\+Users\\+(?!you|name)\w+)")
leaks = [f for f in files if secret.search(f.read_bytes()) and f.name not in ("test_package.py", "build_zip.py")]
if leaks:
    sys.exit("停止打包：这些文件里像是有密钥或个人信息：" + "、".join(str(f.relative_to(ROOT)) for f in leaks))
out = ROOT / "dist" / f"{NAME}-{version}.zip"
out.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for f in files:
        info = zipfile.ZipInfo.from_file(f, f"{NAME}/{f.relative_to(ROOT).as_posix()}")
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = (0o755 if f.suffix == ".sh" else 0o644) << 16
        z.writestr(info, f.read_bytes())
print(f"{out}\n{len(files)} 个文件，{out.stat().st_size / 1024:.0f} KB\nSHA-256 {hashlib.sha256(out.read_bytes()).hexdigest()}")
