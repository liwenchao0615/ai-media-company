"""Transactional task snapshots, revisions and accounting. Monetary unit: CNY."""

from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
import json, os, re, sqlite3, uuid, math

BASE = Path(__file__).resolve().parent
DATA = (
    Path((os.environ.get("STUDIO_DATA") or "").strip() or str(BASE / "data"))
    .expanduser()
    .resolve()
)
PLAT = ["YouTube", "TikTok", "X"]
COST = [
    "模型调用",
    "视频生成",
    "配音",
    "素材",
    "算力电费",
    "服务器分摊",
    "订阅分摊",
    "平台费用",
    "人工",
    "其他",
]
DEFAULT = {
    "daily": 20,
    "per": 6,
    "tokens": 12000,
    "refresh": False,
    "drafts": False,
    "render": False,
}


def load(f, default=None):
    return json.loads(f.read_text("utf-8-sig")) if f.is_file() else default


def dumps(v):
    return json.dumps(v, ensure_ascii=False, allow_nan=False)


def write(f, v):
    f.parent.mkdir(exist_ok=True, parents=True)
    tmp = f.with_name(f.name + "." + uuid.uuid4().hex + ".tmp")
    tmp.write_text(
        json.dumps(v, ensure_ascii=False, indent=2, allow_nan=False), "utf-8"
    )
    tmp.replace(f)


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def day():
    return (
        datetime.now(
            ZoneInfo((os.getenv("STUDIO_TZ") or "").strip() or "Asia/Shanghai")
        )
        .date()
        .isoformat()
    )


def need(cond, msg):
    if not cond:
        raise ValueError(msg)


def money(x):
    try:
        d = Decimal(str(x))
    except (ValueError, InvalidOperation):
        raise ValueError("金额格式不正确") from None
    need(d.is_finite() and 0 <= d <= 10**10, "金额必须为非负有限数值")
    return d.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def safe_id(k):
    need(
        isinstance(k, str) and re.fullmatch(r"[0-9A-Za-z_-]{1,64}", k), "作品编号不合法"
    )
    need((DATA / k).resolve().parent == DATA, "不能越过数据目录")
    return k


def https(s):
    u = urlparse(s)
    return u.scheme == "https" and u.hostname and not u.username and not u.password


def clean_error(e):
    msg = re.sub(r"https?://\S+", "[URL]", str(e))
    for k, v in os.environ.items():
        if ("KEY" in k or "TOKEN" in k or "SECRET" in k) and len(v) > 5:
            msg = msg.replace(v, "***")
    return msg[:380] or type(e).__name__


profiles = load(BASE / "profiles.json")


def profile(cat):
    p = next((p for p in profiles if p["category"] == cat), None)
    need(p, "未配置这个创作者")
    return p


