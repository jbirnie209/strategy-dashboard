// Inflation Compass tab (monitor only): renders compass.json (built by pipeline/compass.py). Same look as app.js.
(function applySavedColours() {                       // the colours chosen in Customise on the main tab
  let cfg = null;
  try { cfg = JSON.parse(localStorage.getItem("custom") || "null"); } catch (e) {}
  cfg = cfg || window.DEFAULT_CUSTOM || {};
  const theme = document.documentElement.getAttribute("data-theme") || "sand";
  for (const [k, v] of Object.entries((cfg.colors || {})[theme] || {})) document.documentElement.style.setProperty(k, v);
})();

const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const C = {};
function readColors() {
  Object.assign(C, {
    text: css("--text"), muted: css("--muted"), faint: css("--faint"), border: css("--border"), card: css("--card"),
    neg: css("--neg"), grid: css("--grid"), band: parseFloat(css("--band")) || 0.2,
    // Boom, Goldilocks, Stagflation, Disinflation
    q: [css("--inflation"), css("--growth"), css("--q-stag"), css("--slowdown")],
    hold: { XLE: css("--a-wti"), XLK: css("--a-spx"), XLU: css("--a-ty"), XLP: css("--a-gold"), IEF: css("--slowdown") }
  });
  Chart.defaults.color = C.muted;
  Chart.defaults.borderColor = C.border;
}
readColors();
Chart.defaults.font.family = "Inter, system-ui, sans-serif";
Chart.defaults.font.size = 11;
Chart.defaults.animation = false;

const RANGES = ["1M", "3M", "YTD", "1Y", "3Y", "5Y", "10Y", "Max"];
const IND_RANGES = ["1M", "3M", "1Y", "3Y", "5Y", "10Y", "Max"];
const $ = id => document.getElementById(id);
const alpha = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };
const pct = (x, d = 1) => x == null ? "—" : (x * 100).toFixed(d).replace("-", "−") + "%";
const fmtDate = s => new Date(s + "T00:00:00Z").toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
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
const state = { perf: "Max", ind: "1Y", asset: "1Y", openAsset: null };
const qName = q => D.quads[q].name;
const qAxes = q => `Growth ${D.quads[q].g ? "up" : "down"} · inflation ${D.quads[q].i ? "rising" : "not rising"}`;
const mixW = w => Object.entries(w).filter(([, x]) => x > 0).map(([k, x]) => `${k} ${pct(x, 0)}`).join(" · ");

function startFor(range, lastStr) {
  const last = new Date(lastStr + "T00:00:00Z"), d = new Date(last);
  if (range === "Max") return null;
  if (range === "YTD") return `${last.getUTCFullYear() - 1}-12-31`;
  const m = { "1M": [0, 1], "3M": [0, 3], "1Y": [1, 0], "3Y": [3, 0], "5Y": [5, 0], "10Y": [10, 0] }[range];
  d.setUTCFullYear(d.getUTCFullYear() - m[0]);
  d.setUTCMonth(d.getUTCMonth() - m[1]);
  return d.toISOString().slice(0, 10);
}
function firstIndex(t, start) {
  if (!start) return 0;
  let lo = 0, hi = t.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (t[mid] <= start) lo = mid + 1; else hi = mid; }
  return Math.max(0, Math.min(lo, t.length - 1));
}
const pts = (t, v) => t.map((x, i) => ({ x, y: v[i] }));

const quadBands = {
  id: "quadBands",
  beforeDatasetsDraw(chart, args, opts) {
    if (!opts || !opts.on) return;
    const { ctx, chartArea: a, scales: { x } } = chart;
    ctx.save();
    ctx.globalAlpha = C.band;
    for (const s of D.spans) {
      const x0 = Math.max(x.getPixelForValue(Date.parse(s.a)), a.left);
      const x1 = Math.min(x.getPixelForValue(Date.parse(s.b)), a.right);
      if (x1 <= a.left || x0 >= a.right || x1 <= x0) continue;
      ctx.fillStyle = C.q[s.q];
      ctx.fillRect(x0, a.top, x1 - x0, a.bottom - a.top);
    }
    ctx.restore();
  }
};
Chart.register(quadBands);

