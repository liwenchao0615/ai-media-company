"""Offline contract tests. Per-test copies; no real tokens, sockets or uploads."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import feeds
import publish
import sync_metrics as sync


class PlatformCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="studio-test-")
        self.addCleanup(tmp.cleanup)
        # Windows runner TEMP can contain an 8.3 alias. Mirror production's
        # resolved base path before testing the file containment guards.
        self.root = Path(tmp.name).resolve() / "data"
        for module in (feeds, publish, sync):
            self.enterContext(patch.object(module, "DATA", self.root))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(
            patch.object(
                socket.socket, "connect", side_effect=AssertionError("no network")
            )
        )
        self.enterContext(
            patch("socket.getaddrinfo", side_effect=AssertionError("no DNS"))
        )

    def clip(self, key="sample"):
        folder = self.root / key
        folder.mkdir(parents=True)
        (folder / "video.mp4").write_bytes(b"mock video")
        feeds.write(
            folder / "job.json",
            dict(title="sample", category="科技", scenes=[{"text": "test"}]),
        )
        return folder


class FeedTests(PlatformCase):
    def sample(self, n=30, offset=0):
        published = datetime(2020, 1, 5, tzinfo=timezone.utc)
        row = feeds.entry(
            "科技",
            "YouTube",
            "test",
            "AI 手机怎么选？",
            "https://youtu.be/fake123?t=5",
            published.isoformat(),
            n,
            "feed1",
        )
        row["collected"] = (published + timedelta(hours=3 + offset)).isoformat()
        return row

    def test_observed_growth_vs_average(self):
        first = feeds.add([self.sample()])["rows"][0]
        self.assertIsNone(first["growth"])
        self.assertEqual(first["speed"], 10)
        self.assertIn("单次", first["reason"])
        second = feeds.add([self.sample(90, 2)])["rows"][0]
        self.assertEqual(
            (second["speed"], second["growth"], second["growth_delta"]), (18, 30, 60)
        )
        corrected = feeds.add([self.sample(85, 3)])["rows"][0]
        self.assertEqual(corrected["growth"], -5)
        self.assertIn("校正", corrected["reason"])
        self.assertEqual(len(feeds.add([self.sample(85, 3)])["rows"][0]["samples"]), 3)

    def test_canonical_links_and_duplicates_keep_distinct_counters(self):
        base = self.sample()
        twin = {**base, "url": "https://www.youtube.com/shorts/fake123"}
        other = feeds.entry(
            "科技",
            "TikTok",
            "test2",
            "ＡＩ手机怎么选 #shorts",
            "https://www.tiktok.com/@name/video/123",
            base["published"],
            40,
            "import",
        )
        items = feeds.add([base, twin, other])["rows"]
        self.assertEqual(len(items), 1)
        self.assertEqual(len(items[0]["duplicates"]), 1)
        self.assertEqual(
            {items[0]["views"], items[0]["duplicates"][0]["views"]}, {30, 40}
        )
        self.assertIn("不相加", items[0]["reason"])
        self.assertEqual(
            len(feeds.add([self.sample(50, 1)])["rows"][0]["duplicates"]), 1
        )

    def test_manual_import(self):
        doc = self.root / "in.json"
        feeds.write(doc, [self.sample()])
        self.assertEqual(feeds.import_json(doc)["rows"][0]["group"], "import")
        feeds.write(doc, [{**self.sample(), "url": "https://notyoutube.example/abc"}])
        with self.assertRaises(ValueError):
            feeds.import_json(doc)
        self.assertEqual(len(feeds.offline()["rows"]), 1)

    def test_public_feed_xml(self):
        data = b"""<feed xmlns:yt="yt" xmlns:media="media"><title>Science</title><entry>
        <yt:videoId>video1</yt:videoId><published>2020-01-01T00:00:00Z</published>
        <title>New app</title><media:statistics views="5"/></entry></feed>"""
        with patch.object(feeds.requests, "get", return_value=Mock(content=data)):
            rows, err = feeds.channel(("科技", "feed1"))
        self.assertFalse(err)
        self.assertEqual(rows[0]["views"], 5)

    def test_offline_preserves_measurements(self):
        feeds.add([self.sample()])
        prior = feeds.add([self.sample(50, 1)])["rows"][0]
        self.assertTrue(feeds.offline()["rows"][0]["cached"])
        with (
            patch.object(feeds, "profiles", [{"category": "科技", "feeds": ["feed1"]}]),
            patch.object(
                feeds.requests, "get", side_effect=feeds.requests.ConnectionError
            ),
            patch.object(feeds.time, "sleep"),
        ):
            d = feeds.update()
        self.assertTrue(d["source_status"][0]["cached"])
        self.assertEqual(d["rows"][0]["samples"], prior["samples"])
        self.assertEqual(d["rows"][0]["growth"], 20)
        self.assertTrue(d["warnings"])

    def test_authorized_only_and_no_impressions_as_views(self):
        with self.assertRaises(ValueError):
            feeds.external("X", "科技")
        with self.assertRaises(ValueError):
            feeds.external("TikTok", "科技")
        os.environ["X_BEARER_TOKEN"] = "fake"
        response = Mock(status_code=200)
        response.json.return_value = {
            "data": [
                {
                    "id": "100",
                    "created_at": self.sample()["published"],
                    "text": "A post",
                    "public_metrics": {"impression_count": 400},
                }
            ]
        }
        with patch.object(feeds.requests, "get", return_value=response):
            row = feeds.external("X", "科技", accept_x_cost=True)["rows"][0]
        self.assertIsNone(row["views"])
        self.assertEqual(row["impressions"], 400)
        os.environ["TIKTOK_ACCESS_TOKEN"] = "fake"
        response.json.return_value = {
            "error": {"code": "ok"},
            "data": {
                "videos": [
                    {
                        "id": "55",
                        "title": "My video",
                        "create_time": 1650000000,
                        "view_count": 41,
                        "share_url": "https://www.tiktok.com/@user/video/55",
                    }
                ]
            },
        }
        with patch.object(feeds.requests, "post", return_value=response) as api:
            items = feeds.external("TikTok", "科技")["rows"]
        self.assertEqual(
            api.call_args.args[0], "https://open.tiktokapis.com/v2/video/list/"
        )
        self.assertEqual(
            next(r for r in items if r["platform"] == "TikTok")["views"], 41
        )


class PublishTests(PlatformCase):
    def setUp(self):
        super().setUp()
        self.item = self.clip()
        self.args = [
            "--id",
            "sample",
            "--platform",
            "YouTube",
            "--visibility",
            "private",
            "--account",
            "my_id",
        ]

    def authorized_args(self, args=None):
        # Credentials and approval flags only exist in this isolated mock environment.
        os.environ.update(
            STUDIO_ALLOW_PUBLISH="1",
            YOUTUBE_ACCESS_TOKEN="fake",
            X_USER_ACCESS_TOKEN="fake",
            TIKTOK_ACCESS_TOKEN="fake",
        )
        args = args or self.args
        return args + ["--plan", publish.run(args)["plan"], "--confirm"]

    def test_default_preview_and_safety_switches(self):
        for platform, vis in (
            ("TikTok", "inbox"),
            ("YouTube", "private"),
            ("X", "public"),
        ):
            r = publish.run(
                ["--id", "sample", "--platform", platform, "--visibility", vis]
            )
            self.assertFalse(r["pending"] or r["submitted"])
        self.assertFalse((self.root / ".submissions").exists())
        with self.assertRaisesRegex(ValueError, "关闭"):
            publish.run(self.args + ["--confirm"])
        args = self.authorized_args()
        with self.assertRaisesRegex(ValueError, "追加|加"):
            publish.run(
                self.authorized_args(
                    [
                        "--id",
                        "sample",
                        "--account",
                        "12",
                        "--platform",
                        "X",
                        "--visibility",
                        "public",
                    ]
                )
            )
        feeds.write(self.item / "posts.json", {"YouTube": "edited caption"})
        with self.assertRaisesRegex(ValueError, "计划|plan"):
            publish.run(args)

    def test_version_and_time_bound_to_plan(self):
        original = publish.run(self.args)
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        args = self.args.copy()
        args[5] = "scheduled"
        self.assertNotEqual(
            publish.run(args + ["--at", future])["plan"], original["plan"]
        )
        confirmed = self.authorized_args()
        (self.item / "video.mp4").write_bytes(b"edited content")
        self.assertNotEqual(publish.run(self.args)["version"], original["version"])
        with self.assertRaisesRegex(ValueError, "plan"):
            publish.run(confirmed)

    def test_expired_token_and_wrong_identity_block_before_upload(self):
        with patch.object(publish.http.client, "HTTPSConnection") as conn:
            conn.return_value.getresponse.return_value.status = 401
            with self.assertRaisesRegex(RuntimeError, "过期"):
                publish.run(self.authorized_args())
        with patch.object(
            publish, "request", return_value=({"items": [{"id": "another"}]}, None)
        ):
            with self.assertRaisesRegex(ValueError, "不一致"):
                publish.run(self.authorized_args())
        self.assertFalse((self.item / ".pending-YouTube").exists())
        self.assertFalse((self.root / ".submissions").exists())

    def test_timeout_keeps_uncertain_state_and_prevents_retry(self):
        args = self.authorized_args()
        with patch.object(
            publish,
            "request",
            side_effect=[
                ({"items": [{"id": "my_id"}]}, None),
                ({}, "https://www.googleapis.com/upload"),
                TimeoutError("late"),
            ],
        ) as net:
            with self.assertRaisesRegex(RuntimeError, "核查"):
                publish.run(args)
            self.assertTrue(publish.run(self.args)["pending"])
            with self.assertRaisesRegex(ValueError, "重发"):
                publish.run(args)
            self.assertEqual(net.call_count, 3)
        pending = feeds.read(self.item / ".pending-YouTube")
        self.assertEqual(pending["state"], "unknown")
        self.assertNotIn("fake", json.dumps(pending))

    def test_confirmed_upload_and_renamed_duplicate(self):
        with patch.object(
            publish,
            "request",
            side_effect=[
                ({"items": [{"id": "my_id"}]}, None),
                ({}, "https://www.googleapis.com/upload"),
                ({"id": "v123", "status": {"privacyStatus": "private"}}, None),
            ],
        ) as net:
            receipt = publish.run(self.authorized_args())
            self.assertEqual(receipt["state"], "acknowledged")
            self.assertEqual(receipt["account"], "my_id")
            self.assertEqual(
                feeds.read(self.item / "receipt-YouTube.json")["id"], "v123"
            )
            with self.assertRaisesRegex(ValueError, "重发"):
                publish.run(self.authorized_args())
            self.clip("copy")
            args = self.args.copy()
            args[1] = "copy"
            args[5] = "public"
            with self.assertRaisesRegex(ValueError, "重发"):
                publish.run(self.authorized_args(args))
            self.assertEqual(net.call_count, 3)
            args[-1] = "other_id"
            self.assertFalse(publish.run(args)["submitted"])

    def test_verified_public_video_blocks_upload_without_api_receipt(self):
        confirmed = self.authorized_args()
        feeds.write(
            self.item / "public-YouTube.json",
            dict(platform="YouTube", public_verified=True, public_id="public-id"),
        )
        preview = publish.run(self.args)
        self.assertTrue(preview["submitted"])
        self.assertEqual(preview["public_id"], "public-id")
        with (
            patch.object(publish, "request") as net,
            self.assertRaisesRegex(ValueError, "重发"),
        ):
            publish.run(confirmed)
        net.assert_not_called()
        self.assertFalse((self.root / ".submissions").exists())

    def test_damaged_public_file_cannot_reenable_upload(self):
        confirmed = self.authorized_args()
        (self.item / "public-YouTube.json").write_text("{", encoding="utf-8")
        self.assertTrue(publish.run(self.args)["pending"])
        with (
            patch.object(publish, "request") as net,
            self.assertRaisesRegex(ValueError, "重发"),
        ):
            publish.run(confirmed)
        net.assert_not_called()

    def test_tiktok_inbox_not_public_and_no_token_on_signed_url(self):
        args = self.authorized_args(
            [
                "--id",
                "sample",
                "--platform",
                "TikTok",
                "--visibility",
                "inbox",
                "--account",
                "o99",
            ]
        )
        with patch.object(
            publish,
            "request",
            side_effect=[
                ({"data": {"user": {"open_id": "o99"}}}, None),
                (
                    {
                        "data": {
                            "upload_url": "https://open-upload.tiktokapis.com/video/",
                            "publish_id": "p",
                        }
                    },
                    None,
                ),
                ({}, None),
                ({"data": {"status": "SEND_TO_USER_INBOX"}}, None),
            ],
        ) as net:
            out = publish.run(args)
            self.assertNotIn("token", net.call_args_list[2].kwargs)
            self.assertEqual(len(net.call_args_list[2].args), 2)
            self.assertIn("待手动", out["status"])
            self.assertEqual(out["url"], "")

    def test_x_wait_for_transcode_before_creating_post(self):
        args = self.authorized_args(
            [
                "--id",
                "sample",
                "--platform",
                "X",
                "--visibility",
                "public",
                "--account",
                "12",
                "--accept-x-cost",
            ]
        )
        with (
            patch.object(publish.time, "sleep"),
            patch.object(
                publish,
                "request",
                side_effect=[
                    ({"data": {"id": "12"}}, None),
                    ({"data": {"id": "222"}}, None),
                    ({}, None),
                    ({"data": {"processing_info": {"state": "pending"}}}, None),
                    ({"data": {"processing_info": {"state": "succeeded"}}}, None),
                    ({"data": {"id": "999"}}, None),
                ],
            ) as net,
        ):
            self.assertEqual(publish.run(args)["id"], "999")
            self.assertIn("command=STATUS", net.call_args_list[-2].args[1])
            self.assertEqual(net.call_args.args[3]["media"]["media_ids"], ["222"])


class MetricsTests(PlatformCase):
    def test_public_id_is_authoritative_for_all_three_platforms(self):
        d = self.clip()
        for platform in ("YouTube", "X", "TikTok"):
            feeds.write(
                d / f"public-{platform}.json",
                dict(platform=platform, public_verified=True, public_id="123"),
            )
            args = ["--id", "sample", "--platform", platform]
            with (
                patch.object(sync, "fetch") as net,
                self.assertRaisesRegex(ValueError, "公开核验"),
            ):
                sync.run(args + ["--video-id", "456", "--confirm", "--accept-x-cost"])
            net.assert_not_called()
            if platform == "TikTok":
                feeds.write(d / "receipt-TikTok.json", dict(id="v_inbox_task"))
                with self.assertRaisesRegex(ValueError, "收件箱"):
                    sync.run(args)
                args += ["--video-id", "123"]
            self.assertEqual(sync.run(args)["video_id"], "123")
        self.assertFalse((d / "metrics.json").exists())

    def test_manual_public_confirmation_preserves_id_in_latest_and_history(self):
        d = self.clip()
        feeds.write(
            d / "public-YouTube.json",
            dict(platform="YouTube", public_verified=True, public_id="V123"),
        )
        os.environ["YOUTUBE_API_KEY"] = "fake"
        with patch.object(sync, "fetch", return_value={"views": 314}) as net:
            result = sync.run(["--id", "sample", "--platform", "YouTube", "--confirm"])
            net.assert_called_once_with("YouTube", "V123", "fake")
        self.assertEqual(result["metrics"]["public_id"], "V123")
        self.assertEqual(sync.save(d, "YouTube", {"likes": 21})["public_id"], "V123")
        with self.assertRaisesRegex(ValueError, "不符"):
            sync.save(d, "YouTube", {"public_id": "wrong", "revenue": 999})
        self.assertEqual(
            [r["public_id"] for r in feeds.read(d / "history.json")], ["V123", "V123"]
        )

    def test_conflicting_receipt_does_not_trigger_lookup(self):
        d = self.clip()
        feeds.write(
            d / "public-X.json",
            dict(platform="X", public_verified=True, public_id="123"),
        )
        feeds.write(d / "receipt-X.json", dict(platform="X", id="234"))
        with (
            patch.object(sync, "fetch") as net,
            self.assertRaisesRegex(ValueError, "回执"),
        ):
            sync.run(
                ["--id", "sample", "--platform", "X", "--confirm", "--accept-x-cost"]
            )
        net.assert_not_called()

    def test_partial_update_preserves_manual_fields_and_history(self):
        d = self.clip()
        sync.save(d, "TikTok", {"likes": 2})
        sync.save(
            d,
            "YouTube",
            {
                "views": 12,
                "qualified": 9,
                "monetizable": 6,
                "impressions": 20,
                "revenue": 7,
                "completion": 63,
            },
        )
        row = sync.save(d, "YouTube", {"views": 15, "likes": 0, "revenue": None})
        self.assertEqual(
            [
                row[k]
                for k in (
                    "views",
                    "likes",
                    "qualified",
                    "monetizable",
                    "impressions",
                    "revenue",
                    "completion",
                )
            ],
            [15, 0, 9, 6, 20, 7, 63],
        )
        self.assertEqual(feeds.read(d / "metrics.json")["TikTok"]["likes"], 2)
        self.assertEqual(len(feeds.read(d / "history.json")), 3)

    def test_x_video_views_and_exposure_are_independent(self):
        post = {
            "id": "7",
            "attachments": {"media_keys": ["k"]},
            "public_metrics": {"impression_count": 135},
        }
        with patch.object(sync, "request", return_value={"data": post}):
            self.assertNotIn("views", sync.fetch("X", "7", "fake"))
        video = {
            "media_key": "k",
            "type": "video",
            "public_metrics": {"view_count": 16},
        }
        with patch.object(
            sync, "request", return_value={"data": post, "includes": {"media": [video]}}
        ):
            result = sync.fetch("X", "7", "fake")
        self.assertEqual((result["views"], result["impressions"]), (16, 135))

    def test_sync_unauthorized_and_timeout_are_read_only(self):
        d = self.clip()
        os.environ["YOUTUBE_API_KEY"] = "fake"
        args = ["--id", "sample", "--platform", "YouTube", "--video-id", "abc"]
        self.assertIn("mode", sync.run(args))
        with patch.object(sync.requests, "request", return_value=Mock(status_code=401)):
            with self.assertRaisesRegex(RuntimeError, "401"):
                sync.run(args + ["--confirm"])
        with patch.object(
            sync.requests, "request", side_effect=sync.requests.Timeout("private")
        ):
            with self.assertRaisesRegex(RuntimeError, "网络"):
                sync.run(args + ["--confirm"])
        self.assertFalse((d / "metrics.json").exists())
        self.assertFalse((d / ".metrics-sync.lock").exists())

    def test_reject_inbox_id_for_tiktok_metrics(self):
        d = self.clip()
        feeds.write(d / "receipt-TikTok.json", {"id": "111"})
        with self.assertRaisesRegex(ValueError, "收件箱"):
            sync.run(["--id", "sample", "--platform", "TikTok", "--video-id", "111"])


if __name__ == "__main__":
    unittest.main()
