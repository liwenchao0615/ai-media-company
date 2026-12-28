"""Behavior tests with isolated data roots. Never touches user works or platform APIs."""

from datetime import datetime, timezone
from pathlib import Path
import unittest, tempfile, sys, socket, os, subprocess
from unittest.mock import patch
from filelock import Timeout
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import operations as ops, agents as a, ledger as db, studio, writer, feeds, publish, sync_metrics


class Suite(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.d = temp / "runtime"
        for module in (db, feeds, publish, sync_metrics):
            self.enterContext(patch.object(module, "DATA", self.d))
        self.enterContext(
            patch.object(
                socket.socket, "connect", side_effect=AssertionError("offline")
            )
        )
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "STUDIO_DATA": str(self.d),
                    "STUDIO_ALLOW_CLOUD": "0",
                    "STUDIO_ALLOW_PUBLISH": "0",
                },
            )
        )
        self.j = db.load(db.BASE / "examples" / "tech.json")
        db.init()

    def item(self):
        uid = a.save(self.j)
        db.snapshot(uid, self.j, "ready", "测试", "测试账本")
        return uid

    def test_graph_review_stop(self):
        with (
            patch.object(
                writer, "plan", return_value={"angle": "测试", "title": "测试题"}
            ),
            patch.object(writer, "draft", return_value=self.j["scenes"]),
        ):
            uid = a.start(
                {
                    "category": "科技",
                    "title": "帧率",
                    "source": "测试",
                    "url": self.j["source"],
                }
            )
            self.assertEqual(db.get(uid)["stage"], "review")
            with self.assertRaises(ValueError):
                a.approve(uid, True)
            a.reject(uid, "重新分镜", True)
            a.reject(uid, "再次核对", True)
            a.reject(uid, "升级人工", True)
            self.assertEqual(db.get(uid)["stage"], "blocked")
            self.assertEqual(db.get(uid)["revision"], 3)
        with db.db() as c:
            steps = [
                r[0].split(" ")[0]
                for r in c.execute(
                    "SELECT detail FROM events WHERE role='LangGraph' ORDER BY seq"
                )
            ]
            self.assertEqual(steps[:3], ["planning", "writing", "checking"])
        self.assertIn("StateGraph", type(a.GRAPH).__name__)

    def test_duplicate_and_review(self):
        self.j["scenes"][1]["text"] = self.j["scenes"][0]["text"]
        uid = a.save(self.j)
        self.assertTrue(a.check(self.j))
        with self.assertRaises(ValueError):
            a.approve(uid, True)
        with self.assertRaises(ValueError):
            a.approve(uid, False)
        with self.assertRaises(ValueError):
            a.preview(uid, "YouTube")
        self.assertFalse((self.d / uid / "video.mp4").exists())

    def test_pause_resume_new_process(self):
        uid = a.save(self.j)
        db.snapshot(uid, self.j, "checking", "测试", "记录检查点")
        a.pause(uid)
        a.run(uid)
        self.assertEqual(db.get(uid)["stage"], "checking")
        p = subprocess.run(
            [sys.executable, str(db.BASE / "cli.py"), "resume", "--id", uid],
            capture_output=True,
            encoding="utf8",
            errors="replace",
            timeout=45,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(db.get(uid)["stage"], "review")

    def test_serialized_clicks(self):
        uid = a.save(self.j)
        with a.lease(uid), self.assertRaises(Timeout):
            a.approve(uid, True)
        self.assertEqual(db.get(uid)["revision"], 1)

    def test_cannot_approve_bad_rights(self):
        self.j["rights"] = "素材授权不明确，需后补"
        uid = a.save(self.j)
        with self.assertRaises(ValueError):
            a.approve(uid, True)

    def test_bounded_retry(self):
        uid = a.save(self.j)
        with patch.object(a.subprocess, "run", side_effect=RuntimeError("error")):
            with self.assertRaises(RuntimeError):
                a.approve(uid, True)
            self.assertEqual(db.get(uid)["stage"], "failed")
            for i in range(3):
                with self.assertRaises(RuntimeError):
                    a.resume(uid, True)
            with self.assertRaises(ValueError):
                a.resume(uid, True)

    def test_financial_case_and_partial_update(self):
        uid = self.item()
        db.expenses(uid, {"配音": 2, "素材": 4})
        db.expenses(uid, {"配音": 2})
        for p in ("X", "TikTok"):
            ops.metrics(uid, p, dict(revenue=4, qualified=2000, views=2000))
        ops.metrics(uid, "X", dict(views=2000, likes=4))
        job = ops.jobs_data()[0][0]
        f = job["finance"]
        self.assertEqual(
            [f[k] for k in ["cost", "revenue", "profit", "roi", "breakEven", "cpm"]],
            [6, 8, 2, 33.33, 3000, 1.5],
        )
        self.assertEqual(len(job["history"]), 3)
        self.assertEqual(job["metrics"]["X"]["revenue"], 4)
        with self.assertRaises(ValueError):
            db.expenses(uid, {"currency": "USD", "素材": 90})

    def test_missing_and_zero(self):
        self.assertIsNone(
            db.finance({"素材": 1}, {"X": {"revenue": 0}}, [{"platform": "TikTok"}])[
                "revenue"
            ]
        )
        self.assertIsNone(
            db.finance({"素材": 0}, {"X": {"revenue": 0, "views": 0}})["roi"]
        )
        self.assertIsNone(db.finance({}, {})["profit"])

    def test_reservations_and_budget(self):
        uid = self.item()
        db.save_config(dict(per=2, daily=2, tokens=200))

        def take(i):
            try:
                return db.budget(uid, "科技", "编剧", "mock", 50, 2)
            except ValueError:
                return None

        with ThreadPoolExecutor(4) as pool:
            holds = list(filter(bool, pool.map(take, range(4))))
        self.assertEqual(len(holds), 1)
        db.settle(holds[0], 30, 14, 1.9)
        self.assertIsNone(take(1))
        with self.assertRaises(ValueError):
            db.budget(uid, "科技", "编剧", "mock", 200, 0)
        with self.assertRaises(ValueError):
            db.budget(uid, "体育", "编剧", "mock", 1, 0)

    def test_scheduler_once(self):
        db.save_config(dict(refresh=True))
        when = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
        with patch.object(ops, "refresh") as refresh:
            ops.schedule_once(when)
            ops.schedule_once(when)
            self.assertEqual(refresh.call_count, 1)

    def test_public_record(self):
        uid = self.item()
        args = [uid, "X", "123456", "2026-01-01T03:00:00+00:00"]
        with self.assertRaises(ValueError):
            ops.public_record(*args, "https://x.com/test/status/2345")
        ops.public_record(*args, "https://x.com/test/status/123456")
        with self.assertRaisesRegex(ValueError, "其他稿件"):
            ops.public_record(
                self.item(), *args[1:], "https://x.com/test/status/123456"
            )
        with self.assertRaises(ValueError):
            ops.metrics(uid, "X", dict(url="https://x.com/test/status/999"))
        ops.metrics(
            uid,
            "X",
            dict(
                qualified=1000,
                completion=78,
                revenue=3,
                observed_at="2026-01-02T03:00:00+00:00",
            ),
        )
        j = next(j for j in ops.jobs_data()[0] if j["id"] == uid)
        self.assertTrue(j["receipts"][0]["public_verified"])
        self.assertFalse(ops.signals([j, j, j], "科技"))

    def test_old_revision(self):
        uid = a.save(self.j)
        ops.act("save", dict(id=uid, revision=1, job=self.j))
        for op in ("approve", "save", "reject"):
            with self.assertRaisesRegex(ValueError, "新版本"):
                ops.act(
                    op,
                    dict(id=uid, revision=1, job=self.j, note="退回修改", confirm=True),
                )
        self.assertEqual(db.get(uid)["revision"], 2)

    def test_private_receipt_is_not_a_revenue_source(self):
        cost = {"素材": 6}
        rows = {"YouTube": {"revenue": 4}, "X": {"url": "https://x.com/i/status/3"}}
        self.assertEqual(
            db.finance(cost, rows, [dict(platform="TikTok", visibility="inbox")])[
                "profit"
            ],
            -2,
        )
        self.assertIsNone(
            db.finance(cost, rows, [dict(platform="X", state="unknown")])["profit"]
        )

    def test_orphan_guard(self):
        d = self.d / "clip-orphan"
        d.mkdir()
        (d / "video.mp4").write_bytes(b"unrelated")
        with self.assertRaisesRegex(ValueError, "不能覆盖"):
            a.save(self.j, uid=d.name)
        self.assertEqual((d / "video.mp4").read_bytes(), b"unrelated")

    def test_reconcile_once(self):
        uid = self.item()
        key = db.budget(uid, "科技", "编剧", "test", 5, 1)
        db.reconcile(key, "charge", "bill-id", 2, 3, "0.2")
        self.assertEqual(ops.jobs_data()[0][0]["finance"]["cost"], 0.2)
        with self.assertRaises(ValueError):
            db.reconcile(key, "charge", "bill-id", 2, 3, "0.2")
        key = db.budget(uid, "科技", "编剧", "test", 5, 1)
        db.reconcile(key, "release", "no charge")
        with self.assertRaises(ValueError):
            db.reconcile(key, "release", "no charge")

    def test_state_api_and_boundary(self):
        client = studio.app.test_client()
        self.assertEqual(client.get("/state", base_url="http://other").status_code, 403)
        self.assertEqual(
            client.get("/state", base_url=studio.URL).get_json()["jobs"], []
        )
        self.assertEqual(
            client.post("/api/config", json={}, base_url=studio.URL).status_code, 403
        )

        def submit(op, body):
            return client.post(
                "/api/" + op,
                base_url=studio.URL,
                json=body,
                headers={"X-Local": "studio"},
            )

        uid = submit("save", {"job": self.j}).get_json()["id"]
        self.assertEqual(
            client.get("/version/" + uid + "/1", base_url=studio.URL).get_json()[
                "title"
            ],
            self.j["title"],
        )
        self.assertEqual(
            submit("cost", {"id": "../secrets", "素材": 0}).status_code, 400
        )
        self.assertEqual(
            submit("publish", {"id": uid, "confirm": True}).status_code, 400
        )
        self.assertEqual(
            client.get(
                "/media/" + uid + "/studio.sqlite3", base_url=studio.URL
            ).status_code,
            404,
        )
