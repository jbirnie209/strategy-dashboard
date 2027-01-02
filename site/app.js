// Strategy Pulse: renders data.json (built nightly by pipeline/build.py).
const REGS = ["Growth", "Inflation", "Slowdown"];
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const C = {};
function readColors() {
  Object.assign(C, {
  text: css("--text"), muted: css("--muted"), faint: css("--faint"), border: css("--border"),
  card: css("--card"), neg: css("--neg"), grid: css("--grid"), band: parseFloat(css("--band")) || 0.2,
  probfill: parseFloat(css("--probfill")) || 0.5,
  reg: [css("--growth"), css("--inflation"), css("--slowdown")],
  assets: [css("--a-spx"), css("--a-r2k"), css("--a-ndx"), css("--a-xlu"), css("--a-ty"), css("--a-gold"), css("--a-wti"), css("--a-cash")]
  });
  Chart.defaults.color = C.muted;
  Chart.defaults.borderColor = C.border;
}
readColors();
const ASSET_KEYS = ["spx", "r2k", "ndx", "xlu", "ty", "gold", "wti", null];
const ASSET_NAMES = ["S&P 500", "Russell 2000", "Nasdaq 100", "XLU (utilities)", "10Y Treasury", "Gold", "WTI crude", "Cash"];
const SHORT = ["S&P", "Russell", "Nasdaq", "XLU", "10Y", "Gold", "WTI", "Cash"];
const N_LEGS = ASSET_KEYS.length - 1;
const EQ = { spx: "S&P", r2k: "Russell", ndx: "Nasdaq" };
const mix = (w, f = pct) => w.map((x, i) => x > 0 ? `${SHORT[i]} ${f(x, 0)}` : null).filter(Boolean).join(" · ");
const PERF_RANGES = ["1M", "3M", "YTD", "1Y", "3Y", "5Y", "10Y", "Max"];
const IND_RANGES = ["1M", "3M", "1Y", "3Y", "5Y", "10Y", "Max"];
const MACRO = {
  sahm: { name: "Sahm rule (real-time)", unit: "pp", ref: 0.5 },
  unrate: { name: "Unemployment rate", unit: "%" },
  nfci: { name: "Chicago Fed NFCI", unit: "", ref: 0 },
  claims: { name: "Initial claims, 4-wk avg", unit: "k" },
  real10: { name: "10Y real yield (TIPS)", unit: "%", ref: 0 }
};

const $ = id => document.getElementById(id);
const alpha = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };
const pct = (x, d = 1) => x == null ? "—" : (x * 100).toFixed(d).replace("-", "−") + "%";
const signed = (x, d = 2) => x == null ? "—" : (x >= 0 ? "+" : "−") + Math.abs(x).toFixed(d);
const fmtDate = s => new Date(s + "T00:00:00Z").toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
// trading dates are already US (New York) dates; clock times are shown in US Eastern time
const fmtET = iso => iso ? new Date(iso).toLocaleString("en-AU", { timeZone: "America/New_York", weekday: "short", day: "numeric",
  month: "short", hour: "numeric", minute: "2-digit", hour12: true }).replace(",", "") + " ET" : "";
const fmtDay = s => new Date(s + "T12:00:00Z").toLocaleDateString("en-AU", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).replace(",", "");
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v; else if (k === "style") e.style.cssText = v; else e.setAttribute(k, v);
  }
  for (const k of kids) e.append(k);
  return e;
};

let D = null;
const charts = {};
const state = { perf: "1Y", ind: "1Y", gate: "1Y", hyt: "1Y", fxt: "1Y", asset: "1Y", risk: "1Y", vol: "1Y", eq: "spx", eqName: "S&P", lev: "1x", macro: null, openAsset: null };
const levKey = () => state.lev === "1x" ? "strat" : "lev";

Chart.defaults.font.family = "Inter, system-ui, sans-serif";
Chart.defaults.font.size = 11;
Chart.defaults.animation = false;

// ---------- time windows ----------
function startFor(range, lastStr) {
  const last = new Date(lastStr + "T00:00:00Z");
  const d = new Date(last);
  const m = { "1M": [0, 1], "3M": [0, 3], "1Y": [1, 0], "3Y": [3, 0], "5Y": [5, 0], "10Y": [10, 0] }[range];
  if (range === "Max") return null;
  if (range === "YTD") return `${last.getUTCFullYear() - 1}-12-31`;
  d.setUTCFullYear(d.getUTCFullYear() - m[0]);
  d.setUTCMonth(d.getUTCMonth() - m[1]);
  return d.toISOString().slice(0, 10);
}
function firstIndex(t, start) {           // first index with t[i] > start (t sorted YYYY-MM-DD)
  if (!start) return 0;
  let lo = 0, hi = t.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (t[mid] <= start) lo = mid + 1; else hi = mid; }
  return Math.max(0, Math.min(lo, t.length - 1));
}
const pts = (t, v) => t.map((x, i) => ({ x, y: v[i] }));

// ---------- regime band plugin ----------
const regimeBands = {
  id: "regimeBands",
  beforeDatasetsDraw(chart, args, opts) {
    if (!opts || !opts.on) return;
    const { ctx, chartArea: a, scales: { x } } = chart;
    ctx.save();
    ctx.globalAlpha = opts.alpha || C.band;
    for (const s of D.spans) {
      const x0 = Math.max(x.getPixelForValue(Date.parse(s.a)), a.left);
      const x1 = Math.min(x.getPixelForValue(Date.parse(s.b)), a.right);
      if (x1 <= a.left || x0 >= a.right || x1 <= x0) continue;
      ctx.fillStyle = C.reg[REGS.indexOf(s.r)];
      ctx.fillRect(x0, a.top, x1 - x0, a.bottom - a.top);
    }
    ctx.restore();
  }
};
Chart.register(regimeBands);

function baseOpts({ log = false, bands = true, yfmt = v => v, stacked = false, ymin, ymax } = {}) {
  return {
    responsive: true, maintainAspectRatio: false, parsing: true, normalized: true,
    interaction: { mode: "index", intersect: false },
    elements: { point: { radius: 0, hitRadius: 6 }, line: { borderWidth: 1.5, tension: 0 } },
    plugins: {
      legend: { display: false },
      regimeBands: { on: bands },
      tooltip: {
        backgroundColor: C.card, borderColor: C.border, borderWidth: 1, titleColor: C.text, bodyColor: C.text,
        callbacks: { label: c => `${c.dataset.label}: ${c.parsed.y == null ? "—" : yfmt(c.parsed.y)}` }
      }
    },
    scales: {
      x: { type: "time", time: { tooltipFormat: "d MMM yyyy" }, grid: { color: C.grid }, ticks: { maxTicksLimit: 5, maxRotation: 0 } },
      y: { type: log ? "logarithmic" : "linear", stacked, min: ymin, max: ymax, grid: { color: C.grid },
           ticks: { maxTicksLimit: 5, callback: v => yfmt(v) } }
    }
  };
}
function draw(id, config) {
  if (charts[id]) charts[id].destroy();
  charts[id] = new Chart($(id), config);
}
const line = (label, data, color, extra = {}) => ({ label, data, borderColor: color, backgroundColor: color, fill: false, ...extra });

