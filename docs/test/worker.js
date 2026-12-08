// Runs the exact My Club solver off the main thread so the page stays responsive.
importScripts("engine.js?v=20261209b");
let S = null;
// The C solver compiled to WebAssembly: same answers as Solver, about 3x faster. Falls back to Solver if it can't load.
let WX = null;
const wasmReady = fetch("game.wasm").then(r => r.arrayBuffer()).then(b => WebAssembly.instantiate(b, {})).then(m => { WX = m.instance.exports; }).catch(() => {});
function wput(A, B) {
  const v = new Int32Array(WX.memory.buffer, WX.inbuf(), 88);
  A.forEach((e, i) => { v[3 * i] = e.a; v[3 * i + 1] = e.c; v[3 * i + 2] = e.d; v[66 + i] = e.t; });
  B.forEach((e, i) => { v[33 + 3 * i] = e.a; v[33 + 3 * i + 1] = e.c; v[33 + 3 * i + 2] = e.d; v[77 + i] = e.t; });
}
const fastLevel = (A, B, f) => { if (WX) { wput(A, B); return WX.run_level(f); } return new Solver(A, B, f).level(); };
const OUT3 = { "-1": 0, 0: 2, 1: 3 };     // run_outcome -1/0/1 -> Solver.outcome() 0 / 2 / 3
const fastOutcome = (A, B, f) => { if (WX) { wput(A, B); return OUT3[WX.run_outcome(f)]; } return new Solver(A, B, f).outcome(); };
// Match Helper works on win / draw / loss only (level 3 / 2 / 0) and, for leads, only checks which moves keep
// the best result reachable - far quicker than scoring every move exactly (fits the 30-second move timer).
const thrOf = v => (v >= 3 ? 1 : v === 2 ? 0 : -1);
onmessage = async (e) => {
  const m = e.data;
  await wasmReady;
  try {
    if (m.type === "solve") {                 // My Club Compare: full result with margins
      const res = [0, 1].map(f => fastLevel(m.A, m.B, f));
      postMessage({ id: m.id, ok: true, result: res });
    } else if (m.type === "start") {          // new match, or a card swapped mid-match: solve from the current state
      S = new Solver(m.A, m.B, m.first);
      postMessage({ id: m.id, ok: true, result: S.outcome(m.ma ?? 2047, m.mb ?? 2047, m.d ?? 0) });
    } else if (m.type === "o2") {             // win/draw/loss (3/2/0) for both lead orders, for the key-card check
      postMessage({ id: m.id, ok: true, result: [0, 1].map(f => fastOutcome(m.A, m.B, f)) });
    } else if (m.type === "lv1") {            // Beat a team: one lead order, exact margin level 0..4
      postMessage({ id: m.id, ok: true, result: fastLevel(m.A, m.B, m.f) });
    } else if (m.type === "pv") {             // the perfect game, move by move (both sides play perfectly)
      const P = new Solver(m.A, m.B, m.first), steps = [];
      let ma = 2047, mb = 2047, d = 0;
      for (let n = 0; n < 10; n++) {
        const aLeads = (n % 2 === 0) === (m.first === 0);
        let best = null;
        if (aLeads) {                         // you lead: the lead that keeps your best result, then wins its round most often
          const V = P.outcome(ma, mb, d), thr = thrOf(V);
          for (let i = 0; i < 11; i++) if (ma >> i & 1) for (let s = 0; s < 3; s++) {
            let ok = true, worst = null;
            for (let j = 0; j < 11 && ok; j++) if (mb >> j & 1) {
              const r = P.duel(i, j, s, true); ok = P.win(ma & ~(1 << i), mb & ~(1 << j), d + r, thr);
            }
            if (!ok) continue;
            for (let j = 0; j < 11; j++) if (mb >> j & 1) {          // their best answer to it
              const r = P.duel(i, j, s, true), v = P.outcome(ma & ~(1 << i), mb & ~(1 << j), d + r);
              const k = [v, r, -P.TB[j]];
              if (!worst || k[0] < worst.k[0] || (k[0] === worst.k[0] && (k[1] < worst.k[1] || (k[1] === worst.k[1] && k[2] > worst.k[2])))) worst = { j, r, k };
            }
            const key = [worst.r, -P.TA[i]];
            if (!best || key[0] > best.key[0] || (key[0] === best.key[0] && key[1] > best.key[1])) best = { i, s, j: worst.j, r: worst.r, key };
          }
        } else {                              // they lead: the lead that holds you lowest; you answer with your best reply
          for (let j = 0; j < 11; j++) if (mb >> j & 1) for (let s = 0; s < 3; s++) {
            let rep = null;
            for (let i = 0; i < 11; i++) if (ma >> i & 1) {
              const r = P.duel(i, j, s, false), v = P.outcome(ma & ~(1 << i), mb & ~(1 << j), d + r);
              const k = [v, r, -P.TA[i]];
              if (!rep || k[0] > rep.k[0] || (k[0] === rep.k[0] && (k[1] > rep.k[1] || (k[1] === rep.k[1] && k[2] > rep.k[2])))) rep = { i, r, k };
            }
            const key = [rep.k[0], rep.r, P.TB[j]];
            if (!best || key[0] < best.key[0] || (key[0] === best.key[0] && (key[1] < best.key[1] || (key[1] === best.key[1] && key[2] < best.key[2])))) best = { i: rep.i, s, j, r: rep.r, key };
          }
        }
        steps.push({ lead: aLeads ? "A" : "B", i: best.i, j: best.j, s: best.s, r: best.r });
        ma &= ~(1 << best.i); mb &= ~(1 << best.j); d += best.r;
      }
      const ai = 31 - Math.clz32(ma), bi = 31 - Math.clz32(mb), gap = P.TA[ai] - P.TB[bi];
      const tb = d >= -1 && d <= 1 ? (gap > 5 ? 1 : gap < -5 ? -1 : 0) : 0;
      postMessage({ id: m.id, ok: true, result: { steps, ai, bi, gap, tb, d } });
    } else if (m.type === "bAnswer") {        // Play mode: their perfect answer to your lead (i, s)
      const { ma, mb, d, i, s: st } = m; let best = null;
      for (let j = 0; j < 11; j++) if (mb >> j & 1) {
        const r = S.duel(i, j, st, true), v = S.outcome(ma & ~(1 << i), mb & ~(1 << j), d + r), k = [v, r, -S.TB[j]];
        if (!best || k[0] < best.k[0] || (k[0] === best.k[0] && (k[1] < best.k[1] || (k[1] === best.k[1] && k[2] > best.k[2])))) best = { j, r, k };
      }
      postMessage({ id: m.id, ok: true, result: { j: best.j, r: best.r } });
    } else if (m.type === "bLead") {          // Play mode: their perfect lead (the one that holds you lowest after your best reply)
      const { ma, mb, d } = m; let best = null;
      for (let j = 0; j < 11; j++) if (mb >> j & 1) for (let st = 0; st < 3; st++) {
        let rep = null;
        for (let i = 0; i < 11; i++) if (ma >> i & 1) {
          const r = S.duel(i, j, st, false), v = S.outcome(ma & ~(1 << i), mb & ~(1 << j), d + r), k = [v, r, -S.TA[i]];
          if (!rep || k[0] > rep.k[0] || (k[0] === rep.k[0] && (k[1] > rep.k[1] || (k[1] === rep.k[1] && k[2] > rep.k[2])))) rep = { i, r, k };
        }
        const key = [rep.k[0], rep.r, S.TB[j]];
        if (!best || key[0] < best.key[0] || (key[0] === best.key[0] && (key[1] < best.key[1] || (key[1] === best.key[1] && key[2] < best.key[2])))) best = { j, s: st, key };
      }
      postMessage({ id: m.id, ok: true, result: { j: best.j, s: best.s } });
    } else if (m.type === "bLeads") {         // Play mode: every lead they could make, with the result it holds you to (lower is better for them)
      const { ma, mb, d } = m, out = [];
      for (let j = 0; j < 11; j++) if (mb >> j & 1) for (let st = 0; st < 3; st++) {
        let rep = null;
        for (let i = 0; i < 11; i++) if (ma >> i & 1) {
          const r = S.duel(i, j, st, false), v = S.outcome(ma & ~(1 << i), mb & ~(1 << j), d + r);
          if (!rep || v > rep.v || (v === rep.v && r > rep.r)) rep = { v, r };
        }
        out.push({ j, s: st, v: rep.v, r: rep.r });
      }
      postMessage({ id: m.id, ok: true, result: out });
    } else if (m.type === "value") {
      postMessage({ id: m.id, ok: true, result: S.outcome(m.ma, m.mb, m.d) });
    } else if (m.type === "leads") {          // leads for side A that keep the best reachable result
      const { ma, mb, d } = m, V = S.outcome(ma, mb, d), thr = thrOf(V), out = [];
      for (let i = 0; i < 11; i++) {
        if (!(ma >> i & 1)) continue;
        for (let s = 0; s < 3; s++) {
          let ok = true, worst = 1, wins = 0, n = 0;
          for (let k = 0; k < 11; k++) if (mb >> k & 1) {
            const r = S.duel(i, k, s, true); n++; if (r > 0) wins++; if (r < worst) worst = r;
            if (ok) ok = S.win(ma & ~(1 << i), mb & ~(1 << k), d + r, thr);
          }
          out.push({ i, s, value: ok ? V : V - 1, worst, share: n ? wins / n : 0 });
        }
      }
      // owner (Dec 2026): among leads that keep the best result, win the game as soon as possible: a lead that wins this
      // round whatever they answer first, then one that can't lose it, then the one that beats most of their cards;
      // only then keep high tiebreak cards for later (before: the lowest tiebreak card first, often a throwaway lead)
      out.sort((x, y) => (y.value - x.value) || (y.worst - x.worst) || (y.share - x.share) || (S.TA[x.i] - S.TA[y.i]));
      postMessage({ id: m.id, ok: true, result: out });
    } else if (m.type === "answers") {        // answers for side A to B's lead (j, s)
      const { ma, mb, d, j, s } = m; const out = [];
      for (let i = 0; i < 11; i++) {
        if (!(ma >> i & 1)) continue;
        const r = S.duel(i, j, s, false);
        out.push({ i, r, value: S.outcome(ma & ~(1 << i), mb & ~(1 << j), d + r) });
      }
      out.sort((x, y) => (y.value - x.value) || (y.r - x.r) || (S.TA[x.i] - S.TA[y.i]));
      postMessage({ id: m.id, ok: true, result: out });
    }
  } catch (err) { postMessage({ id: m.id, ok: false, error: String(err) }); }
};
