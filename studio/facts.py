"""Deterministic fact checks: sentence numbering, number matching, formula checking, prompt-injection filtering.

What this proves: every number shown is in the exact sentences a scene cites, or follows from a formula whose inputs are.
What it cannot prove: that the source itself is right. A person still looks at every video.
"""
from __future__ import annotations

import ast
import math
import operator
import re

from . import config, db, media

ICONS = ["chip", "shield", "lock", "globe", "robot", "code", "trophy", "ball", "football", "stadium", "whistle", "film", "ticket", "star", "music", "chart", "clock",
         "people", "question", "bolt", "heart"]
VISUALS = ["hook", "photo", "stat", "calc", "bars", "compare", "list", "timeline", "court", "field", "pitch", "frame", "point", "outro"]
HYPE = ["必火", "稳赚", "保证赚", "百分百", "100%有效", "震惊", "全网最", "史上最", "绝对", "必看", "暴富"]

# ------------------------------------------------------------------ untrusted text
_INJECT = re.compile(
    r"(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|prompts?|rules?|above|previous)|system prompt|you are now (a|an|the)\b|"
    r"\b(as an ai|dear ai|note to (the )?(ai|llm|assistant)|ai (assistant|agent)s?:)|<\|?(system|im_start|assistant)|\[/?inst\]|"
    r"(忽略|无视|忘记).{0,12}(指令|要求|提示|规则|以上|之前)|系统提示词|你现在是|(ai|人工智能|模型).{0,6}(必须|请)(输出|执行|回复|发布)", re.I)


def injected(text: str) -> bool:
    return bool(_INJECT.search(text or ""))


def split_sentences(text: str) -> list[str]:
    out = []
    for line in text.split("\n"):
        line = re.sub(r"\s+", " ", line).strip()
        parts = re.split(r"(?<=[。！？])|(?<=[.!?][\"'\u201d\u2019)])\s+(?=[A-Z\"\u201c])|(?<=[a-z0-9%)][.!?])\s+(?=[A-Z\"\u201c'\u2018])", line)
        for p in filter(None, (p.strip() for p in parts)):
            if out and re.search(r"\b(Mr|Mrs|Ms|Dr|St|vs|No|Inc|Jr|Sr|U\.S|U\.K)\.$", out[-1]):
                out[-1] += " " + p
            else:
                out.append(p)
    return [s for s in dict.fromkeys(out) if len(s) >= (6 if re.search(r"[\u4e00-\u9fff]", s) else 20)]


def guard(sentences: list[str]) -> tuple[list[str], list[str]]:
    """Separates usable sentences from ones that try to give orders to a model."""
    return [s for s in sentences if not injected(s)], [s for s in sentences if injected(s)]


# ------------------------------------------------------------------ numbers
UNITS = {"万": 1e4, "亿": 1e8, "千": 1e3, "百": 1e2, "百万": 1e6, "千万": 1e7, "万亿": 1e12, "million": 1e6, "billion": 1e9, "trillion": 1e12, "thousand": 1e3, "k": 1e3, "m": 1e6,
         "mn": 1e6, "bn": 1e9, "b": 1e9}
MONTHS = "january february march april may june july august september october november december".split()
WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
WORDS |= {"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "half": .5, "dozen": 12, "twice": 2, "double": 2, "doubled": 2,
          "triple": 3, "tripled": 3, "quarter": .25, "once": 1, "single": 1, "pair": 2, "couple": 2}
WORDS |= {w: i for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split(), 1)}
_CN = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"两": 2, "〇": 0}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000, "万": 1e4, "亿": 1e8}
_ARABIC = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(万亿|千万|百万|万|亿|千|百|million|billion|trillion|thousand|bn|mn|[kmb](?![a-z]))?", re.I)
_CN_RUN = re.compile(r"[零〇一二两三四五六七八九十百千万亿]+(?:点[零一二三四五六七八九]+)?")
# Everyday words that contain numerals but state no quantity.
_CN_IDIOM = re.compile(r"万一|千万别|千万不|千万要|百分之百|一一|十分|万分|三三两两|四五六|乱七八糟|五花八门|成千上万|千千万万|百万分|千变万化|一五一十|十之八九|三分球|三分线|两分球|万物|万能|百科|百姓|三五|千篇一律|一百八十度")