@contextmanager
def db(writeable=False):
    DATA.mkdir(exist_ok=True, parents=True)
    con = sqlite3.connect(DATA / "studio.sqlite3", timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("BEGIN IMMEDIATE" if writeable else "BEGIN")
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def init():
    with db(True) as c:
        version = c.execute("PRAGMA user_version").fetchone()[0]
        need(version <= 1, "数据库版本较新，请使用匹配的程序")
        if version == 0:
            c.executescript(
                "BEGIN IMMEDIATE;\n"
                + (BASE / "migrations/001.sql").read_text("utf8")
                + "\nCOMMIT;"
            )


def setting(k, default, conn=None):
    if conn is None:
        with db() as c:
            return setting(k, default, c)
    row = conn.execute("SELECT value FROM settings WHERE name=?", (k,)).fetchone()
    return json.loads(row[0]) if row else default


def config(c=None):
    return {**DEFAULT, **setting("config", {}, c)}


def save_config(b):
    new = config()
    for key in ("daily", "per", "tokens"):
        if key in b:
            new[key] = float(money(b[key]))
    need(new["daily"] >= new["per"], "单条额度不能高于当日额度")
    new["tokens"] = int(new["tokens"])
    for key in ("refresh", "drafts", "render"):
        if key in b:
            new[key] = b[key] in (True, 1, "on", "true")
    with db(True) as c:
        c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", ("config", dumps(new)))
        log("主编", "更新预算与排程", conn=c)
    return new


def log(role, text, uid="", flag="完成", conn=None):
    if conn is None:
        with db(True) as c:
            return log(role, text, uid, flag, c)
    conn.execute(
        "INSERT INTO events(time,uid,role,flag,detail) VALUES(?,?,?,?,?)",
        (now(), uid, role, flag, str(text)[:650]),
    )


def get(uid, conn=None):
    if conn is None:
        with db() as c:
            return get(uid, c)
    row = conn.execute("SELECT * FROM works WHERE id=?", (safe_id(uid),)).fetchone()
    need(row, "作品不存在")
    return dict(row)


def content(row):
    return json.loads(row["payload"])


def snapshot(uid, j, stage, role, text, version=False, expect=None):
    with db(True) as c:
        r = get(uid, c)
        if expect is not None:
            need(r["revision"] == expect, "版本已更新，请重新打开")
        rev = r["revision"] + int(version)
        if version:
            c.execute(
                "INSERT INTO versions VALUES(?,?,?,?,?)",
                (uid, rev, now(), text, dumps(j)),
            )
        c.execute(
            "UPDATE works SET stage=?,payload=?,updated=?,revision=?,error='' WHERE id=?",
            (stage, dumps(j), now(), rev, uid),
        )
        log(role, text, uid, stage, c)
    return rev


def create(uid, cat, stage, payload):
    profile(cat)
    folder = DATA / safe_id(uid)
    need(
        not folder.exists() or (folder.is_dir() and not any(folder.iterdir())),
        "该 ID 对应目录已有内容，不能覆盖",
    )
    with db(True) as c:
        c.execute(
            "INSERT INTO works(id,brand,created,updated,stage,revision,payload) VALUES(?,?,?,?,?,0,?)",
            (safe_id(uid), cat, now(), now(), stage, dumps(payload)),
        )
        log("主编", cat + " · " + payload["title"], uid, "已建档", c)


def budget(uid, brand, role, model, tokens, estimate):
    """Reserve atomically. An interrupted or ambiguous paid call remains held."""
    key = uuid.uuid4().hex
    estimate = money(estimate)
    need(isinstance(tokens, int) and tokens >= 0, "Token 预留异常")
    with db(True) as c:
        cfg = config(c)
        need(get(uid, c)["brand"] == brand, "账号不匹配")
        holds = c.execute(
            "SELECT * FROM reservations WHERE status IN ('held','unknown')"
        ).fetchall()
        used = c.execute(
            "SELECT COALESCE(SUM(input+output),0) FROM usage WHERE day=?", (day(),)
        ).fetchone()[0]
        need(
            used + sum(h["tokens"] for h in holds) + tokens <= cfg["tokens"],
            "当日 Token 额度不足",
        )
        if estimate > 0:
            amounts = c.execute(
                "SELECT e.*,w.brand FROM expenses e JOIN works w ON w.id=e.uid"
            ).fetchall()
            amounts += c.execute(
                "SELECT u.uid,u.cost AS amount,u.day AS created,w.brand FROM usage u JOIN works w ON w.id=u.uid"
            ).fetchall()
            today = [r for r in amounts if r["created"] == day()]

            def cost(rows):
                return sum((money(r["amount"]) for r in rows), Decimal(0))

            def held(rows):
                return sum((money(r["value"]) for r in rows), Decimal(0))

            need(
                cost(today) + held(holds) + estimate <= money(cfg["daily"]),
                "当日成本预算不足",
            )
            need(
                cost(r for r in amounts if r["uid"] == uid)
                + held(r for r in holds if r["uid"] == uid)
                + estimate
                <= money(cfg["per"]),
                "单条预算不足",
            )
            need(
                cost(r for r in today if r["brand"] == brand)
                + held(r for r in holds if r["brand"] == brand)
                + estimate
                <= money(profile(brand)["budget"]),
                "博主预算不足",
            )
        c.execute(
            "INSERT INTO reservations VALUES(?,?,?,?,?,?,?,?,?,?)",
            (key, day(), uid, brand, role, model, tokens, str(estimate), "held", now()),
        )
    return key


def settle(key, inp, out, value=0):
    with db(True) as c:
        r = c.execute(
            "SELECT * FROM reservations WHERE key=? AND status IN ('held','unknown')",
            (key,),
        ).fetchone()
        need(r, "预留已结算或不存在")
        need(inp >= 0 and out >= 0, "用量异常")
        value = money(value)
        c.execute("UPDATE reservations SET status='settled' WHERE key=?", (key,))
        c.execute(
            "INSERT INTO usage VALUES(?,?,?,?,?,?,?,?,?)",
            (
                key,
                r["day"],
                r["uid"],
                now(),
                r["role"],
                r["model"],
                inp,
                out,
                str(value),
            ),
        )
        log(
            r["role"],
            f"{r['model']} · {inp} 输入 + {out} 输出 · ¥{value}",
            r["uid"],
            "已结算",
            c,
        )


def cancel(key, unknown=False):
    with db(True) as c:
        c.execute(
            "UPDATE reservations SET status=? WHERE key=? AND status='held'",
            ("unknown" if unknown else "released", key),
        )


def reconcile(key, decision, reference, inp=0, out=0, amount=0):
    need(
        isinstance(reference, str) and 4 <= len(reference.strip()) <= 100,
        "请填写能追溯的对账依据编号",
    )
    need(decision in ("release", "charge"), "仅支持 release 或 charge")
    need(
        isinstance(inp, int) and isinstance(out, int) and min(inp, out) >= 0,
        "Token 数无效",
    )
    with db(True) as c:
        r = c.execute(
            "SELECT * FROM reservations WHERE key=? AND status IN ('unknown','held')",
            (key,),
        ).fetchone()
        need(r, "该预留已处理或不存在")
        if decision == "charge":
            c.execute(
                "INSERT INTO usage VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    key,
                    r["day"],
                    r["uid"],
                    now(),
                    r["role"],
                    r["model"],
                    inp,
                    out,
                    str(money(amount)),
                ),
            )
        else:
            need(not (inp or out or money(amount)), "释放预留时不能登记消耗")
        c.execute(
            "UPDATE reservations SET status=? WHERE key=?",
            ("released" if decision == "release" else "settled", key),
        )
        log("对账", decision + " · " + key + " · " + reference, r["uid"], "已核对", c)