function baseOpts({ log = false, bands = true, yfmt = v => v, ymin, ymax } = {}) {
  return {
    responsive: true, maintainAspectRatio: false, normalized: true,
    interaction: { mode: "index", intersect: false },
    elements: { point: { radius: 0, hitRadius: 6 }, line: { borderWidth: 1.5, tension: 0 } },
    plugins: {
      legend: { display: false }, quadBands: { on: bands },
      tooltip: { backgroundColor: C.card, borderColor: C.border, borderWidth: 1, titleColor: C.text, bodyColor: C.text,
                 callbacks: { label: c => `${c.dataset.label}: ${c.parsed.y == null ? "—" : yfmt(c.parsed.y)}` } }
    },
    scales: {
      x: { type: "time", time: { tooltipFormat: "d MMM yyyy" }, grid: { color: C.grid }, ticks: { maxTicksLimit: 5, maxRotation: 0 } },
      y: { type: log ? "logarithmic" : "linear", min: ymin, max: ymax, grid: { color: C.grid }, ticks: { maxTicksLimit: 5, callback: v => yfmt(v) } }
    }
  };
}
function draw(id, config) { if (charts[id]) charts[id].destroy(); charts[id] = new Chart($(id), config); }
const line = (label, data, color, extra = {}) => ({ label, data, borderColor: color, backgroundColor: color, fill: false, ...extra });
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
const tile = (label, v, cmp) => el("div", { class: "tile" }, el("div", { class: "muted xs" }, label), el("div", { class: "v" }, v), el("div", { class: "cmp" }, cmp));

// ---------- quadrant and allocation ----------
function renderPulse() {
  const p = D.pulse;
  $("stamp").textContent = `Data to the ${fmtDate(p.asof)} close · updated ${fmtET(D.generated)}`;
  $("quadName").textContent = qName(p.quad);
  $("quadName").style.color = C.q[p.quad];
  $("quadSince").textContent = `since ${fmtDate(p.since)}`;
  $("quadAxes").textContent = qAxes(p.quad);
  if (p.provisional.length) {
    $("quadProv").hidden = false;
    $("quadProv").textContent = `Today's breakeven is provisional until FRED/Treasury publish it, so the inflation flag keeps its last final reading.`;
  }
  $("gVal").textContent = `${p.growth.dist >= 0 ? "+" : "−"}${Math.abs(p.growth.dist * 100).toFixed(1)}%`;
  $("gCmp").textContent = `${p.growth.up ? "above" : "below"} · ${p.growth.spx.toLocaleString("en-US")} vs ${Math.round(p.growth.ma).toLocaleString("en-US")}`;
  $("beVal").textContent = p.be.v.toFixed(2) + "%";
  $("beCmp").textContent = `${p.be.level ? "above" : "below"} 2.0% · ${p.be.mom ? "up" : "down"} vs ${p.be.v60.toFixed(2)}% 60d ago · basket ${p.basket.slope_up ? "↑" : "↓"}`
    + (p.be.obs < p.asof ? ` · FRED to ${fmtDate(p.be.obs).replace(/ \d{4}$/, "")}` : "");

  const g = $("quadGrid");
  g.replaceChildren(el("div", {}), el("div", { class: "qh" }, "Inflation rising"), el("div", { class: "qh" }, "Not rising"));
  for (const [row, label] of [[true, "Growth up"], [false, "Growth down"]]) {
    g.append(el("div", { class: "qh" }, label));
    for (const inf of [true, false]) {
      const q = D.quads.findIndex(x => x.g === row && x.i === inf);
      const on = q === p.quad;
      g.append(el("div", { class: "qc" + (on ? " on" : ""), style: `border-color:${on ? C.q[q] : ""}` },
        el("b", { style: `color:${C.q[q]}` }, qName(q)), el("span", { class: "muted" }, mixW(D.quads[q].w))));
    }
  }
  $("optA").textContent = p.infl
    ? "Option A (not adopted): inflation rising, so the Countercyclical S&P slot would stay in the S&P."
    : "Option A (not adopted): inflation not rising, so the Countercyclical S&P slot would move to XLK.";

  const bar = $("icBar"), rows = $("icRows");
  bar.replaceChildren(); rows.replaceChildren();
  const trend = Object.fromEntries(D.assets.map(a => [a.key, a]));
  for (const k of D.hold) {
    const w = p.target[k];
    if (w > 0) bar.append(el("div", { style: `flex:${w};background:${C.hold[k]}` }));
    const a = trend[k];
    rows.append(el("div", { class: "allocRow" },
      el("span", {}, el("i", { class: "dot", style: `background:${C.hold[k]}` }), a.name),
      el("span", { class: "muted xs" }, `${a.above ? "↑" : "↓"} ${pct(a.dist)} vs 200d`),
      el("span", { class: "num" }, pct(w, 0))));
  }
  rows.append(el("div", { class: "muted xs" }, "Unlevered, 100% invested. Monitor only: nothing here is traded."));
  $("icReb").textContent = p.changed_today ? "would switch today" : `last switch ${fmtDate(p.last_change)}`;
  const ch = $("icChanges");
  ch.replaceChildren();
  for (const c of D.changes) {
    const w = Object.fromEntries(D.hold.map((k, i) => [k, c.w[i]]));
    ch.append(el("div", { class: "change" }, el("span", { class: "num" }, c.d),
      el("span", { style: `color:${C.q[c.q]}` }, qName(c.q)), el("span", { class: "muted" }, mixW(w))));
  }
}