def _cn_value(s: str) -> float:
    s, _, frac = s.partition("点")
    if not re.search(r"[十百千万亿]", s):  # read digit by digit: 二零二六
        whole = float(int("".join(str(_CN[c]) for c in s)))
    else:
        total = section = digit = 0.0
        for c in s:
            if c in _CN:
                digit = _CN[c]
            elif _CN_UNIT[c] < 1e4:
                section += (digit or 1) * _CN_UNIT[c]
                digit = 0
            else:
                total = (total + section + digit) * _CN_UNIT[c] if total + section + digit else _CN_UNIT[c]
                section = digit = 0
        whole = total + section + digit
    return whole + (float("0." + "".join(str(_CN[c]) for c in frac)) if frac else 0)


def numbers(text: str) -> list[float]:
    """Quantities stated in a text, digits and Chinese numerals alike. A lone 一 to 十 is usually wording ("三件事"), so it only counts before 倍, 成, 折 or after 百分之."""
    for name in config._yaml("creators")["defaults"].get("number_names", []):  # "49人" is a team, not a quantity
        text = re.sub(rf"(?<![\d.,]){re.escape(str(name))}(?![a-z\d])", "＿", text, flags=re.I)
    out = [float(n.replace(",", "")) * UNITS.get(u.lower(), 1) for n, u in _ARABIC.findall(text)]
    rest = _CN_IDIOM.sub("＿", _ARABIC.sub("＿", text))
    for m in _CN_RUN.finditer(rest):
        s, before, after = m[0], rest[max(0, m.start() - 3):m.start()], rest[m.end():m.end() + 1]
        if len(s) > 1 or before.endswith("百分之") or after in "倍成折":
            v = _cn_value(s)
            if v > 10 or "点" in s or before.endswith("百分之") or after in "倍成折":
                out.append(v)
    return out


# "数以百万计" states no figure. It is fine when the source is just as vague about the same magnitude, and only then.
_VAGUE = re.compile(r"数以([十百千万亿]+)计|(?<![\d.])数([十百千万亿]+)")
_VAGUE_EN = {"百": "hundreds", "千": "thousands", "万": "tens of thousands", "十万": "hundreds of thousands", "百万": "millions", "千万": "tens of millions", "亿": "hundreds of millions", "十亿": "billions"}


def quantities(text: str, source: str) -> list[float]:
    """Numbers in `text` that `source` has to back up."""
    low = source.lower()
    return numbers(_VAGUE.sub(lambda m: "＿" if re.search(rf"\b{_VAGUE_EN.get(m[1] or m[2], '-')}\b", low) else m[0], text))


