"""Local dashboard. No publishing or credential endpoints."""

import os, sys, json, threading, time, webbrowser, urllib.request
from flask import Flask, request, jsonify, send_file, abort
from filelock import Timeout
from waitress import create_server
import agents, operations as ops, ledger as db

PORT = int((os.environ.get("STUDIO_PORT") or "").strip() or "8797")
HOST = "127.0.0.1:" + str(PORT)
URL = "http://" + HOST
app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 180000
task = {"busy": False, "text": "空闲", "stamp": "", "error": "", "result": ""}
mutex = threading.RLock()
ASYNC = {
    "refresh": "读取频道",
    "ai": "本地写稿",
    "approve": "制作与预演",
    "demo": "合成示例",
    "retry": "重试任务",
    "resume": "恢复任务",
    "reject": "退稿处理",
}


def begin(desc, func):
    with mutex:
        db.need(not task["busy"], "正在处理其他任务，请稍后再试")
        task.update(busy=True, text=desc, error="", result="", stamp=db.now())

    def target():
        error = ""
        result = ""
        try:
            result = func() or ""
        except Exception as e:
            error = "该作品正在处理" if isinstance(e, Timeout) else db.clean_error(e)
            db.log("系统", desc + " · " + error, flag="失败")
        finally:
            with mutex:
                task.update(
                    busy=False, text="空闲", stamp=db.now(), error=error, result=result
                )

    threading.Thread(target=target, daemon=True).start()


def recover():
    with db.db() as conn:
        items = conn.execute(
            "SELECT id,stage FROM works WHERE paused=0 AND stage IN ('rendering','rehearsal','approved','checking','planning','writing')"
        ).fetchall()
    for r in items:
        uid = r["id"]
        if r["stage"] in ("planning", "writing") and db.content(db.get(uid)).get(
            "allowCloud"
        ):
            agents.pause(uid)
            db.log("调度", "云端任务中断，请先查明费用再继续", uid, "暂停")
            continue
        try:
            agents.run(uid)
        except Timeout:
            continue
        except Exception as e:
            db.log("调度", db.clean_error(e), uid, "失败")


def worker():
    while True:
        time.sleep(25)
        with mutex:
            if task["busy"]:
                continue
            c = db.config()
            if c["refresh"] or c["drafts"]:
                begin("检查排期", ops.schedule_once)


@app.before_request
def local():
    if request.host != HOST:
        abort(403)
    if request.method == "POST" and (
        not request.is_json
        or request.headers.get("X-Local") != "studio"
        or request.headers.get("Origin", URL) != URL
    ):
        abort(403)


@app.after_request
def secure(r):
    r.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; script-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        }
    )
    return r


@app.get("/")
def home():
    return send_file(db.BASE / "index.html")


@app.get("/<file>")
def assets(file):
    if file not in ("style.css", "app.js"):
        abort(404)
    return send_file(
        db.BASE / file,
        mimetype="application/javascript" if file.endswith("js") else "text/css",
    )


@app.get("/media/<uid>/<file>")
def media(uid, file):
    if file not in (
        "video.mp4",
        "cover.jpg",
        "captions.srt",
        "job.json",
        "posts.json",
        "render.json",
    ):
        abort(404)
    d = db.DATA / db.safe_id(uid)
    f = d / file
    if not f.is_file() or f.resolve().parent != d:
        abort(404)
    return send_file(
        f, conditional=True, as_attachment=file.endswith((".srt", ".json"))
    )


@app.get("/version/<uid>/<int:rev>")
def old(uid, rev):
    with db.db() as c:
        r = c.execute(
            "SELECT document FROM versions WHERE uid=? AND revision=?",
            (db.safe_id(uid), rev),
        ).fetchone()
    if not r:
        abort(404)
    return jsonify(json.loads(r[0]))


@app.get("/state")
def state():
    return jsonify(ops.state(task.copy()))


@app.get("/status")
def status():
    return jsonify(**task, studio="ai-media-company", version="2.0.0")


@app.post("/api/<op>")
def cmd(op):
    body = request.get_json()
    db.need(isinstance(body, dict), "需要 JSON 对象")
    if op in ASYNC:
        begin(ASYNC[op], lambda: ops.act(op, body))
        return jsonify(ok=True, async_task=True)
    result = ops.act(op, body)
    if isinstance(result, dict):
        return jsonify(ok=True, **result)
    return jsonify(ok=True, id=result)


@app.errorhandler(Timeout)
def locked(e):
    return jsonify(error="此任务正在处理，请勿重复提交"), 409


@app.errorhandler(TypeError)
@app.errorhandler(KeyError)
@app.errorhandler(AttributeError)
@app.errorhandler(ValueError)
@app.errorhandler(RuntimeError)
def invalid(e):
    return jsonify(error=db.clean_error(e)), 400


def main():
    db.init()
    if "--open" in sys.argv:
        try:
            op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with op.open(URL + "/status", timeout=1) as f:
                if json.load(f).get("studio") == "ai-media-company":
                    webbrowser.open(URL)
                    return
        except Exception:
            pass
    server = create_server(app, host="127.0.0.1", port=PORT, threads=6)
    begin("恢复未完成的本地任务", recover)
    threading.Thread(target=worker, daemon=True).start()
    print("一人片场 · " + URL + "  |  Ctrl+C 停止服务", flush=True)
    if "--open" in sys.argv:
        webbrowser.open(URL)
    server.run()


if __name__ == "__main__":
    main()