// ---------- checklist ----------
function renderChecklist() {
  const c = D.checklist;
  $("icCheckAsOf").textContent = `after the ${fmtDate(c.asof)} close`;
  $("icVerdict").textContent = c.verdict;
  $("icVerdict").classList.toggle("act", c.verdict !== "No change");
  const t = $("icCheckTbl");
  t.replaceChildren(el("tr", {}, el("th", {}, "Check"), el("th", {}, "Y/N"), el("th", {}, "Detail")));
  for (const r of c.rows) {
    t.append(el("tr", { class: r.attention ? "hit" : "" }, el("td", {}, r.check),
      el("td", {}, r.yes == null ? "–" : r.yes ? "Y" : "N"), el("td", {}, r.detail)));
  }
}

// ---------- performance ----------
function renderPerf() {
  const S = D.series, st = D.stats[state.perf], s1 = st.strat, b = st.spy;
  const i0 = firstIndex(S.t, startFor(state.perf, D.pulse.asof));
  const t = S.t.slice(i0);
  const rebase = v => { const a = v.slice(i0), x0 = a[0]; return a.map(x => x / x0); };
  const strat = rebase(S.strat), spy = rebase(S.spy);
  const yrs = (Date.parse(D.pulse.asof) - Date.parse(st.from)) / 3.156e10;
  const useCagr = yrs >= 1 && s1.cagr != null, ret = x => pct(useCagr ? x.cagr : x.ret);
  $("icPerfFrom").textContent = `from ${fmtDate(st.from)}`;
  $("icKpis").replaceChildren(
    tile(useCagr ? "CAGR" : "Return", ret(s1), `S&P 500 TR ${ret(b)}`),
    tile("Sharpe", s1.sharpe == null ? "—" : s1.sharpe.toFixed(2), `S&P 500 TR ${b.sharpe == null ? "—" : b.sharpe.toFixed(2)}`),
    tile("Max drawdown", pct(s1.maxdd), `S&P 500 TR ${pct(b.maxdd)}`),
    tile("Volatility", pct(s1.vol), `S&P ${pct(b.vol)} · ${s1.switches_per_yr} switches / yr`));
  draw("icEqChart", { type: "line", data: { datasets: [
    line("S&P 500 TR", pts(t, spy), C.faint, { borderDash: [4, 3] }),
    line("Inflation Compass", pts(t, strat), C.text, { borderWidth: 2.2 })
  ] }, options: baseOpts({ log: ["5Y", "10Y", "Max"].includes(state.perf), yfmt: v => "$" + (+v).toFixed(v < 10 ? 2 : 0) }) });
  const dd = (() => { let pk = -Infinity; return strat.map(v => (pk = Math.max(pk, v), v / pk - 1)); })();
  draw("icDdChart", { type: "line", data: { datasets: [line("Drawdown", pts(t, dd), C.neg, { fill: "origin", backgroundColor: alpha(C.neg, 0.3), borderWidth: 1 })] },
    options: baseOpts({ bands: false, yfmt: v => pct(v, 0), ymax: 0 }) });
}
function renderLegend() {
  $("icEqLegend").replaceChildren(
    el("span", {}, el("i", { class: "sw", style: `background:${C.text}` }), "Inflation Compass"),
    el("span", {}, el("i", { class: "sw dash" }), "S&P 500 TR"),
    ...D.quads.map((q, i) => el("span", {}, el("i", { class: "sw", style: `background:${C.q[i]}` }), q.name)));
}
function renderTables() {
  const at = $("icAnnualTbl");
  at.replaceChildren(el("tr", {}, el("th", {}, "Year"), el("th", {}, "Compass"), el("th", {}, "S&P 500 TR"), el("th", {}, "Difference")));
  const yNow = new Date(D.pulse.asof).getUTCFullYear();
  for (const a of [...D.annual].reverse()) {
    const td = v => el("td", { class: v < 0 ? "neg" : "" }, pct(v));
    at.append(el("tr", {}, el("td", {}, String(a.y) + (a.y === yNow ? " YTD" : a.y === 2003 ? " (Jul–)" : "")), td(a.strat), td(a.spy), td(a.strat - a.spy)));
  }
  const qt = $("icQuadTbl"), B = D.by_quad;
  qt.replaceChildren(el("tr", {}, el("th", {}, "p.a."), ...B.map(r => el("th", {}, el("i", { class: "sw", style: `background:${C.q[r.q]}` }), qName(r.q)))));
  const row = (label, f, share = false) => {
    const tr = el("tr", {}, el("td", {}, label));
    for (const r of B) { const v = f(r); tr.append(el("td", { class: v != null && v < 0 && !share ? "neg" : "" }, pct(v, share ? 0 : 1))); }
    qt.append(tr);
  };
  row("Time in quadrant", r => r.share, true);
  row("Compass", r => r.strat);
  row("S&P 500 TR", r => r.spy);
  qt.append(el("tr", { class: "sep" }, el("td", { colspan: "5", class: "tblHead" }, "Buy and hold, while each quadrant held")));
  for (const k of D.hold) row(k, r => r.assets[k]);
}

