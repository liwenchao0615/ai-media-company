"""按已核实公开作品和观测窗口汇总表现。

只信显式核对过的 public_id、published_at、public_verified，不把上传当作公开。
只用同一批次录入的有效播放、完播率和收入。observed_at 是可选的取数时刻，
否则 updated 仅代表本地登记时刻，晚录、平台延迟、删减的历史均会影响可见样本。
旧快照若没有 observed_fields 不能区分新测和沿用值，仅用于展示。
利润按当前已知成本在核实公开的平台间均摊。观察结果不是因果结论。
"""

from collections import defaultdict
from datetime import datetime, timezone
import math
import re
from statistics import median
from zoneinfo import ZoneInfo

import ledger as db


WINDOWS = (24, 72, 168)
REQUIRED = ("qualified", "completion", "revenue")


def _when(raw):
    if not isinstance(raw, str):
        return None
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _number(value):
    return type(value) in (int, float) and 0 <= value <= 10**15 and math.isfinite(value)


def _publications(job, now):
    # Current storage is keyed by platform. Multiple distinct posts on one platform
    # cannot be assigned to their respective observations without additional keys.
    found = defaultdict(set)
    for receipt in job.get("receipts") or []:
        if not isinstance(receipt, dict) or receipt.get("public_verified") is not True:
            continue
        platform = receipt.get("platform")
        identifier = str(receipt.get("public_id") or "")
        if platform not in db.PLAT:
            continue
        pattern = (
            r"[A-Za-z0-9_-]{1,64}" if platform == "YouTube" else r"[1-9][0-9]{0,31}"
        )
        if not re.fullmatch(pattern, identifier):
            continue
        released = _when(receipt.get("published_at"))
        if released and released <= now:
            found[platform].add((identifier, released))
    return {p: next(iter(posts)) for p, posts in found.items() if len(posts) == 1}


def _snapshot(row, release, now):
    fields = row.get("observed_fields")
    if not isinstance(fields, list) or not all(
        k in fields and _number(row.get(k)) for k in REQUIRED
    ):
        return None
    if row["completion"] > 100 or int(row["qualified"]) != row["qualified"]:
        return None
    if "views" in fields and (
        not _number(row.get("views")) or row["qualified"] > row["views"]
    ):
        return None
    updated = _when(row.get("updated"))
    observed = _when(row["observed_at"]) if "observed_at" in row else updated
    if not updated or not observed or not release <= observed <= updated <= now:
        return None
    seconds = (observed - release).total_seconds()
    for window in WINDOWS:
        delta = abs(seconds - window * 3600)
        if (
            delta <= window * 360
        ):  # ±10%; at equal distance prefer the most recent correction.
            return window, (delta, -updated.timestamp())
    return None


def signals(jobs, cat):
    """One contribution per (platform, public video ID, window), at least three per cohort."""
    zone = ZoneInfo(db.profile(cat)["timezone"])
    now = datetime.now(timezone.utc)
    best, attribution, conflicts = {}, {}, set()
    for job in jobs:
        if job.get("demo") or job.get("category") != cat:
            continue
        costs = job.get("cost")
        if not costs or not all(_number(v) for v in costs.values()):
            continue
        published = _publications(job, now)
        if not published:
            continue
        cost = sum(costs.values()) / len(published)
        source = str((job.get("topic") or {}).get("source") or "自选")
        for platform, (identifier, release) in published.items():
            identity = (platform, identifier)
            meta = (release, source, cost)
            if attribution.setdefault(identity, meta) != meta:
                # A duplicated receipt with conflicting dates, source or cost is not reliable.
                conflicts.add(identity)
                continue
            hour = release.astimezone(zone).hour // 4 * 4
            history = [
                row
                for row in job.get("history") or []
                if isinstance(row, dict) and row.get("platform") == platform
            ]
            current = (job.get("metrics") or {}).get(platform)
            if isinstance(current, dict):
                history.append(current)
            for row in history:
                if row.get("public_id") and str(row["public_id"]) != identifier:
                    continue
                point = _snapshot(row, release, now)
                if not point:
                    continue
                period, ranking = point
                key = (identity, period)
                if key not in best or ranking < best[key][0]:
                    values = (
                        row["qualified"],
                        row["completion"],
                        row["revenue"] - cost,
                    )
                    best[key] = (ranking, (platform, period, source, hour), values)

    cohorts = defaultdict(list)
    for (identity, period), (_, group, values) in best.items():
        if identity not in conflicts:
            cohorts[group].append(values)
    output = []
    for (platform, period, source, hour), samples in sorted(cohorts.items()):
        if len(samples) < 3:
            continue
        qualified, completion, profit = [median(column) for column in zip(*samples)]
        profit = round(profit, 4)
        adjust = (
            0.08
            if profit > 0 and completion >= 50 and qualified >= 100
            else (-0.05 if profit < 0 else 0)
        )
        output.append(
            dict(
                platform=platform,
                window=period,
                source=source,
                hour=hour,
                samples=len(samples),
                qualified=qualified,
                completion=completion,
                profit=profit,
                adjustment=adjust,
            )
        )
    return output
