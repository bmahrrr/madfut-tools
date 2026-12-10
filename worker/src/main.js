// Puzzles leaderboard server (Cloudflare Worker + D1). Built by adding this after docs/sbc-solver.js and
// docs/puzzle-core.js, so every answer is scored by the same code as the site: nobody can send a made-up score.
// Accounts are a unique name + a 4 to 6 digit PIN, so your scores follow you to any device.
//   POST /register {name, pin}           -> {pid, token, name}     new name (names are unique, any case)
//   POST /login {name, pin}              -> {pid, token, name}     sign in on another device (5 wrong PINs = 15 min wait)
//   GET  /me  (Authorization: Bearer <token>)   -> your name, best per puzzle, best squads, ranks
//   POST /submit {puzzle, team}  (Bearer)       -> checks it, keeps your best
//   POST /name {name}  (Bearer)                 -> change your name
//   GET  /lb?set=<set id or "all">              -> top 50: name, points, puzzles solved (+ your rank if signed in)
//   GET  /records                               -> { records: { puzzle id: top points anyone has } }
//   GET  /lb?puzzle=<puzzle id>                 -> top 50 for one puzzle: name, points, chem, squad rating
//   GET  /pct?puzzle=<puzzle id>&pts=<points>   -> { n: players with a score on it, above: how many of them scored more }
//   GET  /admin?key=<stats key>[&name=<player>]  -> owner only: every Puzzles player's stats, or one player's details
//   GET  /pct?set=<set id or "all">&pts=<points> -> the same for a set's total or the overall total
//   achievements: /submit and /me also return { ach: {key: when earned}, t10, submits } (see PZ_ACH in puzzle-core.js)
//   POST /hit {v, p, s, b}                      -> visit counter: a random id per browser, the tab open, which site, b = still here
//   GET  /stats?key=<stats key>                 -> visitors (owner only: the key's hash is below, the key itself isn't stored)
// Live at https://madfut-puzzles.bmahrrr1.workers.dev
const SITE_DEFAULT = "https://bmahrrr.github.io/madfut-tools/";
const CORS = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET,POST,OPTIONS", "Access-Control-Allow-Headers": "Content-Type, Authorization" };
const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: Object.assign({ "Content-Type": "application/json" }, CORS) });
const now = () => new Date().toISOString();

