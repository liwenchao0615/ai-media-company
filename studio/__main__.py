"""Command line. Same functions as the dashboard. `python mc.py help` lists the commands."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import accounts, config, db, events, flow, growth, llm, media, metrics, money, publish, service

WAIT = {"host": "等 AI 助手写", "budget": "等预算", "script": "等你审稿", "final": "等你看片", "paused": "已暂停"}


def show(p: dict) -> str:
    word = {"queued": "排队", "running": "进行中", "done": "完成", "failed": "停下了", "rejected": "已否决", "cancelled": "已取消"}.get(p["status"]) or WAIT.get(p["wait_kind"], "等待")
    line = f"{p['id']}  {config.creator(p['creator_id'])['name']}  [{flow.STAGES.get(p['stage'], '')}] {word}  {p['title'] or ''}"
    return line + (f"\n    {p['error']}" if p["error"] else "")


def main(argv: list[str]) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="mc.py", description="一人片场：一个人也能运转的 AI 传媒公司")
    ap.add_argument("--json", action="store_true", help="输出 JSON，方便 AI 助手读取")
    ap.add_argument("--by", default="命令行", help="记进流水的操作人，AI 助手代为操作时要写明")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="命令")

    def cmd(name, about, *args):
        p = sub.add_parser(name, help=about, description=about)
        for a, kw in args:
            p.add_argument(*(a if isinstance(a, tuple) else (a,)), **kw)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        p.add_argument("--by", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    pid, who = ("id", {"help": "视频编号"}), ("creator", {"help": "technology、sports 或 entertainment"})
    cmd("serve", "启动看板", ("--port", {"type": int, "default": 8796}), ("--open", {"action": "store_true", "help": "顺便打开浏览器"}), ("--demo", {"action": "store_true", "help": "看 demo 命令做出来的示例，不动正式数据"}))
    cmd("doctor", "检查这台电脑能不能跑")
    cmd("demo", "用随包示例跑一遍完整流程，不需要模型和账号", ("--folder", {"default": str(config.ROOT / "data-demo"), "help": "演示数据放在哪里，和正式数据分开"}))
    cmd("status", "看进度、待办和提醒")
    cmd("collect", "采集并排名热点", ("creator", {"nargs": "?"}))
    cmd("topics", "看选题池", ("creator", {"nargs": "?"}), ("--sort", {"default": "score", "choices": ["score", "recency", "popularity", "growth"]}), ("--limit", {"type": int, "default": 15}))
    cmd("add-topic", "手动加一个选题", who, ("title", {}), ("url", {}))
    cmd("direct", "给创作者定方向", who, ("text", {}))
    cmd("start", "开工一条视频", who, ("--topic", {"type": int, "help": "指定选题编号"}))
    cmd("run", "推进所有能推进的视频", ("--scheduled", {"action": "store_true", "help": "同时处理到点的档期"}))
    cmd("tasks", "列出等 AI 助手完成的写作任务")
    cmd("answer", "交回一项写作任务", ("request", {"help": "任务编号"}), ("file", {"help": "答案 JSON 文件"}), ("--model", {"default": "", "help": "写这份答案的模型名，记进流水"}))
    cmd("show", "看一条视频的全部记录", pid)
    cmd("approve", "通过稿子或成片", pid, ("--scope", {"choices": ["script", "final"], "default": "final"}))
    cmd("revise", "退回并说明要改什么", pid, ("note", {}), ("--scope", {"choices": ["script", "final"], "default": "final"}))
    cmd("reject", "否决", pid, ("--scope", {"choices": ["script", "final"], "default": "final"}), ("--note", {"default": ""}))
    cmd("edit", "用自己改好的稿子替换", pid, ("file", {}))
    cmd("add-source", "给停下来的视频补充一份资料", pid, ("url", {}))
    for n, a in {"pause": "暂停", "resume": "继续", "retry": "从停下的那一步重试", "cancel": "取消", "rerender": "重新出片", "rehearse": "再排练一次"}.items():
        cmd(n, a, pid)
    cmd("approve-live", "批准某条视频发到某个平台（不会立刻上传）", pid, ("platform", {"choices": ["youtube", "tiktok", "x"]}), ("visibility", {}))
    cmd("publish", "上传一条已批准的视频", ("distribution", {"type": int, "help": "分发编号"}), ("--yes", {"action": "store_true", "help": "确认真的上传"}))
    cmd("reconcile", "核对结果不明的上传", ("distribution", {"type": int}))
    cmd("resolve", "人工确认结果不明的上传", ("distribution", {"type": int}), ("--posted", {"help": "已经发出，填写链接"}), ("--not-posted", {"action": "store_true"}))
    cmd("posted", "登记手动发布的链接", pid, ("platform", {"choices": ["youtube", "tiktok", "x"]}), ("url", {}))
    cmd("connect", "授权平台账号（会打开浏览器，由你本人登录）", ("platform", {"choices": ["youtube", "tiktok", "x"]}), ("--account", {"required": True}))
    cmd("disconnect", "删除本机保存的授权", ("platform", {"choices": ["youtube", "tiktok", "x"]}), ("--account", {"required": True}))
    cmd("sync", "从已授权账号读取数据")
    cmd("import-metrics", "导入平台后台导出的数据表", ("file", {}))
    cmd("ledger", "看成本和利润", ("id", {"nargs": "?"}))
    cmd("budget", "看或改预算", ("--daily", {"type": float}), ("--monthly", {"type": float}), ("--per-video", {"type": float}))
    cmd("expense", "记一笔支出", ("category", {}), ("amount", {"type": float}), ("--currency", {"default": "CNY"}), ("--note", {"default": ""}), ("--id", {}))
    cmd("study", "复盘并提出下一轮建议", ("creator", {"nargs": "?"}))
    cmd("decide", "采纳或拒绝一条建议", ("decision", {"type": int}), ("answer", {"choices": ["yes", "no"]}))
    cmd("fx-update", "更新汇率（欧洲央行公开数据）")
    cmd("verify-ledger", "用隔离的合成数据验算账本公式")
    cmd("backup", "备份数据库")
    cmd("restore", "从备份还原数据库", ("file", {}))
    cmd("import-legacy", "导入旧版一人片场的数据（只读旧目录）", ("folder", {}))
    cmd("test", "运行测试，加 --fast 跳过真实出片")  # handled by mc.py before this program starts
    a = ap.parse_args(argv)
    events.actor.set(a.by[:40])
    try:
        out = COMMANDS[a.cmd](a)
    except (events.Waiting, events.Fatal, ValueError, KeyError, FileNotFoundError, RuntimeError) as e:
        print(json.dumps({"error": config.redact(e)}, ensure_ascii=False) if a.json else f"没有完成：{config.redact(e)}", file=sys.stderr)
        return 1
    if isinstance(out, int) and not isinstance(out, bool):
        return out
    if out is not None:
        data, text = out if isinstance(out, tuple) else (out, None)
        print(json.dumps(data, ensure_ascii=False, indent=2, default=str) if a.json or text is None else text)
    return 0


def _serve(a):
    from .server import serve
    if a.demo:
        os.environ["STUDIO_DATA"] = str(config.ROOT / "data-demo")
    return serve(a.port, a.open)


def _doctor(a):
    r = service.doctor()
    mark = {"pass": "正常", "warn": "注意", "fail": "有问题"}
    text = "\n".join(f"{mark[x['status']]}  {x['name']}：{x['detail']}" for x in r)
    if a.json:
        return r, text
    print(text)
    return int(any(x["status"] == "fail" for x in r))


def _demo(a):
    from .demo import run
    print("正在用随包示例跑完整流程，大约一两分钟：", flush=True) if not a.json else None
    r = run(Path(a.folder).resolve())
    return r, (f"完成，{r['duration']:.0f} 秒，质检{ {'pass': '全部通过', 'warn': '有提醒，请看一眼'}.get(r['quality'], '没过') }\n视频：{r['video']}\n离线排练：{'、'.join(r['rehearsals'])}\n"
               f"成本 {r['cost']:.6f} {r['currency']}（电费估算），实际付费 {r['paid']:.2f}" + ("\n这次用的是 Windows 自带的声音，效果较差。装语音模型：python install.py" if media.tts_engine() == "sapi" else "")
               + ("\n在看板里看它：python mc.py serve --demo --open" if Path(a.folder).resolve() == (config.ROOT / "data-demo").resolve() else f"\n在看板里看它：先设 STUDIO_DATA={a.folder}，再运行 serve"))


def _status(a):
    o = service.overview()
    lines = [show(p) for p in o["recent"]] or ["还没有视频。先运行 collect，再运行 start"]
    lines += [""] + [f"提醒：{x['title']}。{x['detail'] or ''}" for x in o["alerts"]]
    b = o["budget"]
    return o, "\n".join(lines) + f"\n今日花费 {b['today']:.2f} / {b['limits']['day']:.2f} {b['currency']}，自动开工{'已打开' if o['auto'] else '关闭'}，真实发布{'已打开' if o['live'] else '关闭'}"


def _topics(a):
    r = service.topic_list(a.creator, sort=a.sort, limit=a.limit)
    return r, "\n".join(f"{t['id']:>5}  {t['score'] or 0:5.1f}  {config.creator(t['creator_id'])['name']}  {t['title'][:70]}\n       {t['source_label']}｜{t['explain'].get('recency', '')}｜{t['explain'].get('growth', '')}" for t in r)


def _moved(r: dict):
    tasks = llm.host_pending()
    text = "\n".join(show(flow.prod(m["id"])) for m in r["moved"]) or ("看板程序正在推进视频，这里不重复做。过一会儿运行 status 查看" if r["busy_elsewhere"] else "没有可以推进的视频")
    return {**r, "assistant_tasks": [{k: t[k] for k in ("id", "role", "purpose", "production_id")} for t in tasks]}, text + (f"\n有 {len(tasks)} 项写作任务等 AI 助手完成，运行 tasks 查看" if tasks else "")


def _run(a):
    publish_recovered = _recover()
    return _moved({**service.tick(a.scheduled), "recovered": publish_recovered})


def _recover() -> int:
    with flow.engine_lock() as mine:
        return publish.recover() if mine else 0


def _start(a):
    p = service.start(a.creator, a.topic)
    return p, show(p)


def _tasks(a):
    r = [{**t, "file": str(llm.host_dir("pending") / f"{t['id']}.json")} for t in llm.host_pending()]
    return r, "\n\n".join(f"任务 {t['id']}｜{t['role']}｜{t['purpose']}\n完整要求：{t['file']}" for t in r) or "没有等待的写作任务"


def _answer(a):
    llm.host_answer(a.request, json.loads(Path(a.file).read_text(encoding="utf-8-sig")), a.model)
    return {"ok": True}, "收到。运行 run 继续"


def _show(a):
    d = service.production(a.id)
    e = d["economics"]
    text = [show(flow.prod(a.id)), f"选题：{(d['topic'] or {}).get('title', '')}", f"角度：{d['angle'] or ''}", f"事实 {len(d['claims'])} 条，稿件 {len(d['revisions'])} 版，成片 {len(d['renders'])} 版"]
    text += [f"分发 {x['id']}：{x['platform']} {'排练' if x['mode'] == 'rehearsal' else '真实'} {x['word']} {x['error'] or ''}" for x in d["distributions"]]
    text += [f"成本 {e['cost']} {e['currency']}，收入 {e['revenue'] if e['revenue'] is not None else '待结算'}，利润 {e['profit'] if e['profit'] is not None else '待结算'}"]
    if d["folder"]:
        text.append(f"文件夹：{config.data_dir() / d['folder']}")
    return d, "\n".join(text)


def _ledger(a):
    if a.id:
        r = {"economics": metrics.of_production(a.id), "rows": db.q("SELECT * FROM ledger WHERE production_id=? ORDER BY id", a.id)}
        return r, "\n".join(f"{x['ts'][:16]}  {x['category']}  {money.units(x['report_micros']):.6f} {money.home()}  {'实付' if x['cash'] else '估算'}  {x['item']}" for x in r["rows"]) + f"\n合计 {r['economics']['cost']} {money.home()}"
    r = metrics.company()
    return r, f"总成本 {r['cost']} {r['currency']}\n收入 {r['revenue'] if r['revenue'] is not None else '待结算（还没有平台数据）'}\n" + "\n".join(f"  {k}：{v}" for k, v in r["by_category"].items()) + f"\n如果这些写作都走 Claude API，约要 {r['what_if_api']} {r['currency']}（没有花，仅供参考）"


def _publish(a):
    if not a.yes:
        raise ValueError("这会真的上传。确认后请加 --yes")
    d = service.go_live(a.distribution)
    return d, f"{publish.WORDS[d['state']]} {d['url'] or ''} {d['error'] or ''}"


def _resolve(a):
    if bool(a.posted) == a.not_posted:
        raise ValueError("请二选一：--posted 链接，或 --not-posted")
    return publish.resolve(a.distribution, bool(a.posted), a.posted or "")


def _study(a):
    ids = [a.creator] if a.creator else [c["id"] for c in config.creators()]
    r = [growth.study(i) for i in ids]
    growth.verify()
    return r, "\n".join(f"{config.creator(x['creator'])['name']}：{x['message']}" for x in r)


def _backup(a):
    f = service.backup()
    return {"file": str(f)}, f"已备份到 {f}"


def _restore(a):
    r = service.restore(Path(a.file))
    more = [f"保留了 {r['uploads']} 条真实上传记录"] * bool(r["uploads"]) + [f"保留了 {r['payments']} 笔真实支出"] * bool(r["payments"]) + [f"{r['orphans']} 条真实上传对应的视频不在备份里，只能在还原前的数据里查到"] * bool(r["orphans"])
    return r, "\n".join([f"已还原。还原前的数据保存在 {r['previous']}", *more])


def _import_legacy(a):
    from .legacy import run
    return run(Path(a.folder))


def _cred(a):
    accounts.disconnect(a.platform, a.account)
    return {"ok": True}, "已删除本机保存的授权。如需彻底撤销，请到平台的“已连接应用”里移除"


COMMANDS = {
    "serve": _serve, "doctor": _doctor, "demo": _demo, "status": _status, "collect": lambda a: service.collect(a.creator), "topics": _topics, "add-topic": lambda a: {"topic": service.add_topic(a.creator, a.title, a.url)},
    "direct": lambda a: {"direction": service.set_direction(a.creator, a.text)}, "start": _start, "run": _run, "tasks": _tasks, "answer": _answer, "show": _show,
    "approve": lambda a: (service.decide(a.id, a.scope, "approve"), "已通过。运行 run 继续"), "revise": lambda a: (service.decide(a.id, a.scope, "revise", a.note), "已退回。运行 run 继续"),
    "reject": lambda a: (service.decide(a.id, a.scope, "reject", a.note), "已否决"), "edit": lambda a: {"revision": service.edit_script(a.id, json.loads(Path(a.file).read_text(encoding="utf-8-sig")))},
    "add-source": lambda a: (service.add_source(a.id, a.url), "已补充。运行 run 继续"),
    **{n: (lambda f: lambda a: (lambda p: (p, show(p) if isinstance(p, dict) else "\n".join(f"{d['platform']}：{publish.WORDS[d['state']]} {d['error'] or ''}" for d in p)))(f(a.id)))(getattr(service, n)) for n in ("pause", "resume", "retry", "cancel", "rerender", "rehearse")},
    "approve-live": lambda a: service.approve_live(a.id, a.platform, a.visibility), "publish": _publish, "reconcile": lambda a: publish.reconcile(a.distribution), "resolve": _resolve,
    "posted": lambda a: publish.manual(a.id, a.platform, a.url), "connect": lambda a: (accounts.connect(a.platform, a.account), "授权完成")[1:] and {"ok": True}, "disconnect": _cred, "sync": lambda a: metrics.sync(),
    "import-metrics": lambda a: metrics.import_csv(Path(a.file).read_text(encoding="utf-8-sig")), "ledger": _ledger, "budget": lambda a: service.set_budget(a.daily, a.monthly, a.per_video) if any(x is not None for x in (a.daily, a.monthly, a.per_video)) else money.budget_state(),
    "expense": lambda a: {"ledger": service.expense(a.category, a.amount, a.currency, a.note, a.id)}, "study": _study, "decide": lambda a: growth.apply(a.decision, a.answer == "yes"), "fx-update": lambda a: service.fx_update(),
    "verify-ledger": lambda a: service.verify_ledger(), "backup": _backup, "restore": _restore, "import-legacy": _import_legacy}


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