// ---------- regime map (grid in the regime card, history cloud card) ----------
const allocTxt = w => ASSET_KEYS.map((k, i) => k && w[k] ? `${SHORT[i]} ${Math.round(w[k] * 100)}` : null).filter(Boolean).join(" · ");
function renderRegGrid(p, ri) {
  const cell = (r, style, extra) => {
    const on = r === ri;
    return el("div", { class: "qc" + (on ? " on" : ""), style: style + (on ? `;border-color:${C.reg[r]}` : "") }, ...[
      el("b", { style: `color:${C.reg[r]}` }, REGS[r]),
      el("span", { class: "muted" }, allocTxt(r === 1 && p.gate && !p.gate.on ? p.alloc_infl_off : p.alloc[REGS[r]])),
      r === 1 && p.gate ? el("span", { class: "muted xxs" }, `WTI gate ${p.gate.on ? "on" : "off"}`) : null,
      ...[on ? el("span", { class: "here", style: `color:${C.reg[r]}` }, `● Now · since ${fmtDate(p.since).replace(/ \d{4}$/, "")}`) : null,
        extra ? el("span", { class: "muted xxs" }, extra) : null].filter(Boolean)].filter(Boolean));
  };
  $("regGrid").replaceChildren(
    el("div", {}), el("div", { class: "qh" }, "HY below median (tight)"), el("div", { class: "qh" }, "HY above median (wide)"),
    el("div", { class: "qh", style: "grid-row:2" }, "Slope above median"), cell(2, "grid-row:2;grid-column:2"),
    cell(0, "grid-row:2/4;grid-column:3", "Any slope"),
    el("div", { class: "qh", style: "grid-row:3" }, "Slope below median"), cell(1, "grid-row:3;grid-column:2"));
}
const SVGNS = "http://www.w3.org/2000/svg";
const sv = (tag, a, txt) => { const e = document.createElementNS(SVGNS, tag); for (const k in a) e.setAttribute(k, a[k]); if (txt != null) e.textContent = txt; return e; };
function renderMap() {
  const svg = $("mapSvg");
  if (!svg || !D || svg.closest("[hidden]")) return;
  const W = Math.max(300, svg.clientWidth || 600), H = Math.round(Math.min(W * .72, 520));
  const s = D.series, p = D.pulse, ri = REGS.indexOf(p.regime);
  const xr = [-2.5, 6.5], yr = [-3, 3], pad = { l: 30, r: 10, t: 8, b: 34 };
  const X = v => pad.l + (v - xr[0]) / (xr[1] - xr[0]) * (W - pad.l - pad.r);
  const Y = v => pad.t + (yr[1] - v) / (yr[1] - yr[0]) * (H - pad.t - pad.b);
  const L = X(xr[0]), R = X(xr[1]), T = Y(yr[1]), B = Y(yr[0]), x0 = X(0), y0 = Y(0);
  const regVar = ["var(--growth)", "var(--inflation)", "var(--slowdown)"];
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.replaceChildren();
  const zone = (x, y, w, h, r) => svg.append(sv("rect", { x, y, width: w, height: h, fill: regVar[r], "fill-opacity": .12 }));
  zone(x0, T, R - x0, B - T, 0); zone(L, T, x0 - L, y0 - T, 2); zone(L, y0, x0 - L, B - y0, 1);
  for (const v of [-2, -1, 1, 2, 3, 4, 5, 6]) {
    svg.append(sv("line", { x1: X(v), x2: X(v), y1: T, y2: B, stroke: "var(--grid)" }));
    svg.append(sv("text", { x: X(v), y: B + 14, "text-anchor": "middle", fill: "var(--faint)", "font-size": 10 }, (v > 0 ? "+" : "") + v));
  }
  for (const v of [-2, -1, 1, 2]) {
    svg.append(sv("line", { x1: L, x2: R, y1: Y(v), y2: Y(v), stroke: "var(--grid)" }));
    svg.append(sv("text", { x: L - 5, y: Y(v) + 3, "text-anchor": "end", fill: "var(--faint)", "font-size": 10 }, (v > 0 ? "+" : "") + v));
  }
  svg.append(sv("line", { x1: x0, x2: x0, y1: T, y2: B, stroke: "var(--muted)", "stroke-width": 1.2 }));
  svg.append(sv("line", { x1: L, x2: x0, y1: y0, y2: y0, stroke: "var(--muted)", "stroke-width": 1.2, "stroke-dasharray": "4 3" }));
  for (const r of [1, 2]) svg.append(sv("ellipse", { cx: x0, cy: y0, rx: (X(1) - x0) * r, ry: (y0 - Y(1)) * r, fill: "none", stroke: "var(--muted)", "stroke-opacity": .35, "stroke-dasharray": "2 3" }));
  // one point a week (the series is weekly before the last two years, daily after)
  let last = 0;
  const g = sv("g", {});
  s.t.forEach((t, k) => {
    const zx = s.z_hy[k], zy = s.z_sl[k];
    if (zx == null || zy == null) return;
    const ms = Date.parse(t);
    if (ms - last < 6.5 * 864e5) return;
    last = ms;
    g.append(sv("circle", { cx: X(Math.max(xr[0], Math.min(xr[1], zx))), cy: Y(Math.max(yr[0], Math.min(yr[1], zy))), r: 1.7, fill: regVar[s.regime[k]], "fill-opacity": .32 }));
  });
  svg.append(g);
  const fs = 13;
  svg.append(sv("text", { x: R - 8, y: T + fs + 4, "text-anchor": "end", fill: regVar[0], "font-size": fs, "font-weight": 700 }, "Growth"));
  svg.append(sv("text", { x: L + 8, y: T + fs + 4, fill: regVar[2], "font-size": fs, "font-weight": 700 }, "Slowdown"));
  svg.append(sv("text", { x: L + 8, y: B - 8, fill: regVar[1], "font-size": fs, "font-weight": 700 }, "Inflation"));
  for (const [lab, x, y] of [["2008", 5.9, 1.75], ["2000–01", 4.5, -1.85]]) svg.append(sv("text", { x: X(x), y: Y(y), "text-anchor": "middle", fill: "var(--faint)", "font-size": 10 }, lab));
  svg.append(sv("text", { x: (L + R) / 2, y: H - 4, "text-anchor": "middle", fill: "var(--muted)", "font-size": 11 }, "HY spread vs median (SDs)"));
  svg.append(sv("text", { x: 0, y: 0, "text-anchor": "middle", fill: "var(--muted)", "font-size": 11, transform: `translate(10 ${(T + B) / 2}) rotate(-90)` }, "Slope vs median (SDs)"));
  const cx = X(Math.max(xr[0], Math.min(xr[1], p.z_hy))), cy = Y(Math.max(yr[0], Math.min(yr[1], p.z_sl)));
  svg.append(sv("circle", { cx, cy, r: 10, fill: "none", stroke: "var(--text)", "stroke-width": 2 }));
  svg.append(sv("circle", { cx, cy, r: 5, fill: regVar[ri], stroke: "var(--bg)", "stroke-width": 1.5 }));
  const right = cx < R - 170;
  svg.append(sv("text", { x: cx + (right ? 14 : -14), y: cy + 16, "text-anchor": right ? "start" : "end", fill: "var(--text)", "font-size": 12, "font-weight": 600 }, `Now · ${signed(p.z_hy)} / ${signed(p.z_sl)} SD`));
  const zIn = ri === 0 ? p.z_hy : ri === 2 ? p.z_sl : Math.min(-p.z_hy, -p.z_sl);
  $("mapNote").textContent = `Today is ${Math.abs(zIn).toFixed(2)} SD inside ${p.regime} (${fmtDate(p.asof)}). Dots are coloured by the confirmed regime, so a few sit across a line while the 5-day rule catches up. Rings mark 1 and 2 SD; labels mark the widest spreads, in 2000–01 and 2008.`;
}
let mapRO;

