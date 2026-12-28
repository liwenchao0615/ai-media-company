"""Platform numbers: cumulative totals, partial updates, imports."""
import pytest
from studio import db, metrics, money, publish


@pytest.fixture
def post(production):
    p = production()
    return p, publish.manual(p["id"], "youtube", "https://www.youtube.com/shorts/abc")["id"]


def test_a_partial_update_keeps_the_revenue(post):
    p, d = post
    metrics.add(d, kind="measured", source="t", at="2026-12-01T00:00:00Z", plays=1000, qualified_views=600, revenue=1.5, currency="USD", revenue_status="estimated", completion=61.5)
    metrics.add(d, kind="measured", source="t", at="2026-12-02T00:00:00Z", plays=1800)
    m = metrics.merged(d)
    assert (m["plays"], m["qualified_views"], m["revenue_micros"], m["currency"], m["completion"]) == (1800, 600, 1_500_000, "USD", 61.5)
    assert metrics.of_production(p["id"])["revenue"] == pytest.approx(1.5 * float(money.fx("USD")))


def test_cumulative_snapshots_are_never_added_up(post):
    p, d = post
    for i, (v, r) in enumerate(((1000, 1), (2500, 2), (4000, 8)), 1):
        metrics.add(d, kind="measured", source="t", at=f"2026-12-0{i}T00:00:00Z", qualified_views=v, revenue=r, currency="CNY", revenue_status="settled")
    e = metrics.of_production(p["id"])
    assert e["totals"]["qualified_views"] == 4000 and e["revenue"] == 8.0 and metrics.company()["revenue"] == 8.0


def test_daily_revenue_is_the_increase(post):
    from datetime import datetime, timedelta, timezone
    _, d = post
    now = datetime.now(timezone.utc)
    for back, r in ((2, 3), (1, 5), (0, 9)):
        metrics.add(d, kind="measured", source="t", at=db.iso(now - timedelta(days=back)), revenue=r, currency="CNY", revenue_status="settled")
    assert [x["revenue"] for x in metrics.company(3)["days"]] == [3.0, 2.0, 4.0]


def test_missing_revenue_is_pending_not_zero(post):
    p, d = post
    e = metrics.of_production(p["id"])
    assert (e["revenue"], e["profit"], e["roi"], e["revenue_status"]) == (None, None, None, "pending")
    metrics.add(d, kind="measured", source="t", plays=10)
    assert metrics.of_production(p["id"])["revenue_status"] == "pending"
    metrics.add(d, kind="measured", source="t", revenue=0, currency="CNY", revenue_status="settled")
    assert metrics.of_production(p["id"])["revenue"] == 0.0  # a reported zero is a number


def test_view_counts_stay_apart(post):
    p, d = post
    metrics.add(d, kind="measured", source="t", impressions=9000, plays=3000, qualified_views=1200, monetizable_views=700)
    t = metrics.of_production(p["id"])["totals"]
    assert (t["impressions"], t["plays"], t["qualified_views"], t["monetizable_views"]) == (9000, 3000, 1200, 700)


def test_rehearsals_and_bad_numbers_are_refused(production, post):
    r = publish.plan(production("ams-20261228-test-0002"), "rehearsal")[0]
    with pytest.raises(ValueError, match="排练"):
        metrics.add(r["id"], kind="measured", source="t", plays=5)
    for bad in ({"plays": -1}, {"plays": 1.5}, {"revenue": 3, "currency": "CNY"}, {"revenue": 3, "currency": "ABC", "revenue_status": "settled"}, {"likez": 1}, {}, {"completion": 900}):
        with pytest.raises(ValueError):
            metrics.add(post[1], kind="measured", source="t", **bad)
    assert not db.q("SELECT 1 FROM metric_snapshots")


def test_simulated_numbers_never_reach_the_totals(post):
    p, d = post
    money.record("假的", 99, currency="CNY", kind="simulated", role="finance", pid=p["id"])
    metrics.add(d, kind="simulated", source="t", plays=10**6, revenue=500, currency="CNY", revenue_status="settled")
    assert metrics.company()["revenue"] is None and metrics.company()["cost"] == 0 and metrics.of_production(p["id"])["totals"]["plays"] is None


def test_importing_a_table(post):
    text = ("链接,时间,播放,合格播放,完播率,收入,币种,收入状态\n"
            "https://www.youtube.com/shorts/abc,2026-12-20 08:00,\"4,000\",3000,63.5%,8,CNY,已结算\n"
            "https://www.youtube.com/shorts/abc,2026-12-21 08:00,4200,,,,,\n"
            "https://www.youtube.com/shorts/none,2026-12-21 08:00,1,,,,,\n")
    r = metrics.import_csv(text)
    m = metrics.merged(post[1])
    assert r["imported"] == 2 and "第 4 行" in r["errors"][0] and (m["plays"], m["qualified_views"], m["revenue_micros"], m["revenue_status"]) == (4200, 3000, 8_000_000, "settled")