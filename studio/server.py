"""Dashboard server: static files and a small JSON API over service.py. Listens on 127.0.0.1 only."""
from __future__ import annotations

import mimetypes
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, request, send_from_directory

from . import config, db, events, growth, metrics, publish, service

WEB = config.ROOT / "web"
app = Flask(__name__, static_folder=None)
app.json.ensure_ascii = False
app.json.sort_keys = False
worker: service.Worker | None = None
mimetypes.add_type("text/javascript", ".js")  # the Windows registry sometimes says text/plain


# ------------------------------------------------------------------ safety
@app.before_request
def guard():
    """Local use only. The Host check stops DNS rebinding; the custom header stops other websites from posting here."""
    if (urlsplit("//" + request.host).hostname or "") not in ("127.0.0.1", "localhost", "::1"):
        abort(403)
    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("Origin")
        if request.headers.get("X-Studio") != "1" or (origin and urlsplit(origin).netloc != request.host):
            abort(403)


@app.after_request
def headers(r):
    r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    if not request.path.startswith("/files/"):
        r.headers["Cache-Control"] = "no-store"
    return r


@app.errorhandler(Exception)
def oops(e):
    code = getattr(e, "code", None) or (400 if isinstance(e, (ValueError, KeyError, TypeError, StopIteration)) else 409 if isinstance(e, (events.Fatal, events.Waiting, ConnectionError)) else 500)
    msg = getattr(e, "description", None) or (f"缺少或不认识的内容：{e}" if isinstance(e, KeyError) else str(e))
    if code == 500:
        events.emit("system", "看板请求出错", level="error", status="failed", detail={"message": f"{type(e).__name__}: {e}", "path": request.path})
        msg = "看板出错了，详情在“流水”里"
    return jsonify(error=config.redact(msg)), code


@app.get("/")
def index():
    return send_from_directory(WEB, "index.html")


@app.get("/<path:name>")
def static_file(name):
    return send_from_directory(WEB, name)


@app.get("/files/<path:name>")
def files(name):
    # Rooted at the productions folder, so no path can climb up to the database next to it.
    return send_from_directory(config.data_dir() / "productions", name, conditional=True, as_attachment="download" in request.args)


# ------------------------------------------------------------------ read
def _money():
    m = metrics.company(30)
    rows = []
    for p in db.q("SELECT id, title, creator_id, status, created_at FROM productions WHERE version>0 OR id IN (SELECT DISTINCT production_id FROM ledger) ORDER BY created_at DESC LIMIT 200"):
        rows.append({**p, "economics": metrics.of_production(p["id"])})
    return {**m, "productions": rows, "ledger": db.q("SELECT * FROM ledger WHERE kind!='simulated' ORDER BY id DESC LIMIT 200"), "example": db.setting("ledger_check"),
            "tokens": db.q("SELECT role, provider, model, tokens_kind, COUNT(*) calls, SUM(cache_hit) hits, SUM(input_tokens) input, SUM(output_tokens) output, SUM(cached_tokens) cached, SUM(COALESCE(api_equivalent_micros,0))/1000000.0 equivalent "
                           "FROM model_calls GROUP BY role, provider, model, tokens_kind ORDER BY equivalent DESC")}


def _dist():
    rows = db.q("SELECT d.*, p.title, r.folder, r.posts FROM distributions d JOIN productions p ON p.id=d.production_id LEFT JOIN renders r ON r.production_id=d.production_id AND r.version=d.version ORDER BY d.id DESC LIMIT 200")
    return [{**r, "posts": None, "word": publish.WORDS[r["state"]], "receipts": [{**x, "detail": db.dec(x["detail"])} for x in db.q("SELECT * FROM receipts WHERE distribution_id=? ORDER BY id", r["id"])]} for r in rows]


def _events():
    a, sql, args = request.args, "SELECT * FROM events WHERE 1=1", []
    for col in ("role", "level", "production_id"):
        if a.get(col):
            sql, args = f"{sql} AND {col}=?", args + [a[col]]
    return [{**r, "detail": db.dec(r["detail"])} for r in db.q(sql + " ORDER BY id DESC LIMIT ?", *args, min(400, int(a.get("limit", 150))))]


def _growth():
    return {"decisions": [{**d, **{k: db.dec(d[k]) for k in ("basis", "before", "after", "outcome")}} for d in db.q("SELECT * FROM decisions ORDER BY id DESC LIMIT 60")],
            "rules": service.settings()["growth"], "samples": [{"creator_id": c["id"], "platform": t["platform"], "n": db.val("SELECT COUNT(*) FROM distributions WHERE creator_id=? AND platform=? AND mode='live' AND state IN ('private','public')", c["id"], t["platform"])}
                                                              for c in config.creators() for t in c["targets"]]}