// ---------- indicators ----------
function renderIndicators() {
  const S = D.series, p = D.pulse;
  const i0 = firstIndex(S.t, startFor(state.ind, p.asof));
  const t = S.t.slice(i0), cut = v => v.slice(i0);
  $("beNow").textContent = `${p.be.v.toFixed(2)}% vs ${p.be.v60.toFixed(2)}% 60d ago`;
  const two = t.length ? [{ x: t[0], y: 2 }, { x: t[t.length - 1], y: 2 }] : [];
  draw("beChart", { type: "line", data: { datasets: [
    line("2.0% threshold", two, C.neg, { borderDash: [5, 4], borderWidth: 1 }),
    line("60 trading days earlier", pts(t, cut(S.be60)), C.faint, { borderDash: [2, 3], borderWidth: 1.2 }),
    line("5Y breakeven", pts(t, cut(S.be)), C.text, { borderWidth: 2 })
  ] }, options: baseOpts({ yfmt: v => (+v).toFixed(2) + "%" }) });
  $("ratioNow").textContent = `trend ${p.basket.slope_up ? "up" : "down"}`;
  const r = cut(S.ratio), r0 = r[0];
  draw("ratioChart", { type: "line", data: { datasets: [line("Pro-inflation ÷ defensive (rebased)", pts(t, r.map(x => x / r0)), C.text, { borderWidth: 2 })] },
    options: baseOpts({ yfmt: v => (+v).toFixed(2) }) });
  $("spxNow").textContent = `${p.growth.dist >= 0 ? "+" : "−"}${Math.abs(p.growth.dist * 100).toFixed(1)}% vs 200d`;
  draw("spxChart", { type: "line", data: { datasets: [
    line("200-day average", pts(t, cut(S.spx_ma)), C.muted, { borderDash: [5, 4] }),
    line("S&P 500 futures", pts(t, cut(S.spx)), C.text, { borderWidth: 2 })
  ] }, options: baseOpts({ yfmt: v => Math.round(+v).toLocaleString("en-US") }) });
}