def expenses(uid, values):
    """Manual charges are additive to measured costs, never overwrite inference logs."""
    with db(True) as c:
        get(uid, c)
        need(values.get("currency", "CNY") == "CNY", "本账本仅接收折算后的人民币")
        need(any(k in values for k in COST), "未提交费用")
        for k in COST:
            if k not in values:
                continue
            if values[k] in ("", None):
                c.execute("DELETE FROM expenses WHERE uid=? AND item=?", (uid, k))
            else:
                c.execute(
                    "INSERT INTO expenses VALUES(?,?,?,?) ON CONFLICT(uid,item) DO UPDATE SET amount=excluded.amount",
                    (uid, k, str(money(values[k])), day()),
                )
        log("财务", "更新成本 · CNY；保留未提交的字段", uid, "已登记", c)


def charges(uid, c):
    items = {
        r["item"]: float(r["amount"])
        for r in c.execute("SELECT * FROM expenses WHERE uid=?", (uid,))
    }
    cloud = sum(
        (money(r[0]) for r in c.execute("SELECT cost FROM usage WHERE uid=?", (uid,))),
        Decimal(0),
    )
    if cloud:
        items["云端推理（价表估算）"] = float(cloud)
    return items


def finance(cost, metrics, receipts=None):
    records = {
        p
        for p, m in metrics.items()
        if any(
            m.get(k) is not None
            for k in (
                "views",
                "likes",
                "comments",
                "shares",
                "completion",
                "followers",
                "revenue",
                "monetizable",
                "qualified",
                "impressions",
            )
        )
    }
    records.update(
        p["platform"] for p in (receipts or []) if p.get("public_verified") is True
    )
    unresolved = any(
        p["platform"] not in records and p.get("visibility") not in ("private", "inbox")
        for p in (receipts or [])
    )

    def full(k):
        vals = [metrics.get(p, {}).get(k) for p in records]
        return (
            sum(vals)
            if not unresolved and vals and all(v is not None for v in vals)
            else None
        )

    amount = round(sum(cost.values()), 6) if cost else None
    rev, views, q = full("revenue"), full("views"), full("qualified")
    profit = round(rev - amount, 6) if amount is not None and rev is not None else None
    return dict(
        currency="CNY",
        cost=amount,
        views=views,
        qualified=q,
        monetizable=full("monetizable"),
        revenue=rev,
        profit=profit,
        roi=round(100 * profit / amount, 2) if amount and profit is not None else None,
        cpm=round(amount * 1000 / views, 4) if views and amount is not None else None,
        breakEven=math.ceil(amount * q / rev)
        if amount is not None and rev and q
        else None,
    )
