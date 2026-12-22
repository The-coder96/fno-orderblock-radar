/**
 * Cloudflare Worker + KV Backend for OrderBlock Proto
 * - GET  /api/board  -> serves latest board.json from KV (`BOARD_JSON`)
 * - POST /api/board  -> Python scanner pushes latest snapshot (Bearer token auth)
 * - Static UI files  -> served automatically via Wrangler `[assets]` (`../dashboard`)
 */

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const cors = {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
    };

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: cors });
    }

    if (url.pathname === "/api/board" && request.method === "GET") {
      const data = await env.OB_KV.get("BOARD_JSON");
      if (!data) {
        return new Response(JSON.stringify({ error: "No snapshot pushed yet" }), {
          status: 404,
          headers: { ...cors, "Content-Type": "application/json" },
        });
      }
      return new Response(data, {
        status: 200,
        headers: {
          ...cors,
          "Content-Type": "application/json",
          "Cache-Control": "public, max-age=15",
        },
      });
    }

    if (url.pathname === "/api/board" && request.method === "POST") {
      const auth = request.headers.get("Authorization") || "";
      const expected = env.OB_PUSH_TOKEN ? `Bearer ${env.OB_PUSH_TOKEN}` : "";
      if (!expected || auth !== expected) {
        return new Response(JSON.stringify({ error: "Unauthorized" }), {
          status: 401,
          headers: { ...cors, "Content-Type": "application/json" },
        });
      }
      const body = await request.text();
      if (!body || body.length < 20) {
        return new Response(JSON.stringify({ error: "Empty payload" }), {
          status: 400,
          headers: { ...cors, "Content-Type": "application/json" },
        });
      }
      await env.OB_KV.put("BOARD_JSON", body);
      return new Response(JSON.stringify({ ok: true, bytes: body.length }), {
        status: 200,
        headers: { ...cors, "Content-Type": "application/json" },
      });
    }

    return env.ASSETS.fetch(request);
  },
};
