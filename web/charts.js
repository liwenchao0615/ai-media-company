/* Small SVG charts: line, columns, horizontal bars. Every chart has hover, keyboard focus and a table view. */
"use strict";
const NS = "http://www.w3.org/2000/svg";
function s(tag, attrs, ...kids) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs || {}) if (attrs[k] != null) e.setAttribute(k, attrs[k]);
  for (const k of kids.flat()) if (k != null) e.append(k);
  return e;
}
const tipBox = () => document.getElementById("tip");
function showTip(x, y, title, rows) {
  const t = tipBox();
  t.replaceChildren();
  const b = document.createElement("div");
  b.className = "tip-title";
  b.textContent = title;
  t.append(b);
  for (const r of rows) {
    const d = document.createElement("div"), v = document.createElement("strong"), n = document.createElement("span");
    d.className = "tip-row";
    if (r.color) { const k = document.createElement("i"); k.style.background = r.color; d.append(k); }
    v.textContent = r.value; n.textContent = r.name;
    d.append(v, n); t.append(d);
  }
  t.hidden = false;
  const w = t.offsetWidth, hh = t.offsetHeight;
  t.style.left = Math.max(8, Math.min(x + 14, innerWidth - w - 8)) + "px";
  t.style.top = Math.max(8, y - hh - 12 < 8 ? y + 16 : y - hh - 12) + "px";
}
function hideTip() { tipBox().hidden = true; }

function niceMax(v) {
  if (!(v > 0)) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (v <= m * p * 1.0001) return m * p;
  return 10 * p;
}

/* A figure with title, legend, chart/table toggle. draw(width) returns an SVG; it is called again on resize. */
function figure({ title, note, legend, table, draw, height = 240, empty }) {
  const f = document.createElement("figure");
  f.className = "chart";
  const cap = document.createElement("figcaption");
  const tt = document.createElement("div");
  const h = document.createElement("h3");
  h.textContent = title;
  tt.append(h);
  if (note) { const p = document.createElement("p"); p.textContent = note; tt.append(p); }
  cap.append(tt);
  const body = document.createElement("div");
  body.className = "chart-body";
  if (empty) {
    body.className += " empty";
    body.textContent = empty;
    f.append(cap, body);
    return f;
  }
  const btn = document.createElement("button");
  btn.className = "link";
  btn.type = "button";
  btn.textContent = "看表格";
  cap.append(btn);
  f.append(cap);
  if (legend && legend.length > 1) {
    const l = document.createElement("div");
    l.className = "legend";
    for (const g of legend) {
      const x = document.createElement("span"), k = document.createElement("i");
      k.className = g.line ? "key-line" : "key-box";
      k.style.background = g.color;
      x.append(k, document.createTextNode(g.name));
      l.append(x);
    }
    f.append(l);
  }
  f.append(body);
  body.style.minHeight = height + "px";
  let asTable = false, last = 0;
  const paint = () => {
    const w = Math.floor(body.clientWidth);
    if (!w) return;
    last = w;
    body.replaceChildren(asTable ? makeTable(table) : draw(w, height));
  };
  btn.onclick = () => { asTable = !asTable; btn.textContent = asTable ? "看图表" : "看表格"; hideTip(); paint(); };
  new ResizeObserver(() => { if (!asTable && Math.floor(body.clientWidth) !== last) paint(); }).observe(body);
  return f;
}

function makeTable({ head, rows, align = [] }) {
  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  const t = document.createElement("table"), th = document.createElement("thead"), tb = document.createElement("tbody"), tr = document.createElement("tr");
  head.forEach((x, i) => { const c = document.createElement("th"); c.textContent = x; if (align[i] === "r" || (align[i] == null && i)) c.className = "num"; tr.append(c); });
  th.append(tr);
  for (const r of rows) {
    const row = document.createElement("tr");
    r.forEach((x, i) => {
      const c = document.createElement("td");
      if (x instanceof Node) c.append(x); else c.textContent = x ?? "暂无";
      if (align[i] === "r" || (align[i] == null && i)) c.className = "num";
      row.append(c);
    });
    tb.append(row);
  }
  t.append(th, tb);
  wrap.append(t);
  return wrap;
}

function axes(g, w, h, m, max, fmt) {
  const lead = +(max / 10 ** Math.floor(Math.log10(max) + 1e-9)).toFixed(1), ticks = { 1: 5, 1.2: 4, 1.5: 3, 2: 4, 2.5: 5, 3: 3, 4: 4, 5: 5, 6: 3, 8: 4 }[lead] || 4;
  for (let i = 0; i <= ticks; i++) {
    const v = max * i / ticks, y = h - m.b - (h - m.t - m.b) * i / ticks;
    g.append(s("line", { x1: m.l, x2: w - m.r, y1: y, y2: y, class: i ? "grid" : "axis" }));
    const t = s("text", { x: m.l - 8, y: y + 4, class: "tick", "text-anchor": "end" });
    t.textContent = fmt(v);
    g.append(t);
  }
}

