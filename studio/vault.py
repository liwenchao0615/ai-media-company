"""Small encrypted store for tokens that must be rewritten when they are refreshed.

Windows: encrypted with DPAPI, so only this Windows user on this PC can read it.
Other systems: a file readable by the owner only (0600). It is not encrypted there; the docs say so.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

from . import config

_lock = threading.RLock()


def _file() -> Path:
    return config.data_dir() / "private" / "vault.bin"


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("n", wintypes.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):  # 1 = never show a prompt
        raise OSError("Windows 无法解密本机凭证。换过电脑或用户后，需要重新授权")
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        ctypes.windll.kernel32.LocalFree(out.p)


def _load() -> dict:
    f = _file()
    if not f.exists():
        return {}
    raw = f.read_bytes()
    return json.loads(_dpapi(raw, False) if sys.platform == "win32" else raw)


def _save(d: dict) -> None:
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(d, ensure_ascii=False).encode()
    tmp = f.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as h:
        h.write(_dpapi(raw, True) if sys.platform == "win32" else raw)
    tmp.replace(f)


def get(name: str):
    with _lock:
        return _load().get(name)


def put(name: str, value) -> None:
    with _lock:
        d = _load()
        if value is None:
            d.pop(name, None)
        else:
            d[name] = value
        _save(d)


def names() -> list[str]:
    with _lock:
        return sorted(_load())
