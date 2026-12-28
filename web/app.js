/* Dashboard. No build step, no external requests. All text goes through textContent. */
"use strict";
const $ = q => document.querySelector(q);
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const store = { get: (k, d) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } } };

function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else if (k === "style") for (const [a, b] of Object.entries(v)) a.startsWith("--") ? e.style.setProperty(a, b) : e.style[a] = b;
    else if (k in e && typeof v !== "string") e[k] = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(4)) if (k != null && k !== false) e.append(k);
  return e;
}

const NAV = [["每天", [["", "今天"], ["topics", "选题"], ["videos", "视频"], ["publish", "分发"]]], ["经营", [["creators", "创作者"], ["money", "账本"], ["growth", "增长"]]], ["系统", [["settings", "设置"], ["log", "流水"]]]];
const STAGE = { select: "选题", research: "查证", write: "写稿", check: "审核", produce: "制作", approve: "看片", distribute: "排练", close: "入账" };
const STATUS = { queued: "排队", running: "进行中", waiting: "等待", done: "完成", failed: "停下了", rejected: "已否决", cancelled: "已取消" };
const WAIT = { host: "等 AI 助手写", budget: "等预算", script: "等你审稿", final: "等你看片", paused: "已暂停" };
const TONE = { done: "good", rehearsed: "good", uploaded: "good", draft: "good", private: "good", public: "good", settled: "good", multi: "good", pass: "good", waiting: "warn", unknown: "bad", failed: "bad", fail: "bad", rejected: "bad", error: "bad", warn: "warn", warning: "warn", retry: "warn", running: "live", uploading: "live" };
const PLATFORM = { youtube: "YouTube Shorts", tiktok: "TikTok", x: "X", web: "网页" };
const SCOPE = { trend: "大盘热点", channel: "频道样本", news: "媒体", community: "社区", account: "自有账号", manual: "你指定" };
const HOW = { code: "代码", model: "模型", human: "人工", mock: "本地仿真", live: "官方接口" };
const SEE = { private: "私密", unlisted: "不公开列出", public: "公开", draft: "草稿箱", SELF_ONLY: "仅自己可见", MUTUAL_FOLLOW_FRIENDS: "互关好友", FOLLOWER_OF_CREATOR: "粉丝", PUBLIC_TO_EVERYONE: "公开" };
const REV = { none: "还没发布", pending: "待结算", partial: "部分平台待结算", settled: "已结算", platform_estimate: "平台预估，未结算" };
const VISUAL = { hook: "开场", photo: "照片", stat: "关键数字", calc: "算式", bars: "柱图", compare: "对比", list: "清单", timeline: "时间线", court: "篮球战术", field: "橄榄球战术", pitch: "足球战术", frame: "构图", point: "观点", outro: "结尾" };
const TIERS = { filter: "选题和整理事实", write: "写稿和改稿", review: "独立审核" };
const PROVIDER = { auto: "自动", host: "AI 助手", local: "本机模型", openai_compat: "兼容接口", anthropic: "Claude API", template: "测试" };

let O = null, page = null, filters = { creator: "", scope: "", platform: "", sort: "score", status: "ranked", role: "", level: "" };
const who = id => O.creators.find(c => c.id === id) || { id, name: id === "company" ? "公司公摊" : id, color: "#888" };
const role = id => O.roles.find(r => r.id === id)?.name || id;

// ------------------------------------------------------------ formatting
const pad = n => String(n).padStart(2, "0");
const day = t => { if (!t) return "未定"; const d = new Date(t); return `${d.getMonth() + 1}月${d.getDate()}日 ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const num = v => v == null ? "暂无" : v >= 1e8 ? (v / 1e8).toFixed(1) + " 亿" : v >= 1e4 ? (v / 1e4).toFixed(1) + " 万" : Math.round(v).toLocaleString("en-US");
const money = (v, none = "待结算") => {
  if (v == null) return none;
  const a = Math.abs(v), d = a === 0 || a >= 1 ? 2 : a >= .01 ? 3 : a >= .0001 ? 4 : 6;
  return (v < 0 ? "−" : "") + ({ CNY: "¥", USD: "$", EUR: "€" }[O?.budget.currency] || "") + a.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
};
const pct = v => v == null ? "暂无" : (v < 0 ? "−" : "") + Math.abs(v * 100).toFixed(1) + "%";
const ago = t => { const x = (Date.now() - new Date(t)) / 1000; return x < 60 ? "刚刚" : x < 3600 ? `${Math.floor(x / 60)} 分钟前` : x < 86400 ? `${Math.floor(x / 3600)} 小时前` : `${Math.floor(x / 86400)} 天前`; };
const badge = (st, text) => h("span", { class: `badge ${TONE[st] || ""}` }, text || STATUS[st] || st);
const avatar = (c, big) => h("span", { class: "avatar" + (big ? " big" : ""), style: { background: c.color }, "aria-hidden": "true" }, c.name.at(-1));
const link = (url, text) => /^https?:/.test(url || "") ? h("a", { href: url, target: "_blank", rel: "noreferrer noopener" }, text || url) : h("span", null, text || url || "");
const file = (p, name) => p.folder ? `/files/${p.folder.replace(/^productions\//, "")}/${name}` : null;
const cover = p => p.folder ? h("img", { src: file(p, "cover.jpg"), alt: "" }) : h("span", { class: "nocover" }, STAGE[p.stage] || "");
const panel = (title, tools, ...kids) => h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", null, title), tools), kids);
const none = t => h("p", { class: "blank" }, t);
const state = p => badge(p.status, p.status === "waiting" ? WAIT[p.wait_kind] : p.status === "running" ? `正在${STAGE[p.stage]}` : STATUS[p.status]);
const table = (head, rows, align) => rows.length ? makeTable({ head, rows, align }) : none("还没有记录");
const byName = c => ({ youtube: "--c8", tiktok: "--c7", x: "--c4" }[c]);

// ------------------------------------------------------------ api
async function get(path) {
  const r = await fetch("/api/" + path), d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `读取失败（${r.status}）`);
  return d;
}
async function act(name, body) {
  const r = await fetch("/api/do/" + name, { method: "POST", headers: { "Content-Type": "application/json", "X-Studio": "1" }, body: JSON.stringify(body || {}) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `没有完成（${r.status}）`);
  return d.result;
}
let toastTimer;
function toast(msg, bad) {
  const t = $("#toast");
  t.textContent = msg; t.className = bad ? "bad" : ""; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.hidden = true, bad ? 8000 : 3500);
}
/* A button wired to the backend. `off` is the reason it cannot be used now; it is shown, not hidden. */
function button(label, fn, { cls = "btn", ok, off } = {}) {
  const b = h("button", { class: cls, type: "button", disabled: !!off, title: off || null, onclick: async () => {
    b.disabled = true;
    try { const r = await fn(); if (r !== false) { if (ok) toast(typeof ok === "function" ? ok(r) : ok); await refresh(true); } } catch (x) { toast(x.message, true); } finally { b.disabled = false; }
  } }, label);
  return b;
}
/* A small form in a dialog. Resolves to the values, or null when cancelled. */
function ask(title, fields, { note, yes = "确定" } = {}) {
  return new Promise(done => {
    const d = $("#ask"), inputs = {};
    const close = v => { d.close(); done(v); };
    const form = h("form", { method: "dialog", onsubmit: e => { e.preventDefault(); close(Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value.trim()]))); } },
      fields.map(f => h("label", { class: "field" }, h("span", null, f.label), inputs[f.name] = f.options ? h("select", null, f.options.map(([v, t]) => h("option", { value: v, selected: v === f.value }, t))) :
        f.long ? h("textarea", { required: !f.optional, placeholder: f.hint || null }, f.value || "") : h("input", { type: f.type || "text", step: "any", required: !f.optional, value: f.value == null ? "" : String(f.value), placeholder: f.hint || null }), f.help && h("small", null, f.help))),
      h("div", { class: "row-actions" }, h("button", { class: "btn primary", type: "submit" }, yes), h("button", { class: "btn quiet", type: "button", onclick: () => close(null) }, "取消")));
    d.replaceChildren(h("h2", null, title), ...(note ? [h("p", { class: "muted" }, note)] : []), form);
    d.oncancel = () => done(null);
    d.showModal();
  });
}
const token = () => crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2);