// ---------- assets ----------
function renderAssets() {
  const list = $("icAssetList"), f = D.fetched || {};
  list.replaceChildren();
  $("icAssetAsOf").textContent = `Latest prices: ${fmtDay(D.pulse.asof)} close (ETFs 4:00 pm ET; S&P futures session ends 5:00 pm ET)`
    + (f.compass ? `, ETFs fetched ${fmtET(f.compass)}` : D.pulse.source === "seed" ? ", ETFs from the workbook seed" : "") + ".";
  for (const a of D.assets) {
    const open = state.openAsset === a.key;
    const row = el("button", { class: "assetRow", type: "button", "aria-expanded": String(open) },
      el("span", {}, a.name, " ", el("span", { class: "tag" }, a.held ? "200d · held" : "200d"),
        a.asof < D.pulse.asof ? el("span", { class: "muted xxs" }, ` to ${fmtDate(a.asof).replace(/ \d{4}$/, "")}`) : ""),
      el("span", { class: "num muted xs" }, a.price.toLocaleString("en-US", { maximumFractionDigits: a.price > 1000 ? 0 : 2 })),
      el("span", { class: "num" }, `${a.above ? "↑" : "↓"} ${a.dist >= 0 ? "+" : "−"}${Math.abs(a.dist * 100).toFixed(1)}%`));
    row.addEventListener("click", () => { state.openAsset = open ? null : a.key; renderAssets(); });
    list.append(row);
    if (open) {
      list.append(el("div", { class: "assetChart" }, el("div", { class: "chartBox" },
        el("canvas", { id: "icAssetChart", role: "img", "aria-label": `${a.name} with its 200-day average` }))));
      const S = D.series, i0 = firstIndex(S.t, startFor(state.asset, D.pulse.asof)), t = S.t.slice(i0);
      draw("icAssetChart", { type: "line", data: { datasets: [
        line("200-day average", pts(t, S[a.key + "_ma"].slice(i0)), C.muted, { borderDash: [5, 4] }),
        line(a.name, pts(t, S[a.key].slice(i0)), C.text, { borderWidth: 2 })
      ] }, options: baseOpts({ log: ["10Y", "Max"].includes(state.asset), yfmt: v => (+v).toLocaleString("en-US", { maximumFractionDigits: a.price > 1000 ? 0 : 1 }) }) });
    }
  }
}

// ---------- boot ----------
async function load() {
  try {
    const r = await fetch(`compass.json?t=${Date.now()}`, { cache: "no-store" });
    if (!r.ok) throw new Error(`compass.json ${r.status}`);
    D = await r.json();
  } catch (e) {
    $("stamp").replaceChildren(el("span", { class: "err" }, `Could not load data (${e.message}).`));
    return;
  }
  renderPulse();
  renderChecklist();
  pills("icPerfPills", RANGES, "perf", renderPerf);
  pills("icIndPills", IND_RANGES, "ind", renderIndicators);
  pills("icAssetPills", IND_RANGES, "asset", renderAssets);
  renderLegend();
  renderPerf();
  renderTables();
  renderIndicators();
  renderAssets();
}
(function themeToggle() {
  const navy = document.documentElement.getAttribute("data-theme") === "navy";
  const b = el("button", { class: "themeBtn", type: "button" }, navy ? "Switch to Sand theme" : "Switch to Navy theme");
  b.addEventListener("click", () => {
    try { localStorage.setItem("theme", navy ? "sand" : "navy"); } catch (e) {}
    location.replace(location.pathname + (navy ? "?theme=sand" : "?theme=navy"));
  });
  $("themes").append(b);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", css("--bg"));
})();
// refresh: same Worker as the main tab (one update builds both tabs)
let refreshing = false;
$("refresh").addEventListener("click", async () => {
  if (refreshing) return;
  refreshing = true;
  $("refresh").classList.add("spin");
  const before = D && D.generated;
  try {
    if (window.REFRESH_URL) {
      let started = false;
      try { started = (await (await fetch(window.REFRESH_URL, { method: "POST" })).json()).started; } catch (e) {}
      $("stamp").textContent = started ? "Fetching new data… about 2 minutes" : "An update ran recently, checking for it…";
      for (let i = 0; i < 24; i++) {
        await new Promise(r => setTimeout(r, 10000));
        try { if ((await (await fetch(`compass.json?t=${Date.now()}`, { cache: "no-store" })).json()).generated !== before) break; } catch (e) {}
      }
    }
    await load();
  } finally { refreshing = false; $("refresh").classList.remove("spin"); }
});
load();
