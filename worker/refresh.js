// Cloudflare Worker: lets the dashboard's refresh button start a data update (GitHub Actions run).
// Secret GH_TOKEN: fine-grained GitHub token for jbirnie209/strategy-dashboard with "Actions: Read and write" only.
// Starts at most one run every 5 minutes, so the public endpoint can't be used to spam the repo.
// A POST with {"layout": {...}} (the dashboard's "Set as default" button) starts a run that saves that layout as the
// default (checked strictly by pipeline/layout.py); those are limited to one a minute.
const REPO = "jbirnie209/strategy-dashboard";
const ORIGIN = "https://jbirnie209.github.io";
const cors = { "Access-Control-Allow-Origin": ORIGIN, "Access-Control-Allow-Methods": "POST, OPTIONS", "Content-Type": "application/json" };
const reply = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: cors });

const dispatch = (env, inputs) => fetch(`https://api.github.com/repos/${REPO}/actions/workflows/update.yml/dispatches`, {
  method: "POST", body: JSON.stringify(inputs ? { ref: "main", inputs } : { ref: "main" }),
  headers: { Authorization: `Bearer ${env.GH_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "strategy-dashboard-refresh" }
});

export default {
  // Cron Triggers (set in the Worker's Settings > Triggers): start updates on time, since GitHub's own schedule runs hours late
  async scheduled(event, env, ctx) { ctx.waitUntil(dispatch(env)); },
  async fetch(req, env) {
    if (req.method === "OPTIONS") return new Response(null, { headers: cors });
    if (req.method !== "POST") return reply({ error: "POST only" }, 405);
    const gh = (path, init = {}) => fetch(`https://api.github.com/repos/${REPO}${path}`, {
      ...init,
      headers: { Authorization: `Bearer ${env.GH_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "strategy-dashboard-refresh" }
    });
    let layout = null;
    const text = await req.text();
    if (text) {
      if (text.length > 8000) return reply({ started: false, reason: "layout too large" }, 400);
      try { layout = JSON.parse(text).layout || null; } catch (e) { return reply({ started: false, reason: "bad request" }, 400); }
    }
    const last = (await (await gh("/actions/runs?per_page=1")).json()).workflow_runs?.[0];
    const age = last ? Date.now() - Date.parse(last.created_at) : Infinity;
    if (layout) {
      if (age < 60e3) return reply({ started: false, reason: "an update started less than a minute ago, try again shortly" });
    } else if (last && (last.status !== "completed" || age < 5 * 60e3))
      return reply({ started: false, reason: "an update is running or ran in the last 5 minutes" });
    const r = await dispatch(env, layout ? { layout: JSON.stringify(layout) } : null);
    return reply({ started: r.status === 204, ...(layout ? { layout: true } : {}) }, r.status === 204 ? 200 : 502);
  }
};
