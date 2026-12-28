"""Role definitions. Each YAML file in this folder is one role: what it does, which tools it may use, what it must hand over."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ORDER = ["scout", "analyst", "editor", "researcher", "writer", "reviewer", "producer", "publisher", "finance", "growth"]


@lru_cache(maxsize=1)
def all_roles() -> dict[str, dict]:
    out = {}
    for rid in ORDER:
        r = yaml.safe_load((HERE / f"{rid}.yaml").read_text(encoding="utf-8"))
        out[rid] = {"id": rid, "tools": [], "instructions": "", **r}
    out["operator"] = {"id": "operator", "name": "你", "kind": "human", "duty": "定方向和预算，审内容，决定发不发", "tools": ["*"], "handoff": ""}
    out["system"] = {"id": "system", "name": "系统", "kind": "code", "duty": "调度、恢复和告警", "tools": ["*"], "handoff": ""}
    return out


def get(rid: str) -> dict:
    return all_roles()[rid]
