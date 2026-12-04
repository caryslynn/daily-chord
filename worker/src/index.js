/**
 * Daily Chord refresh relay (Cloudflare Worker).
 *
 * The website is static files, so its Refresh button can't rescan news by itself. This relay
 * holds a GitHub token that can ONLY start the site's build workflow, and starts one when asked:
 *
 *   POST /refresh  -> starts a rebuild, unless one started in the last MIN_GAP_SECONDS
 *                     (then it reports that one instead, so clicks can't pile up)
 *   GET  /status   -> whether a rebuild is running right now
 *
 * Only the Daily Chord site may call it (CORS), and the token never leaves Cloudflare.
 */
const GH = "https://api.github.com";

function cors(env) {
  return {
    "Access-Control-Allow-Origin": env.ALLOWED_ORIGIN,
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
}

function json(env, body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...cors(env) } });
}

async function github(env, path, init = {}) {
  return fetch(`${GH}/repos/${env.REPO}${path}`, {
    ...init,
    headers: {
      "Authorization": `Bearer ${env.GITHUB_TOKEN}`,
      "Accept": "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "daily-chord-refresh-relay",
      ...(init.headers || {}),
    },
  });
}

async function latestRun(env) {
  const r = await github(env, `/actions/workflows/${env.WORKFLOW}/runs?per_page=1`);
  if (!r.ok) throw new Error(`GitHub said ${r.status}`);
  const run = (await r.json()).workflow_runs?.[0];
  return run ? { id: run.id, status: run.status, createdAt: run.created_at } : null;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors(env) });
    if (request.headers.get("Origin") && request.headers.get("Origin") !== env.ALLOWED_ORIGIN) {
      return json(env, { error: "not allowed" }, 403);
    }
    try {
      if (url.pathname === "/status" && request.method === "GET") {
        const run = await latestRun(env);
        return json(env, { running: !!run && run.status !== "completed", run });
      }
      if (url.pathname === "/refresh" && request.method === "POST") {
        const run = await latestRun(env);
        const age = run ? (Date.now() - Date.parse(run.createdAt)) / 1000 : Infinity;
        if (run && age < Number(env.MIN_GAP_SECONDS)) {
          return json(env, { started: false, reason: "a rescan started moments ago", run });
        }
        const r = await github(env, `/actions/workflows/${env.WORKFLOW}/dispatches`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ref: env.BRANCH }),
        });
        if (r.status !== 204) return json(env, { started: false, error: `GitHub said ${r.status}` }, 502);
        return json(env, { started: true });
      }
      return json(env, { error: "not found" }, 404);
    } catch (e) {
      return json(env, { error: String(e.message || e) }, 502);
    }
  },
};