READ = {"overview": lambda: {**service.overview(), "busy": bool(worker and worker.busy), "creators": [{k: c[k] for k in ("id", "name", "role", "color")} for c in config.creators()]},
        "topics": lambda: service.topic_list(request.args.get("creator") or None, request.args.get("scope") or None, request.args.get("platform") or None, request.args.get("status", "ranked"), request.args.get("sort", "score"), 150),
        "productions": lambda: service.productions(request.args.get("creator") or None, 200), "creators": service.creators, "money": _money, "distributions": _dist, "growth": _growth, "settings": service.settings, "events": _events,
        "doctor": service.doctor}


@app.get("/api/<name>")
def read(name):
    return jsonify(READ[name]() if name in READ else abort(404))


@app.get("/api/productions/<pid>")
def one(pid):
    return jsonify(service.production(pid))


# ------------------------------------------------------------------ write
def _collect(b):
    return service.collect(b.get("creator"))


DO = {
    "collect": _collect, "topic": lambda b: {"id": service.add_topic(b["creator"], b["title"], b["url"], b.get("note", ""))}, "direction": lambda b: {"id": service.set_direction(b["creator"], b["text"])},
    "direction-off": lambda b: service.drop_direction(int(b["id"])), "start": lambda b: service.start(b["creator"], b.get("topic"), token=str(b["token"])), "decide": lambda b: service.decide(b["id"], b["scope"], b["decision"], b.get("note", ""), b.get("version")),
    "script": lambda b: {"revision": service.edit_script(b["id"], b["script"], b.get("note", ""))}, "rerender": lambda b: service.rerender(b["id"]), "pause": lambda b: service.pause(b["id"]), "resume": lambda b: service.resume(b["id"]),
    "retry": lambda b: service.retry(b["id"]), "cancel": lambda b: service.cancel(b["id"]), "source": lambda b: service.add_source(b["id"], b["url"]), "rehearse": lambda b: service.rehearse(b["id"]),
    "approve-live": lambda b: service.approve_live(b["id"], b["platform"], b["visibility"]), "go-live": lambda b: service.go_live(int(b["distribution"])), "reconcile": lambda b: publish.reconcile(int(b["distribution"])),
    "resolve": lambda b: publish.resolve(int(b["distribution"]), bool(b["posted"]), b.get("url", "")), "posted": lambda b: publish.manual(b["id"], b["platform"], b["url"]), "budget": lambda b: service.set_budget(b.get("daily"), b.get("monthly"), b.get("per_video"), b.get("creators")),
    "setting": lambda b: service.set_setting(b["key"], b["value"]), "schedule": lambda b: service.set_schedule(b["creator"], b["times"]), "expense": lambda b: {"id": service.expense(b["category"], b["amount"], b["currency"], b.get("note", ""), b.get("id"))},
    "fx": lambda b: service.fx_update(), "release-hold": lambda b: service.release_hold(int(b["id"])), "metrics": lambda b: metrics.import_csv(b["csv"]), "sync": lambda b: metrics.sync(), "study": lambda b: [growth.study(c["id"]) for c in config.creators()] + (growth.verify() and []),
    "suggestion": lambda b: growth.apply(int(b["id"]), bool(b["accept"])), "weights": lambda b: {"id": growth.propose_weights(b["creator"], b["weights"], b.get("why", "手动调整"))}, "ledger-check": lambda b: _check()}


def _check():
    r = service.verify_ledger()
    db.set_setting("ledger_check", {**r, "at": db.now()})
    return r


@app.post("/api/do/<name>")
def do(name):
    if name not in DO:
        abort(404)
    out = DO[name](request.get_json(silent=True) or {})
    if worker:
        worker.wake.set()
    return jsonify(ok=True, result=out)


def serve(port: int = 8796, open_page: bool = False) -> int:
    global worker
    import socket
    import webbrowser

    from werkzeug.serving import make_server

    with socket.socket() as s:  # Windows lets two servers share a port, so ask first
        if s.connect_ex(("127.0.0.1", port)) == 0:
            print(f"端口 {port} 已被占用，请换一个：python mc.py serve --port {port + 1}")
            return 1
    srv = make_server("127.0.0.1", port, app, threaded=True)
    worker = service.Worker()
    worker.start()
    print(f"看板已启动：http://127.0.0.1:{port}  （按 Ctrl+C 停止）", flush=True)
    if open_page:
        webbrowser.open(f"http://127.0.0.1:{port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("已停止")
    return 0