// ---------- credit jump trigger ----------
function renderHyTrig() {
  const h = D.pulse.hytrig, S = D.series;
  if (!h || !S.hy_gap) { $("hyCard").hidden = true; return; }
  $("hyTrigAsOf").textContent = `HY to ${fmtDate(h.obs)}`;
  $("hyTrigName").textContent = h.on ? "On" : "Off";
  $("hyTrigName").style.color = h.on ? C.neg : C.muted;
  $("hyTrigSince").textContent = h.since ? `since ${fmtDate(h.since)}` : "";
  $("hyTrigWhat").textContent = h.on ? "Equity legs (S&P, Russell, Nasdaq, XLU) at half their trend sizing, on top of any volatility halving."
    : `Equity legs at their normal trend sizing. It switches on if the HY spread rises ${Math.max(0, Math.round((h.jump - h.gap) * 100))}bp more from here.`;
  $("hyTrigProv").hidden = !h.provisional;
  if (h.provisional) $("hyTrigProv").textContent = "Yesterday's HY spread isn't published yet (FRED posts it the next morning), so today's reading is provisional and won't alert.";
  const tile = (label, v, cmp, hot) => el("div", { class: "tile" }, el("div", { class: "muted xs" }, label),
    el("div", { class: "v", style: hot ? `color:${C.neg}` : "" }, v), el("div", { class: "cmp" }, cmp));
  $("hyTrigTiles").replaceChildren(
    tile("HY spread (previous day)", h.hy.toFixed(2) + "%", "ICE BofA US HY OAS"),
    tile("2-month low", h.low.toFixed(2) + "%", `lowest of the last ${h.window} days`),
    tile("Gap vs 75bp", `${Math.round(h.gap * 100)}bp`, h.on ? "at or above: trigger on" : "below: trigger off", h.on));
  const e = h.heal;
  if (e) {
    $("hyHealLine").textContent = `Healing release ${e.on ? "on" : "off"}: HY ${Math.round(e.gap * 100)}bp below its 3-month high of ${e.high.toFixed(2)}% (needs ${Math.round(e.drop * 100)}bp).`
      + (e.overrides ? " Both equity halvings are released." : e.on ? " No halving is active, so nothing to release." : " While on, neither the volatility nor the credit halving applies.");
    $("hyHealLine").style.color = e.on ? C.reg[0] : "";
  }
  $("hyGapNow").textContent = `${Math.round(h.gap * 100)}bp vs ${Math.round(h.jump * 100)}bp`;
  const i0 = firstIndex(S.t, startFor(state.hyt, D.pulse.asof));
  const t = S.t.slice(i0);
  draw("hyGapChart", { type: "line", data: { datasets: [
    line("75bp trigger", t.map(x => ({ x, y: h.jump * 100 })), C.neg, { borderDash: [5, 4], borderWidth: 1 }),
    line("Gap over 2-month low", pts(t, S.hy_gap.slice(i0).map(v => v == null ? null : v * 100)), C.text, { borderWidth: 1.6 })
  ] }, options: baseOpts({ ymin: 0, yfmt: v => Math.round(+v) + "bp" }) });
}

// ---------- currency exposure (follows the S&P volatility trigger) ----------
function renderFxTrig() {
  const f = D.pulse.fxtrig, S = D.series;
  if (!f || !S.fx_on) { $("fxCard").hidden = true; return; }
  $("fxAlloc").textContent = `Currency exposure: ${f.on ? f.legs.map(l => `${l.side} ${l.code} ${pct(Math.abs(l.w), 0)}`).join(", ") + ` of NAV at ${f.leverage.toFixed(1)}x` : "none (Volatility Trigger off)"}.`;
  $("fxAlloc").style.color = f.on ? C.neg : C.muted;
  $("fxAsOf").textContent = `prices to ${fmtDate(D.pulse.asof)}`;
  $("fxName").textContent = f.on ? "On" : "Off";
  $("fxName").style.color = f.on ? C.neg : C.muted;
  $("fxSince").textContent = f.since ? `since ${fmtDate(f.since)}` : "";
  $("fxWhat").textContent = f.on ? `Following the S&P Volatility Trigger, which is on: hold the safe-haven basket (${Math.round(f.size * 100)}% of NAV before leverage).`
    : `No currency positions while the S&P Volatility Trigger is off. Held on ${f.days_on_1y} days in the last year.`;
  const tile = (label, v, cmp, col) => el("div", { class: "tile" }, el("div", { class: "muted xs" }, label),
    el("div", { class: "v", style: col ? `color:${col}` : "" }, v), el("div", { class: "cmp" }, cmp));
  $("fxLegs").replaceChildren(...f.legs.map(l => tile(`${l.code} · ${l.name}`, l.w ? (l.w < 0 ? "−" : "+") + pct(Math.abs(l.w), 0) : "0%",
    `${l.side} at ${f.leverage.toFixed(1)}x, % of NAV`, l.w ? (l.w < 0 ? C.neg : C.reg[0]) : "")));
  $("fxPairs").replaceChildren(...f.pairs.map(q => tile(q.name, q.move == null ? "—" : (q.move >= 0 ? "+" : "") + pct(q.move, 1),
    q.move == null ? `carry −${pct(q.carry, 1)} a year while held` : `since switch-on · carry −${pct(q.carry, 1)}/yr`)));
  const i0 = firstIndex(S.t, startFor(state.fxt, D.pulse.asof));
  const t = S.t.slice(i0), b = S.fx_basket.slice(i0), on = S.fx_on.slice(i0);
  const b0 = b.find(v => v != null) || 1;
  const rel = b.map(v => v == null ? null : v / b0 - 1);
  const lo = Math.min(...rel.filter(v => v != null)), hi = Math.max(...rel.filter(v => v != null));
  draw("fxChart", { type: "line", data: { datasets: [
    { type: "bar", label: "Trigger on", data: t.map((x, i) => ({ x, y: on[i] ? hi : null })), backgroundColor: C.neg + "33", borderWidth: 0, barPercentage: 1, categoryPercentage: 1, base: lo },
    line("Basket vs AUD", pts(t, rel), C.text, { borderWidth: 1.6 })
  ] }, options: baseOpts({ bands: false, yfmt: v => pct(+v, 0) }) });
}