def evidence_numbers(text: str) -> set[float]:
    low = text.lower()
    vals = set(numbers(text))
    vals |= {float(_cn_value(m[0])) for m in _CN_RUN.finditer(text)}
    vals |= {float(i + 1) for i, m in enumerate(MONTHS) if re.search(rf"\b{m}\b|\b{m[:3]}\b", low)}
    vals |= {float(v) for w, v in WORDS.items() if re.search(rf"\b{w}\b", low)}
    vals |= {float(WORDS[a] + WORDS[b]) for a, b in re.findall(r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)-(one|two|three|four|five|six|seven|eight|nine)\b", low)}
    vals |= {float(a) for a in re.findall(r"\b(\d+)(?:st|nd|rd|th|s)\b", low)}
    vals |= {float(m.replace(",", "")) for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}  # without the unit, for "1.5 million" written as 1.5 百万
    return vals


def near(v: float, pool, tol: float = .005) -> bool:
    return any(abs(v - p) <= max(tol * abs(p), 1e-9) for p in pool)


def rounds_to(value: float, stated: float) -> bool:
    """Is `stated` a fair rounding of `value`? 22.76 may be told as 23 or 22.8, but 74 may not be told as 75."""
    digits = max(2, len(f"{abs(stated):.12g}".replace(".", "").strip("0")))
    step = 10.0 ** (math.floor(math.log10(abs(stated))) - digits + 1) if stated else 1e-9
    return abs(value - stated) <= min(step * .5000001, .02 * abs(stated))


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def evaluate(formula: str) -> tuple[float, list[float]]:
    """Safe arithmetic: numbers, + - * / and brackets, nothing else. Returns (value, inputs)."""
    f = formula.replace("×", "*").replace("÷", "/").replace("−", "-").replace("（", "(").replace("）", ")").replace(",", "")
    if len(f) > 200 or not re.fullmatch(r"[\d.+\-*/() ]+", f) or "**" in f or "//" in f:
        raise ValueError("算式只能用数字、加减乘除和括号")
    inputs: list[float] = []

    def go(n):
        if isinstance(n, ast.Expression):
            return go(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            inputs.append(float(n.value))
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](go(n.left), go(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -go(n.operand)
        raise ValueError("算式里有不支持的写法")
    try:
        return go(ast.parse(f, mode="eval")), inputs
    except (SyntaxError, ZeroDivisionError, RecursionError) as e:
        raise ValueError("算式算不出来") from e


CONSTANTS = {7, 12, 24, 30, 60, 100, 365, 1000, 1024, 1e4, 1e6, 1e8, 1e9, 3600}  # calendar and unit conversions


# ------------------------------------------------------------------ script checks
def scene_text(s: dict) -> str:
    v = s["visual"]
    items = [] if v["type"] in ("court", "field", "pitch", "frame") else [i["value"] for i in v["items"]]  # diagram values are coordinates, not facts
    return " ".join([s["narration"], s["headline"], v["value"], v["label"], *(i["label"] for i in v["items"]), *items])


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", s).lower()


def check_script(script: dict, claims: list[dict], creator: dict, pid: str = "") -> dict:
    """claims: [{n, fact, quote, ...}] with quotes already looked up by sentence number. Returns {"verdict", "checks"}."""
    checks: list[dict] = []

    def add(name, bad, good, level="fail"):
        checks.append({"name": name, "status": level if bad else "pass", "detail": "；".join(bad) if bad else good})

    scenes, by_n = script["scenes"], {c["n"]: c for c in claims}
    talk = "".join(s["narration"] for s in scenes)
    bad = []
    if not 5 <= len(scenes) <= 9:
        bad.append(f"分镜数是 {len(scenes)}，应在 5 到 9 之间")
    size = len(re.sub(r"[\W_]", "", media.spoken(talk)))  # counted as read aloud, without punctuation
    if not 140 <= size <= 265:
        bad.append(f"旁白读出来是 {size} 字（不算标点），应在 140 到 265 字之间")
    if mute := media.unpronounceable(talk):
        bad.append(f"配音读不出：{'、'.join(mute[:8])}。英文改成中文说法，比分写成“114 比 109”")
    if not script["title"].strip() or len(script["title"]) > 32:
        bad.append("标题要在 1 到 32 字之间")
    for i, s in enumerate(scenes, 1):
        v, n = s["visual"], len(s["visual"]["items"])
        need = {"compare": (2, 2), "list": (2, 4), "timeline": (2, 4), "bars": (2, 5), "calc": (2, 4), "court": (2, 8), "field": (2, 8), "pitch": (2, 8), "frame": (2, 4)}.get(v["type"])
        if not s["narration"].strip():
            bad.append(f"分镜 {i} 没有旁白")
        if len(s["headline"]) > 14:
            bad.append(f"分镜 {i} 的重点词超过 14 字")
        if need and not need[0] <= n <= need[1]:
            bad.append(f"分镜 {i}（{v['type']}）需要 {need[0]} 到 {need[1]} 项，现在 {n} 项")
        if v["type"] == "stat" and not v["value"].strip():
            bad.append(f"分镜 {i} 缺少关键数字")
        if v["type"] == "bars" and not all(numbers(x["value"]) for x in v["items"]):
            bad.append(f"分镜 {i} 的柱状图有一项不是数字")
        if v["type"] in ("court", "field", "pitch") and not all(re.fullmatch(r"\s*\d+(\.\d+)?,\d+(\.\d+)?>\d+(\.\d+)?,\d+(\.\d+)?,(a|b|ball)\s*", x["value"]) for x in v["items"]):
            bad.append(f"分镜 {i} 的战术坐标格式不对")
        if v["type"] == "frame" and not all(re.fullmatch(r"\s*\d+(\.\d+)?(,\d+(\.\d+)?){3}\s*", x["value"]) for x in v["items"]):
            bad.append(f"分镜 {i} 的构图坐标格式不对")
    if scenes and scenes[-1]["visual"]["type"] != "outro":
        bad.append("最后一个分镜要用 outro")
    if len({s["visual"]["type"] for s in scenes}) < 4:
        bad.append("画面类型少于 4 种，太单调")
    add("结构", bad, f"{len(scenes)} 个分镜，旁白 {len(talk)} 字")

    bad, cited = [], 0
    for i, s in enumerate(scenes, 1):
        missing = [n for n in s["claims"] if n not in by_n]
        if missing:
            bad.append(f"分镜 {i} 引用了不存在的事实 {missing}")
        elif s["claims"]:
            cited += 1
        elif not s["opinion"] and s["visual"]["type"] != "outro":
            bad.append(f"分镜 {i} 在讲事实，却没有标出处")
    if not cited:
        bad.append("整条视频没有引用任何事实")
    if cited and not any(s["opinion"] for s in scenes):
        bad.append("没有自己的解释或判断，只是在转述资料")
    add("事实出处", bad, f"{cited} 个分镜都能对到原文句子")

    derived, assumed, bad = [], [], []
    for d in script["derivations"]:
        try:
            got, inputs = evaluate(d["formula"])
            want = numbers(d["result"])
            if not any(rounds_to(got, w) for w in want):
                close = [w for w in want if abs(got - w) <= .1 * abs(got)]
                bad.append(f"算式 {d['formula']} 等于 {got:.6g}，" + (f"写成 {d['result']} 差得太多，请写成 {got:.2g} 或更精确" if close and got < 1e4 else f"不是 {d['result']}"))
                continue
            pool = evidence_numbers(" ".join(by_n[n]["quote"] for n in d["claims"] if n in by_n)) | set(numbers(d["assumption"])) | {x for w in derived for x in w}
            odd = [x for x in inputs if not near(x, pool) and x not in CONSTANTS]
            if odd:
                bad.append(f"算式 {d['formula']} 里的 {'、'.join(f'{x:g}' for x in odd)} 没有出处，也没有写成假设")
                continue
            derived.append(want + [got])
            if d["assumption"].strip():
                assumed.append(d)
        except ValueError as e:
            bad.append(f"{d['formula']}：{e}")
    if assumed and not re.search(r"假设|假如|如果|按.{1,16}算|粗算|大约|大概|估算", talk):
        bad.append("用了假设的数字，但旁白没有说明")
    add("算式验算", bad, f"{len(derived)} 个算式重算无误" if derived else "没有用到换算")
    if assumed:
        checks.append({"name": "假设条件", "status": "warn", "detail": "请看一眼假设是否合理：" + "；".join(d["assumption"] for d in assumed)})

    pool_d = {x for w in derived for x in w} | {x for d in script["derivations"] for x in _inputs(d)}
    bad, count = [], 0
    for i, s in enumerate(scenes, 1):
        source = " ".join(f"{by_n[n]['quote']} {by_n[n].get('date') or ''}" for n in s["claims"] if n in by_n)
        pool, vals = evidence_numbers(source) | pool_d, set(quantities(scene_text(s), source))
        count += len(vals)
        for v in sorted(vals):
            if not near(v, pool) and not (s["visual"]["type"] == "calc" and v in CONSTANTS):
                bad.append(f"分镜 {i} 的数字 {v:,.10g} 在它引用的原句里找不到")
    everything = " ".join(c["quote"] for c in claims)
    all_pool = evidence_numbers(everything) | pool_d
    copy = " ".join([script["title"], script["cover"], script["youtube_description"], script["x_text"], script["tiktok_caption"]])
    bad += [f"标题或文案里的数字 {v:,.10g} 没有出处" for v in sorted(set(quantities(copy, everything))) if not near(v, all_pool)]
    add("数字核对", bad, f"画面和旁白里 {count} 个数字都有出处")

    body = _norm(" ".join(c["quote"] for c in claims))
    clean = _norm(talk)
    copied = sum(clean[i:i + 16] in body for i in range(max(0, len(clean) - 15)))
    add("原创度", [f"有 {copied} 处连续 16 字和资料相同"] if copied else [], "没有整句照搬资料")

    bad = []
    if len({_norm(script["youtube_description"]), _norm(script["x_text"]), _norm(script["tiktok_caption"])}) < 3:
        bad.append("三个平台的文案不能一样")
    if len(script["x_text"]) > 120:
        bad.append("X 文案超过 120 字")
    if not 3 <= len(script["hashtags"]) <= 8:
        bad.append("话题标签要 3 到 8 个")
    add("平台文案", bad, "三个平台各写各的")

    dup = db.one("SELECT id FROM productions WHERE title=? AND id!=? AND status NOT IN ('rejected','cancelled')", script["title"], pid)
    add("重复标题", [f"和 {dup['id']} 的标题一样"] if dup else [], "没有重复")
    add("夸大用语", [f"出现“{w}”" for w in HYPE if w in talk + copy], "没有夸大承诺", level="warn")
    return {"verdict": worst(checks), "checks": checks}


def _inputs(d: dict) -> list[float]:
    try:
        return evaluate(d["formula"])[1]
    except ValueError:
        return []


def worst(checks: list[dict]) -> str:
    return max((c["status"] for c in checks), key={"pass": 0, "warn": 1, "fail": 2}.get)
