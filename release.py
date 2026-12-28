"""Build a clean ZIP or install its exact file set as a Codex skill."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile
import zipfile

BASE = Path(__file__).resolve().parent
VERSION = "2.0.0"
NAME = "ai-media-company"
DOC_MEDIA = {
    "docs/images/dashboard.jpg": "98876393f8ed662808db01ae8d97fba6662dcaa5ec2105abd8328923242aba35",
    "docs/images/showcase.gif": "951079bd3327a7dd2885c04eb1a5b4992389639059e4962bd944449fa5cde16e",
}
FILES = """
.github/workflows/test.yml .env.example .gitignore
agents.py analysis_growth.py app.js bootstrap.py cli.py feeds.py index.html
Install-Model.cmd Install.cmd Install-Skill.cmd ledger.py migrate.py model.lock operations.py
profiles.json prompts.json providers.py publish.py release.py renderer.py requirements.lock
selftest.py setup_model.py Start.cmd studio.py style.css sync_metrics.py writer.py
SKILL.md LICENSE CHANGELOG.md README.md README.en.md CONTRIBUTING.md THIRD_PARTY_NOTICES.md
docs/DEPENDENCIES.md docs/MIGRATION.md docs/PLATFORMS.md docs/PROVIDERS.md docs/VISUALS.md
docs/OPERATIONS.md examples/arts.json examples/sports.json examples/tech.json migrations/001.sql
tests/test_growth.py tests/test_migrate.py tests/test_platforms.py tests/test_providers.py
tests/test_renderer.py tests/test_workflow.py tests/test_distribution.py
""".split() + list(DOC_MEDIA)


def collect(base=BASE):
    payload = {}
    for name in sorted(FILES):
        path = base / name
        if path.resolve() != path or path.is_symlink() or not path.is_file():
            raise ValueError("Missing, linked or unsafe source: " + name)
        body = path.read_bytes()
        if name in DOC_MEDIA:
            # Only reviewed images from the isolated, sample-only workspace.
            if hashlib.sha256(body).hexdigest() != DOC_MEDIA[name]:
                raise ValueError("Review changed documentation media: " + name)
            payload[name] = body
            continue
        text = body.decode("utf-8")
        if len(body) > 1_500_000 or "\x00" in text:
            raise ValueError("Unexpected binary or large file: " + name)
        if re.search(
            r"(?i)(?:[A-Z]:[\\/]Users[\\/](?!%|<)|/Users/[\w.-]+/|/home/[\w.-]+/|-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|gh[pousr]_[a-z0-9]{30}|sk-[a-z0-9_-]{32}|AIza[A-Za-z0-9_-]{35})",
            text,
        ):
            raise ValueError("Review possible personal path or key: " + name)
        if name == ".env.example":
            for line in text.splitlines():
                if re.match(r"^[A-Z_]*(?:TOKEN|SECRET|KEY)=.+", line):
                    raise ValueError("Example must not contain credentials")
        if name.endswith(".json"):
            json.loads(text)
        if name.endswith(".md"):
            for url in re.findall(r"\]\(([^)\s]+)\)", text):
                if not url.startswith(("http:", "https:", "#")):
                    target = (
                        (path.parent / url.split("#")[0])
                        .resolve()
                        .relative_to(base)
                        .as_posix()
                    )
                    if target not in FILES:
                        raise ValueError(f"Broken link: {name} -> {url}")
        if name.endswith(".cmd"):
            body = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")
        else:
            body = text.replace("\r\n", "\n").encode("utf-8")
        payload[name] = body
    return payload


def install(payload):
    root = Path.home() / ".agents" / "skills"
    target = root / NAME
    if target.exists() or target.is_symlink():
        raise SystemExit(
            f"Existing skill left unchanged: {target}. Back it up before upgrading."
        )
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / NAME
        for name, buf in payload.items():
            f = stage / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(buf)
        stage.rename(target)
    print(
        f"Installed: {target}\nUse Install.cmd in that folder to initialize the environment."
    )
    return target


def pack(payload, output):
    output = Path(output).resolve()
    if output.suffix.lower() != ".zip":
        raise ValueError("Output path must end with .zip")
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        archive = Path(tmp) / output.name
        with zipfile.ZipFile(archive, "w") as z:
            for name, buf in sorted(payload.items()):
                info = zipfile.ZipInfo(NAME + "/" + name, (2026, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                z.writestr(
                    info, buf, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
                )
        with zipfile.ZipFile(archive) as z:
            if z.testzip() or len(z.namelist()) != len(FILES):
                raise ValueError("Invalid release")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        archive.replace(output)
    output.with_name(output.name + ".sha256").write_bytes(
        f"{digest}  {output.name}\n".encode("ascii")
    )
    print(f"{output} | {len(payload)} files | SHA256 {digest}")
    return digest


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--output", type=Path, default=BASE / "dist" / f"{NAME}-{VERSION}.zip"
    )
    cli.add_argument("--install-skill", action="store_true")
    args = cli.parse_args()
    files = collect()
    if args.install_skill:
        install(files)
    else:
        pack(files, args.output)