let DATA = null, DATA_AT = 0;
const STATS_HASH = "d63681a7fd7e9d56731b3b7075212b9c14e9a987cf5c6ebd6a47880908e78667";
const dayOf = t => new Date(t + 10 * 3600e3).toISOString().slice(0, 10);   // the owner's day (Brisbane)
async function data(env) {
  const SITE = (env && env.SITE) || SITE_DEFAULT;
  if (DATA && Date.now() - DATA_AT < 10 * 60e3) return DATA;
  const get = f => fetch(SITE + f + "?v=" + Math.floor(Date.now() / 600e3), { cf: { cacheTtl: 300 } }).then(r => { if (!r.ok) throw new Error(f + " " + r.status); return r.json(); });
  const [cj, pj, fj, mj] = await Promise.all([get("cards.json"), get("puzzles.json"), get("formations.json"), get("puzzles_max.json").catch(() => ({ puzzles: {} }))]);
  const BYID = new Map();
  for (const r of cj.cards) { const c = {}; cj.fields.forEach((f, i) => c[f] = r[i]); BYID.set(c.id, c); }
  const PZ = new Map();
  for (const s of pj.sets) for (const p of s.puzzles) PZ.set(p.id, { pz: p, set: s.id, tier: s.tier });
  const TOP = new Map(Object.entries(mj.puzzles || {}).map(([id, r]) => [id, r.max]));
  DATA = { BYID, PZ, FORMS: fj, TOP, SETS: pj.sets }; DATA_AT = Date.now();
  return DATA;
}
const cleanName = n => String(n || "").replace(/[^\p{L}\p{N} _.-]/gu, "").replace(/\s+/g, " ").trim().slice(0, 16);
const okPin = p => typeof p === "string" && /^\d{4,6}$/.test(p);
const hex = b => [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, "0")).join("");
const rand = n => hex(crypto.getRandomValues(new Uint8Array(n)));
const sha = async s => hex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)));
async function pinHash(pin, salt) {             // PBKDF2, light enough for the free plan's CPU limit; the lockout does the real work
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(pin), "PBKDF2", false, ["deriveBits"]);
  return hex(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: new TextEncoder().encode(salt), iterations: 20000 }, key, 256));
}
async function newToken(env, pid) {
  const t = rand(24);
  await env.DB.prepare("INSERT INTO tokens (token_hash, pid, at) VALUES (?1, ?2, ?3)").bind(await sha(t), pid, now()).run();
  return t;
}
async function who(env, req) {
  const m = /^Bearer ([a-f0-9]{48})$/.exec(req.headers.get("Authorization") || "");
  if (!m) return null;
  const r = await env.DB.prepare("SELECT p.pid, p.name FROM tokens t JOIN players p ON p.pid = t.pid WHERE t.token_hash = ?1").bind(await sha(m[1])).first();
  return r || null;
}
// one board: the whole game ("all"), a set, or (with puzzle) a single puzzle. Ties: first to get there ranks higher
async function board(env, set, puzzle) {
  const q = puzzle
    ? env.DB.prepare("SELECT p.name, s.pts, s.chem, s.rating FROM scores s JOIN players p ON p.pid = s.pid WHERE s.puzzle = ?1 ORDER BY s.pts DESC, s.at ASC LIMIT 50").bind(puzzle)
    : set === "all"
    ? env.DB.prepare("SELECT s.pid, p.name, SUM(s.pts) AS pts, COUNT(*) AS solved FROM scores s JOIN players p ON p.pid = s.pid GROUP BY s.pid ORDER BY pts DESC, MAX(s.at) ASC LIMIT 50")
    : env.DB.prepare("SELECT s.pid, p.name, SUM(s.pts) AS pts, COUNT(*) AS solved FROM scores s JOIN players p ON p.pid = s.pid WHERE s.set_id = ?1 GROUP BY s.pid ORDER BY pts DESC, MAX(s.at) ASC LIMIT 50").bind(set);
  const rows = (await q.all()).results;
  if (puzzle || !rows.length) return rows;
  // medals: how many puzzles each player has at Perfect / Gold / Silver / Bronze (against the top score, or a higher one someone has)
  try {
    const { TOP } = await data(env), rec = new Map((await env.DB.prepare("SELECT puzzle, MAX(pts) AS pts FROM scores GROUP BY puzzle").all()).results.map(r => [r.puzzle, r.pts]));
    const ids = rows.map(r => r.pid), ph = ids.map((_, i) => "?" + (i + 1)).join(",");
    const all = (await env.DB.prepare(`SELECT pid, puzzle, pts FROM scores WHERE pid IN (${ph})${set === "all" ? "" : ` AND set_id = ?${ids.length + 1}`}`).bind(...ids, ...(set === "all" ? [] : [set])).all()).results;
    const med = new Map(ids.map(id => [id, {}]));
    for (const r of all) { const b = pzBandOf(Math.max(TOP.get(r.puzzle) || 0, rec.get(r.puzzle) || 0), r.pts); if (b && b !== "plain") { const m = med.get(r.pid); m[b] = (m[b] || 0) + 1; } }
    rows.forEach(r => { r.medals = med.get(r.pid); });
    if (set === "all") {   // achievements: the ones from the bests, plus the ones earned by sending squads
      const { SETS } = await data(env), top = id => Math.max(TOP.get(id) || 0, rec.get(id) || 0), bests = new Map(ids.map(id => [id, {}]));
      for (const r of all) bests.get(r.pid)[r.puzzle] = r.pts;
      await achTables(env);
      const ev = new Map((await env.DB.prepare(`SELECT pid, COUNT(*) AS n FROM ach WHERE pid IN (${ph}) AND k NOT LIKE 't10:%' GROUP BY pid`).bind(...ids).all()).results.map(r => [r.pid, r.n]));
      rows.forEach(r => { r.ach = pzAchFrom(bests.get(r.pid), top, SETS).size + (ev.get(r.pid) || 0); });
    }
  } catch (e) {}
  rows.forEach(r => { delete r.pid; });
  return rows;
}
// achievements earned by sending squads (count ones come from the bests). t10:<puzzle> = was in the top 10% on it
let ACH_OK = false;
async function achTables(env) {
  if (ACH_OK) return;
  await env.DB.batch([env.DB.prepare("CREATE TABLE IF NOT EXISTS ach (pid TEXT NOT NULL, k TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (pid, k))"),
    env.DB.prepare("CREATE TABLE IF NOT EXISTS pstats (pid TEXT PRIMARY KEY, submits INTEGER NOT NULL DEFAULT 0)")]);
  ACH_OK = true;
}
async function achOf(env, pid) {
  await achTables(env);
  const rows = (await env.DB.prepare("SELECT k, at FROM ach WHERE pid = ?1").bind(pid).all()).results, st = await env.DB.prepare("SELECT submits FROM pstats WHERE pid = ?1").bind(pid).first();
  return { ach: Object.fromEntries(rows.filter(r => !r.k.startsWith("t10:")).map(r => [r.k, r.at])), t10: rows.filter(r => r.k.startsWith("t10:")).length, submits: st ? st.submits : 0 };
}
// players on a board (n) and how many of them have more than pts (above): one puzzle, a set's totals or the overall totals
async function pctOf(env, set, puzzle, pts) {
  const r = await (puzzle ? env.DB.prepare("SELECT COUNT(*) AS n, SUM(CASE WHEN pts > ?2 THEN 1 ELSE 0 END) AS above FROM scores WHERE puzzle = ?1").bind(puzzle, pts)
    : !set || set === "all" ? env.DB.prepare("SELECT COUNT(*) AS n, SUM(CASE WHEN t > ?1 THEN 1 ELSE 0 END) AS above FROM (SELECT SUM(pts) AS t FROM scores GROUP BY pid)").bind(pts)
    : env.DB.prepare("SELECT COUNT(*) AS n, SUM(CASE WHEN t > ?2 THEN 1 ELSE 0 END) AS above FROM (SELECT SUM(pts) AS t FROM scores WHERE set_id = ?1 GROUP BY pid)").bind(set, pts)).first();
  return { n: (r && r.n) || 0, above: (r && r.above) || 0 };
}
// your place on a board: rank = 1 + players with more points
async function rankIn(env, pid, set, puzzle) {
  const mine = await (puzzle ? env.DB.prepare("SELECT pts AS t FROM scores WHERE pid = ?1 AND puzzle = ?2").bind(pid, puzzle)
    : set === "all" ? env.DB.prepare("SELECT SUM(pts) AS t FROM scores WHERE pid = ?1").bind(pid)
    : env.DB.prepare("SELECT SUM(pts) AS t FROM scores WHERE pid = ?1 AND set_id = ?2").bind(pid, set)).first();
  if (!mine || mine.t == null) return null;
  const above = await (puzzle ? env.DB.prepare("SELECT COUNT(*) AS n FROM scores WHERE puzzle = ?2 AND pts > ?1").bind(mine.t, puzzle)
    : set === "all" ? env.DB.prepare("SELECT COUNT(*) AS n FROM (SELECT SUM(pts) AS t FROM scores GROUP BY pid) WHERE t > ?1").bind(mine.t)
    : env.DB.prepare("SELECT COUNT(*) AS n FROM (SELECT SUM(pts) AS t FROM scores WHERE set_id = ?2 GROUP BY pid) WHERE t > ?1").bind(mine.t, set)).first();
  return { rank: above.n + 1, pts: mine.t };
}

