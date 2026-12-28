"""Tests use synthetic snapshots only. No uploads or real user directories."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import migrate


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(
            self.enterContext(tempfile.TemporaryDirectory(prefix="test-migration-"))
        )
        self.old = self.base / "old" / "data"
        self.new = self.base / "new"
        self.clip = self.old / "clip-17"
        self.clip.mkdir(parents=True)
        self.enterContext(
            patch.dict(
                os.environ, {"STUDIO_DATA": str(self.new), "STUDIO_TZ": "Asia/Shanghai"}
            )
        )
        self.at = "2026-01-01T18:00:00+00:00"
        self.job = dict(
            category="科技",
            title="光圈",
            created=self.at,
            scenes=[dict(headline="问题", highlight="光圈", text="怎样看光圈？")],
        )
        self.put(self.clip / "job.json", self.job)

    @staticmethod
    def put(f, v):
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8-sig")

    def test_preview_makes_no_files(self):
        summary = migrate.migrate(self.old.parent)
        self.assertEqual(summary["mode"], "dry-run")
        self.assertEqual(summary["drafts"], 1)
        self.assertFalse(self.new.exists())
        self.assertEqual(list(self.clip.iterdir()), [self.clip / "job.json"])

    def test_works_revisions_costs_topics_usage_history_and_safety_markers(self):
        self.put(self.clip / "first-draft.json", {**self.job, "title": "原文"})
        self.put(self.clip / "cost.json", {"配音": 1.2, "素材": 0, "其他": 0.000005})
        (self.clip / "video.mp4").write_bytes(b"placeholder")
        (self.clip / ".pending-TikTok").write_text(self.at)
        self.put(self.clip / "receipt-X.json", dict(platform="X", id="1", at=self.at))
        self.put(self.clip / "preview-YouTube.json", dict(platform="YouTube"))
        self.put(
            self.old / "settings.json",
            dict(daily=25, per=3, tokens=1024, render=True, drafts=True),
        )
        self.put(
            self.old / "activity.json",
            [
                dict(time=self.at, uid="clip-17", role="审校", text="二"),
                dict(time=self.at, uid="clip-17", role="主编", text="一"),
            ],
        )
        row = dict(
            platform="YouTube", views=13, completion=20, revenue=None, updated=self.at
        )
        self.put(self.clip / "metrics.json", {"YouTube": row})
        self.put(self.clip / "history.json", [row])
        self.put(
            self.old / "usage.json",
            [
                dict(time=self.at, uid="clip-17", input=100, output=23, role="主编"),
                dict(time=self.at, uid="deleted", input=20, output=10, role="编剧"),
            ],
        )
        topics = dict(rows=[dict(title="主题", url="https://youtu.be/abc", views=15)])
        self.put(self.old / "topics.json", topics)
        self.put(self.old / "draft" / "job.json", self.job)
        self.put(self.old / "cache" / "result.json", {"cache": 1})
        (self.clip / ".env").write_text("not-for-copy")
        snapshot = {f: f.read_bytes() for f in self.old.rglob("*") if f.is_file()}
        self.new.mkdir()
        report = migrate.migrate(self.old, apply=True)
        self.assertEqual(
            {f: f.read_bytes() for f in self.old.rglob("*") if f.is_file()}, snapshot
        )
        self.assertEqual(report["cost_cny"], "1.200005")
        self.assertEqual(report["versions"], 3)
        self.assertEqual(report["history"], 1)
        self.assertEqual(report["tokens"], 153)
        self.assertEqual(report["orphan_usage"], 1)
        self.assertEqual(report["receipts"], 1)
        self.assertEqual(report["pending"], 1)
        self.assertEqual(
            json.loads((self.new / "topics.json").read_text("utf8")), topics
        )
        dst = self.new / "clip-17"
        self.assertFalse((self.new / "cache").exists())
        self.assertFalse((dst / ".env").exists())
        for name in (
            "first-draft.json",
            ".pending-TikTok",
            "receipt-X.json",
            "history.json",
            "metrics.json",
            "preview-YouTube.json",
            "video.mp4",
        ):
            self.assertEqual((self.clip / name).read_bytes(), (dst / name).read_bytes())
        with closing(sqlite3.connect(self.new / "studio.sqlite3")) as c:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(
                c.execute("SELECT id,stage,revision FROM works ORDER BY id").fetchall(),
                [("clip-17", "ready", 2), ("draft", "review", 1)],
            )
            self.assertEqual(
                c.execute("SELECT count(*) FROM expenses").fetchone()[0], 3
            )
            self.assertEqual(
                c.execute("SELECT day FROM usage LIMIT 1").fetchone()[0], "2026-01-02"
            )
            self.assertEqual(
                c.execute("SELECT detail FROM events ORDER BY seq").fetchall(),
                [("一",), ("二",)],
            )
            cfg = json.loads(
                c.execute("SELECT value FROM settings WHERE name='config'").fetchone()[
                    0
                ]
            )
            self.assertFalse(cfg["render"] or cfg["drafts"])
            self.assertEqual(cfg["per"], 3)
        with self.assertRaises(ValueError):
            migrate.migrate(self.old, apply=True)

    def test_reject_overlap_and_nonempty_destination(self):
        self.new.mkdir()
        marker = self.new / "do-not-replace"
        marker.write_bytes(b"keep")
        for target in (self.old, self.old / "output", self.old.parent, self.new):
            with self.subTest(target=target), self.assertRaises(ValueError):
                migrate.migrate(self.old, target, apply=True)
        self.assertEqual(marker.read_bytes(), b"keep")
        self.assertFalse((self.new / "studio.sqlite3").exists())

    def test_reject_bad_id_or_file_metadata(self):
        for uid in ("../../oops", "a.b", "汉字", "COM1", "nul", "A" * 65):
            with self.subTest(uid=uid), self.assertRaises(ValueError):
                migrate.uid_for(uid)
        self.put(self.clip / "job.json", {**self.job, "id": "../other"})
        with self.assertRaises(ValueError):
            migrate.migrate(self.old, apply=True)
        self.assertFalse(self.new.exists())

    def test_deny_source_links(self):
        link = self.old / "exposed"
        try:
            link.symlink_to(self.clip, target_is_directory=True)
        except (NotImplementedError, OSError) as err:
            if sys.platform != "win32":
                self.skipTest(f"Cannot make test symlink: {err}")
            # NTFS junctions also redirect directory reads and need no symlink privilege.
            import _winapi

            _winapi.CreateJunction(str(self.clip), str(link))
            self.assertTrue(link.is_junction())
        with self.assertRaisesRegex(ValueError, "链接"):
            migrate.migrate(self.old, apply=True)
        self.assertFalse(self.new.exists())

    def test_deny_pending_hardlink(self):
        external = self.base / "outside"
        external.write_text("external")
        try:
            (self.clip / ".pending-X").hardlink_to(external)
        except OSError as err:
            self.skipTest(f"Cannot create a test hardlink: {err}")
        with self.assertRaises(ValueError):
            migrate.migrate(self.old, apply=True)
        self.assertFalse(self.new.exists())

    def test_invalid_cost_and_copy_failure_leave_target_empty(self):
        self.new.mkdir()
        self.put(self.clip / "cost.json", {"配音": -1})
        with self.assertRaises(ValueError):
            migrate.migrate(self.old, apply=True)
        self.assertFalse(list(self.new.iterdir()))
        self.put(self.clip / "cost.json", {"配音": 0})
        (self.clip / "video.mp4").write_bytes(b"fake")
        with patch.object(migrate.shutil, "copyfileobj", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                migrate.migrate(self.old, apply=True)
        self.assertFalse(list(self.new.iterdir()))
        self.assertFalse(list(self.base.glob(".studio-import-*")))


if __name__ == "__main__":
    unittest.main()
