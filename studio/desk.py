"""The editorial desk: editor, researcher, writer and reviewer. These four use a model; everything they return is checked by code.

External text is numbered into sentences first. A claim can only point at sentence numbers, and the quote is looked up here,
so a model cannot invent a quotation.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from . import config, db, events, facts, llm, roles, sources, topics
from .llm import B, I, S, arr, enum, obj

EDITOR = obj(pick=I, angle=S, why=S, risk=S)
RESEARCH = obj(enough=B, reason=S, conflict=S, claims=arr(obj(fact=S, refs=arr(S))))
SCRIPT = obj(
    title=S, cover=S, youtube_description=S, x_text=S, tiktok_caption=S, hashtags=arr(S),
    scenes=arr(obj(narration=S, headline=S, claims=arr(I), opinion=B, icon=enum(*facts.ICONS),
                   visual=obj(type=enum(*facts.VISUALS), value=S, label=S, items=arr(obj(label=S, value=S))), image=obj(query=S, must=S))),
    derivations=arr(obj(result=S, formula=S, claims=arr(I), assumption=S)))
REVIEW = obj(verdict=enum("pass", "revise", "reject"), summary=S, support=arr(obj(scene=I, supported=B, why=S)), issues=arr(obj(scene=I, problem=S, fix=S)))


def persona(c: dict) -> str:
    return f"创作者：{c['name']}（{c['role']}）\n口吻：{c['persona']}\n观众：{c['audience']}\n选题规则：{c['rules']}\n结尾口号：{c['signature']}"


def _call(role: str, c: dict, purpose: str, prompt: str, schema: dict, pid: str):
    r = roles.get(role)
    return llm.call(role, tier=r["tier"], purpose=purpose, system=f"{r['instructions'].strip()}\n\n{persona(c)}", prompt=prompt, schema=schema, pid=pid, creator_id=c["id"])


# ------------------------------------------------------------------ editor
def choose(p: dict) -> dict:
    """Picks a topic and an angle. Returns the topic row."""
    c = config.creator(p["creator_id"])
    if p["topic_id"]:
        pool = [db.one("SELECT * FROM topics WHERE id=?", p["topic_id"])]
    else:
        tried = tuple(r["topic_id"] for r in db.q("SELECT DISTINCT json_extract(detail,'$.topic_id') topic_id FROM events WHERE production_id=? AND title LIKE '换题%'", p["id"]))
        pool = topics.candidates(c["id"], skip=tried)
    if not pool:
        raise events.Fatal("候选池里没有合适的题。请先采集热点，或手动加一个链接")
    want = "\n".join(f"- {d['text']}" for d in db.q("SELECT text FROM directions WHERE creator_id IN (?, 'all') AND active=1 ORDER BY id DESC LIMIT 5", c["id"])) or "- 没有特别要求，按定位来"
    rows = []
    for t in pool:
        e = db.dec(t["explain"], {})
        rows.append(f"[{t['id']}] {t['title']}\n  来源：{t['source_label']}（{ {'trend': '大盘热点', 'channel': '频道样本', 'news': '媒体', 'community': '社区', 'account': '自有账号', 'manual': '老板指定'}[t['scope']]}）  总分 {t['score']}\n"
                    f"  {e.get('recency', '')}｜{e.get('popularity', '')}｜{e.get('growth', '')}｜{e.get('outlets', '')}\n  摘要：{(t['summary'] or '无')[:220]}")
    with events.task("editor", f"「{c['name']}」选题：从 {len(pool)} 条里挑一条", pid=p["id"], how="model") as out:
        data, how = _call("editor", c, f"「{c['name']}」选题", f"老板给的方向：\n{want}\n\n候选表：\n" + "\n".join(rows), EDITOR, p["id"])
        out.update(how=how, **data)
        t = next((t for t in pool if t["id"] == data["pick"]), None)
        if not t:
            raise events.Fatal(f"总编认为现在没有合适的题：{data['why']}" if data["pick"] == 0 else "总编选了候选表以外的编号")
        out["title"] = t["title"]
    db.update("topics", t["id"], status="used", reason=None)
    db.update("productions", p["id"], topic_id=t["id"], angle=data["angle"], title=t["title"])
    events.emit("editor", f"定题：{data['angle']}", to="researcher", pid=p["id"], detail={"topic_id": t["id"], "why": data["why"], "risk": data["risk"]})
    return t


# ------------------------------------------------------------------ researcher
def _site(url: str) -> str:
    return (urlsplit(url).hostname or url).removeprefix("www.")


def _owner(url: str) -> str:
    """The site behind a page. Two articles on one site are one source, whatever section they come from."""
    parts = _site(url).split(".")
    return ".".join(parts[-3:] if len(parts) > 2 and len(parts[-1]) == 2 and len(parts[-2]) <= 3 else parts[-2:])


def gather(p: dict, t: dict) -> list[dict]:
    """Reads the main page and other outlets on the same story, numbered sentence by sentence."""
    have = db.q("SELECT * FROM evidence WHERE production_id=? ORDER BY n", p["id"])
    if have:
        return have
    with events.task("researcher", f"读原始资料：{t['title'][:40]}", pid=p["id"]) as out:
        urls = {t["url"]: t["source_label"] if t["scope"] in ("news", "channel", "account") else _site(t["url"])}  # a story found on a forum is still written by the site it links to
        urls |= {x["url"]: x["source"] for x in db.dec(t["links"], []) if x.get("url")}
        urls |= {r["url"]: r["source_label"] for r in db.q("SELECT url, source_label FROM topics WHERE cluster=? AND id!=? AND creator_id=?", t["cluster"], t["id"], t["creator_id"])}
        extra = db.setting(f"extra:{p['id']}") or []
        known = {_owner(u): s for u, s in urls.items()}
        urls |= {u: known.get(_owner(u)) or _site(u) for u in extra if u not in urls}  # shown on screen, so it must name the publisher
        todo = [(u, s) for u, s in urls.items() if "youtube.com/" not in u and "youtu.be/" not in u][:4 + len(extra)]
        with ThreadPoolExecutor(4) as pool:
            import contextvars
            docs = [f.result() for f in [pool.submit(contextvars.copy_context().run, sources.fetch_page, u, s) for u, s in todo]]
        if len(t["summary"] or "") > 200:  # a video's own description is the only text a video offers
            docs.insert(0, {"url": t["url"], "source": f"{t['source_label']}（视频或条目说明）", "ok": True, "text": t["summary"].replace(". ", ".\n"), "error": "", "fetched_at": t["last_seen_at"]})
        for n, d in enumerate(docs, 1):
            good, bad = facts.guard(facts.split_sentences(d["text"])[:70])
            if bad:
                events.emit("researcher", f"资料 {n} 里有 {len(bad)} 句像是在指挥模型，已删掉", level="warning", pid=p["id"], detail={"message": " / ".join(bad)[:400]})
            db.ex("INSERT OR IGNORE INTO evidence(production_id,n,url,source,fetched_at,ok,error,sentences,removed) VALUES(?,?,?,?,?,?,?,?,?)",
                  p["id"], n, d["url"], d["source"], d["fetched_at"], int(d["ok"]), d["error"], db.enc(good), db.enc(bad))
        have = db.q("SELECT * FROM evidence WHERE production_id=? ORDER BY n", p["id"])
        out.update(pages=len(have), usable=sum(e["ok"] for e in have), failed=[f"{e['source']}：{e['error']}" for e in have if not e["ok"]])
    return have


def research(p: dict) -> dict:
    """Returns {"enough": bool, "reason": str}. Claims are stored with quotes copied from the numbered sentences."""
    c, t = config.creator(p["creator_id"]), db.one("SELECT * FROM topics WHERE id=?", p["topic_id"])
    ev = [e for e in gather(p, t) if e["ok"]]
    index = {f"{e['n']}.{i}": (s, e) for e in ev for i, s in enumerate(db.dec(e["sentences"], []), 1)}
    total = sum(len(s) for s, _ in index.values())
    if total < 500:
        return {"enough": False, "reason": f"能读到的资料只有 {total} 个字符"}
    stop = topics.hits(" ".join(s for s, _ in index.values()), config._yaml("creators")["defaults"]["evidence_block"])
    if stop and t["scope"] != "manual":
        return {"enough": False, "reason": f"原文涉及伤病或隐私：{'、'.join(stop[:3])}"}
    docs = "\n\n".join(f"资料 {e['n']}｜{e['source']}｜{e['url']}\n" + "\n".join(f"[{e['n']}.{i}] {s}" for i, s in enumerate(db.dec(e["sentences"], []), 1)) for e in ev)
    with events.task("researcher", "列事实清单", pid=p["id"], how="model") as out:
        data, how = _call("researcher", c, f"整理事实：{t['title'][:40]}", f"选题：{t['title']}\n发布时间：{t['published_at'] or '未知'}\n角度：{p['angle']}\n\n{docs[:26000]}", RESEARCH, p["id"])
        rows, dropped = [], []
        for x in data["claims"]:
            refs = [r.strip("[] ") for r in x["refs"]]
            if not refs or any(r not in index for r in refs):
                dropped.append(x["fact"])
                continue
            quote = " ".join(index[r][0] for r in refs)
            odd = [v for v in facts.quantities(x["fact"], quote) if not facts.near(v, facts.evidence_numbers(f"{quote} {t['published_at'] or ''}"))]
            if odd:
                dropped.append(f"{x['fact']}（数字 {'、'.join(f'{v:g}' for v in odd)} 和原句不符）")
                continue
            names = {index[r][1]["source"] for r in refs}
            owners = {_owner(index[r][1]["url"]) for r in refs}
            rows.append((p["id"], len(rows) + 1, x["fact"], db.enc(refs), quote, index[refs[0]][1]["url"], "multi" if len(owners) > 1 else "single", "、".join(sorted(names))))
        with db.tx() as k:
            k.execute("DELETE FROM claims WHERE production_id=?", (p["id"],))
            k.executemany("INSERT INTO claims(production_id,n,fact,refs,quote,url,status,note) VALUES(?,?,?,?,?,?,?,?)", rows)
        out.update(how=how, claims=len(rows), dropped=dropped, conflict=data["conflict"], enough=data["enough"], reason=data["reason"])
    if not data["enough"] or len(rows) < 3:
        return {"enough": False, "reason": data["reason"] or f"能核对的事实只有 {len(rows)} 条"}
    events.emit("researcher", f"交付 {len(rows)} 条可核对的事实", to="writer", pid=p["id"], detail={"conflict": data["conflict"]})
    return {"enough": True, "reason": ""}


def claims_of(pid: str) -> list[dict]:
    pub = db.val("SELECT t.published_at FROM productions p JOIN topics t ON t.id=p.topic_id WHERE p.id=?", pid)
    return [{**c, "date": pub} for c in db.q("SELECT * FROM claims WHERE production_id=? ORDER BY n", pid)]


# ------------------------------------------------------------------ writer
def latest(pid: str) -> dict | None:
    return db.one("SELECT * FROM revisions WHERE production_id=? ORDER BY n DESC LIMIT 1", pid)


def add_revision(pid: str, author: str, script: dict, request: str = "") -> int:
    with db.tx() as c:
        n = c.execute("SELECT COALESCE(MAX(n),0)+1 FROM revisions WHERE production_id=?", (pid,)).fetchone()[0]
        db.insert("revisions", c, production_id=pid, n=n, author=author, script=script, request=request, created_at=db.now())
    db.update("productions", pid, title=script["title"])
    return n


def write(p: dict, notes: list[str]) -> int:
    c, t = config.creator(p["creator_id"]), db.one("SELECT * FROM topics WHERE id=?", p["topic_id"])
    sheet = "\n".join(f"事实 {x['n']}：{x['fact']}\n  原句：{x['quote']}\n  来源：{x['note']}" for x in claims_of(p["id"]))
    prompt = f"选题：{t['title']}\n角度：{p['angle']}\n事件时间：{t['published_at'] or '未知'}\n\n事实清单：\n{sheet}"
    last = latest(p["id"])
    if notes and last:
        prompt += f"\n\n上一稿（第 {last['n']} 稿）：\n{last['script']}\n\n需要修改，请交一份完整的新稿：\n" + "\n".join(f"- {x}" for x in notes)
    with events.task("writer", f"「{c['name']}」写稿" + (f"：按意见改第 {last['n'] + 1} 稿" if notes and last else ""), pid=p["id"], how="model") as out:
        data, how = _call("writer", c, f"「{c['name']}」写稿：{p['angle'][:40]}", prompt, SCRIPT, p["id"])
        n = add_revision(p["id"], how["model"], data, "\n".join(notes))
        out.update(how=how, revision=n, title=data["title"], scenes=len(data["scenes"]))
    events.emit("writer", f"交第 {n} 稿：《{data['title']}》", to="reviewer", pid=p["id"])
    return n


# ------------------------------------------------------------------ reviewer
def review(p: dict) -> dict:
    """Code checks first: they are free. The model reviewer only reads drafts that pass them. Returns {"verdict", "notes"}."""
    c, r = config.creator(p["creator_id"]), latest(p["id"])
    script, claims = db.dec(r["script"]), claims_of(p["id"])
    with events.task("reviewer", f"程序核查第 {r['n']} 稿", pid=p["id"]) as out:
        res = facts.check_script(script, claims, c, p["id"])
        out.update(res)
    db.update("revisions", r["id"], checks=res)
    if res["verdict"] == "fail":
        notes = [f"{x['name']}：{x['detail']}" for x in res["checks"] if x["status"] == "fail"]
        db.update("revisions", r["id"], verdict="revise")
        events.emit("reviewer", f"退回第 {r['n']} 稿：{len(notes)} 项没过", to="writer", pid=p["id"], level="warning", detail={"notes": notes})
        return {"verdict": "revise", "notes": notes}
    by_n = {x["n"]: x for x in claims}
    text = []
    for i, s in enumerate(script["scenes"], 1):
        v = s["visual"]
        text.append(f"分镜 {i}（{'观点' if s['opinion'] else '事实'}，画面 {v['type']}）\n  旁白：{s['narration']}\n  屏幕：{s['headline']}｜{v['value']} {v['label']}｜" + "；".join(f"{x['label']} {x['value']}" for x in v["items"])
                    + "".join(f"\n  引用原句 {n}：{by_n[n]['quote']}" for n in s["claims"]))
    sums = "\n".join(f"- {d['formula']} = {d['result']}；假设：{d['assumption'] or '无'}" for d in script["derivations"]) or "- 无"
    with events.task("reviewer", f"逐镜审核第 {r['n']} 稿", pid=p["id"], how="model") as out:
        data, how = _call("reviewer", c, f"审核《{script['title']}》第 {r['n']} 稿", f"标题：{script['title']}\n角度：{p['angle']}\n\n" + "\n\n".join(text) + f"\n\n算式：\n{sums}\n\n"
                          f"YouTube 说明：{script['youtube_description']}\nX：{script['x_text']}\nTikTok：{script['tiktok_caption']}", REVIEW, p["id"])
        seen = {x["scene"]: x for x in data["support"]}
        unsupported = [f"分镜 {i}：{seen[i]['why'] if i in seen else '审核员没有给出结论'}" for i in range(1, len(script["scenes"]) + 1) if i not in seen or not seen[i]["supported"]]
        verdict = "revise" if data["verdict"] == "pass" and unsupported else data["verdict"]
        notes = [f"分镜 {x['scene']}：{x['problem']}。改法：{x['fix']}" for x in data["issues"]] + ([] if data["issues"] else unsupported)
        out.update(how=how, verdict=verdict, summary=data["summary"], issues=notes)
    db.update("revisions", r["id"], review={**data, "how": how}, verdict=verdict)
    word = {"pass": "通过", "revise": "退回", "reject": "否决选题"}[verdict]
    events.emit("reviewer", f"{word}第 {r['n']} 稿：{data['summary'][:80]}", to={"pass": "producer", "revise": "writer", "reject": "editor"}[verdict], pid=p["id"],
                level="info" if verdict == "pass" else "warning", detail={"notes": notes})
    return {"verdict": verdict, "notes": notes or [data["summary"]]}


def words(script: dict) -> int:
    return len(re.sub(r"\s", "", "".join(s["narration"] for s in script["scenes"])))