// ---- the nightly build's start: Cloudflare's clock (on time, unlike GitHub's schedules, which run up to 14 hours late)
// asks GitHub to run the card update at 04:17 Brisbane; the build follows it. Needs the worker secret GH_DISPATCH
// (a GitHub token that may only run this repo's Actions), set by the deploy from the repo secret GH_DISPATCH_TOKEN.
async function startNightly(env) {
  if (!env.GH_DISPATCH) return;
  for (let k = 0; k < 3; k++) {
    try {
      const r = await fetch("https://api.github.com/repos/bmahrrr/madfut-tools/actions/workflows/update-data.yml/dispatches", {
        method: "POST", body: JSON.stringify({ ref: "main", inputs: { nightly: "yes" } }),
        headers: { Authorization: "Bearer " + env.GH_DISPATCH, Accept: "application/vnd.github+json", "User-Agent": "madfut-tools-nightly", "Content-Type": "application/json" } });
      if (r.status === 204) return;
    } catch (e) {}
    await new Promise(r => setTimeout(r, 20000));
  }
}
export default {
  async scheduled(event, env, ctx) { ctx.waitUntil(startNightly(env)); },
  async fetch(req, env) {
    if (req.method === "OPTIONS") return new Response(null, { headers: CORS });
    const url = new URL(req.url), P = url.pathname;
    try {
      if (req.method === "GET" && P === "/records") {   // the top score anyone has on each puzzle (beats a known top score = new top score)
        const r = (await env.DB.prepare("SELECT puzzle, MAX(pts) AS pts FROM scores GROUP BY puzzle").all()).results;
        return json({ records: Object.fromEntries(r.map(x => [x.puzzle, x.pts])) });
      }
      if (req.method === "POST" && P === "/hit") {   // anonymous: no names, no addresses, just a random id per browser
        let b = {}; try { b = JSON.parse(await req.text()); } catch (e) {}
        const v = String(b.v || "").replace(/[^a-z0-9]/gi, "").slice(0, 24), p = String(b.p || "").replace(/[^a-z0-9_-]/gi, "").slice(0, 20) || "other";
        const s = ["live", "beta", "test"].includes(b.s) ? b.s : "live", t = Date.now(), day = dayOf(t);
        if (v.length < 6) return json({ ok: false }, 400);
        const st = [env.DB.prepare("INSERT INTO online (vid, at, page, site) VALUES (?1, ?2, ?3, ?4) ON CONFLICT(vid) DO UPDATE SET at = ?2, page = ?3, site = ?4").bind(v, t, p, s)];
        if (!b.b) st.push(env.DB.prepare("INSERT OR IGNORE INTO seen (vid, day) VALUES (?1, ?2)").bind(v, day),
          env.DB.prepare("INSERT OR IGNORE INTO visits (day, vid, site) VALUES (?1, ?2, ?3)").bind(day, v, s),
          env.DB.prepare("INSERT INTO views (day, page, site, n) VALUES (?1, ?2, ?3, 1) ON CONFLICT(day, page, site) DO UPDATE SET n = n + 1").bind(day, p, s));
        if (Math.random() < .02) st.push(env.DB.prepare("DELETE FROM online WHERE at < ?1").bind(t - 86400e3));
        await env.DB.batch(st);
        return json({ ok: true });
      }
      if (req.method === "GET" && P === "/stats") {
        if (await sha(url.searchParams.get("key") || "") !== STATS_HASH) return json({ error: "Wrong key" }, 403);
        const t = Date.now(), q = (sql, ...a) => env.DB.prepare(sql).bind(...a).all().then(r => r.results), from = dayOf(t - 29 * 86400e3);
        return json({
          today: dayOf(t),
          online: await q("SELECT page, site, COUNT(*) AS n FROM online WHERE at > ?1 GROUP BY page, site", t - 150e3),
          days: await q("SELECT day, site, COUNT(*) AS n FROM visits WHERE day >= ?1 GROUP BY day, site ORDER BY day", from),
          fresh: await q("SELECT day, COUNT(*) AS n FROM seen WHERE day >= ?1 GROUP BY day", from),
          pages: await q("SELECT page, site, SUM(n) AS n, SUM(CASE WHEN day = ?2 THEN n ELSE 0 END) AS today FROM views WHERE day >= ?1 GROUP BY page, site", dayOf(t - 6 * 86400e3), dayOf(t)),
          total: (await env.DB.prepare("SELECT COUNT(*) AS n FROM seen").first()).n,
        });
      }
      if (req.method === "GET" && P === "/admin") {   // owner only (stats key): every Puzzles player, or one player's details with &name=
        if (await sha(url.searchParams.get("key") || "") !== STATS_HASH) return json({ error: "Wrong key" }, 403);
        await achTables(env);
        const { TOP, SETS, PZ } = await data(env), q = (sql, ...a) => env.DB.prepare(sql).bind(...a).all().then(r => r.results);
        const rec = new Map((await q("SELECT puzzle, MAX(pts) AS pts FROM scores GROUP BY puzzle")).map(r => [r.puzzle, r.pts]));
        const top = id => Math.max(TOP.get(id) || 0, rec.get(id) || 0);
        const name = (url.searchParams.get("name") || "").trim().toLowerCase();
        if (name) {
          const pl = await env.DB.prepare("SELECT pid, name, at FROM players WHERE name_lc = ?1").bind(name).first();
          if (!pl) return json({ error: "No player with that name" }, 404);
          const sc = (await q("SELECT puzzle, set_id, pts, chem, rating, team, at FROM scores WHERE pid = ?1", pl.pid)).map(r => ({ ...r, team: (() => { try { return JSON.parse(r.team); } catch (e) { return []; } })() }));
          const best = Object.fromEntries(sc.map(r => [r.puzzle, r.pts])), ev = await q("SELECT k, at FROM ach WHERE pid = ?1", pl.pid);
          const st = await env.DB.prepare("SELECT submits FROM pstats WHERE pid = ?1").bind(pl.pid).first();
          return json({ name: pl.name, joined: pl.at, submits: st ? st.submits : 0,
            scores: sc.map(r => ({ ...r, top: top(r.puzzle), band: pzBandOf(top(r.puzzle), r.pts) })).sort((a, b) => a.puzzle < b.puzzle ? -1 : 1),
            ach: { from_scores: [...pzAchFrom(best, top, SETS)], earned: ev.filter(r => !r.k.startsWith("t10:")), top10: ev.filter(r => r.k.startsWith("t10:")).length } });
        }
        const pls = await q("SELECT p.name, p.at AS joined, COUNT(s.puzzle) AS solved, COALESCE(SUM(s.pts), 0) AS pts, MAX(s.at) AS last, COALESCE(st.submits, 0) AS submits FROM players p LEFT JOIN scores s ON s.pid = p.pid LEFT JOIN pstats st ON st.pid = p.pid GROUP BY p.pid ORDER BY pts DESC, p.at ASC");
        const all = await q("SELECT p.name, s.puzzle, s.pts FROM scores s JOIN players p ON p.pid = s.pid"), by = new Map(pls.map(r => [r.name, { medals: {}, best: {} }]));
        for (const r of all) { const m = by.get(r.name); if (!m) continue; m.best[r.puzzle] = r.pts; const b = pzBandOf(top(r.puzzle), r.pts); if (b && b !== "plain") m.medals[b] = (m.medals[b] || 0) + 1; }
        const ev = new Map((await q("SELECT p.name, COUNT(*) AS n FROM ach a JOIN players p ON p.pid = a.pid WHERE a.k NOT LIKE 't10:%' GROUP BY a.pid")).map(r => [r.name, r.n]));
        return json({ puzzles: PZ.size, achievements: PZ_ACH.length, players: pls.map((r, i) => { const m = by.get(r.name);
          return { ...r, rank: i + 1, medals: m.medals, ach: pzAchFrom(m.best, top, SETS).size + (ev.get(r.name) || 0) }; }) });
      }
      if (req.method === "GET" && P === "/pct") {   // where a score sits on a puzzle, a set or overall ("Top 12%")
        const puzzle = url.searchParams.get("puzzle") || "", set = url.searchParams.get("set") || "", pts = Number(url.searchParams.get("pts")) || 0;
        const r = await pctOf(env, set, puzzle, pts);
        return json({ puzzle, set, n: r.n, above: r.above });
      }
      if (req.method === "GET" && P === "/lb") {
        const set = url.searchParams.get("set") || "all", puzzle = url.searchParams.get("puzzle") || "", me = await who(env, req);
        return json({ set, puzzle, rows: await board(env, set, puzzle), you: me ? await rankIn(env, me.pid, set, puzzle) : null, n: (await pctOf(env, set, puzzle, 0)).n });
      }
      if (req.method === "POST" && P === "/register") {
        const b = await req.json(), name = cleanName(b.name);
        if (name.length < 2) return json({ error: "Pick a name of 2 to 16 letters or numbers" }, 400);
        if (!okPin(b.pin)) return json({ error: "Your PIN needs 4 to 6 digits" }, 400);
        const taken = await env.DB.prepare("SELECT 1 FROM players WHERE name_lc = ?1").bind(name.toLowerCase()).first();
        if (taken) return json({ error: "That name is taken. If it's yours, sign in instead." }, 409);
        const pid = rand(12), salt = rand(12);
        await env.DB.prepare("INSERT INTO players (pid, name, name_lc, salt, pin_hash, at) VALUES (?1, ?2, ?3, ?4, ?5, ?6)").bind(pid, name, name.toLowerCase(), salt, await pinHash(b.pin, salt), now()).run();
        return json({ pid, name, token: await newToken(env, pid) });
      }
      if (req.method === "POST" && P === "/login") {
        const b = await req.json(), name = cleanName(b.name);
        const p = await env.DB.prepare("SELECT pid, name, salt, pin_hash, fails, locked_until FROM players WHERE name_lc = ?1").bind(name.toLowerCase()).first();
        if (!p || !okPin(b.pin)) return json({ error: "Name or PIN is wrong" }, 401);
        if (p.locked_until > Date.now()) return json({ error: `Too many wrong PINs. Try again in ${Math.ceil((p.locked_until - Date.now()) / 60e3)} min.` }, 429);
        if (await pinHash(b.pin, p.salt) !== p.pin_hash) {
          const f = p.fails + 1, lock = f >= 5 ? Date.now() + 15 * 60e3 : 0;
          await env.DB.prepare("UPDATE players SET fails = ?2, locked_until = ?3 WHERE pid = ?1").bind(p.pid, lock ? 0 : f, lock).run();
          return json({ error: lock ? "Too many wrong PINs. Try again in 15 min." : "Name or PIN is wrong" }, 401);
        }
        await env.DB.prepare("UPDATE players SET fails = 0, locked_until = 0 WHERE pid = ?1").bind(p.pid).run();
        return json({ pid: p.pid, name: p.name, token: await newToken(env, p.pid) });
      }
      const me = await who(env, req);
      if (P === "/me" || P === "/submit" || P === "/name") if (!me) return json({ error: "Please sign in again" }, 401);
      if (req.method === "GET" && P === "/me") {
        const { results } = await env.DB.prepare("SELECT puzzle, set_id, pts, team FROM scores WHERE pid = ?1").bind(me.pid).all();
        const sets = [...new Set(results.map(r => r.set_id))], ranks = { all: await rankIn(env, me.pid, "all") };
        for (const s of sets) ranks[s] = await rankIn(env, me.pid, s);
        return json(Object.assign({ name: me.name, best: Object.fromEntries(results.map(r => [r.puzzle, r.pts])), teams: Object.fromEntries(results.map(r => [r.puzzle, JSON.parse(r.team)])), ranks }, await achOf(env, me.pid).catch(() => ({}))));
      }
      if (req.method === "POST" && P === "/name") {
        const b = await req.json(), name = cleanName(b.name);
        if (name.length < 2) return json({ error: "Pick a name of 2 to 16 letters or numbers" }, 400);
        const taken = await env.DB.prepare("SELECT pid FROM players WHERE name_lc = ?1").bind(name.toLowerCase()).first();
        if (taken && taken.pid !== me.pid) return json({ error: "That name is taken" }, 409);
        await env.DB.prepare("UPDATE players SET name = ?2, name_lc = ?3 WHERE pid = ?1").bind(me.pid, name, name.toLowerCase()).run();
        return json({ ok: true, name });
      }
      if (req.method === "POST" && P === "/submit") {
        const b = await req.json(), D = await data(env), hit = D.PZ.get(b.puzzle);
        if (!hit) return json({ error: "Unknown puzzle" }, 400);
        const slots = D.FORMS[hit.pz.formation];
        if (!Array.isArray(b.team) || b.team.length !== slots.length) return json({ error: "Fill every spot" }, 400);
        const team = b.team.map(id => D.BYID.get(String(id)) || null);
        if (team.some(c => !c)) return json({ error: "Unknown card" }, 400);
        const sc = pzScore(hit.pz, slots, team);
        if (!sc.ok) return json({ error: sc.why, chem: sc.total }, 400);
        const old = await env.DB.prepare("SELECT pts, at FROM scores WHERE pid = ?1 AND puzzle = ?2").bind(me.pid, b.puzzle).first();
        if (!old || sc.pts > old.pts)
          await env.DB.prepare("INSERT INTO scores (pid, puzzle, set_id, pts, chem, rating, team, at) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8) ON CONFLICT(pid, puzzle) DO UPDATE SET pts = ?4, chem = ?5, rating = ?6, team = ?7, at = ?8")
            .bind(me.pid, b.puzzle, hit.set, sc.pts, sc.total, sc.rating, JSON.stringify(b.team), now()).run();
        const best = Math.max(sc.pts, old ? old.pts : 0), rk = { puzzle: await rankIn(env, me.pid, hit.set, b.puzzle), set: await rankIn(env, me.pid, hit.set), all: await rankIn(env, me.pid, "all") };
        let ach = {};
        try {   // achievements from this squad, the ranks it reached, the top 10% on this puzzle, and the squads sent so far
          await achTables(env);
          const t = Date.now(), at = now(), top = Math.max(D.TOP.get(b.puzzle) || 0, ((await env.DB.prepare("SELECT MAX(pts) AS m FROM scores WHERE puzzle = ?1").bind(b.puzzle).first()) || {}).m || 0);
          const keys = pzAchEvent({ pz: hit.pz, tier: hit.tier, sc, top, prev: old ? { pts: old.pts, at: Date.parse(old.at) } : null, now: t, undo: b.undo !== false,
            rank: { puzzle: rk.puzzle && rk.puzzle.rank, set: rk.set && rk.set.rank, all: rk.all && rk.all.rank } });
          const pc = await env.DB.prepare("SELECT COUNT(*) AS n, SUM(CASE WHEN pts > ?2 THEN 1 ELSE 0 END) AS above FROM scores WHERE puzzle = ?1").bind(b.puzzle, best).first();
          if (pc && pc.n && pzTopPctOf(pc.above || 0, pc.n) <= 10) keys.push("t10:" + b.puzzle);
          const st = await env.DB.prepare("INSERT INTO pstats (pid, submits) VALUES (?1, 1) ON CONFLICT(pid) DO UPDATE SET submits = submits + 1 RETURNING submits").bind(me.pid).first();
          if (st && st.submits >= 100) keys.push("grinder");
          if (keys.length) await env.DB.batch(keys.map(k => env.DB.prepare("INSERT OR IGNORE INTO ach (pid, k, at) VALUES (?1, ?2, ?3)").bind(me.pid, k, at)));
          const A = await achOf(env, me.pid);
          if (A.t10 >= 10 && !A.ach.elite) { await env.DB.prepare("INSERT OR IGNORE INTO ach (pid, k, at) VALUES (?1, 'elite', ?2)").bind(me.pid, at).run(); A.ach.elite = at; }
          ach = A;
        } catch (e) {}
        return json(Object.assign({ ok: true, pts: sc.pts, best, chem: sc.total }, rk, ach));
      }
      return json({ error: "not found" }, 404);
    } catch (e) { return json({ error: String(e.message || e) }, 500); }
  },
};
