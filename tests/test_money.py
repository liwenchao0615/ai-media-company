"""Ledger, budgets and unit economics."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from studio import config, db, demo, events, flow, llm, metrics, money, publish, service


# ------------------------------------------------------------------ a paid model endpoint on this PC
class Paid:
    def __init__(self):
        self.calls, self.mode, story = [], [], demo.story()["answers"]
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                sys_msg, user = body["messages"][0]["content"], body["messages"][1]["content"]
                role = "editor" if '"pick"' in sys_msg else "researcher" if '"enough"' in sys_msg else "writer" if '"cover"' in sys_msg else "reviewer"
                outer.calls.append(role)
                mode = outer.mode.pop(0) if outer.mode else "ok"
                if mode == "drop":
                    self.close_connection = True
                    return
                if mode == "500":
                    self.send_response(500)
                    self.end_headers()
                    return
                text = "sorry, no JSON {" if mode == "junk" else json.dumps(demo.reply({"answers": story}, {"role": role, "prompt": user}), ensure_ascii=False)
                raw = json.dumps({"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 10000, "completion_tokens": 2000}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def paid(monkeypatch):
    p = Paid()
    monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{p.srv.server_port}/v1")
    monkeypatch.setenv("LLM_MODEL", "paid-test")
    monkeypatch.setitem(config.models()["prices"], "paid-test", {"input": 2.0, "output": 10.0, "cached": 0.2})
    monkeypatch.setattr(events.time, "sleep", lambda s: None)
    yield p
    p.srv.shutdown()


EACH = 10000 * 2 / 1e6 + 2000 * 10 / 1e6  # 0.04 USD


def test_paid_calls_are_reserved_then_settled_at_the_real_usage(paid, quick, desk_):
    pid = desk_.begin()
    assert desk_.run(pid)["wait_kind"] == "final"
    rows = db.q("SELECT * FROM ledger WHERE cash=1")
    assert [r["role"] for r in rows] == ["editor", "researcher", "writer", "reviewer"] == paid.calls
    assert all(r["amount_micros"] == money.micros(EACH) and r["kind"] == "measured" and r["currency"] == "USD" for r in rows)
    assert money.spent(cash=True) == 4 * money.convert(money.micros(EACH), "USD")
    assert {r["state"] for r in db.q("SELECT state FROM reservations")} == {"settled"} and db.val("SELECT COUNT(*) FROM reservations") == 4


def test_budget_exhaustion_pauses_and_a_raise_resumes(paid, quick, desk_):
    service.set_budget(daily=0)
    pid = desk_.begin()
    p = desk_.run(pid)
    assert (p["status"], p["wait_kind"]) == ("waiting", "budget") and paid.calls == []
    assert db.one("SELECT 1 FROM alerts WHERE key LIKE 'budget:%' AND closed_at IS NULL")
    for _ in range(3):
        service.tick(scheduled=False)
    assert paid.calls == []
    service.set_budget(daily=10)
    assert desk_.run(pid)["wait_kind"] == "final" and len(paid.calls) == 4
    assert not db.one("SELECT 1 FROM alerts WHERE key LIKE 'budget:%' AND closed_at IS NULL")


def test_the_item_limit_stops_one_video_part_way(paid, quick, desk_):
    service.set_budget(per_video=.7)  # each call costs about 0.27 CNY
    pid = desk_.begin()
    assert desk_.run(pid)["wait_kind"] == "budget"
    n = len(paid.calls)
    assert 0 < n < 4 and money.spent(pid=pid, cash=True) <= money.micros(.7)
    service.set_budget(per_video=5)
    assert desk_.run(pid)["wait_kind"] == "final" and len(paid.calls) == 4  # finished steps were not bought twice


def test_two_workers_cannot_spend_the_last_of_a_budget():
    service.set_budget(daily=.10)
    got, gate = [], threading.Barrier(8)

    def go():
        gate.wait()
        try:
            got.append(money.reserve(.06, currency="CNY", purpose="race"))
        except events.Waiting:
            got.append(None)
    ts = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sum(x is not None for x in got) == 1


def test_an_unusable_reply_is_still_booked(paid, quick, desk_):
    paid.mode = ["junk"]
    pid = desk_.begin()
    desk_.run(pid)
    assert paid.calls[:2] == ["editor", "editor"] and money.spent(pid=pid, cash=True) == 5 * money.convert(money.micros(EACH), "USD")


def test_a_refused_call_costs_nothing(paid, quick, desk_):
    paid.mode = ["500"]
    pid = desk_.begin()
    desk_.run(pid)
    assert len(paid.calls) == 5 and money.spent(pid=pid, cash=True) == 4 * money.convert(money.micros(EACH), "USD")


def test_a_lost_receipt_keeps_its_budget_until_someone_checks(paid, quick, desk_):
    paid.mode = ["drop"]
    desk_.run(desk_.begin())
    held = db.q("SELECT * FROM reservations WHERE state='held'")
    assert len(held) == 1 and db.one("SELECT 1 FROM alerts WHERE key=?", f"hold:{held[0]['id']}")
    service.release_hold(held[0]["id"])
    assert money.budget_state()["held"] == 0


def test_the_same_question_is_not_bought_twice(paid, monkeypatch):
    schema = llm.obj(verdict=llm.S, summary=llm.S, support=llm.arr(llm.obj(scene=llm.I, supported=llm.B, why=llm.S)), issues=llm.arr(llm.S))
    a = llm.call("reviewer", tier="review", purpose="t", system="s", prompt="p", schema=schema)
    b = llm.call("reviewer", tier="review", purpose="t", system="s", prompt="p", schema=schema)
    assert a[0] == b[0] and b[1]["cached"] and len(paid.calls) == 1


def test_a_model_without_a_price_is_refused(paid, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "mystery")
    with pytest.raises(events.Fatal, match="没有单价"):
        llm.call("writer", tier="write", purpose="t", system="s", prompt="p", schema=llm.obj(a=llm.S))


# ------------------------------------------------------------------ arithmetic
def test_the_worked_example_stays_out_of_the_live_ledger():
    r = service.verify_ledger()
    assert r["ok"] and r["got"] == {"cost": 6.0, "revenue": 8.0, "profit": 2.0, "roi": 0.333333, "break_even_views": 3000}
    assert db.val("SELECT COUNT(*) FROM ledger") == 0 and money.spent() == 0 and metrics.company()["revenue"] is None


def test_zero_denominators_give_no_answer_instead_of_a_wrong_one():
    M = money.M
    assert money.economics(0, 5 * M, 100, M)["roi"] is None
    e = money.economics(6 * M, None, 0, None)
    assert (e["profit"], e["roi"], e["cost_per_1000"], e["break_even_views"]) == (None,) * 4
    assert money.economics(6 * M, 0, 1000, 2 * M) == {"cost": 6.0, "revenue": 0.0, "profit": -6.0, "roi": -1.0, "cost_per_1000": 6.0, "break_even_views": 3000}


def test_currencies():
    db.set_setting("fx", {"USD": {"rate": 7, "as_of": "2026-01-01", "source": "test"}})
    money.record("x", 2, currency="USD", kind="measured", role="finance")
    money.record("x", 1, currency="CNY", kind="measured", role="finance")
    assert money.spent() == 15 * money.M
    db.set_setting("fx", {"USD": {"rate": 8, "as_of": "2026-01-02", "source": "test"}})
    assert money.spent() == 15 * money.M  # a booked row keeps the rate of its day
    with pytest.raises(ValueError, match="汇率"):
        money.record("x", 1, currency="GBP", kind="measured", role="finance")


def test_subscriptions_are_booked_once_a_day():
    service.set_setting("subscriptions", [{"name": "助手", "monthly": 30, "currency": "CNY"}])
    n = db.val("SELECT COUNT(*) FROM ledger")
    metrics.accrue()
    metrics.accrue()
    assert n == 1 == db.val("SELECT COUNT(*) FROM ledger") and db.one("SELECT cash, kind FROM ledger") == {"cash": 0, "kind": "estimated"}


def test_three_platforms_share_one_production_cost(production):
    p = production()
    money.record("制作", 6, currency="CNY", kind="measured", role="finance", pid=p["id"])
    ids = [publish.manual(p["id"], x, f"https://example.com/{x}")["id"] for x in ("youtube", "tiktok", "x")]
    for d in ids:
        metrics.add(d, kind="measured", source="t", qualified_views=1000, revenue=3, currency="CNY", revenue_status="settled")
    e = metrics.of_production(p["id"])
    assert (e["cost"], e["revenue"], e["profit"], e["roi"]) == (6.0, 9.0, 3.0, 0.5)
    assert metrics.company()["cost"] == 6.0 and e["cost_per_1000"] == 2.0


def test_a_rehearsed_video_books_only_estimated_electricity(made):
    assert db.q("SELECT DISTINCT kind, cash FROM ledger") == [{"kind": "estimated", "cash": 0}]
    assert metrics.of_production(made)["revenue_status"] == "none" and flow.prod(made)["status"] == "done"