// ---------- WTI gate (Compass inflation flag) ----------
function renderGate() {
  const g = D.pulse.gate, S = D.series;
  const card = $("gateCard");
  if (!g || !S.be) { card.hidden = true; return; }
  const ci = C.reg[1];
  $("gateAsOf").textContent = `5Y breakeven to ${fmtDate(g.obs)}`;
  $("gateName").textContent = g.on ? "On" : "Off";
  $("gateName").style.color = g.on ? ci : C.muted;
  $("gateSince").textContent = g.since ? `inflation ${g.on ? "rising" : "not rising"} · since ${fmtDate(g.since)}` : "";
  const inInfl = D.pulse.regime === "Inflation";
  $("gateWhat").textContent = (g.on ? "In Inflation: WTI and XLU held (S&P 24 · XLU 24 · Nasdaq 12 · Gold 20 · WTI 20)." : "In Inflation: WTI and XLU out (S&P 64 · Nasdaq 16 · Gold 20).")
    + (inInfl ? " Applies now." : ` No effect while the regime is ${D.pulse.regime}.`);
  $("gateProv").hidden = !g.provisional;
  if (g.provisional) $("gateProv").textContent = "Today's breakeven is provisional until FRED/Treasury publish it, so the flag keeps its last final reading.";
  const tile = (label, v, cmp, ok) => el("div", { class: "tile" }, el("div", { class: "muted xs" }, label),
    el("div", { class: "v", style: ok ? `color:${ci}` : "" }, v), el("div", { class: "cmp" }, cmp));
  $("gateTiles").replaceChildren(
    tile("5Y breakeven vs 2.0%", g.be.toFixed(2) + "%", g.level ? "above: required condition met" : "below: flag off", g.level),
    tile("vs 60 days ago", signed(g.be - g.be60), `${g.mom ? "up" : "not up"} from ${g.be60.toFixed(2)}%`, g.mom),
    tile("Basket 60-day trend", g.bup ? "Up" : "Down", "pro-inflation vs defensive sectors", g.bup));
  $("beNow").textContent = `${g.be.toFixed(2)}% vs ${g.be60.toFixed(2)}%`;
  const i0 = firstIndex(S.t, startFor(state.gate, D.pulse.asof));
  const t = S.t.slice(i0), cut = v => v.slice(i0);
  const thr = t.map(x => ({ x, y: g.thr }));
  draw("beChart", { type: "line", data: { datasets: [
    line("2.0% threshold", thr, C.faint, { borderDash: [5, 4], borderWidth: 1 }),
    line("60 days ago", pts(t, cut(S.be60)), C.muted, { borderDash: [2, 3], borderWidth: 1.2 }),
    line("5Y breakeven", pts(t, cut(S.be)), ci, { borderWidth: 2 })
  ] }, options: baseOpts({ yfmt: v => (+v).toFixed(1) + "%" }) });
  draw("basketChart", { type: "line", data: { datasets: [
    line("Pro-inflation / defensive", pts(t, cut(S.basket)), C.text, { borderWidth: 1.8 })
  ] }, options: baseOpts({ yfmt: v => (+v).toFixed(2) }) });
}

// ---------- pulse ----------
function renderPulse() {
  const p = D.pulse;
  $("stamp").textContent = `Data to the ${fmtDate(p.asof)} close · updated ${fmtET(D.generated)}`;
  const ri = REGS.indexOf(p.regime);
  $("regimeName").textContent = p.regime;
  $("regimeName").style.color = C.reg[ri];
  $("regimeSince").textContent = `confirmed · since ${fmtDate(p.since)}`;
  if (p.pending) {
    $("pending").hidden = false;
    $("pending").textContent = `Raw signal reads ${p.pending.regime}: day ${p.pending.days} of ${p.pending.needed} needed to confirm a switch.`
      + (p.pending.provisional ? " Today's reading is provisional until the FRED/Treasury data is out, so it can't confirm yet." : "");
  }
  $("hyVal").textContent = p.hy.toFixed(2) + "%";
  const obs = k => p.obs && p.obs[k] && p.obs[k] < p.asof ? ` · FRED to ${fmtDate(p.obs[k]).replace(/ \d{4}$/, "")}` : "";
  $("hyCmp").textContent = `${p.hy > p.hy_med ? "above" : "below"} ${p.hy_med.toFixed(2)}% median${obs("hy")}`;
  $("slVal").textContent = p.slope.toFixed(2);
  $("slCmp").textContent = `${p.slope < p.sl_med ? "below" : "above"} ${p.sl_med.toFixed(2)} median${obs("slope")}`;

  renderRegGrid(p, ri);

  const bar = $("probBar"), leg = $("probLegend");
  bar.replaceChildren(); leg.replaceChildren();
  REGS.forEach((r, i) => {
    const v = p.probs[r];
    bar.append(el("div", { style: `flex:${Math.max(v, 0.001)};background:${C.reg[i]}`, title: `${r} ${pct(v, 0)}` }));
    leg.append(el("span", {}, el("i", { class: "sw", style: `background:${C.reg[i]}` }), `${r} `, el("span", { class: "num" }, pct(v, 0))));
  });
  $("probDate").textContent = `Mahalanobis · week of ${fmtDate(p.probs.date)}`;

  const depthWord = Math.abs(p.depth) < 0.5 ? "shallow" : Math.abs(p.depth) < 1 ? "moderate" : "deep";
  const zName = p.regime === "Growth" ? "HY z" : p.regime === "Slowdown" ? "slope z" : "inside both, z";
  $("depthTxt").textContent = `${zName} ${signed(p.depth)} · ${depthWord}`;
  $("gDot").style.left = `${50 + Math.max(-2, Math.min(2, p.depth)) * 25}%`;
  $("gDot").style.background = C.reg[ri];
  $("gauge").style.setProperty("--gauge", C.reg[ri]);
  $("depthHelp").textContent = {
    Growth: "Growth has paid best when shallow (HY z below 0.5); very deep Growth has meant crisis.",
    Inflation: "Depth in Inflation has not mattered much historically.",
    Slowdown: "Deep Slowdown (slope z above 0.5) has paid best for the 10Y; shallow Slowdown has been close to cash."
  }[p.regime];

  // allocation
  const ab = $("allocBar"), rows = $("allocRows");
  ab.replaceChildren(); rows.replaceChildren();
  const trend = {};
  for (const a of D.assets) trend[a.key] = a;
  p.target.forEach((w, i) => {
    if (w > 0) ab.append(el("div", { style: `flex:${w};background:${C.assets[i]}` }));
    const k = ASSET_KEYS[i];
    const tr = k ? trend[k] : null;
    const eq = p.risk.eq[k];
    const note = eq ? `${Object.values(eq.trend).filter(Boolean).length}/3 trends${eq.spike ? " · vol spike, halved" : ""}${p.hytrig && p.hytrig.heal && p.hytrig.heal.overrides ? " · halvings released (credit healing)" : p.hytrig && p.hytrig.on ? " · credit trigger, halved" : ""} · keep ${pct(eq.e, 0)}`
      : k === "xlu" ? `follows S&P trend · keep ${pct(p.risk.eq.spx.e, 0)}`
      : tr ? (tr.confirmed_up ? "↑ in trend (200d)" : "↓ below trend (200d)")
        + (k === "wti" && p.gate && !p.gate.on && p.regime === "Inflation" ? " · inflation gate off" : "") : `T-bill ${p.tbill.toFixed(2)}%`;
    rows.append(el("div", { class: "allocRow" },
      el("span", {}, el("i", { class: "dot", style: `background:${C.assets[i]}` }), ASSET_NAMES[i]),
      el("span", { class: "muted xs" }, note),
      el("span", { class: "num" }, pct(w, 0))));
  });
  const L = p.risk.leverage, g = p.target.slice(0, N_LEGS).map(w => w * L);
  rows.append(el("div", { class: "muted xs" }, g.some(x => x > 0)
    ? `At ${L}x: ${mix(g)} of capital, funded at the T-bill rate`
    : `At ${L}x: nothing to lever while the allocation is all cash`));
  $("rebTxt").textContent = p.rebalance_today ? "rebalance today" : `last change ${fmtDate(p.last_change)}`;
  $("blendTxt").textContent = `${mix(p.blend)} (weekly probabilities as of ${fmtDate(p.probs.date)})`;
  const ch = $("changes");
  ch.replaceChildren(el("div", { class: "lbl" }, "Recent regime and allocation changes"));
  for (const c of D.changes) {
    const parts = c.wc === false ? `${mix(c.w)} (regime change, weights unchanged)` : mix(c.w);
    ch.append(el("div", { class: "change" },
      el("span", { class: "num" }, c.d),
      el("span", { style: `color:${C.reg[REGS.indexOf(c.r)]}` }, c.r),
      el("span", { class: "muted" }, parts)));
  }
}

