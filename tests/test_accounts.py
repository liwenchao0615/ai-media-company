"""Tokens: refresh, rotation, revocation, encryption, redaction. A stand-in token server answers; no real account is involved."""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

import pytest
from studio import accounts, config, db, events, vault


@pytest.fixture
def issuer(monkeypatch):
    """Hands out a new refresh token each time and rejects a used one, like TikTok and X do."""
    class S:
        good, status, asked = "refresh-0", 200, []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            b = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
            S.asked.append(b)
            code, body = S.status, {"error": "invalid_grant"}
            if code == 200 and b["refresh_token"] == S.good:
                S.good = f"refresh-{len(S.asked)}"
                body = {"access_token": f"access-{len(S.asked)}", "refresh_token": S.good, "expires_in": 7200}
            elif code == 200:
                code = 400
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())
    S.asked = []
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setitem(accounts.OAUTH["x"], "token", f"http://127.0.0.1:{srv.server_port}/token")
    monkeypatch.setenv("X_CLIENT_ID", "public-client-id")
    accounts.remember("account:x:a", {"refresh_token": "refresh-0", "user_id": "7"})
    yield S
    srv.shutdown()


def test_a_token_is_refreshed_once_and_the_new_one_is_kept(issuer):
    got = []
    ts = [threading.Thread(target=lambda: got.append(accounts.token("x", "a"))) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert set(got) == {"access-1"} and len(issuer.asked) == 1 and accounts.info("x", "a")["refresh_token"] == "refresh-1" and accounts.info("x", "a")["user_id"] == "7"
    accounts.remember("account:x:a", {**accounts.info("x", "a"), "expires_at": time.time() - 1})
    assert accounts.token("x", "a") == "access-2"


def test_a_revoked_account_raises_an_alert_that_clears_itself(issuer):
    issuer.good = "someone-revoked-it"
    with pytest.raises(events.Fatal, match="重新授权"):
        accounts.token("x", "a")
    assert db.one("SELECT 1 FROM alerts WHERE key='auth:x:a' AND closed_at IS NULL")
    issuer.good = "refresh-0"
    accounts.token("x", "a")
    assert not db.one("SELECT 1 FROM alerts WHERE key='auth:x:a' AND closed_at IS NULL")


def test_an_outage_is_not_a_revocation(issuer):
    issuer.status = 503
    with pytest.raises(ConnectionError):
        accounts.token("x", "a")
    assert not db.q("SELECT 1 FROM alerts") and accounts.connected("x", "a")


def test_not_configured_says_which_setting_is_missing():
    with pytest.raises(events.Fatal, match="还没有授权"):
        accounts.token("youtube", "nobody")
    with pytest.raises(events.Fatal, match="YOUTUBE_CLIENT_ID.*docs/accounts.md"):
        accounts.connect("youtube", "a")


def test_tokens_are_not_readable_on_disk_or_in_the_log(monkeypatch):
    accounts.remember("account:x:a", {"refresh_token": "SUPER-SECRET-TOKEN-123"})
    f = config.data_dir() / "private" / "vault.bin"
    assert f.exists() and (sys.platform != "win32" or b"SUPER-SECRET" not in f.read_bytes())
    monkeypatch.setenv("LLM_API_KEY", "sk-live-abcdefghijklmnop")
    events.emit("system", "x", detail={"headers": "Authorization: Bearer abc.def.ghijklmnop", "url": "https://a/?access_token=zzzzzzzzzz", "k": "sk-live-abcdefghijklmnop", "deep": [{"refresh_token": "plain-looking-value"}]})
    log = json.dumps(db.q("SELECT * FROM events"))
    assert "ghijklmnop" not in log and "zzzzzzzzzz" not in log and "plain-looking" not in log and "已隐藏" in db.val("SELECT detail FROM events")
    accounts.disconnect("x", "a")
    assert not accounts.connected("x", "a") and vault.names() == []
