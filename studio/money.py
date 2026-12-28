"""Ledger, budget reservations and unit economics.

kind  measured   usage a provider reported, times its list price; or a fee the operator entered from a bill
      estimated  approximations: electricity and the daily share of subscriptions
      simulated  made-up numbers for demos. Never enters totals.
cash  1 = paid per use and counted against the budget, 0 = a real cost that no single call triggers (electricity, subscriptions)

Paid work follows reserve -> call -> settle. The reservation is taken inside one write transaction, so two workers
cannot both spend the last of a budget. A reservation left open by a crash keeps counting until someone closes it.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from . import config, db, events

M = 1_000_000


def micros(x) -> int:
    return int((Decimal(str(x)) * M).to_integral_value(ROUND_HALF_UP))


def units(m: int | None) -> float | None:
    return None if m is None else float(Decimal(m) / M)


def home() -> str:
    return config.company()["currency"]["report"]


def fx(currency: str) -> Decimal:
    """Report-currency units per one unit of `currency`."""
    if currency == home():
        return Decimal(1)
    r = (db.setting("fx") or config.company()["currency"]["rates"]).get(currency)
    if not r:
        raise ValueError(f"没有 {currency} 的汇率，请在“设置”里填写")
    return Decimal(str(r["rate"]))


def convert(amount_micros: int, currency: str) -> int:
    return int((Decimal(amount_micros) * fx(currency)).to_integral_value(ROUND_HALF_UP))


# ------------------------------------------------------------------ ledger
def record(category: str, amount, *, currency: str = "USD", kind: str, role: str, cash: bool = True, provider: str = "", item: str = "", qty: float = 0,
           unit: str = "", pid: str | None = None, creator_id: str | None = None, distribution_id: int | None = None,
           reservation_id: int | None = None, note: str = "", c=None) -> int:
    a = micros(amount)
    if a < 0:
        raise ValueError("成本不能是负数")
    return db.insert("ledger", c, ts=db.now(), run_id=events.run_id.get(), production_id=pid, creator_id=creator_id, distribution_id=distribution_id,
                     role=role, category=category, provider=provider, item=item, qty=qty, unit=unit, amount_micros=a, currency=currency,
                     report_micros=convert(a, currency), fx_rate=str(fx(currency)), kind=kind, cash=int(cash), reservation_id=reservation_id, note=note)


def day_start() -> str:
    return db.iso(config.midnight(config.local().date()))


def month_start() -> str:
    return db.iso(config.midnight(config.local().date().replace(day=1)))


def spent(*, since: str | None = None, pid: str | None = None, creator_id: str | None = None, cash: bool | None = None, c=None) -> int:
    """Micros in the report currency. Simulated rows never count."""
    sql, args = "SELECT COALESCE(SUM(report_micros),0) s FROM ledger WHERE kind!='simulated'", []
    for cond, v in (("ts>=?", since), ("production_id=?", pid), ("creator_id=?", creator_id), ("cash=?", None if cash is None else int(cash))):
        if v is not None:
            sql, args = f"{sql} AND {cond}", args + [v]
    return c.execute(sql, args).fetchone()[0] if c is not None else db.val(sql, *args)


# ------------------------------------------------------------------ budget
def limits(creator_id: str | None = None) -> dict:
    """Limits in the report currency. The operator's own values override the config file."""
    b = {**config.company()["budget"], **(db.setting("budget") or {})}
    out = {"item": b["per_video"], "day": b["daily"], "month": b["monthly"]}
    if creator_id:
        out["creator"] = (b.get("creators") or {}).get(creator_id, config.creator(creator_id)["budget"]["daily"])
    return out


def _held(c, where: str = "1=1", *args) -> int:
    return c.execute(f"SELECT COALESCE(SUM(amount_micros),0) FROM reservations WHERE state='held' AND {where}", args).fetchone()[0]