function lineChart({ title, note, x, series, fmt, xfmt = String, height = 260, empty }) {
  const has = x.length && series.length;
  return figure({
    title, note, height, empty: has ? null : empty || "还没有数据",
    legend: series.map(q => ({ name: q.name, color: q.color, line: true })),
    table: { head: ["时间", ...series.map(q => q.name)], rows: x.map((d, i) => [xfmt(d), ...series.map(q => fmt(q.values[i]))]) },
    draw(w, h) {
      const m = { l: 56, r: 84, t: 14, b: 30 }, max = niceMax(Math.max(...series.flatMap(q => q.values), 0));
      const X = i => m.l + (x.length === 1 ? (w - m.l - m.r) / 2 : (w - m.l - m.r) * i / (x.length - 1)), Y = v => h - m.b - (h - m.t - m.b) * v / max;
      const svg = s("svg", { width: w, height: h, role: "img", "aria-label": title, tabindex: 0 });
      axes(svg, w, h, m, max, fmt);
      const every = Math.ceil(x.length / Math.max(2, Math.floor((w - m.l - m.r) / 74)));
      x.forEach((d, i) => { if (i % every === 0) { const t = s("text", { x: X(i), y: h - 8, class: "tick", "text-anchor": "middle" }); t.textContent = xfmt(d); svg.append(t); } });
      const ends = [];
      for (const q of series) {
        const p = q.values.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
        if (series.length === 1) svg.append(s("path", { d: `${p}L${X(x.length - 1)},${h - m.b}L${X(0)},${h - m.b}Z`, fill: q.color, opacity: .1 }));
        svg.append(s("path", { d: p, fill: "none", stroke: q.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
        const v = q.values.at(-1);
        svg.append(s("circle", { cx: X(x.length - 1), cy: Y(v), r: 5, fill: q.color, class: "ring" }));
        ends.push({ y: Y(v), text: fmt(v) });
      }
      ends.sort((a, b) => a.y - b.y);
      let py = -99;
      for (const e of ends) if (e.y - py >= 16) { const t = s("text", { x: X(x.length - 1) + 12, y: e.y + 4, class: "mark-label" }); t.textContent = e.text; svg.append(t); py = e.y; }
      const cross = s("line", { y1: m.t, y2: h - m.b, class: "cross", visibility: "hidden" });
      const dots = series.map(q => s("circle", { r: 5, fill: q.color, class: "ring", visibility: "hidden" }));
      svg.append(cross, ...dots);
      let at = x.length - 1;
      const go = (i, cx, cy) => {
        at = Math.max(0, Math.min(x.length - 1, i));
        cross.setAttribute("x1", X(at)); cross.setAttribute("x2", X(at)); cross.setAttribute("visibility", "visible");
        dots.forEach((d, k) => { d.setAttribute("cx", X(at)); d.setAttribute("cy", Y(series[k].values[at])); d.setAttribute("visibility", "visible"); });
        const r = svg.getBoundingClientRect();
        showTip(cx ?? r.left + X(at), cy ?? r.top + 60, xfmt(x[at]), series.map(q => ({ name: q.name, value: fmt(q.values[at]), color: q.color })));
      };
      const off = () => { cross.setAttribute("visibility", "hidden"); dots.forEach(d => d.setAttribute("visibility", "hidden")); hideTip(); };
      svg.addEventListener("pointermove", e => { const r = svg.getBoundingClientRect(); go(Math.round((e.clientX - r.left - m.l) / Math.max(1, w - m.l - m.r) * (x.length - 1)), e.clientX, e.clientY); });
      svg.addEventListener("pointerleave", off);
      svg.addEventListener("blur", off);
      svg.addEventListener("focus", () => { if (svg.matches(":focus-visible")) go(at); });
      svg.addEventListener("keydown", e => { if (e.key === "ArrowLeft") go(at - 1); else if (e.key === "ArrowRight") go(at + 1); });
      return svg;
    }
  });
}

function hoverable(node, title, rows) {
  node.setAttribute("tabindex", 0);
  node.addEventListener("pointermove", e => showTip(e.clientX, e.clientY, title, rows));
  node.addEventListener("pointerleave", hideTip);
  node.addEventListener("focus", () => { if (!node.matches(":focus-visible")) return; const r = node.getBoundingClientRect(); showTip(r.left + r.width / 2, r.top, title, rows); });
  node.addEventListener("blur", hideTip);
}

function columnChart({ title, note, rows, color, fmt, name, ref, height = 220, empty }) {
  const has = rows.some(r => r.value > 0);
  return figure({
    title, note, height, empty: has ? null : empty || "还没有数据",
    table: { head: ["日期", name], rows: rows.map(r => [r.label, fmt(r.value)]) },
    draw(w, h) {
      const m = { l: 60, r: 12, t: 22, b: 28 }, max = niceMax(Math.max(...rows.map(r => r.value), ref && ref.value <= Math.max(...rows.map(r => r.value)) * 3 ? ref.value : 0));
      const svg = s("svg", { width: w, height: h, role: "img", "aria-label": title });
      axes(svg, w, h, m, max, fmt);
      const band = (w - m.l - m.r) / rows.length, bw = Math.min(24, band * .6), top = Math.max(...rows.map(r => r.value));
      const every = Math.ceil(rows.length / Math.max(2, Math.floor((w - m.l - m.r) / 60)));
      rows.forEach((r, i) => {
        const cx = m.l + band * (i + .5), bh = (h - m.t - m.b) * r.value / max, y = h - m.b - bh, k = Math.min(4, bh);
        const g = s("g", { class: "mark" });
        g.append(s("rect", { x: cx - band / 2, y: m.t, width: band, height: h - m.t - m.b, fill: "transparent" }));
        if (bh > 0) g.append(s("path", { d: `M${cx - bw / 2},${h - m.b}V${y + k}Q${cx - bw / 2},${y} ${cx - bw / 2 + k},${y}H${cx + bw / 2 - k}Q${cx + bw / 2},${y} ${cx + bw / 2},${y + k}V${h - m.b}Z`, fill: color }));
        hoverable(g, r.label, [{ name, value: fmt(r.value), color }]);
        svg.append(g);
        if (r.value === top && top > 0) { const t = s("text", i > rows.length * .85 ? { x: w - 2, y: y - 7, class: "mark-label", "text-anchor": "end" } : { x: cx, y: y - 7, class: "mark-label", "text-anchor": "middle" }); t.textContent = fmt(r.value); svg.append(t); }
        if ((rows.length - 1 - i) % every === 0) { const t = s("text", { x: cx, y: h - 8, class: "tick", "text-anchor": "middle" }); t.textContent = r.short || r.label; svg.append(t); }
      });
      if (ref && ref.value <= max) {
        const y = h - m.b - (h - m.t - m.b) * ref.value / max, t = s("text", { x: w - m.r, y: y - 6, class: "tick", "text-anchor": "end" });
        t.textContent = `${ref.name} ${fmt(ref.value)}`;
        svg.append(s("line", { x1: m.l, x2: w - m.r, y1: y, y2: y, class: "ref" }), t);
      }
      return svg;
    }
  });
}

/* rows: [{label, value, color, tip:[{name,value}]}] */
function barChart({ title, note, rows, fmt, name, empty }) {
  const height = Math.max(90, rows.length * 44 + 10);
  return figure({
    title, note, height, empty: rows.some(r => r.value > 0) ? null : empty || "还没有数据",
    table: { head: ["项目", name], rows: rows.map(r => [r.label, fmt(r.value)]) },
    draw(w, h) {
      const svg = s("svg", { width: w, height: h, role: "img", "aria-label": title });
      const left = Math.min(150, w * .32), right = 84, max = Math.max(...rows.map(r => r.value), 1e-12);
      svg.append(s("line", { x1: left, x2: left, y1: 2, y2: h - 8, class: "axis" }));
      rows.forEach((r, i) => {
        const y = 8 + i * 44, bw = (w - left - right) * r.value / max, k = Math.min(4, bw), g = s("g", { class: "mark" });
        g.append(s("rect", { x: 0, y: y - 6, width: w, height: 40, fill: "transparent" }));
        const lab = s("text", { x: left - 12, y: y + 17, class: "bar-label", "text-anchor": "end" });
        lab.textContent = r.label;
        g.append(lab);
        if (bw > 0) g.append(s("path", { d: `M${left},${y + 3}H${left + bw - k}Q${left + bw},${y + 3} ${left + bw},${y + 3 + k}V${y + 23 - k}Q${left + bw},${y + 23} ${left + bw - k},${y + 23}H${left}Z`, fill: r.color }));
        const v = s("text", { x: left + bw + 10, y: y + 18, class: "mark-label" });
        v.textContent = fmt(r.value);
        g.append(v);
        hoverable(g, r.label, [{ name, value: fmt(r.value), color: r.color }, ...(r.tip || [])]);
        svg.append(g);
      });
      return svg;
    }
  });
}