// ---------- performance ----------
function pills(boxId, ranges, key, onChange) {
  const box = $(boxId);
  box.querySelectorAll("button").forEach(b => b.remove());
  for (const r of ranges) {
    const b = el("button", { class: "pill" + (state[key] === r ? " on" : ""), type: "button", "aria-pressed": String(state[key] === r) }, r);
    b.addEventListener("click", () => {
      state[key] = r;
      box.querySelectorAll("button").forEach(x => { const on = x.textContent === r; x.classList.toggle("on", on); x.setAttribute("aria-pressed", String(on)); });
      onChange();
    });
    box.append(b);
  }
}

function renderPerf() {
  const S = D.series, st = D.stats[state.perf];
  const i0 = firstIndex(S.t, startFor(state.perf, D.pulse.asof));
  const t = S.t.slice(i0);
  const rebase = v => { const a = v.slice(i0), b = a[0]; return a.map(x => x / b); };
  const key = levKey(), s1 = st[key];
  const strat = rebase(S[key === "lev" ? "lev" : "strat"]), b64 = rebase(S.b6040), spx = rebase(S.spx_bh);
  const yrs = (Date.parse(D.pulse.asof) - Date.parse(st.from)) / 3.156e10;
  $("perfFrom").textContent = `from ${fmtDate(st.from)}`;
  const k = $("kpis");
  k.replaceChildren();
  const tile = (label, v, cmp) => el("div", { class: "tile" }, el("div", { class: "muted xs" }, label), el("div", { class: "v" }, v), el("div", { class: "cmp" }, cmp));
  const useCagr = yrs >= 1 && s1.cagr != null;
  const ret = x => pct(useCagr ? x.cagr : x.ret);
  const other = key === "lev" ? `1x ${ret(st.strat)}` : `${D.pulse.risk.leverage}x ${ret(st.lev)}`;
  k.append(
    tile(useCagr ? "CAGR" : "Return", ret(s1), `${other} · 60/40 ${ret(st.b6040)} · S&P ${ret(st.spx)}`),
    tile("Sharpe", s1.sharpe == null ? "—" : s1.sharpe.toFixed(2),
         `3-asset rule ${st.rec.sharpe?.toFixed(2) ?? "—"} · 60/40 ${st.b6040.sharpe?.toFixed(2) ?? "—"} · S&P ${st.spx.sharpe?.toFixed(2) ?? "—"}`),
    tile("Max drawdown", pct(s1.maxdd), `60/40 ${pct(st.b6040.maxdd)} · S&P ${pct(st.spx.maxdd)}`),
    tile("Volatility", pct(s1.vol), `S&P ${pct(st.spx.vol)} · ${st.strat.reb_per_yr} rebalances / yr`)
  );
  $("stratLbl").textContent = key === "lev" ? `Strategy ${D.pulse.risk.leverage}x` : "Strategy";
  const log = ["5Y", "10Y", "Max"].includes(state.perf);
  draw("eqChart", {
    type: "line",
    data: { datasets: [
      line("S&P 500", pts(t, spx), C.faint, { borderDash: [4, 3] }),
      line("60/40", pts(t, b64), C.muted),
      line(key === "lev" ? `Strategy ${D.pulse.risk.leverage}x` : "Strategy", pts(t, strat), C.text, { borderWidth: 2.2 })
    ] },
    options: baseOpts({ log, yfmt: v => "$" + (+v).toFixed(v < 10 ? 2 : 0) })
  });
  const dd = (() => { let pk = -Infinity; return strat.map(v => (pk = Math.max(pk, v), v / pk - 1)); })();
  draw("ddChart", {
    type: "line",
    data: { datasets: [line("Drawdown", pts(t, dd), C.neg, { fill: "origin", backgroundColor: alpha(C.neg, 0.3), borderWidth: 1 })] },
    options: baseOpts({ bands: false, yfmt: v => pct(v, 0), ymax: 0 })
  });
}

function renderTables() {
  const at = $("annualTbl");
  at.replaceChildren(el("tr", {}, el("th", {}, "Year"), el("th", {}, "Strategy"), el("th", {}, `${D.pulse.risk.leverage}x`), el("th", {}, "60/40"), el("th", {}, "S&P 500")));
  for (const a of [...D.annual].reverse()) {
    const td = v => el("td", { class: v < 0 ? "neg" : "" }, pct(v));
    at.append(el("tr", {}, el("td", {}, String(a.y) + (a.y === new Date(D.pulse.asof).getUTCFullYear() ? " YTD" : "")), td(a.strat), td(a.lev), td(a.b6040), td(a.spx)));
  }
  const rt = $("regimeTbl");
  const B = D.by_regime;
  rt.replaceChildren(el("tr", {}, el("th", {}, "p.a."), ...B.map(r =>
    el("th", {}, el("i", { class: "sw", style: `background:${C.reg[REGS.indexOf(r.r)]}` }), r.r))));
  const row = (label, f, cls = "") => {
    const tr = el("tr", { class: cls }, el("td", {}, label));
    for (const r of B) { const v = f(r); tr.append(el("td", { class: (v <= -0.0005 && cls !== "share" ? "neg" : "") + (cls === "total" ? " strong" : "") }, pct(Math.abs(v) < 0.0005 ? 0 : v, cls === "share" ? 0 : 1))); }
    rt.append(tr);
  };
  row("Time in regime", r => r.share, "share");
  row("Strategy", r => r.ann);
  row(`Strategy ${D.pulse.risk.leverage}x`, r => r.ann_lev);
  row("60/40", r => r.ann_6040);
  const head = txt => rt.append(el("tr", { class: "sep" }, el("td", { colspan: "4", class: "tblHead" }, txt)));
  head("Buy and hold, while each regime held");
  ASSET_KEYS.slice(0, N_LEGS).forEach((k, i) => row(ASSET_NAMES[i], r => r.assets[k]));
  head("Contribution to the strategy (1x, % a year)");
  ASSET_KEYS.forEach((k, i) => row(ASSET_NAMES[i], r => r.contrib[k ?? "cash"]));
  row("Total", r => Object.values(r.contrib).reduce((x, y) => x + y, 0), "total");
}

