"""Paths, YAML settings and credentials. Credentials are never written to the database, logs or API responses."""
from __future__ import annotations

import os
import re
import sys
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
# LangChain can send traces to a hosted service when these are set in the environment. This tool stays local.
for _k in ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2"):
    os.environ[_k] = "false"
os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")


def full_speed(handle: int | None = None) -> None:
    """Windows 11 slows down programs without a window ("efficiency mode"): a render started in the background took four times as long.
    This opts out for one process only, this one or a child. No system setting changes, and older Windows ignores it."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32")
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    state = (wintypes.ULONG * 3)(1, 1, 0)  # version 1, take control of execution speed, throttling off
    k.SetProcessInformation(handle or k.GetCurrentProcess(), 4, ctypes.byref(state), ctypes.sizeof(state))


try:
    full_speed()  # runs in every worker process too, because each one imports this module
except (OSError, AttributeError):
    pass


def data_dir() -> Path:
    d = Path(os.environ.get("STUDIO_DATA") or ROOT / "data")
    d.mkdir(parents=True, exist_ok=True)
    return d


def models_dir() -> Path:
    return Path(os.environ.get("STUDIO_MODELS") or ROOT / "models")


@lru_cache(maxsize=None)
def _yaml(name: str) -> dict:
    with open(Path(os.environ.get("STUDIO_CONFIG") or ROOT / "config") / f"{name}.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def company() -> dict:
    return _yaml("company")


def models() -> dict:
    return _yaml("models")


def creators() -> list[dict]:
    return _yaml("creators")["creators"]


def creator(cid: str) -> dict:
    for c in creators():
        if c["id"] == cid:
            return c
    raise KeyError(f"没有这个创作者：{cid}")


# Name -> purpose. Only "is it set" is ever shown.
CREDENTIALS = {
    "ANTHROPIC_API_KEY": "Claude API 写稿（按量付费，可选）",
    "LLM_API_KEY": "OpenAI 兼容接口密钥（可选）",
    "YOUTUBE_API_KEY": "YouTube 热门榜和公开数据（免费配额）",
    "YOUTUBE_CLIENT_ID": "YouTube 授权：客户端 ID",
    "YOUTUBE_CLIENT_SECRET": "YouTube 授权：客户端密钥",
    "TIKTOK_CLIENT_KEY": "TikTok 授权：客户端 Key",
    "TIKTOK_CLIENT_SECRET": "TikTok 授权：客户端密钥",
    "X_CLIENT_ID": "X 授权：客户端 ID",
    "X_BEARER_TOKEN": "X 热点搜索（按量付费）",
}


def secret(name: str) -> str | None:
    """Environment or .env first, then the encrypted local vault."""
    v = os.environ.get(name, "").strip()
    if v:
        return v
    from . import vault
    return vault.get(name)


def live_enabled() -> bool:
    """Real uploads need PUBLISH_MODE=live in .env. The dashboard cannot switch this on."""
    return os.environ.get("PUBLISH_MODE", "").strip().lower() == "live"


_SECRET = re.compile(r"(sk-ant-[\w-]+|AIza[\w-]{20,}|ya29\.[\w.-]+|1//[\w-]{20,}|Bearer\s+[\w.~+/=-]{8,}|"
                     r"(?:access_token|refresh_token|client_secret|upload_id|key|code)=[^&\s\"']+|"
                     r"\"(?:access_token|refresh_token|client_secret)\"\s*:\s*\"[^\"]+\")", re.I)


def redact(text) -> str:
    """Removes anything that looks like a credential, plus the exact value of every configured one."""
    s = _SECRET.sub("[已隐藏]", str(text))
    for k in CREDENTIALS:
        v = os.environ.get(k, "").strip()
        if len(v) >= 8:
            s = s.replace(v, "[已隐藏]")
    return s


_PRIVATE = re.compile(r"(access|refresh|bearer|id)_?token$|secret$|password|authorization|api_?key$|cookie|code_verifier", re.I)


def scrub(v):
    """redact() for a whole log entry: every string at any depth, and any field whose name says it holds a credential."""
    if isinstance(v, dict):
        return {k: "[已隐藏]" if _PRIVATE.search(str(k)) and x else scrub(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [scrub(x) for x in v]
    return redact(v) if isinstance(v, str) else v


# ------------------------------------------------------------------ the company's own calendar
def zone():
    """None means the computer's own time zone, which is what datetime.astimezone(None) uses, daylight saving included."""
    from zoneinfo import ZoneInfo

    name = str(company().get("timezone") or "local")
    return None if name == "local" else ZoneInfo(name)


def local(moment=None):
    """A moment (default: now) as wall-clock time in the company's time zone."""
    from datetime import datetime, timezone

    return (moment or datetime.now(timezone.utc)).astimezone(zone())


def midnight(day):
    """The first instant of a local date, as an aware datetime."""
    from datetime import datetime

    z = zone()
    d = datetime(day.year, day.month, day.day)
    return d.astimezone() if z is None else d.replace(tzinfo=z)
