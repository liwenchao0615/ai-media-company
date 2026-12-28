"""Public-release and metric-age regression tests, using no accounts or network."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis_growth import signals
import sync_metrics


RELEASE = datetime(2024, 4, 1, 2, tzinfo=timezone.utc)


def measurement(hour, **kw):
    data = dict(
        platform="X",
        updated=(RELEASE + timedelta(hours=hour)).isoformat(),
        observed_fields=["qualified", "completion", "revenue"],
        qualified=200,
        completion=65,
        revenue=5,
    )
    data.update(kw)
    return data


def works(count=3):
    return [
        dict(
            category="科技",
            id=f"item{i}",
            topic={"source": "频道甲"},
            cost={"素材": 2},
            receipts=[
                dict(
                    platform="X",
                    public_verified=True,
                    public_id=str(i + 10),
                    published_at=RELEASE.isoformat(),
                )
            ],
            metrics={"X": measurement(24)},
            history=[],
        )
        for i in range(count)
    ]


class GrowthTests(unittest.TestCase):
    def test_three_verified_posts(self):
        self.assertEqual(signals(works(2), "科技"), [])
        self.assertEqual(signals(works(), "娱乐"), [])
        self.assertEqual(
            signals(works(), "科技"),
            [
                dict(
                    platform="X",
                    window=24,
                    source="频道甲",
                    hour=8,
                    samples=3,
                    qualified=200,
                    completion=65,
                    profit=3,
                    adjustment=0.08,
                )
            ],
        )

    def test_rejected_drafts_and_unverified_plans_do_not_count(self):
        for status in (
            "平台未接受 · 请核查",
            "已投递收件箱",
            "已上传 · 公开",
            "已发帖",
            "待定时",
        ):
            items = works()
            for item in items:
                item["receipts"][0].update(
                    public_verified=False,
                    visibility="public",
                    status=status,
                    at=RELEASE.isoformat(),
                    scheduled_at=RELEASE.isoformat(),
                )
            self.assertEqual(signals(items, "科技"), [])
        for k in ("published_at", "public_id", "public_verified"):
            items = works()
            items[0]["receipts"][0].pop(k)
            self.assertEqual(signals(items, "科技"), [])

    def test_duplicates_do_not_raise_sample_count(self):
        item = works(1)[0]
        self.assertEqual(signals([item, item, item], "科技"), [])
        items = works()
        self.assertEqual(signals(items + [deepcopy(items[0])], "科技")[0]["samples"], 3)
        mismatch = deepcopy(items[0])
        mismatch["topic"]["source"] = "不同来源"
        self.assertEqual(signals(items + [mismatch], "科技"), [])

    def test_nearest_history_points_for_three_windows(self):
        items = works()
        for item in items:
            item["history"] = [
                measurement(24.5, revenue=1),
                measurement(25, revenue=1000),
                measurement(70, qualified=30),
                measurement(72, qualified=333),
                measurement(74, qualified=88),
                measurement(80, qualified=1),
            ]
            item["metrics"]["X"] = measurement(168, revenue=2)
        self.assertEqual(
            [
                (r["window"], r["samples"], r["qualified"], r["adjustment"])
                for r in signals(items, "科技")
            ],
            [(24, 3, 200, -0.05), (72, 3, 333, 0.08), (168, 3, 200, 0)],
        )

    def test_partial_updates_do_not_refresh_stale_revenue(self):
        items = works()
        for item in items:
            item["history"] = [measurement(24)]
            item["metrics"]["X"] = measurement(72, observed_fields=["likes", "views"])
        self.assertEqual([r["window"] for r in signals(items, "科技")], [24])
        items[0]["history"][0].pop("observed_fields")
        self.assertEqual(signals(items, "科技"), [])

    def test_actual_observation_precedes_late_manual_entry(self):
        items = works()
        for item in items:
            item["metrics"]["X"] = measurement(
                72, observed_at=measurement(24)["updated"]
            )
        self.assertEqual([r["window"] for r in signals(items, "科技")], [24])
        items[0]["metrics"]["X"] = measurement(
            72, observed_at=measurement(168)["updated"]
        )
        self.assertFalse(signals(items, "科技"))

    def test_missing_or_invalid_data_is_not_silently_imputed(self):
        for invalid in (
            dict(completion=101),
            dict(qualified=-1),
            dict(revenue=None),
            dict(qualified=1.5),
            dict(updated="no date"),
            dict(updated="2024-04-02T02:00:00"),
            dict(public_id="99"),
            dict(revenue=float("inf")),
        ):
            items = works()
            items[0]["metrics"]["X"].update(invalid)
            self.assertEqual(signals(items, "科技"), [])
        for patch in (dict(demo=True), dict(cost={}), dict(topic={"source": "频道乙"})):
            items = works()
            items[0].update(patch)
            self.assertEqual(signals(items, "科技"), [])

    def test_id_scope_is_per_platform_and_only_public_destinations_share_cost(self):
        items = works()
        for item in items:
            item["receipts"].append({**item["receipts"][0], "platform": "TikTok"})
            item["receipts"].append({"platform": "YouTube", "visibility": "private"})
            item["metrics"]["TikTok"] = measurement(24, platform="TikTok")
        self.assertEqual(
            [(r["platform"], r["profit"]) for r in signals(items, "科技")],
            [("TikTok", 4), ("X", 4)],
        )

    def test_sync_tracks_observed_fields_for_each_update(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            when = measurement(24)["updated"]
            sync_metrics.save(
                folder,
                "X",
                {"qualified": 123, "completion": 40, "revenue": 0, "observed_at": when},
            )
            sync_metrics.save(
                folder,
                "X",
                {"likes": 0, "views": 500, "revenue": None, "completion": ""},
            )
            latest = sync_metrics.read(folder / "metrics.json", {})["X"]
            old, new = sync_metrics.read(folder / "history.json", [])
        self.assertEqual(old["observed_fields"], ["completion", "qualified", "revenue"])
        self.assertEqual(old["observed_at"], when)
        self.assertNotIn("observed_at", latest)
        self.assertEqual(new["observed_fields"], ["likes", "views"])
        self.assertEqual(latest["observed_fields"], new["observed_fields"])
        self.assertEqual((latest["revenue"], latest["completion"]), (0, 40))


if __name__ == "__main__":
    unittest.main()
