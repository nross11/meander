// Street Mapper API. Static files in public/ are served by Workers static assets;
// only /api/* reaches this code (see run_worker_first in wrangler.jsonc).

const json = (data, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json; charset=utf-8" } });

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname === "/api/health") {
      const { results } = await env.DB.prepare(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '_cf_%' ORDER BY name"
      ).all();
      return json({ ok: true, tables: results.map(r => r.name), signInConfigured: Boolean(env.GOOGLE_CLIENT_ID) });
    }

    return json({ error: "Not found" }, 404);
  },
};
