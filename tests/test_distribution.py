from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
import sys, unittest, zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release


class Distribution(unittest.TestCase):
    def test_empty_path_overrides_keep_runtime_out_of_source(self):
        import subprocess

        check = """
import os
os.environ.update(STUDIO_DATA='',STUDIO_MODELS='  ')
import ledger, feeds, publish, sync_metrics, setup_model
assert all(m.DATA == ledger.BASE/'data' for m in [ledger,feeds,publish,sync_metrics])
assert setup_model.root == ledger.BASE/'models'
"""
        subprocess.run(
            [sys.executable, "-c", check], cwd=release.BASE, check=True, timeout=45
        )

    def test_repeatable_source_archive(self):
        payload = release.collect()
        with TemporaryDirectory() as td, redirect_stdout(StringIO()):
            d = Path(td)
            a = release.pack(payload, d / "a.zip")
            b = release.pack(payload, d / "b.zip")
            self.assertEqual(a, b)
            with zipfile.ZipFile(d / "a.zip") as z:
                self.assertIn("ai-media-company/SKILL.md", z.namelist())
                self.assertFalse(
                    any(
                        set(Path(n).parts) & {"data", "models", ".venv", ".git", ".env"}
                        for n in z.namelist()
                    )
                )

    def test_install_fresh_reject_overwrite(self):
        with (
            TemporaryDirectory() as td,
            patch.object(Path, "home", return_value=Path(td).resolve()),
            redirect_stdout(StringIO()),
        ):
            target = release.install(release.collect())
            preview = target / "docs/images/showcase.gif"
            original = preview.read_bytes()
            self.assertTrue(original.startswith(b"GIF"))
            preview.write_bytes(b"unreviewed")
            with self.assertRaisesRegex(ValueError, "documentation media"):
                release.collect(target)
            preview.write_bytes(original)
            (target / ".env").write_text("private")
            with self.assertRaises(SystemExit):
                release.install(release.collect())
            self.assertEqual((target / ".env").read_text(), "private")
            with self.assertRaises(ValueError):
                (target / ".env.example").write_text("X_BEARER_TOKEN=placeholder")
                release.collect(target)