// ---------- equity exposure and volatility ----------
function renderRisk() {
  const S = D.series, p = D.pulse, rk = p.risk, st = D.stats.Max;
  const tile = (label, v, cmp, hot) => el("div", { class: "tile" }, el("div", { class: "muted xs" }, label),
    el("div", { class: "v", style: hot ? `color:${C.neg}` : "" }, v), el("div", { class: "cmp" }, cmp));
  const legs = ["spx", "r2k", "ndx"];
  const h = p.hytrig || {}, healed = h.heal && h.heal.on;
  // ---- equity exposure (50/100/200d trends)
  $("riskAsOf").textContent = fmtDate(p.asof);
  $("riskTiles").replaceChildren(...legs.map(a => {
    const e = rk.eq[a], n = Object.values(e.trend).filter(Boolean).length;
    const cutBy = healed ? "" : [e.spike ? "vol" : "", h.on ? "credit" : ""].filter(Boolean).join(" + ");
    return tile(`${EQ[a]} exposure`, pct(e.e, 0), Object.entries(e.trend).map(([k, up]) => `${k}d ${up ? "↑" : "↓"}`).join(" · ")
      + ` · ${n}/3 trends` + (cutBy ? ` · halved (${cutBy})` : ""));
  }), tile("XLU exposure", pct(rk.eq.spx.e, 0), "follows the S&P"));
  const i0 = firstIndex(S.t, startFor(state.risk, p.asof));
  const t = S.t.slice(i0), cut = v => v.slice(i0);
  draw("expChart", { type: "line", data: { datasets: [
    line("S&P exposure", pts(t, cut(S.e_spx)), C.assets[0], { stepped: true, borderWidth: 1.6 }),
    line("Russell exposure", pts(t, cut(S.e_r2k)), C.assets[1], { stepped: true, borderWidth: 1.6, borderDash: [4, 2] }),
    line("Nasdaq exposure", pts(t, cut(S.e_ndx)), C.assets[2], { stepped: true, borderWidth: 1.6, borderDash: [1, 2] })
  ] }, options: baseOpts({ bands: false, ymin: 0, ymax: 1, yfmt: v => pct(+v, 0) }) });

  // ---- volatility trigger
  const on = legs.filter(a => rk.eq[a].spike);
  $("volAsOf").textContent = fmtDate(p.asof);
  $("volTrigName").textContent = on.length ? "On" : "Off";
  $("volTrigName").style.color = on.length ? C.neg : C.muted;
  $("volTrigSub").textContent = on.length ? `${on.map(a => EQ[a]).join(", ")} halved${healed ? " · released by credit healing" : ""}` : "no leg above its trigger";
  $("volTiles").replaceChildren(...legs.map(a => {
    const e = rk.eq[a];
    return tile(`${EQ[a]} 10d vol`, pct(e.vol10), `trigger ${pct(e.trigger)} (2 × 1y ${pct(e.vol252)})`, e.spike);
  }));
  const e = rk.eq[state.eq], pre = state.eq === "spx" ? "" : state.eq + "_";
  $("volTitle").textContent = `${EQ[state.eq]} 10-day volatility vs trigger`;
  $("volNow").textContent = `${pct(e.vol10)} vs ${pct(e.trigger)}`;
  const j0 = firstIndex(S.t, startFor(state.vol, p.asof));
  const tv0 = S.t.slice(j0), cv = v => v.slice(j0);
  draw("volChart", { type: "line", data: { datasets: [
    line("Trigger (2 × 1y vol)", pts(tv0, cv(S[pre + "vol_trig"])), C.neg, { borderDash: [5, 4] }),
    line("10-day vol", pts(tv0, cv(S[pre + "vol10"])), C.text, { borderWidth: 1.6 })
  ] }, options: baseOpts({ bands: false, ymin: 0, yfmt: v => pct(+v, 0) }) });

  // ---- triggers summary
  const g = p.gate;
  $("trigSummary").textContent = `Volatility ${on.length ? "on" : "off"} · Credit ${h.on ? "on" : "off"}${healed ? " (healing release on)" : ""} · Inflation ${g ? (g.on ? "on" : "off") : "—"}`;

  // ---- leverage and realised vol (Performance card)
  $("levX").textContent = rk.leverage.toFixed(1);
  $("levTiles").replaceChildren(
    tile("Leverage", `${rk.leverage.toFixed(1)}x`, `targets S&P vol ${pct(rk.target_vol)}`),
    tile(`Vol at ${rk.leverage.toFixed(1)}x`, pct(st.lev.vol), `since 1987 · last 3M ${pct(rk.rv_lev)}`));
  $("rvNow").textContent = `3M ${pct(rk.rv_lev)} vs ${pct(rk.target_vol)}`;
  const k0 = firstIndex(S.t, startFor(state.perf, p.asof));
  const tk = S.t.slice(k0);
  const tv = tk.length ? [{ x: tk[0], y: rk.target_vol }, { x: tk[tk.length - 1], y: rk.target_vol }] : [];
  draw("rvChart", { type: "line", data: { datasets: [
    line("Target (S&P vol since 1987)", tv, C.faint, { borderDash: [5, 4], borderWidth: 1 }),
    line(`3M realised vol at ${rk.leverage}x`, pts(tk, S.rv_lev.slice(k0)), C.text, { borderWidth: 1.8 })
  ] }, options: baseOpts({ ymin: 0, yfmt: v => pct(+v, 0) }) });
}

