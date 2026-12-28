"""Optional, non-streaming, text-only screenplay adapter. See docs/PROVIDERS.md."""

from decimal import Decimal, InvalidOperation, ROUND_CEILING
import hashlib
import json
import os
import re
from urllib.parse import urlsplit

import requests

import ledger as db


MAX_OUTPUT = 512
MAX_RESPONSE_BYTES = 256 * 1024
ENV = (
    "STUDIO_CLOUD_URL",
    "STUDIO_CLOUD_MODEL",
    "STUDIO_CLOUD_TOKEN",
    "STUDIO_INPUT_CNY_PER_M",
    "STUDIO_OUTPUT_CNY_PER_M",
)


def _rate(raw):
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError("请填写有效的人民币每百万 Token 单价") from None
    if not value.is_finite() or not Decimal("0.000001") <= value <= 10**8:
        raise ValueError("输入和输出单价均需为正数，单位为人民币每百万 Token")
    return value


def _config():
    if os.getenv("STUDIO_ALLOW_CLOUD") != "1":
        raise ValueError("云端编剧已关闭")
    values = [os.getenv(name, "").strip() for name in ENV]
    missing = [name for name, value in zip(ENV, values) if not value]
    if missing:
        raise ValueError("未配置 " + ", ".join(missing))
    url, model, token, inp, out = values
    try:
        parts = urlsplit(url)
        valid = (
            parts.scheme == "https"
            and parts.hostname
            and parts.port in (None, 443)
            and re.fullmatch(r"[a-zA-Z0-9.-]+(?::443)?", parts.netloc)
            and parts.path.rstrip("/") in ("", "/v1", "/v1/chat/completions")
            and not any(ch in url for ch in "?#\\\r\n\t ")
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(
            "云端地址须为 HTTPS 服务根地址、/v1 或 /v1/chat/completions，不接受凭据或额外参数"
        )
    if not re.fullmatch(r"[\x21-\x7e]+", token):
        raise ValueError("令牌格式无效")
    if not re.fullmatch(r"[a-zA-Z0-9_./:@-]{1,160}", model) or token in model:
        raise ValueError("云端模型名称无效")
    endpoint = "https://" + parts.netloc.lower() + "/v1/chat/completions"
    identity = (
        "cloud/" + hashlib.sha256(endpoint.encode()).hexdigest()[:16] + "/" + model
    )
    return endpoint, model, token, _rate(inp), _rate(out), identity


def enabled():
    """A partial opt-in is an error. Do not silently switch providers."""
    if os.getenv("STUDIO_ALLOW_CLOUD") != "1":
        return False
    _config()
    return True


def model_id():
    """Cache identity, with no URL or credentials."""
    return _config()[-1]


def _cost(inp, out, input_rate, output_rate):
    amount = (inp * input_rate + out * output_rate) / Decimal(1_000_000)
    return amount.quantize(Decimal("0.000001"), rounding=ROUND_CEILING)


def _payload(model, messages, fmt):
    # Restrict the outbound request to the two plain text messages used by writer.invoke.
    if (
        not isinstance(messages, list)
        or len(messages) != 2
        or any(
            not isinstance(m, dict)
            or set(m) != {"role", "content"}
            or m["role"] != role
            or not isinstance(m["content"], str)
            or not m["content"].strip()
            for role, m in zip(("system", "user"), messages)
        )
    ):
        raise ValueError("编剧只接受 system 和 user 两条纯文本消息")
    properties = fmt.get("properties") if isinstance(fmt, dict) else None
    if (
        not isinstance(properties, dict)
        or not properties
        or fmt.get("type") != "object"
        or fmt.get("additionalProperties") is not False
        or set(fmt.get("required") or []) != set(properties)
        or any(
            not re.fullmatch("[A-Za-z_][A-Za-z_0-9]{0,50}", k)
            or v != {"type": "string"}
            for k, v in properties.items()
        )
    ):
        raise ValueError("编剧输出模板必须是字段固定的字符串对象")
    schema = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    data = {
        "model": model,
        "messages": messages,
        "stream": False,
        "max_completion_tokens": MAX_OUTPUT,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "screenplay", "strict": True, "schema": schema},
        },
    }
    return json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def _request(url, token, payload):
    """One HTTPS POST, no redirects or retries. Bound the decoded body in memory."""
    with requests.Session() as session:
        session.trust_env = False
        with session.post(
            url,
            data=payload,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            },
            timeout=(8, 75),
            stream=True,
            allow_redirects=False,
        ) as response:
            if response.status_code in (400, 401, 403, 404, 405, 413, 415, 422, 429):
                return response.status_code, None
            if response.status_code != 200:
                raise RuntimeError("未取得明确的成功回执")
            body = bytearray()
            for chunk in response.iter_content(chunk_size=8192):
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise RuntimeError("响应超过大小限制")
                body.extend(chunk)
            return 200, json.loads(body)