def reserve(amount, *, currency: str = "USD", purpose: str, pid: str | None = None, creator_id: str | None = None) -> int | None:
    """Holds budget for a paid call or raises Waiting('budget'). Free work needs no reservation."""
    want = convert(micros(amount), currency)
    if want <= 0:
        return None
    lim = limits(creator_id)
    with db.tx() as c:
        rows = [("今日", spent(since=day_start(), cash=True, c=c) + _held(c), lim["day"]),
                ("本月", spent(since=month_start(), cash=True, c=c) + _held(c), lim["month"])]
        if creator_id:
            rows.append(("这位创作者今日", spent(since=day_start(), creator_id=creator_id, cash=True, c=c) + _held(c, "creator_id=?", creator_id), lim["creator"]))
        if pid:
            rows.append(("这条视频", spent(pid=pid, cash=True, c=c) + _held(c, "production_id=?", pid), lim["item"]))
        short = next((r for r in rows if r[1] + want > micros(r[2])), None)
        if not short:
            return db.insert("reservations", c, ts=db.now(), production_id=pid, creator_id=creator_id, purpose=purpose, amount_micros=want, state="held")
    name, used, cap = short
    msg = f"{name}预算不够：已用和预留 {units(used):.4f}，还要 {units(want):.4f}，上限 {cap:.2f} {home()}"
    events.emit("finance", msg, level="warning", pid=pid, status="waiting")
    events.alert(f"budget:{name}", "预算用完，付费任务已暂停", detail=msg, pid=pid)
    raise events.Waiting("budget", msg)


def settle(rid: int | None, rows: list[dict]) -> int:
    """Books what was really used and closes the reservation, atomically."""
    with db.tx() as c:
        total = 0
        for r in rows:
            lid = record(**r, reservation_id=rid, c=c)
            total += c.execute("SELECT report_micros FROM ledger WHERE id=?", (lid,)).fetchone()[0]
        if rid:
            c.execute("UPDATE reservations SET state='settled', actual_micros=?, closed_at=? WHERE id=? AND state='held'", (total, db.now(), rid))
    return total


def release(rid: int | None) -> None:
    if rid:
        db.ex("UPDATE reservations SET state='released', actual_micros=0, closed_at=? WHERE id=? AND state='held'", db.now(), rid)


def budget_state() -> dict:
    lim = limits()
    held = db.val("SELECT COALESCE(SUM(amount_micros),0) s FROM reservations WHERE state='held'")
    return {"currency": home(), "limits": lim, "today": units(spent(since=day_start(), cash=True)), "month": units(spent(since=month_start(), cash=True)),
            "held": units(held), "creators": {c["id"]: {"limit": limits(c["id"])["creator"], "today": units(spent(since=day_start(), creator_id=c["id"], cash=True))}
                                              for c in config.creators()}}


def electricity(seconds: float, *, role: str, pid=None, creator_id=None) -> None:
    e = config.company()["compute"]
    record("算力电费", seconds * e["watts"] / 3_600_000 * e["price_per_kwh"], currency=e["currency"], kind="estimated", cash=False, role=role, provider="本机", item="配音与渲染",
           qty=round(seconds, 1), unit="秒", pid=pid, creator_id=creator_id, note=f"按 {e['watts']} 瓦、每度 {e['price_per_kwh']} {e['currency']} 估算")


# ------------------------------------------------------------------ unit economics (pure arithmetic)
def economics(cost: int, revenue: int | None, views: int | None, rate_per_1000: int | None = None) -> dict:
    """All money in micros of one currency. Unknown stays None; a zero denominator gives None, not infinity or zero."""
    profit = None if revenue is None else revenue - cost
    be = math.ceil(Decimal(cost) * 1000 / rate_per_1000) if rate_per_1000 else None
    return {"cost": units(cost), "revenue": units(revenue), "profit": units(profit),
            "roi": round(float(Decimal(profit) / Decimal(cost)), 6) if profit is not None and cost else None,
            "cost_per_1000": units(round(Decimal(cost) * 1000 / views)) if views else None,
            "break_even_views": be}


def revenue_from(qualified_views: int, rate_per_1000) -> int:
    return int((Decimal(qualified_views) * Decimal(str(rate_per_1000)) * M / 1000).to_integral_value(ROUND_HALF_UP))


def today_local() -> str:
    return config.local().date().isoformat()