// ---------- indicators ----------
function renderIndicators() {
  const S = D.series, p = D.pulse;
  const i0 = firstIndex(S.t, startFor(state.ind, p.asof));
  const t = S.t.slice(i0), cut = v => v.slice(i0);
  $("hyNow").textContent = `${p.hy.toFixed(2)}% vs ${p.hy_med.toFixed(2)}%`;
  $("slNow").textContent = `${p.slope.toFixed(2)} vs ${p.sl_med.toFixed(2)}`;
  draw("hyChart", { type: "line", data: { datasets: [
    line("10y median", pts(t, cut(S.hy_med)), C.reg[0], { borderDash: [5, 4] }),
    line("HY spread", pts(t, cut(S.hy)), C.text, { borderWidth: 2 })
  ] }, options: baseOpts({ yfmt: v => (+v).toFixed(1) + "%" }) });
  draw("slChart", { type: "line", data: { datasets: [
    line("10y median", pts(t, cut(S.sl_med)), C.reg[1], { borderDash: [5, 4] }),
    line("10Y − 1Y", pts(t, cut(S.slope)), C.text, { borderWidth: 2 })
  ] }, options: baseOpts({ yfmt: v => (+v).toFixed(1) }) });
  draw("depthChart", { type: "line", data: { datasets: [
    line("HY z", pts(t, cut(S.z_hy)), C.reg[0]),
    line("Slope z", pts(t, cut(S.z_sl)), C.reg[2])
  ] }, options: baseOpts({ yfmt: v => signed(+v, 1) }) });

  const W = D.weekly;
  const j0 = firstIndex(W.t, startFor(state.ind, p.asof));
  const wt = W.t.slice(j0);
  draw("probChart", { type: "line", data: { datasets: [
    line("Growth", pts(wt, W.G.slice(j0)), C.reg[0], { fill: "origin", borderWidth: 0, backgroundColor: alpha(C.reg[0], C.probfill), stack: "p" }),
    line("Inflation", pts(wt, W.I.slice(j0)), C.reg[1], { fill: "-1", borderWidth: 0, backgroundColor: alpha(C.reg[1], C.probfill), stack: "p" }),
    line("Slowdown", pts(wt, W.S.slice(j0)), C.reg[2], { fill: "-1", borderWidth: 0, backgroundColor: alpha(C.reg[2], C.probfill), stack: "p" })
  ] }, options: baseOpts({ bands: false, stacked: true, ymin: 0, ymax: 1, yfmt: v => pct(+v, 0) }) });
}

function renderMacroPills() {
  const box = $("macroPills");
  for (const [k, m] of Object.entries(MACRO)) {
    if (!D.macro[k]) continue;
    const b = el("button", { class: "pill", type: "button", "aria-pressed": "false" }, m.name.split(" (")[0].replace(", 4-wk avg", ""));
    b.addEventListener("click", () => {
      state.macro = state.macro === k ? null : k;
      box.querySelectorAll("button").forEach(x => { const on = x === b && state.macro === k; x.classList.toggle("on", on); x.setAttribute("aria-pressed", String(on)); });
      renderMacro();
    });
    box.append(b);
  }
}
function renderMacro() {
  const k = state.macro;
  $("macroBox").hidden = !k;
  if (!k) return;
  const m = MACRO[k], s = D.macro[k];
  // monthly and weekly series need a longer window than 1M/3M to show a line
  const short = { "1M": k === "sahm" || k === "unrate" ? "1Y" : "3M", "3M": k === "sahm" || k === "unrate" ? "1Y" : "3M" }[state.ind];
  const i0 = firstIndex(s.t, startFor(short || state.ind, D.pulse.asof));
  const t = s.t.slice(i0), v = s.v.slice(i0);
  $("macroTitle").textContent = m.name + (short && short !== state.ind ? ` (last ${short === "1Y" ? "year" : "3 months"})` : "");
  $("macroNow").textContent = `${(+s.v[s.v.length - 1]).toFixed(k === "claims" ? 0 : 2)}${m.unit} · ${fmtDate(s.last)}`;
  const ds = [line(m.name, pts(t, v), C.text, { borderWidth: 2 })];
  if (m.ref != null) ds.unshift(line("Reference", t.length ? [{ x: t[0], y: m.ref }, { x: t[t.length - 1], y: m.ref }] : [], C.faint, { borderDash: [3, 3], borderWidth: 1 }));
  draw("macroChart", { type: "line", data: { datasets: ds }, options: baseOpts({ yfmt: x => (+x).toFixed(k === "claims" ? 0 : 1) + m.unit }) });
}

// ---------- assets ----------
function renderAssets() {
  const list = $("assetList");
  list.replaceChildren();
  const ty = D.assets.find(a => a.key === "ty"), f = D.fetched || {};
  $("assetAsOf").textContent = `Latest prices: ${fmtDay(D.pulse.asof)} close (CME futures, session ends 5:00 pm ET)`
    + (f.prices ? `, fetched ${fmtET(f.prices)}` : "")
    + (ty ? `. 10Y yield: ${fmtDay(ty.asof)} (US Treasury, published late afternoon ET)` : "") + ".";
  for (const a of D.assets) {
    const row = el("button", { class: "assetRow", type: "button", "aria-expanded": String(state.openAsset === a.key) },
      el("span", {}, a.name, " ", el("span", { class: "tag" }, a.sized_by ? "follows S&P trend" : `${a.ma_len}d${a.in_rules ? "" : " · not in rules"}`),
        a.asof && a.asof < D.pulse.asof ? el("span", { class: "muted xxs" }, ` to ${fmtDate(a.asof).replace(/ \d{4}$/, "")}`) : ""),
      el("span", { class: "num muted xs" }, a.price.toLocaleString("en-US", { maximumFractionDigits: a.price > 100 ? 1 : 4 })),
      el("span", { class: "num" }, `${a.above ? "↑" : "↓"} ${a.dist >= 0 ? "+" : "−"}${Math.abs(a.dist * 100).toFixed(1)}%`));
    row.addEventListener("click", () => { state.openAsset = state.openAsset === a.key ? null : a.key; renderAssets(); });
    list.append(row);
    if (state.openAsset === a.key) {
      const leg = ["spx", "r2k", "ndx"].includes(a.key) ? el("div", { class: "legend xs muted" },
        el("span", {}, el("i", { class: "sw", style: `background:${C.text}` }), a.name),
        el("span", {}, el("i", { class: "sw", style: `background:${C.reg[1]}` }), "50d MA"),
        el("span", {}, el("i", { class: "sw", style: `background:${C.assets[0]}` }), "100d MA"),
        el("span", {}, el("i", { class: "sw", style: `background:${C.muted}` }), "200d MA")) : "";
      const box = el("div", { class: "assetChart" }, leg, el("div", { class: "chartBox" }, el("canvas", { id: "assetChart", role: "img", "aria-label": `${a.name} with ${a.ma_len}-day moving average` })));
      list.append(box);
      const S = D.series;
      const i0 = firstIndex(S.t, startFor(state.asset, D.pulse.asof));
      const t = S.t.slice(i0);
      const extra = [50, 100].filter(n => S[`${a.key}_ma${n}`]).map((n, j) =>
        line(`${n}d MA`, pts(t, S[`${a.key}_ma${n}`].slice(i0)), [C.reg[1], C.assets[0]][j], { borderDash: [2, 3], borderWidth: 1.2 }));
      draw("assetChart", { type: "line", data: { datasets: [
        ...extra,
        line(`${a.ma_len}d MA`, pts(t, S[a.key + "_ma"].slice(i0)), C.muted, { borderDash: [5, 4] }),
        line(a.name, pts(t, S[a.key].slice(i0)), C.text, { borderWidth: 2 })
      ] }, options: baseOpts({ log: ["10Y", "Max"].includes(state.asset) ,
                               yfmt: v => (+v).toLocaleString("en-US", { maximumFractionDigits: a.price > 100 ? 0 : 3 }) }) });
    }
  }
}