def _usage(reply):
    usage = reply["usage"]
    inp, out = usage["prompt_tokens"], usage["completion_tokens"]
    if type(inp) is not int or type(out) is not int or inp <= 0 or out < 0:
        raise ValueError("用量回执异常")
    if "total_tokens" in usage and usage["total_tokens"] != inp + out:
        raise ValueError("用量合计不一致")
    return inp, out


def _parse(reply, fmt, token):
    try:
        choice = reply["choices"][0]
        if choice.get("finish_reason") != "stop" or choice["message"].get("refusal"):
            raise ValueError
        result = json.loads(choice["message"]["content"])
        if (
            not isinstance(result, dict)
            or set(result) != set(fmt["required"])
            or any(
                not isinstance(x, str) or not x.strip() or token in x
                for x in result.values()
            )
        ):
            raise ValueError
        return result
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        RecursionError,
    ):
        raise ValueError(
            "模型未给出完整合规的编剧 JSON，已按用量回执记账，不自动重试"
        ) from None


def ask(uid, brand, role, messages, fmt):
    """Return a validated screenplay or raise. Ambiguous outcomes keep their reservation."""
    if role != "编剧":
        raise ValueError("仅允许编剧角色使用可选云端模型")
    url, model, token, input_rate, output_rate, identity = _config()
    payload = _payload(model, messages, fmt)
    if token.encode() in payload:
        raise ValueError("检测到凭据误入请求正文，已中止")
    # Byte-sized tokens plus a prompt framing allowance. Provider billing rules can differ.
    input_bound = len(payload) + 1024
    estimate = _cost(input_bound, MAX_OUTPUT, input_rate, output_rate)
    ticket = db.budget(uid, brand, role, identity, input_bound + MAX_OUTPUT, estimate)
    try:
        status, reply = _request(url, token, payload)
    except Exception:
        db.cancel(ticket, unknown=True)
        raise RuntimeError(
            "未获可靠云端回执，已保留预算，请核对账单。预留号 " + ticket
        ) from None
    if status != 200:
        db.cancel(ticket, unknown=False)
        reason = "令牌过期或权限不足" if status in (401, 403) else "请求被拒绝或受限"
        raise RuntimeError(f"云端 HTTP {status}，{reason}，已释放预留，不自动重试")
    try:
        inp, out = _usage(reply)
        value = _cost(inp, out, input_rate, output_rate)
        db.settle(ticket, inp, out, value)
    except Exception:
        db.cancel(ticket, unknown=True)
        raise RuntimeError(
            "云端用量未能确认或入账，已保留预算，请人工核对。预留号 " + ticket
        ) from None
    if inp > input_bound or out > MAX_OUTPUT:
        raise RuntimeError(
            "服务商返回的用量超过预留上界，已按回执入账，请核查限额与价表"
        )
    return _parse(reply, fmt, token)
