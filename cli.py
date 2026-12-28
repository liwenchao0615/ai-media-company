"""Headless interface. Uses the same service layer as the dashboard."""

from pathlib import Path
import json, sys, argparse
import operations as ops, ledger as db, agents, writer


def parser():
    a = argparse.ArgumentParser(description="一人片场 · 本地生产与预演")
    p = a.add_subparsers(dest="cmd", required=True)
    for name in ("init", "status", "refresh", "list", "tick", "advice"):
        p.add_parser(name)
    for name in ("demo", "recommend"):
        g = p.add_parser(name)
        g.add_argument("--category", default="科技")
    g = p.add_parser("topics")
    g.add_argument("--category")
    g.add_argument("--limit", type=int, default=5)
    g.add_argument(
        "--sort", choices=["growth", "views", "published", "score"], default="score"
    )
    g = p.add_parser("draft")
    g.add_argument("--url", required=True)
    g.add_argument("--angle", default="")
    g.add_argument("--evidence", default="")
    g.add_argument("--rights", default="")
    g.add_argument("--use-paid-writer", action="store_true")
    g = p.add_parser("save")
    g.add_argument("file", type=Path)
    g.add_argument("--id")
    g.add_argument("--revision", type=int)
    g.add_argument("--note", default="编辑提交")
    for name in ("pause", "resume", "retry", "approve", "reject", "show", "preview"):
        g = p.add_parser(name)
        g.add_argument("--id", required=True)
        if name in ("reject", "approve"):
            g.add_argument("--revision", required=True, type=int)
        if name == "approve":
            g.add_argument("--reviewed", action="store_true", required=True)
        if name == "reject":
            g.add_argument("--note", required=True)
            g.add_argument("--rewrite", action="store_true")
        if name == "preview":
            g.add_argument("--platform", choices=db.PLAT, required=True)
    for name in ("lead", "config", "metrics", "cost"):
        g = p.add_parser(name)
        g.add_argument("file", type=Path)
    p.add_parser("holds")
    g = p.add_parser("reconcile")
    g.add_argument("--key", required=True)
    g.add_argument("--decision", choices=["release", "charge"], required=True)
    g.add_argument("--reference", required=True)
    for k in ("inp", "out"):
        g.add_argument("--" + k, type=int, default=0)
    g.add_argument("--amount", default="0")
    g = p.add_parser("record-public")
    for k in ("id", "platform", "public-id", "published-at", "url"):
        g.add_argument("--" + k, required=True)
    g.add_argument("--verified", action="store_true", required=True)
    return a


def main():
    opts = vars(parser().parse_args())
    op = opts.pop("cmd")
    db.init()
    if op == "record-public":
        return ops.public_record(
            opts["id"],
            opts["platform"],
            opts["public_id"],
            opts["published_at"],
            opts["url"],
        )
    if op == "holds":
        with db.db() as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM reservations WHERE status IN ('unknown','held')"
                )
            ]
    if op == "reconcile":
        db.reconcile(**opts)
        return {"ok": True}
    if op in ("init", "status"):
        return {
            "version": "2.0.0",
            "model": writer.available(),
            "profiles": [p["name"] for p in db.profiles],
            "topics": len(ops.topics()["rows"]),
            "works": len(ops.jobs_data()[0]),
            "config": db.config(),
        }
    if op == "topics":
        items = [
            r
            for r in ops.topics()["rows"]
            if not opts["category"] or r["category"] == opts["category"]
        ]
        field = opts["sort"]
        items.sort(
            key=lambda q: q[field] if q.get(field) != None else -1e12, reverse=True
        )
        return [
            {
                k: r.get(k)
                for k in (
                    "title",
                    "category",
                    "url",
                    "platform",
                    "source",
                    "views",
                    "growth",
                    "published",
                    "collected",
                    "reason",
                )
            }
            for r in items[: opts["limit"]]
        ]
    if op == "show":
        return next(
            (j for j in ops.jobs_data()[0] if j["id"] == opts["id"]),
            {"error": "作品不存在"},
        )
    if op == "list":
        return [
            {
                k: j[k]
                for k in (
                    "id",
                    "category",
                    "title",
                    "status",
                    "revision",
                    "tokens",
                    "finance",
                )
            }
            for j in ops.jobs_data()[0]
        ]
    if op == "tick":
        return {"new": ops.schedule_once()}
    if op == "advice":
        return ops.advice(ops.jobs_data()[0])
    if op == "approve":
        opts["confirm"] = opts.pop("reviewed")
    if op == "draft":
        if opts.pop("use_paid_writer"):
            import providers

            db.need(providers.enabled(), "需先确认价格与云端模型配置")
            row = next(
                (r for r in ops.topics()["rows"] if r["url"] == opts["url"]), None
            )
            db.need(row, "找不到选题")
            return {
                "id": agents.start(
                    row,
                    opts["angle"],
                    opts["evidence"],
                    opts["rights"],
                    allow_cloud=True,
                )
            }
        op = "ai"
    if "file" in opts:
        f = opts.pop("file")
        db.need(f.is_file(), "输入文件不存在")
        data = db.load(f)
        if op == "save":
            opts["job"] = data
        else:
            opts = data
    result = ops.act(op, opts)
    if op == "refresh":
        return {
            "topics": len(ops.topics()["rows"]),
            "warnings": ops.topics()["warnings"],
        }
    return result if isinstance(result, dict) else {"ok": True, "id": result}


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except Exception as e:
        sys.exit(db.clean_error(e))