// ------------------------------------------------------------ shell
function shell() {
  const cur = location.hash.replace(/^#\/?/, "").split("/")[0], at = cur === "video" ? "videos" : cur, n = O.todo.length;
  $("#side").replaceChildren(h("a", { class: "brand", href: "#/" }, h("img", { src: "icon.svg", alt: "", width: 34, height: 34 }), h("span", null, O.company.name)),
    h("nav", { "aria-label": "主导航" }, NAV.map(([g, items]) => h("div", { class: "nav-group" }, h("p", null, g), items.map(([id, name]) => h("a", { href: "#/" + id, class: id === at ? "on" : "", "aria-current": id === at ? "page" : null }, name, id === "" && n ? `（${n}）` : ""))))),
    h("div", { class: "side-foot" }, h("span", null, O.live ? "真实发布已打开" : "只做离线排练"), h("span", null, O.auto ? "按档期自动开工" : "手动开工")));
  const name = cur === "video" ? "视频" : NAV.flatMap(g => g[1]).find(x => x[0] === at)?.[1] || "今天";
  document.title = `${name} · ${O.company.name}`;
  const b = O.budget;
  $("#top").replaceChildren(h("h1", null, name), h("div", { class: "top-tools" }, O.working.length ? h("span", { class: "badge live" }, `${role(O.working[0].role)}：${O.working[0].title.slice(0, 18)}`) : null,
    h("span", { class: "muted" }, `今日已花 ${money(b.today)}，上限 ${money(b.limits.day)}`),
    h("button", { type: "button", class: "btn quiet icon", title: "切换深色和浅色", "aria-label": "切换深色和浅色", onclick: () => { const d = document.documentElement; d.dataset.theme = d.dataset.theme === "dark" ? "light" : "dark"; store.set("theme", d.dataset.theme); render(); } }, "◐"),
    button("开工一条", startOne, { cls: "btn primary" })));
}
async function startOne() {
  const v = await ask("开工一条", [{ name: "creator", label: "谁来做", options: O.creators.map(c => [c.id, `${c.name}（${c.role}）`]) }], { note: "总编会从排名最高的选题里挑一条。想指定题目，请到“选题”页点“做这条”。", yes: "开工" });
  if (!v) return false;
  const p = await act("start", { creator: v.creator, token: token() });
  toast("已开工"); location.hash = "#/video/" + p.id;
}

// ------------------------------------------------------------ shared pieces
function stages(p) {
  const keys = Object.keys(STAGE), at = keys.indexOf(p.stage);
  return h("div", { class: "stages", role: "img", "aria-label": `走到第 ${at + 1} 步，共 8 步：${STAGE[p.stage]}` }, keys.map((k, i) => h("i", { title: STAGE[k], class: p.status === "done" || i < at ? "done" : i > at ? "" : ["failed", "rejected", "cancelled"].includes(p.status) ? "bad" : p.status === "waiting" ? "stop" : "now" })));
}
async function decide(p, scope, decision) {
  let note = "";
  if (decision !== "approve") {
    const v = await ask(decision === "revise" ? "退回修改" : "否决", [{ name: "note", label: decision === "revise" ? "要改什么" : "原因", long: true, optional: decision === "reject", hint: "例如：第 3 个分镜说得太绝对，改成“最多”" }], { yes: decision === "revise" ? "退回" : "否决" });
    if (!v) return false;
    note = v.note;
  }
  await act("decide", { id: p.id, scope, decision, note, version: scope === "final" ? p.version : null });
  toast({ approve: "已通过，接着往下做", revise: "已退回编剧", reject: "已否决" }[decision]);
}
function verdicts(p) {
  if (p.status !== "waiting" || !["script", "final"].includes(p.wait_kind)) return null;
  const k = p.wait_kind;
  return [button(k === "final" ? "通过成片" : "通过稿子", () => decide(p, k, "approve"), { cls: "btn primary" }), button("退回修改", () => decide(p, k, "revise")), button("否决", () => decide(p, k, "reject"), { cls: "btn quiet" })];
}
function controls(p) {
  const ended = ["done", "rejected", "cancelled", "failed"].includes(p.status);
  return [p.status === "failed" && button("从这一步重试", () => act("retry", { id: p.id }), { cls: "btn primary", ok: "已重新开始这一步" }),
    p.wait_kind === "paused" ? button("继续", () => act("resume", { id: p.id }), { cls: "btn primary", ok: "已继续" }) : button("暂停", () => act("pause", { id: p.id }), { ok: "做完手上这一步就停", off: ended ? "这条已经结束" : "" }),
    button("重新出片", () => act("rerender", { id: p.id }), { ok: "会用现在的稿子再出一版", off: !p.version ? "还没有成片" : ["waiting", "done", "failed"].includes(p.status) ? "" : "请等当前步骤结束" }),
    ["failed", "waiting"].includes(p.status) && p.title && button("补充资料", async () => { const v = await ask("补充一份资料", [{ name: "url", label: "网页链接", type: "url", hint: "https://" }], { note: "研究员会读这个页面，再重新整理事实。" }); if (!v) return false; await act("source", { id: p.id, url: v.url }); }, { ok: "已补充，重新查证" }),
    !ended && button("取消这条", async () => { if (!await ask("取消这条视频？", [], { note: "已经产生的记录会保留。", yes: "取消这条视频" })) return false; await act("cancel", { id: p.id }); }, { cls: "btn quiet", ok: "已取消" })];
}

// ------------------------------------------------------------ today
async function today() {
  const m = O.money, blocked = O.blocked, creators = O.creators;
  const active = O.recent.filter(p => ["queued", "running"].includes(p.status));
  const row = p => h("div", { class: "todo-row" }, h("a", { href: "#/video/" + p.id, "aria-label": p.title || p.id }, cover(p)),
    h("div", null, h("p", null, h("a", { href: "#/video/" + p.id }, h("b", null, p.title || "还在选题"))), h("div", { class: "line" }, h("span", null, who(p.creator_id).name), state(p), p.duration && h("span", { class: "muted" }, `${Math.round(p.duration)} 秒`)), h("p", { class: "why" }, p.error || p.wait_message || ""), stages(p)),
    h("div", { class: "row-actions" }, verdicts(p) || (p.status === "failed" && button("重试", () => act("retry", { id: p.id }), { ok: "已重新开始" })) || (p.wait_kind === "paused" && button("继续", () => act("resume", { id: p.id }), { ok: "已继续" })) || null));
  return [
    h("div", { class: "tiles money5" }, [["总成本", money(m.cost), "全部实付和估算"], ["收入", money(m.revenue), m.live_posts ? "来自平台数据" : "还没有真实发布"], ["利润", money(m.profit), m.profit == null ? "有收入数据后计算" : `投资回报率 ${pct(m.roi)}`],
      ["完成的视频", String(O.counts.done || 0), `进行中 ${(O.counts.running || 0) + (O.counts.queued || 0) + (O.counts.waiting || 0)} 条`], ["本月已花", money(O.budget.month), `上限 ${money(O.budget.limits.month)}，预留 ${money(O.budget.held)}`]]
      .map(([a, b, c]) => h("div", { class: "tile" }, h("p", { class: "tile-label" }, a), h("p", { class: "tile-value" }, b), h("p", { class: "tile-sub" }, c)))),
    panel(`等你处理（${O.todo.length}）`, null, O.todo.length ? h("div", { class: "todo" }, O.todo.map(row)) : none("没有要你拍板的事")),
    active.length ? panel("正在做", null, h("div", { class: "todo" }, active.map(row))) : null,
    blocked.length ? panel("停着等条件", null, blocked.some(p => p.wait_kind === "host") && h("p", { class: "note" }, "“等 AI 助手写”表示稿件任务已经排好。在 Claude Code 里说“继续一人片场”，或在“设置”里换成 API。"), h("div", { class: "todo" }, blocked.map(row))) : null,
    O.alerts.length ? panel("提醒", null, O.alerts.map(a => h("div", { class: "alert-row" }, badge(a.level, a.title), h("span", null, a.detail), a.production_id ? h("a", { href: "#/video/" + a.production_id }, "去处理") : null))) : null,
    O.holds.length ? panel("没收到回执的付费调用", null, h("p", { class: "muted" }, "先按预留金额占着预算。请到服务商后台确认，没有扣费就释放。"), table(["用途", "时间", "预留", ""], O.holds.map(x => [x.purpose, day(x.ts), money(x.amount_micros / 1e6), button("没有扣费，释放", () => act("release-hold", { id: x.id }), { cls: "link", ok: "已释放" })]))) : null,
    h("div", { class: "cols" },
      panel("接下来的档期", h("a", { href: "#/creators" }, "调整"), O.upcoming.length ? h("ul", { class: "slots" }, O.upcoming.slice(0, 6).map(x => h("li", { class: "line" }, avatar(who(x.creator_id)), h("b", null, who(x.creator_id).name), h("span", null, `当地时间 ${x.local.slice(5)}`), h("span", { class: "muted" }, x.tz)))) : none("没有排档期"),
        h("div", { class: "row-actions narrow" }, button(O.auto ? "关闭自动开工" : "打开自动开工", () => act("setting", { key: "auto", value: !O.auto }), { ok: O.auto ? "已关闭，只在你点开工时做" : "已打开，到点前自动开工" }))),
      panel("三位创作者", null, h("div", { class: "who" }, creators.map(c => { const x = m.creators[c.id]; return h("a", { href: "#/creators" }, avatar(c), h("b", null, c.name), h("span", { class: "muted" }, `成本 ${money(m.by_creator[c.id] || 0)}`), h("span", { class: "muted" }, `播放 ${num(x?.live ? x.plays : null)}`), h("span", { class: "muted" }, `收入 ${money(x?.revenue)}`)); })))),
    panel("最近的视频", h("a", { href: "#/videos" }, "全部"), O.recent.length ? h("div", { class: "vrow" }, O.recent.slice(0, 6).map(card)) : none("还没有视频。点右上角“开工一条”"))];
}
const card = p => h("a", { class: "vcard", href: "#/video/" + p.id }, h("div", { class: "cover" }, cover(p), p.duration && h("span", { class: "len" }, `${Math.round(p.duration)} 秒`)), h("p", { class: "vtitle" }, p.title || "还在选题"), h("div", { class: "vmeta" }, h("span", null, who(p.creator_id).name), state(p), p.origin === "legacy" && h("span", { class: "tag" }, "旧版导入")));

// ------------------------------------------------------------ topics
async function topicsPage() {
  const q = new URLSearchParams(Object.entries({ creator: filters.creator, scope: filters.scope, platform: filters.platform, sort: filters.sort, status: filters.status }).filter(x => x[1])), rows = await get("topics?" + q);
  const pick = (k, label, opts) => h("label", { class: "line" }, label, h("select", { onchange: e => { filters[k] = e.target.value; render(); } }, opts.map(([v, t]) => h("option", { value: v, selected: filters[k] === v }, t))));
  return [h("div", { class: "filters" }, pick("creator", "创作者", [["", "全部"], ...O.creators.map(c => [c.id, c.name])]), pick("scope", "范围", [["", "全部"], ...Object.entries(SCOPE)]), pick("platform", "平台", [["", "全部"], ["youtube", "YouTube"], ["x", "X"], ["tiktok", "TikTok"], ["web", "网页"]]),
    pick("sort", "排序", [["score", "综合分"], ["recency", "新鲜度"], ["popularity", "总热度"], ["growth", "近期增速"]]), pick("status", "状态", [["ranked", "可以做"], ["blocked", "被拦下"], ["used", "做过"], ["rejected", "查证没过"], ["all", "全部"]]),
    button("重新采集", () => act("collect", { creator: filters.creator || null }), { ok: r => `读到 ${r.collected} 条，新增 ${r.new} 条${r.sources_failed.length ? "，失败：" + r.sources_failed.join("、") : ""}` }),
    button("自己加一条", async () => { const v = await ask("自己加一条选题", [{ name: "creator", label: "给谁做", options: O.creators.map(c => [c.id, c.name]), value: filters.creator || O.creators[0].id }, { name: "title", label: "标题" }, { name: "url", label: "资料链接", type: "url", hint: "https://" }]); if (!v) return false; await act("topic", v); }, { ok: "已加入选题池" })),
    h("p", { class: "lead" }, "三个指标分开排名：新鲜度看发布时间，总热度看平台公开的累计数，增速看两次采集之间涨了多少。只采集过一次时，增速是估算。"),
    rows.length ? h("div", { class: "topics" }, rows.map(t => { const c = who(t.creator_id), e = t.explain || {}; return h("details", { class: `topic ${t.status}` }, h("summary", null, h("span", { class: "rank-score", style: { "--who": c.color, "--p": `${t.score || 0}%` } }, t.score == null ? "–" : t.score.toFixed(0)),
      h("span", { class: "topic-main" }, h("b", null, t.title), h("span", { class: "muted" }, `${c.name}｜${t.source_label}｜${SCOPE[t.scope]}`), t.reason && h("span", { class: "topic-why" }, t.reason)), h("span", { class: "topic-state" }, { ranked: "可以做", blocked: "被拦下", used: "做过", rejected: "查证没过", new: "未排名" }[t.status] || t.status)),
      h("div", { class: "topic-more" }, h("div", { class: "parts" }, [["新鲜度", t.recency], ["总热度", t.popularity], ["近期增速", t.growth], ["媒体覆盖", t.outlets == null ? null : Math.min(100, (t.outlets - 1) / 3 * 100)]].filter(x => x[1] != null).map(([n, v]) => h("div", null, h("span", null, n), h("span", { class: "track", style: { "--who": c.color } }, h("i", { style: { width: `${v}%` } })), h("b", null, v.toFixed(0))))),
        h("div", null, Object.values(e).filter(x => typeof x === "string").map(x => h("p", null, x)), h("p", { class: "muted" }, `采集于 ${day(t.last_seen_at)}，共 ${t.snapshots} 次快照。原文发布于 ${day(t.published_at)}`), h("div", { class: "row-actions" }, link(t.url, "打开原文"), button("做这条", async () => { const p = await act("start", { creator: t.creator_id, topic: t.id, token: token() }); location.hash = "#/video/" + p.id; }, { off: ["ranked", "used"].includes(t.status) ? "" : `这条${{ blocked: "被规则拦下了", rejected: "没通过查证" }[t.status] || "还没排名"}` }))))); })) : none("没有符合条件的选题。点“重新采集”")];
}

// ------------------------------------------------------------ videos
async function videosPage() {
  const rows = await get("productions" + (filters.creator ? "?creator=" + filters.creator : ""));
  return [h("div", { class: "chips" }, [["", "全部"], ...O.creators.map(c => [c.id, c.name])].map(([v, t]) => h("button", { type: "button", class: "chip", "aria-pressed": String(filters.creator === v), onclick: () => { filters.creator = v; render(); } }, t))), rows.length ? h("div", { class: "vgrid" }, rows.map(card)) : none("还没有视频")];
}

async function videoPage(pid, which) {
  const p = await get("productions/" + pid), rev = p.revisions.at(-1), v = p.renders.at(-1), e = p.economics;
  const tabs = [["script", `稿子（${p.revisions.length} 版）`], ["facts", `事实（${p.claims.length}）`], ["quality", "质检和授权"], ["dist", `分发（${p.distributions.length}）`], ["cost", "成本和收入"], ["trail", "全过程"]], cur = tabs.some(t => t[0] === which) ? which : "script";
  const body = { script: () => scriptTab(p, rev), facts: () => factsTab(p), quality: () => qualityTab(p, rev, v), dist: () => distTab(p, v), cost: () => costTab(p, e), trail: () => h("div", { class: "panel" }, eventList(p.events.slice().reverse())) }[cur]();
  return [h("div", { class: "trace" }, h("div", { class: "trace-side" }, p.folder ? h("video", { src: file(p, "video.mp4") + "?v=" + p.version, poster: file(p, "cover.jpg") + "?v=" + p.version, controls: true, preload: "metadata" }) : h("div", { class: "nocover tall" }, STAGE[p.stage] || ""),
    p.folder && h("div", { class: "row-actions" }, [["video.mp4", "视频"], ["captions.srt", "字幕"], ["cover.jpg", "封面"], ["youtube.txt", "YouTube 文案"], ["tiktok.txt", "TikTok 文案"], ["x.txt", "X 文案"], ["manual-steps.md", "发布步骤"]].map(([f, t]) => h("a", { href: file(p, f) + "?download", download: f }, t))),
    h("div", { class: "row-actions" }, verdicts(p), controls(p))),
    h("div", null, h("h2", null, p.title || "还在选题"), h("div", { class: "line" }, avatar(who(p.creator_id)), h("b", null, who(p.creator_id).name), state(p), h("span", { class: "muted" }, p.id)), stages(p), (p.error || p.wait_message) && h("p", { class: "note", style: { margin: "14px 0 0" } }, p.error || p.wait_message),
      h("p", { class: "muted", style: { margin: "12px 0 16px" } }, p.angle || ""), h("div", { class: "tabs", role: "tablist" }, tabs.map(([k, t]) => h("button", { type: "button", role: "tab", "aria-selected": String(k === cur), onclick: () => { location.hash = `#/video/${pid}/${k}`; } }, t))), body))];
}
function scriptTab(p, rev) {
  if (!rev) return none("还没写稿");
  const s = rev.script, facts = Object.fromEntries(p.claims.map(c => [c.n, c])), can = ["waiting", "done", "failed"].includes(p.status), boxes = [];
  const issues = rev.review?.issues || [];
  const list = s.scenes.map((x, i) => { const t = h("textarea", { "aria-label": `分镜 ${i + 1} 旁白`, disabled: !can }, x.narration); boxes.push(t); return h("div", { class: "scene" }, h("div", { class: "line" }, h("b", null, `${i + 1}. ${x.headline}`), h("span", { class: "tag" }, x.opinion ? "我的看法" : "讲事实"), h("span", { class: "tag" }, VISUAL[x.visual.type] || x.visual.type), x.image.query && h("span", { class: "tag" }, "真实照片")), t, x.claims.map(n => facts[n] && h("q", null, `事实 ${n}：${facts[n].quote.slice(0, 220)}`)), issues.filter(q => q.scene === i + 1).map(q => h("p", { class: "badge warn" }, q.problem))); });
  const save = button("保存成新版，重新审核", async () => { const n = structuredClone(s); boxes.forEach((b, i) => n.scenes[i].narration = b.value.trim()); await act("script", { id: p.id, script: n }); }, { ok: "已保存，会重新核对事实并出片", off: can ? "" : "请等当前步骤结束" });
  return h("div", null, h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", null, `第 ${rev.n} 稿`), h("span", { class: "muted" }, `${rev.author} · ${day(rev.created_at)}`), save), rev.review?.summary && h("p", { class: "note" }, `审核意见：${rev.review.summary}`), list, s.derivations.length ? h("div", { class: "scene" }, h("b", null, "算式"), s.derivations.map(d => h("p", null, `${d.formula} = ${d.result}${d.assumption ? "，假设：" + d.assumption : ""}`))) : null),
    p.revisions.length > 1 && panel("改稿记录", null, table(["版本", "作者", "结论", "修改要求"], p.revisions.map(r => [`第 ${r.n} 稿`, r.author, { pass: "通过", revise: "退回", reject: "否决" }[r.verdict] || "还没审", r.request || "无"]), ["l", "l", "l", "l"])),
    p.approvals.length ? panel("你的决定", null, table(["时间", "内容", "决定", "操作人", "备注"], p.approvals.map(a => [day(a.created_at), a.scope === "script" ? `第 ${a.version} 稿` : a.scope === "final" ? `第 ${a.version} 版成片` : `发布到 ${PLATFORM[a.scope.split(":")[1]]}（${SEE[a.scope.split(":")[2]]}）`, { approve: "通过", revise: "退回", reject: "否决" }[a.decision], a.actor, a.note || ""]), ["l", "l", "l", "l", "l"])) : null);
}
function factsTab(p) {
  return h("div", null, panel("事实清单", null, p.claims.length ? p.claims.map(c => h("div", { class: "fact" }, h("div", { class: "line" }, h("b", null, `${c.n}. ${c.fact}`), badge(c.status, c.status === "multi" ? "多个来源" : "单一来源")), h("q", null, c.quote), h("span", { class: "muted" }, link(c.url, c.note)))) : none("还没有整理事实")),
    panel("读过的资料", null, table(["来源", "读取时间", "结果", "句数", "删掉的可疑指令"], p.evidence.map(e => [link(e.url, e.source), day(e.fetched_at), e.ok ? "已读" : e.error, (e.sentences || []).length, (e.removed || []).length]), ["l", "l", "l"])));
}
function qualityTab(p, rev, v) {
  const list = cs => h("ul", { class: "checks" }, cs.map(c => h("li", { class: c.status }, h("span", { class: "mark-ico" }, { pass: "✓", warn: "!", fail: "×" }[c.status]), h("b", null, c.name), h("span", null, c.detail))));
  return h("div", null, panel("稿件检查", null, rev?.checks?.checks ? list(rev.checks.checks) : none("还没检查")), panel("成片质检", v && h("span", { class: "muted" }, `第 ${v.version} 版，渲染用时 ${Math.round(v.seconds)} 秒`), v ? list(v.qc.checks) : none("还没有成片")),
    panel("素材和授权", null, table(["素材", "分镜", "作者", "许可", "状态"], p.assets.filter(a => !v || a.revision === v.revision).map(a => [a.source_url ? link(a.source_url, a.name) : a.name, a.scene ?? "全片", a.author || "无", a.license_url ? link(a.license_url, a.license) : a.license, a.status === "ok" ? "可用" : a.note || a.status]), ["l", "l", "l", "l", "l"])));
}
function distTab(p, v) {
  const live = O.live, done = p.status === "done";
  return h("div", null, panel("分发记录", button("再排练一次", () => act("rehearse", { id: p.id }), { ok: "排练完成", off: v ? "" : "还没有成片" }), h("p", { class: "muted" }, "排练会走完整的上传代码，但只连接这台电脑上的仿真平台，不会上传到任何网站。"), p.distributions.length ? p.distributions.map(distRow) : none("通过成片后会自动排练")),
    panel("真实发布", null, h("p", { class: "muted" }, live ? "真实发布已打开。每个平台、每个版本都要单独批准。" : "现在关闭。要打开，请在 .env 里设置 PUBLISH_MODE=live 并授权账号。也可以按“发布步骤”自己上传，再回来登记链接。"),
      h("div", { class: "row-actions" }, button("批准发到平台", async () => { const f = await ask("批准发布", [{ name: "to", label: "平台和可见范围", options: Object.entries({ youtube: ["private", "unlisted", "public"], tiktok: ["draft", "SELF_ONLY", "PUBLIC_TO_EVERYONE"], x: ["public"] }).flatMap(([k, vs]) => vs.map(s => [`${k}:${s}`, `${PLATFORM[k]}，${SEE[s]}`])) }], { note: `只对第 ${p.version} 版有效。批准后还要再点一次“上传”。`, yes: "批准" }); if (!f) return false; const [platform, visibility] = f.to.split(":"), r = await act("approve-live", { id: p.id, platform, visibility }); toast(r.blocked ? "已批准。还不能上传：" + r.blocked : "已批准，可以上传"); }, { off: done ? "" : "要先通过成片审核" }),
        button("我已手动发布", async () => { const f = await ask("登记手动发布", [{ name: "platform", label: "平台", options: Object.entries(PLATFORM).filter(x => x[0] !== "web") }, { name: "url", label: "视频或帖子链接", type: "url", hint: "https://" }]); if (!f) return false; await act("posted", { id: p.id, ...f }); }, { ok: "已登记，数据和收入会记到这条视频", off: v ? "" : "还没有成片" }))));
}
function distRow(d) {
  return h("div", { class: "dist" }, h("div", { class: "line" }, h("b", null, PLATFORM[d.platform]), h("span", { class: "tag" }, d.mode === "live" ? "真实" : "离线排练"), badge(d.state, d.word), h("span", { class: "muted" }, `第 ${d.version} 版，${SEE[d.visibility] || d.visibility}`), d.title && h("a", { href: "#/video/" + d.production_id }, d.title), d.url && link(d.url, "打开"),
    d.mode === "live" && ["queued", "failed"].includes(d.state) && button("上传", async () => { if (!await ask("现在上传？", [], { note: `会真的上传到 ${PLATFORM[d.platform]}，可见范围是“${SEE[d.visibility]}”。`, yes: "上传" })) return false; const r = await act("go-live", { distribution: d.id }); toast(r.error || "上传完成", !!r.error); }, { off: O.live ? "" : "真实发布没有打开" }),
    ["unknown", "uploaded"].includes(d.state) && button("向平台核对", () => act("reconcile", { distribution: d.id }), { ok: "已核对" }), d.state === "unknown" && button("我来确认", async () => { const f = await ask("这条到底发出去了吗？", [{ name: "url", label: "发出去了就填链接，没发出去请留空", type: "url", optional: true }]); if (!f) return false; await act("resolve", { distribution: d.id, posted: !!f.url, url: f.url }); }, { ok: "已记录" })),
    d.error && h("p", { class: "why" }, d.error), h("details", null, h("summary", { class: "link" }, `回执（${d.receipts.length}）`), h("div", { class: "receipts" }, d.receipts.map(r => h("span", null, `${day(r.ts)}　${r.ok ? "✓" : "×"} ${r.stage}　${r.ref || ""}`)))));
}
function costTab(p, e) {
  return h("div", null, h("div", { class: "tiles money5" }, [["成本", money(e.cost), `直接 ${money(e.direct)}，公摊 ${money(e.share)}`], ["收入", money(e.revenue, REV[e.revenue_status]), e.revenue == null ? "" : REV[e.revenue_status]], ["利润", money(e.profit), "收入减成本"], ["投资回报率", pct(e.roi), "利润 ÷ 成本"], ["保本播放", num(e.break_even_views), e.break_even_views == null ? "要先有每千次单价" : "次合格播放"]].map(([a, b, c]) => h("div", { class: "tile" }, h("p", { class: "tile-label" }, a), h("p", { class: "tile-value" }, b), h("p", { class: "tile-sub" }, c)))),
    e.assumed_revenue != null && h("p", { class: "note" }, `按你填的单价估算，收入约 ${money(e.assumed_revenue)}。这是估算，没有计入利润。`),
    panel("支出明细", button("记一笔", async () => { const v = await ask("记一笔支出", [{ name: "category", label: "名目", hint: "例如：素材" }, { name: "amount", label: "金额", type: "number" }, { name: "currency", label: "币种", value: O.budget.currency }, { name: "note", label: "备注", optional: true }]); if (!v) return false; await act("expense", { ...v, id: p.id }); }, { ok: "已入账" }), table(["时间", "名目", "项目", "数量", "金额", "性质"], p.ledger.map(r => [day(r.ts), r.category, r.item || "", `${num(r.qty)} ${r.unit || ""}`, money(r.report_micros / 1e6), r.kind === "measured" ? "实测" : "估算"]), ["l", "l", "l"])),
    panel("各平台数据", null, h("p", { class: "muted" }, "制作成本只算一次，不会因为发到三个平台变成三份。"), table(["平台", "展示", "播放", "合格播放", "可变现播放", "完播率", "收入", "平台费用"], e.platforms.map(x => [PLATFORM[x.platform], num(x.impressions), num(x.plays), num(x.qualified_views), num(x.monetizable_views), x.completion == null ? "暂无" : x.completion + "%", money(x.revenue), money(x.fee)]))),
    panel("模型用量", null, table(["岗位", "接入", "模型", "输入 token", "输出 token", "说明"], p.calls.map(c => [role(c.role), PROVIDER[c.provider], c.model, num(c.input_tokens), num(c.output_tokens), c.cache_hit ? "用了缓存" : c.tokens_kind === "measured" ? "接口实测" : "按字数估算"]), ["l", "l", "l"])));
}

// ------------------------------------------------------------ distribution, creators, money, growth
async function publishPage() {
  const rows = await get("distributions");
  return [panel("平台数据", h("div", { class: "row-actions" }, button("从账号读取", () => act("sync"), { ok: r => `更新 ${r.updated} 条${r.failed.length ? "；" + r.failed[0] : ""}` }), button("粘贴数据表", async () => { const v = await ask("粘贴平台数据", [{ name: "csv", label: "第一行是表头", long: true, value: "链接,播放,合格播放,完播率,收入,币种,收入状态\n" }], { note: "从平台后台复制累计数。空着的格子表示平台没给，不会覆盖以前的数。收入状态填“预估”或“已结算”。", yes: "导入" }); if (!v) return false; const r = await act("metrics", v); toast(`导入 ${r.imported} 条${r.errors.length ? "；" + r.errors[0] : ""}`, !!r.errors.length); })), h("p", { class: "muted" }, "先在视频页登记链接，再导入数据。")),
    panel(`分发记录（${rows.length}）`, null, rows.length ? rows.map(distRow) : none("还没有分发记录"))];
}
async function creatorsPage() {
  const cs = await get("creators");
  return h("div", { class: "creators" }, cs.map(c => h("section", { class: "panel creator" }, h("div", { class: "creator-top" }, avatar(c, true), h("div", null, h("h2", null, c.name), h("span", { class: "muted" }, c.role))), h("p", { class: "quote" }, c.tagline), h("dl", null, [["观众", c.audience], ["口吻", c.persona], ["选题规则", c.rules], ["来源", c.sources.map(s => s.label).join("、")], ["档期", `${c.schedule.join("、") || "不排"}（${c.timezone}）`], ["发布到", c.targets.map(t => PLATFORM[t.platform] + (c.connected.includes(t.platform) ? "，已授权" : "，未授权")).join("；")], ["每日预算", `${money(c.budget.limit)}，今日已用 ${money(c.budget.today)}`], ["成绩", `完成 ${c.finished} 条，成本 ${money(c.cost)}，收入 ${money(c.numbers?.revenue)}`]].map(([a, b]) => [h("dt", null, a), h("dd", null, b)])),
    h("div", null, h("b", null, "当前方向"), c.directions.length ? c.directions.map(d => h("p", { class: "line" }, d.text, button("取消", () => act("direction-off", { id: d.id }), { cls: "link", ok: "已取消" }))) : h("p", { class: "muted" }, "没有特别要求，按定位来")),
    h("div", { class: "weights" }, Object.entries({ recency: "新鲜度", popularity: "总热度", growth: "增速", outlets: "媒体覆盖" }).map(([k, t]) => h("span", null, t, h("b", null, pct(c.weights[k]))))),
    h("div", { class: "row-actions" }, button("定方向", async () => { const v = await ask(`给「${c.name}」定方向`, [{ name: "text", label: "接下来多做什么，或不做什么", long: true }]); if (!v) return false; await act("direction", { creator: c.id, text: v.text }); }, { ok: "总编下次选题会照办" }), button("改档期", async () => { const v = await ask("改档期", [{ name: "t", label: `当地时间（${c.timezone}），用逗号分开`, value: c.schedule.join(", "), optional: true }]); if (!v) return false; await act("schedule", { creator: c.id, times: v.t.split(/[,，\s]+/).filter(Boolean) }); }, { ok: "档期已更新" }),
      button("调权重", async () => { const names = { recency: "新鲜度", popularity: "总热度", growth: "增速", outlets: "媒体覆盖" }; const v = await ask(`「${c.name}」的选题权重`, Object.entries(names).map(([k, t]) => ({ name: k, label: t, type: "number", value: c.weights[k] })), { note: "数字越大越看重。先存成一条建议，到“增长”页采纳后才生效。", yes: "存成建议" }); if (!v) return false; await act("weights", { creator: c.id, weights: Object.fromEntries(Object.keys(names).map(k => [k, +v[k]])) }); }, { ok: "已存成建议，去“增长”页采纳" }),
      button("改预算", async () => { const v = await ask("每日预算", [{ name: "b", label: O.budget.currency, type: "number", value: c.budget.limit }]); if (!v) return false; await act("budget", { creators: { [c.id]: +v.b } }); }, { ok: "预算已更新" }), button("做一条", async () => { const p = await act("start", { creator: c.id, token: token() }); location.hash = "#/video/" + p.id; }, { cls: "btn primary" })))));
}
async function moneyPage() {
  const m = await get("money"), ds = m.days, short = d => d.slice(5).replace("-", "/");
  const total = ds.map(d => ({ label: d.day, short: short(d.day), value: d.paid + d.other })), c1 = css("--c1");
  return [h("div", { class: "tiles money5" }, [["总成本", money(m.cost), "成本只记一次"], ["收入", money(m.revenue), m.live_posts ? `${m.live_posts} 条真实发布` : "还没有真实发布"], ["利润", money(m.profit), "收入减成本"], ["投资回报率", pct(m.roi), "利润 ÷ 成本"], ["如果全走 API", money(m.what_if_api), "没有花，只作参考"]].map(([a, b, c]) => h("div", { class: "tile" }, h("p", { class: "tile-label" }, a), h("p", { class: "tile-value" }, b), h("p", { class: "tile-sub" }, c)))),
    h("div", { class: "cols" }, h("div", { class: "panel" }, columnChart({ title: "每天的成本", note: "最近 30 天，实付加估算", rows: total, color: c1, fmt: money, name: "成本" })), h("div", { class: "panel" }, columnChart({ title: "每天新增的收入", note: "两次累计数之间的差，不重复相加", rows: ds.map(d => ({ label: d.day, short: short(d.day), value: Math.max(0, d.revenue || 0) })), color: css("--c3"), fmt: money, name: "收入", empty: "还没有平台收入。发布并导入数据后才会出现" })),
      h("div", { class: "panel" }, barChart({ title: "钱花在哪", rows: Object.entries(m.by_category).map(([k, v]) => ({ label: k, value: v, color: c1 })), fmt: money, name: "成本" })), h("div", { class: "panel" }, barChart({ title: "谁花的", rows: Object.entries(m.by_creator).map(([k, v]) => ({ label: who(k).name, value: v, color: who(k).color })), fmt: money, name: "成本" }))),
    panel("每条视频", null, table(["视频", "成本", "收入", "利润", "回报率", "每千次成本"], m.productions.map(p => [h("a", { href: "#/video/" + p.id }, p.title || p.id), money(p.economics.cost), money(p.economics.revenue, REV[p.economics.revenue_status]), money(p.economics.profit), pct(p.economics.roi), money(p.economics.cost_per_1000, "暂无")]))),
    panel("各平台", null, table(["平台", "发布", "展示", "播放", "合格播放", "收入"], Object.entries(m.platforms).map(([k, x]) => [PLATFORM[k], x.posts, num(x.impressions), num(x.plays), num(x.qualified_views), money(x.revenue)]))),
    panel("公式验算", button("用合成数据验算", () => act("ledger-check"), { ok: r => r.ok ? "验算通过，真实账本没有变化" : "验算不一致" }), h("p", { class: "muted" }, "成本 6 元、4000 次合格播放、每千次 2 元：收入 8 元，利润 2 元，回报率 33.33%，保本 3000 次。在临时账本里计算，不碰这里的数据。"), m.example && badge(m.example.ok ? "pass" : "fail", `${day(m.example.at)}：${m.example.ok ? "通过" : "不一致"}`)),
    panel("最近的流水", button("记一笔公司支出", async () => { const v = await ask("记一笔公司支出", [{ name: "category", label: "名目" }, { name: "amount", label: "金额", type: "number" }, { name: "currency", label: "币种", value: O.budget.currency }, { name: "note", label: "备注", optional: true }]); if (!v) return false; await act("expense", v); }, { ok: "已入账" }), table(["时间", "名目", "项目", "创作者", "金额", "性质"], m.ledger.slice(0, 60).map(r => [day(r.ts), r.category, r.item || "", who(r.creator_id || "company").name, money(r.report_micros / 1e6), `${r.kind === "measured" ? "实测" : "估算"}${r.cash ? "，按次付费" : ""}`]), ["l", "l", "l", "l", "r", "l"])),
    panel("模型用量", null, table(["岗位", "接入", "模型", "次数", "缓存命中", "输入", "输出", "走 API 约"], m.tokens.map(t => [role(t.role), PROVIDER[t.provider], t.model, t.calls, t.hits, num(t.input), num(t.output), t.provider === "host" ? money(t.equivalent) : "已计入"]), ["l", "l", "l"]))];
}
async function growthPage() {
  const g = await get("growth"), W = { proposed: "等你决定", applied: "已采纳", declined: "没采纳" };
  return [panel("建议和决定", button("复盘一次", () => act("study"), { ok: r => r.map(x => x.message).filter(Boolean)[0] || "复盘完成" }), g.decisions.length ? g.decisions.map(d => h("div", { class: "dist" }, h("div", { class: "line" }, h("b", null, d.title), badge(d.state === "applied" ? "done" : d.state === "proposed" ? "waiting" : "", W[d.state]), h("span", { class: "muted" }, day(d.ts)), d.state === "proposed" && [button("采纳", () => act("suggestion", { id: d.id, accept: true }), { ok: "已采纳，下次选题生效" }), button("不采纳", () => act("suggestion", { id: d.id, accept: false }), { cls: "btn quiet" })]),
    d.basis?.platform ? h("p", { class: "why" }, `${PLATFORM[d.basis.platform]} 发布 ${d.basis.window_hours} 小时后比较${d.basis.dimension}：${Object.entries(d.basis.median).map(([k, v]) => `${k} ${num(v)}（${d.basis.samples[k]} 条）`).join("，")}`) : h("p", { class: "why" }, d.basis?.why || ""), d.outcome && h("p", null, `检验结果：${d.outcome.verdict}。采纳前中位数 ${num(d.outcome.before)}，采纳后 ${num(d.outcome.after)}`))) : none("还没有建议。样本不够时不会硬给结论")),
    panel("样本够不够", null, h("p", { class: "muted" }, `只比较发布后同样时长的数据（${g.rules.windows_hours.join("、")} 小时）。每组至少 ${g.rules.min_videos} 条、累计 ${num(g.rules.min_views)} 次播放才下结论。`), table(["创作者", "平台", "真实发布", "至少需要"], g.samples.map(s => [who(s.creator_id).name, PLATFORM[s.platform], s.n, g.rules.min_videos * 2]), ["l", "l"]))];
}

// ------------------------------------------------------------ settings and log
async function settingsPage() {
  const [s, d] = await Promise.all([get("settings"), get("doctor")]), f = {}, field = (k, label, v, help) => h("label", { class: "field" }, label, f[k] = h("input", { type: "number", step: "any", min: 0, value: String(v) }), help && h("small", null, help));
  const save = (key, value, ok) => act("setting", { key, value }).then(() => ok);
  return h("div", { class: "settings" }, panel("预算", null, h("div", { class: "fields" }, field("daily", `每天（${s.currency}）`, s.budget.day), field("monthly", "每月", s.budget.month), field("per_video", "每条视频", s.budget.item, "付费调用前先预留，到上限就暂停")), button("保存预算", () => act("budget", { daily: +f.daily.value, monthly: +f.monthly.value, per_video: +f.per_video.value }), { ok: "预算已保存" })),
    panel("审批", null, h("div", { class: "fields" }, [["script", "稿子", "自动：检查和审核都通过就继续。没通过仍会找你"], ["final", "成片", "自动：质检全部通过就进入离线排练"]].map(([k, t, help]) => h("label", { class: "field" }, t, h("select", { onchange: e => save("approval", { ...s.approval, [k]: e.target.value }).then(() => { toast("已保存"); refresh(true); }, x => toast(x.message, true)) }, [["human", "每次都让我看"], ["auto", "没问题就自动过"]].map(([v, n]) => h("option", { value: v, selected: s.approval[k] === v }, n))), h("small", null, help)))), h("p", { class: "muted" }, "真实发布永远要单独批准，不受这里影响。")),
    panel("模型", null, h("div", { class: "fields" }, Object.entries(s.tiers).map(([k, t]) => h("label", { class: "field" }, TIERS[k], h("select", { onchange: e => save("providers", { ...Object.fromEntries(Object.entries(s.tiers).map(([a, b]) => [a, b.chosen])), [k]: e.target.value }).then(() => { toast("已保存"); refresh(true); }, x => toast(x.message, true)) }, Object.entries(PROVIDER).filter(x => x[0] !== "template").map(([v, n]) => h("option", { value: v, selected: t.chosen === v }, n))), h("small", null, `现在用：${PROVIDER[t.current]}${t.current === "host" ? "" : "，" + t.model}`))))),
    panel("订阅和单价", null, h("p", { class: "muted" }, "每月固定的订阅会平摊到每一天。每千次单价默认是 0，表示不做收入估算。"), table(["订阅", "每月", ""], s.subscriptions.map(x => [x.name, `${x.monthly} ${x.currency}`, button("删除", () => save("subscriptions", s.subscriptions.filter(y => y !== x)), { cls: "link" })])), h("div", { class: "row-actions" }, button("加一项订阅", async () => { const v = await ask("加一项订阅", [{ name: "name", label: "名称" }, { name: "monthly", label: "月费", type: "number" }, { name: "currency", label: "币种", value: "CNY" }]); if (!v) return false; await save("subscriptions", [...s.subscriptions, { ...v, monthly: +v.monthly }]); }, { ok: "已添加，从今天开始分摊" }),
      button("改每千次单价", async () => { const v = await ask("每千次合格播放的收入", Object.entries(s.rate_per_1000).map(([k, r]) => ({ name: k, label: `${PLATFORM[k]}（${r.currency}）`, type: "number", value: r.rate })), { note: "填你自己后台里的历史单价。只用于估算，不会算进利润。" }); if (!v) return false; await save("rate_per_1000", Object.fromEntries(Object.entries(v).map(([k, r]) => [k, { rate: +r, currency: s.rate_per_1000[k].currency }]))); }, { ok: "已保存" }), button("更新汇率", () => act("fx"), { ok: "已更新为欧洲央行参考汇率" })), h("p", { class: "muted" }, Object.entries(s.fx).map(([k, r]) => `1 ${k} = ${r.rate} ${s.currency}（${r.as_of}）`).join("，"))),
    panel("账号和密钥", null, h("p", { class: "muted" }, "密钥写在本机 .env 文件里，这里只显示有没有。授权账号请在终端运行 python mc.py connect，浏览器里由你本人登录。"), table(["账号", "平台", "状态"], s.accounts.map(a => [`${a.creator}（${a.account}）`, PLATFORM[a.platform], a.connected ? "已授权" : "未授权"]), ["l", "l", "l"]), h("details", null, h("summary", { class: "link" }, "密钥清单"), table(["名称", "用途", "状态"], s.credentials.map(c => [c.name, c.about, c.set ? "已填写" : "没填"]), ["l", "l", "l"]))),
    panel("本机检查", null, h("ul", { class: "checks" }, d.map(c => h("li", { class: c.status }, h("span", { class: "mark-ico" }, { pass: "✓", warn: "!", fail: "×" }[c.status]), h("b", null, c.name), h("span", null, c.detail))))));
}
function eventList(rows) {
  return rows.length ? rows.map(e => { const line = [h("time", null, day(e.ts)), h("span", null, (e.role === "operator" && e.detail?.by || role(e.role)) + (e.to_role ? ` → ${role(e.to_role)}` : "")), h("span", { class: "event-title" }, e.title), h("span", { class: "muted" }, HOW[e.how] || e.how), badge(e.status === "failed" ? "failed" : e.level === "warning" ? "warn" : e.status, { done: "完成", failed: "失败", running: "进行中", waiting: "等待", retry: "重试" }[e.status] || e.status), h("span", { class: "event-ms" }, e.ms == null ? "" : e.ms < 1000 ? "不到 1 秒" : `${(e.ms / 1000).toFixed(1)} 秒`)];
    return e.detail ? h("details", { class: "event" }, h("summary", { class: "event-line" }, line), h("div", { class: "event-more" }, h("dl", null, Object.entries(e.detail).map(([k, v]) => [h("dt", null, k), h("dd", null, typeof v === "string" ? v : JSON.stringify(v))])))) : h("div", { class: "event" }, h("div", { class: "event-line" }, line)); }) : none("还没有记录");
}
async function logPage() {
  const q = new URLSearchParams(Object.entries({ role: filters.role, level: filters.level, limit: 200 }).filter(x => x[1])), rows = await get("events?" + q), pick = (k, opts, label) => h("label", { class: "line" }, label, h("select", { onchange: e => { filters[k] = e.target.value; render(); } }, opts.map(([v, t]) => h("option", { value: v, selected: filters[k] === v }, t))));
  return [h("div", { class: "filters" }, pick("role", [["", "全部"], ...O.roles.map(r => [r.id, r.name])], "岗位"), pick("level", [["", "全部"], ["warning", "提醒"], ["error", "错误"]], "级别")), h("section", { class: "panel" }, eventList(rows)),
    panel("岗位表", null, h("div", { class: "roster" }, O.roles.map(r => h("div", null, h("p", null, h("b", null, r.name), h("span", { class: "tag" }, HOW[r.kind] || r.kind)), h("p", { class: "muted" }, r.duty), h("p", { class: "roster-n" }, `可用工具：${(r.tools || []).join("、") || "无"}`), r.handoff && h("p", { class: "roster-n" }, `交接标准：${r.handoff}`)))))];
}

// ------------------------------------------------------------ router
const PAGES = { "": today, topics: topicsPage, videos: videosPage, video: videoPage, publish: publishPage, creators: creatorsPage, money: moneyPage, growth: growthPage, settings: settingsPage, log: logPage };
let drawing = 0;
async function render() {
  const [name, arg, sub] = location.hash.replace(/^#\/?/, "").split("/"), mine = ++drawing, fn = PAGES[name] || today;
  shell();
  try {
    const kids = [await fn(arg, sub)].flat(3).filter(Boolean);
    if (mine !== drawing) return;
    hideTip();
    const here = `${name}/${arg || ""}`, same = page === here, y = scrollY, v = $("video");
    if (same && v && !v.paused) {  // keep the playing video, redraw only what is beside it
      const next = h("div", null, kids).querySelector(".trace > div:last-child"), old = $(".trace > div:last-child");
      if (next && old) old.replaceWith(next);
      return;
    }
    $("#main").replaceChildren(h("div", null, kids));
    if (same) scrollTo(0, y); else { scrollTo(0, 0); page = here; }
  } catch (x) { if (mine === drawing) $("#main").replaceChildren(h("p", { class: "note" }, "读取失败：" + x.message)); }
}
let mark = "";
async function refresh(force) {
  try { O = await get("overview"); } catch (x) { if (force) toast("连不上看板程序，请确认它还在运行", true); return; }
  const now = JSON.stringify([O.recent.map(p => [p.id, p.updated_at, p.status]), O.alerts.length, O.working.map(w => w.id), O.budget.today]);
  const typing = document.activeElement?.matches("textarea, input, select") || $("#ask").open || document.querySelector("details[open]");
  if (force || (now !== mark && !typing)) { mark = now; await render(); }
}
document.documentElement.dataset.theme = store.get("theme", "dark");
addEventListener("hashchange", () => render());
refresh(true).then(() => setInterval(refresh, 4000));
