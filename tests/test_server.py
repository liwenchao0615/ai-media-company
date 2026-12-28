"""The dashboard's own API: safety checks, every button wired to a real action, nothing secret in a reply."""
import json
import re

import pytest
from studio import accounts, config, db, server

OK = {"X-Studio": "1", "Host": "127.0.0.1:8796"}


@pytest.fixture
def web():
    c = server.app.test_client()

    class W:
        def get(self, path, **h):
            return c.get(path, headers={**OK, **h})

        def do(self, name, body=None, **h):
            return c.post(f"/api/do/{name}", json=body or {}, headers={**OK, **h})
    return W()


def test_every_button_on_the_page_has_a_backend():
    js = (config.ROOT / "web" / "app.js").read_text(encoding="utf-8")
    used = set(re.findall(r'\bact\("([a-z-]+)"', js))
    assert used and used == set(server.DO), used ^ set(server.DO)


def test_other_websites_cannot_use_it(web):
    assert web.get("/api/overview", Host="evil.example").status_code == 403
    assert web.do("ledger-check", **{"X-Studio": "0"}).status_code == 403
    assert web.do("ledger-check", Origin="https://evil.example").status_code == 403
    assert web.do("ledger-check", Origin="http://127.0.0.1:8796").status_code == 200


def test_files_stop_at_the_videos(web, production):
    production()
    assert web.get("/files/ams-20261228-test-0001/v1/video.mp4", Range="bytes=0-9").status_code == 206
    for p in ("/files/../studio.db", "/files/..%2fstudio.db", "/files/%2e%2e/private/vault.bin", "/../config/company.yaml", "/files/C:/Windows/win.ini"):
        assert web.get(p).status_code in (400, 403, 404), p


def test_every_page_loads_empty_and_full(web, made):
    for n in server.READ:
        r = web.get(f"/api/{n}")
        assert r.status_code == 200, (n, r.json)
    assert web.get("/").status_code == 200 and web.get("/app.js").content_type.startswith("text/javascript")
    d = web.get(f"/api/productions/{made}").json
    assert d["claims"] and d["distributions"] and d["economics"]["revenue"] is None


def test_no_secret_ever_reaches_the_page(web, monkeypatch):
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "GOCSPX-very-secret-value")
    monkeypatch.setenv("LLM_API_KEY", "sk-very-secret-value-123456")
    accounts.remember("account:youtube:tech-main", {"refresh_token": "1//very-secret-refresh"})
    for n in server.READ:
        assert "very-secret" not in web.get(f"/api/{n}").get_data(as_text=True), n


def test_the_whole_job_can_be_driven_from_the_page(web, quick, desk_):
    pid = desk_.begin()
    desk_.run(pid)
    assert web.do("decide", {"id": pid, "scope": "final", "decision": "revise", "note": ""}).status_code in (400, 409)
    assert web.do("decide", {"id": pid, "scope": "final", "decision": "approve", "version": 1}).status_code == 200
    desk_.run(pid)
    assert web.do("rehearse", {"id": pid}).status_code == 200
    r = web.do("approve-live", {"id": pid, "platform": "youtube", "visibility": "private"}).json["result"]
    assert r["blocked"] and web.do("go-live", {"distribution": r["distribution"]["id"]}).status_code >= 400
    assert web.do("posted", {"id": pid, "platform": "tiktok", "url": "https://www.tiktok.com/@a/video/9"}).status_code == 200
    csv = "链接,播放,收入,币种,收入状态\nhttps://www.tiktok.com/@a/video/9,500,1.2,CNY,已结算\n"
    assert web.do("metrics", {"csv": csv}).json["result"]["imported"] == 1
    m = web.get("/api/money").json
    assert m["revenue"] == 1.2 and m["productions"][0]["economics"]["totals"]["plays"] == 500


def test_settings_from_the_page(web):
    assert web.do("budget", {"daily": 3, "monthly": 50, "per_video": 1}).status_code == 200 and web.get("/api/settings").json["budget"] == {"day": 3, "month": 50, "item": 1}
    assert web.do("schedule", {"creator": "sports", "times": ["07:15"]}).status_code == 200
    assert web.do("direction", {"creator": "sports", "text": "多讲防守"}).status_code == 200
    assert web.do("expense", {"category": "素材", "amount": 9.9, "currency": "CNY"}).status_code == 200 and db.val("SELECT SUM(amount_micros) FROM ledger") == 9_900_000
    for name, bad in (("budget", {"daily": -1}), ("setting", {"key": "secret_backdoor", "value": 1}), ("schedule", {"creator": "nobody", "times": []}), ("expense", {"category": "x", "amount": -1, "currency": "CNY"}), ("start", {}), ("nothing", {})):
        assert web.do(name, bad).status_code in (400, 404, 409), name


def test_a_crash_is_logged_and_not_shown(web, monkeypatch):
    monkeypatch.setitem(server.READ, "topics", lambda: (_ for _ in ()).throw(RuntimeError("inner detail")))
    r = web.get("/api/topics")
    assert r.status_code == 500 and "inner detail" not in r.get_data(as_text=True) and "inner detail" in json.dumps(db.q("SELECT detail FROM events"))