// ---------- daily execution checklist ----------
function renderChecklist() {
  const c = D.checklist;
  if (!c) return;
  $("checkAsOf").textContent = `after the ${fmtDate(c.asof)} close`;
  $("verdict").textContent = c.verdict;
  $("verdict").classList.toggle("act", c.verdict !== "No action today");
  const t = $("checkTbl");
  t.replaceChildren(el("tr", {}, el("th", {}, "Check"), el("th", {}, "Y/N"), el("th", {}, "Detail")));
  for (const r of c.rows) {
    const yn = r.yes == null ? "–" : r.yes ? "Y" : "N";
    const show = r.yes == null || r.yes || r.attention || r.check === "Data current" || r.check === "Signals final";
    t.append(el("tr", { class: r.attention ? "hit" : "" },
      el("td", {}, r.check), el("td", {}, yn), el("td", { class: r.yes ? "" : "dim" }, show ? r.detail : "")));
  }
  $("levTxt").textContent = c.leverage;
  const nav = $("navIn");
  try { if (!nav.value) nav.value = localStorage.getItem("nav") || ""; } catch (e) {}
  const draw = () => {
    try { localStorage.setItem("nav", nav.value); } catch (e) {}
    const N = parseFloat(nav.value) || 0, st = $("sizeTbl");
    st.replaceChildren(el("tr", {}, el("th", {}, "Leg"), el("th", {}, `Target (${c.leverage}x)`), el("th", {}, "Per contract"), el("th", {}, "Contracts")));
    for (const [k, z] of Object.entries(c.sizing)) {
      const w = z.w * c.leverage;
      if (k.startsWith("fx_") && !z.w) continue;          // currency legs only while the currency exposure is on
      st.append(el("tr", {}, el("td", {}, `${z.name || SHORT[ASSET_KEYS.indexOf(k)]} · ${z.code}`), el("td", {}, (w < 0 ? "−" : "") + pct(Math.abs(w), 0)),
        el("td", {}, "$" + Math.round(z.notional).toLocaleString("en-US")),
        el("td", {}, N ? String(Math.round(N * w / z.notional)).replace("-", "−") : "—")));
    }
  };
  nav.oninput = draw;
  draw();
}

// ---------- boot ----------
async function load() {
  try {
    const r = await fetch(`data.json?t=${Date.now()}`, { cache: "no-store" });
    if (!r.ok) throw new Error(`data.json ${r.status}`);
    D = await r.json();
  } catch (e) {
    $("stamp").innerHTML = "";
    $("stamp").append(el("span", { class: "err" }, `Could not load data (${e.message}).`));
    return;
  }
  renderPulse();
  pills("perfPills", PERF_RANGES, "perf", () => { renderPerf(); renderRisk(); });
  pills("indPills", IND_RANGES, "ind", renderIndicators);
  pills("riskPills", IND_RANGES, "risk", renderRisk);
  pills("volPills", IND_RANGES, "vol", renderRisk);
  pills("eqPills", ["S&P", "Russell", "Nasdaq"], "eqName", () => { state.eq = { "S&P": "spx", Russell: "r2k", Nasdaq: "ndx" }[state.eqName]; renderRisk(); });
  pills("levPills", ["1x", `${D.pulse.risk.leverage}x`], "lev", renderPerf);
  pills("assetPills", IND_RANGES, "asset", renderAssets);
  renderPerf();
  renderTables();
  renderRisk();
  renderIndicators();
  pills("hyTrigPills", IND_RANGES, "hyt", renderHyTrig);
  pills("fxPills", IND_RANGES, "fxt", renderFxTrig);
  renderFxTrig();
  renderHyTrig();
  pills("gatePills", IND_RANGES, "gate", renderGate);
  renderGate();
  renderMap();
  if (!mapRO) { mapRO = new ResizeObserver(() => renderMap()); mapRO.observe($("mapSvg")); }
  renderAssets();
  renderChecklist();
}
function renderThemeToggle() {
  const navy = document.documentElement.getAttribute("data-theme") === "navy";
  const b = el("button", { class: "themeBtn", type: "button" }, navy ? "Switch to Sand theme" : "Switch to Navy theme");
  b.addEventListener("click", () => {
    try { localStorage.setItem("theme", navy ? "sand" : "navy"); } catch (e) {}
    location.replace(location.pathname + (navy ? "?theme=sand" : "?theme=navy"));
  });
  $("themes").append(b);
}
renderThemeToggle();
const meta = document.querySelector('meta[name="theme-color"]');
if (meta) meta.setAttribute("content", css("--bg"));
// ---------- refresh: button or pull-down ----------
// With window.REFRESH_URL set (layout.js), ask the Worker to start a data update, then wait for it to publish.
let refreshing = false;
async function refreshAll() {
  if (refreshing) return;
  refreshing = true;
  $("refresh").classList.add("spin");
  const before = D && D.generated;
  try {
    if (window.REFRESH_URL) {
      let started = false;
      try { started = (await (await fetch(window.REFRESH_URL, { method: "POST" })).json()).started; } catch (e) {}
      $("stamp").textContent = started ? "Fetching new data… about 2 minutes" : "An update ran recently, checking for it…";
      for (let i = 0; i < 24; i++) {                     // up to 4 minutes
        await new Promise(r => setTimeout(r, 10000));
        try {
          const j = await (await fetch(`data.json?t=${Date.now()}`, { cache: "no-store" })).json();
          if (j.generated !== before) break;
        } catch (e) {}
      }
    }
    await load();
  } finally {
    refreshing = false;
    $("refresh").classList.remove("spin");
  }
}
$("refresh").addEventListener("click", refreshAll);
(() => {                                                 // pull down at the top of the page to refresh
  const tip = el("div", { class: "pullTip", "aria-hidden": "true" }, "Release to refresh");
  document.body.prepend(tip);
  let y0 = null, dy = 0;
  addEventListener("touchstart", e => { y0 = scrollY <= 0 && !document.body.classList.contains("cOpen") ? e.touches[0].clientY : null; dy = 0; }, { passive: true });
  addEventListener("touchmove", e => {
    if (y0 == null) return;
    dy = e.touches[0].clientY - y0;
    tip.style.transform = `translateY(${Math.min(Math.max(dy, 0), 90) - 40}px)`;
    tip.classList.toggle("ready", dy > 80);
  }, { passive: true });
  addEventListener("touchend", () => {
    if (y0 != null && dy > 80) refreshAll();
    y0 = null; tip.style.transform = ""; tip.classList.remove("ready");
  });
})();
// called by customise.js after colours change: re-read them and redraw everything
window.redrawAll = () => {
  readColors();
  if (meta) meta.setAttribute("content", css("--bg"));
  if (!D) return;
  renderPulse(); renderPerf(); renderTables(); renderRisk(); renderIndicators(); renderHyTrig(); renderFxTrig(); renderGate(); renderMap(); renderAssets(); renderChecklist();
};
const cBtn = el("button", { class: "themeBtn", type: "button" }, "Customise colours and layout");
cBtn.addEventListener("click", () => window.openCustomise());
$("themes").append(cBtn);
$("customiseTop").addEventListener("click", () => window.openCustomise());
load();
