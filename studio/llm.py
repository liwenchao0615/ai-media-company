"""Model access: routing, caching, metering, budget reservation.

Providers
  host           No key. The request is written to data/host/pending and the assistant running this Skill answers it.
                 Covered by that assistant's own subscription, so nothing is billed per call.
  local          A GGUF file run inside this process with llama-cpp-python (optional install).
  openai_compat  Any OpenAI-compatible endpoint, for example a local Ollama or llama-server.
  anthropic      Claude API through the official SDK.
  template       No model at all. Tests and CI only.
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

from . import config, db, events, money

PROVIDERS = ("host", "local", "openai_compat", "anthropic", "template")
_local_lock = threading.Lock()


class LLMError(RuntimeError):
    """Transient: worth another try. `use` = the reply was billed although unusable; `lost` = we cannot tell whether it was billed."""

    def __init__(self, message: str, use: dict | None = None, lost: bool = False):
        super().__init__(message)
        self.use, self.lost = use, lost


def provider(tier: str = "write") -> str:
    p = (db.setting("providers") or {}).get(tier) or config.models()["tiers"][tier].get("provider") or "auto"
    if p != "auto":
        return p
    if config.secret("ANTHROPIC_API_KEY"):
        return "anthropic"
    return "openai_compat" if os.environ.get("LLM_BASE_URL", "").strip() else "host"


def route(tier: str) -> dict:
    prov = provider(tier)
    r = dict(config.models()["routing"].get(prov, {}).get(tier, {}))
    if prov == "openai_compat":
        r["model"] = os.environ.get("LLM_MODEL", "").strip() or r.get("model", "local")
    if prov == "local":
        r["model"] = Path(os.environ.get("LOCAL_MODEL", "local.gguf")).stem
    return {"model": "template", **r, "provider": prov}


def price(model: str) -> dict | None:
    return config.models()["prices"].get(model)


def cost_of(model: str, inp: int, out: int, cached: int = 0, cache_write: int = 0) -> float:
    p = price(model)
    return (inp * p["input"] + out * p["output"] + cached * p.get("cached", p["input"]) + cache_write * p["input"] * 1.25) / 1e6


def rough_tokens(text: str) -> int:
    """Rough count, for budgeting only: about 1.1 tokens per Chinese character, one per 3.5 other characters."""
    cjk = len(re.findall(r"[\u3000-\u9fff\uff00-\uffef]", text))
    return int(cjk * 1.1 + (len(text) - cjk) / 3.5) + 1


# ------------------------------------------------------------------ schemas
S, I, B = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}


def obj(**props) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def arr(item: dict) -> dict:
    return {"type": "array", "items": item}


def enum(*xs: str) -> dict:
    return {"type": "string", "enum": list(xs)}


def problems(x, schema: dict, at: str = "答案") -> list[str]:
    """Checks a value against the small part of JSON Schema used here."""
    t = schema["type"]
    ok = {"string": lambda: isinstance(x, str), "integer": lambda: isinstance(x, int) and not isinstance(x, bool), "boolean": lambda: isinstance(x, bool),
          "array": lambda: isinstance(x, list), "object": lambda: isinstance(x, dict)}[t]()
    if not ok:
        return [f"{at} 应该是 {t}"]
    if t == "string" and "enum" in schema and x not in schema["enum"]:
        return [f"{at} 只能是 {'、'.join(schema['enum'])}"]
    if t == "array":
        return [p for i, v in enumerate(x, 1) for p in problems(v, schema["items"], f"{at}第 {i} 项")]
    if t == "object":
        out = [f"{at} 缺少 {k}" for k in schema["required"] if k not in x]
        out += [f"{at} 多了 {k}" for k in x if k not in schema["properties"]]
        return out + [p for k, v in x.items() if k in schema["properties"] for p in problems(v, schema["properties"][k], f"{at}.{k}")]
    return []


# ------------------------------------------------------------------ one structured call
def call(role: str, *, tier: str, purpose: str, system: str, prompt: str, schema: dict, pid: str | None = None, creator_id: str | None = None,
         max_tokens: int = 16000) -> tuple[dict, dict]:
    """Returns (answer, how). `how` names the provider and model, for the audit trail."""
    events.need("model")
    r = route(tier)
    prov, model = r["provider"], r["model"]
    if prov == "host":
        model = ""  # the assistant names its own model when it answers
    key = hashlib.sha256(json.dumps([prov, model, system, prompt, schema], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]
    how = {"provider": prov, "model": model, "request": key}
    hit = db.one("SELECT response FROM llm_cache WHERE key=?", key)
    if hit:
        _log(pid, role, tier, r, {}, 0, "cache", 1)
        return json.loads(hit["response"]), {**how, "cached": True}
    t0 = time.perf_counter()
    if prov == "host":
        data, use = _host(key, role, purpose, system, prompt, schema, pid)
        how["model"] = use["model"]
    else:
        if price(model) is None and prov in ("anthropic", "openai_compat"):
            raise events.Fatal(f"模型 {model} 没有单价，请在 config/models.yaml 的 prices 里补上（本机模型填 0）")
        fn = {"anthropic": _anthropic, "openai_compat": _openai, "local": _local}.get(prov)
        if fn is None:
            raise events.Fatal(f"“{purpose}”需要一个模型，但当前设置是 {prov}")
        est = cost_of(model, rough_tokens(system + prompt), min(max_tokens, r.get("expected_output", 3000))) if price(model) else 0

        def book(rid, use, note):
            m = use.get("model") or model
            money.settle(rid, [dict(category="模型 Token", amount=_amount(m, model, use), kind="measured" if use.get("kind") == "measured" else "estimated", note=note, provider=prov, item=m,
                                    qty=_tokens(use), unit="token", role=role, pid=pid, creator_id=creator_id)])

        def attempt():
            """Each attempt holds its own budget: a reply that cannot be used is still billed."""
            rid = money.reserve(est, purpose=f"{role}：{purpose}"[:200], pid=pid, creator_id=creator_id) if prov != "local" else None
            try:
                data, use = fn(r, system, prompt, schema, max_tokens)
                if bad := problems(data, schema):
                    raise LLMError("输出格式不对：" + "；".join(bad[:4]), use=use)
            except BaseException as e:
                if getattr(e, "use", None) and prov != "local":
                    book(rid, e.use, "这次输出不能用，但接口照样计费")
                elif getattr(e, "lost", False) and rid:
                    events.alert(f"hold:{rid}", "一次模型调用没有收到回执", detail=f"不确定有没有扣费，先按 {money.units(money.convert(money.micros(est), 'USD')):.4f} {money.home()} 占用预算。请到服务商后台核对", pid=pid)
                else:
                    money.release(rid)
                raise
            if prov != "local":
                book(rid, use, "接口返回的用量乘官方单价" if use.get("kind") == "measured" else "接口没有返回用量，按字数估算")
            return data, use
        data, use = events.retry(attempt, role=role, what="模型调用", pid=pid)
    ms = int((time.perf_counter() - t0) * 1000)
    used_model = use.get("model") or model
    if prov == "local":
        money.electricity(ms / 1000, role=role, pid=pid, creator_id=creator_id)
    _log(pid, role, tier, {**r, "model": used_model}, use, ms, "ok", 0, money.convert(money.micros(_amount(used_model, model, use)), "USD"))
    db.ex("INSERT OR REPLACE INTO llm_cache VALUES(?,?,?)", key, json.dumps(data, ensure_ascii=False), db.now())
    return data, how


def _amount(used: str, routed: str, use: dict) -> float:
    m = used if price(used) else routed
    return cost_of(m, use["input"], use["output"], use.get("cached", 0), use.get("cache_write", 0)) if price(m) else 0.0


def _tokens(use: dict) -> int:
    return use["input"] + use["output"] + use.get("cached", 0) + use.get("cache_write", 0)


def _log(pid, role, tier, r, use, ms, status, hit, equivalent=0):
    db.insert("model_calls", ts=db.now(), run_id=events.run_id.get(), production_id=pid, role=role, tier=tier, provider=r["provider"], model=r["model"],
              input_tokens=use.get("input", 0), output_tokens=use.get("output", 0), cached_tokens=use.get("cached", 0), tokens_kind=use.get("kind", "measured"),
              cache_hit=hit, ms=ms, status=status, api_equivalent_micros=equivalent)


# ------------------------------------------------------------------ the assistant that runs this Skill
def host_dir(kind: str) -> Path:
    d = config.data_dir() / "host" / kind
    d.mkdir(parents=True, exist_ok=True)
    return d


def _host(key, role, purpose, system, prompt, schema, pid):
    answer = host_dir("answers") / f"{key}.json"
    if not answer.exists():
        req = host_dir("pending") / f"{key}.json"
        if not req.exists():
            for old in host_pending():  # a newer request for the same video replaces the older one
                if old["production_id"] == pid:
                    (host_dir("pending") / f"{old['id']}.json").unlink(missing_ok=True)
            req.write_text(json.dumps({"id": key, "role": role, "purpose": purpose, "production_id": pid, "system": system, "prompt": prompt, "schema": schema,
                                       "created_at": db.now()}, ensure_ascii=False, indent=2), encoding="utf-8")
        raise events.Waiting("host", f"等 AI 助手完成：{purpose}", request=key)
    saved = json.loads(answer.read_text(encoding="utf-8"))
    data = saved["answer"]
    return data, {"input": rough_tokens(system + prompt), "output": rough_tokens(json.dumps(data, ensure_ascii=False)), "kind": "estimated", "model": saved.get("model") or "AI 助手（没有说明型号）"}


def host_pending() -> list[dict]:
    done = {p.name for p in host_dir("answers").glob("*.json")}
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(host_dir("pending").glob("*.json")) if p.name not in done]


def host_answer(key: str, data: dict, model: str = "") -> None:
    f = host_dir("pending") / f"{key}.json"
    if not re.fullmatch(r"[0-9a-f]{24}", key) or not f.exists():
        raise ValueError(f"没有这个待办请求：{key}")
    bad = problems(data, json.loads(f.read_text(encoding="utf-8"))["schema"])
    if bad:
        raise ValueError("答案格式不对：" + "；".join(bad[:8]))
    (host_dir("answers") / f"{key}.json").write_text(json.dumps({"answer": data, "model": model.strip()[:60]}, ensure_ascii=False, indent=2), encoding="utf-8")


# ------------------------------------------------------------------ Claude API
def _anthropic(r, system, prompt, schema, max_tokens):
    import anthropic

    kw = dict(model=r["model"], max_tokens=max_tokens, system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
              messages=[{"role": "user", "content": prompt}],
              output_config={"effort": r.get("effort", "medium"), "format": {"type": "json_schema", "schema": schema}})
    client = anthropic.Anthropic(api_key=config.secret("ANTHROPIC_API_KEY"), max_retries=0, timeout=600)
    try:
        if "haiku" in r["model"]:  # Haiku has no server-side refusal fallback
            resp = client.messages.create(**kw)
        else:
            resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
    except anthropic.AuthenticationError as e:
        raise events.Fatal("Claude API 凭证无效或已过期，请检查 .env 里的 ANTHROPIC_API_KEY") from e
    except anthropic.BadRequestError as e:
        raise events.Fatal(f"请求被拒绝：{e.message}") from e
    except anthropic.RateLimitError as e:
        raise LLMError("触发限流") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"服务端错误 {e.status_code}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError("网络连接中断", lost=True) from e
    u = resp.usage
    use = {
        "input": u.input_tokens, "output": u.output_tokens, "model": resp.model, "cached": u.cache_read_input_tokens or 0,
        "cache_write": u.cache_creation_input_tokens or 0, "kind": "measured"}
    if resp.stop_reason == "refusal":
        no = events.Fatal("模型拒绝了这个选题")
        no.use = use
        raise no
    if resp.stop_reason != "end_turn":
        raise LLMError(f"输出不可用：{resp.stop_reason}", use=use)
    return _json("".join(b.text for b in resp.content if b.type == "text"), use), use


# ------------------------------------------------------------------ OpenAI-compatible endpoints
def _openai(r, system, prompt, schema, max_tokens):
    import requests

    base = os.environ.get("LLM_BASE_URL", "").rstrip("/")
    if not base:
        raise events.Fatal("没有配置 LLM_BASE_URL")
    sys_msg = f"{system}\n\n只输出一个 JSON 对象，严格符合这个 JSON Schema：\n{json.dumps(schema, ensure_ascii=False)}"
    try:
        resp = requests.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {config.secret('LLM_API_KEY') or 'none'}"}, timeout=600, json={
            "model": r["model"], "max_tokens": min(max_tokens, 8000), "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}]})
    except requests.RequestException as e:
        raise LLMError(f"连不上 {base}：{type(e).__name__}", lost=not isinstance(e, requests.ConnectTimeout)) from e
    if resp.status_code in (400, 401, 403, 404):
        raise events.Fatal(f"接口返回 {resp.status_code}：{resp.text[:200]}")
    if resp.status_code != 200:
        raise LLMError(f"接口返回 {resp.status_code}")
    body = resp.json()
    text = body["choices"][0]["message"]["content"]
    u = body.get("usage") or {}
    use = {"input": u.get("prompt_tokens") or rough_tokens(sys_msg + prompt), "output": u.get("completion_tokens") or rough_tokens(text),
           "kind": "measured" if u else "estimated"}
    return _json(text, use), use


def _json(text: str, use: dict | None = None) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m[0]) if m else {}
    except ValueError as e:
        raise LLMError("模型没有返回完整的 JSON", use=use) from e


# ------------------------------------------------------------------ in-process GGUF
@functools.lru_cache(maxsize=1)
def _llama(path: str):
    try:
        from llama_cpp import Llama
    except ImportError as e:
        raise events.Fatal("没有安装 llama-cpp-python。安装方法见 docs/models.md") from e
    return Llama(model_path=path, n_ctx=8192, n_threads=max(4, (os.cpu_count() or 8) // 3), verbose=False)


def _local(r, system, prompt, schema, max_tokens):
    path = os.environ.get("LOCAL_MODEL", "").strip()
    if not path or not Path(path).is_file():
        raise events.Fatal("没有找到本机模型文件，请在 .env 里填写 LOCAL_MODEL")
    with _local_lock:
        out = _llama(path).create_chat_completion(
            messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}], temperature=.2,
            max_tokens=min(max_tokens, r.get("expected_output", 1500)), response_format={"type": "json_object", "schema": schema})
    u = out["usage"]
    return _json(out["choices"][0]["message"]["content"]), {"input": u["prompt_tokens"], "output": u["completion_tokens"], "kind": "measured"}
