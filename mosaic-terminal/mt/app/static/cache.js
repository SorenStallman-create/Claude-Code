// Client cache for the app: stale-while-revalidate for GET /api/*, request de-dup, idle prefetch, lazy module loading.
// Layers: memory (instant, this session) -> localStorage (survives restarts, 3 MB cap, oldest evicted first).
// Every entry keeps its fetch time t, so the UI can say "cached 12s ago" next to the source/as-of line.
// ?mock=1 uses its own key prefix so sample data never lands in the real cache.
const MOCK = new URLSearchParams(location.search).get('mock') === '1';
const LS_P = MOCK ? 'mosaic.m.' : 'mosaic.c.', LS_CAP = 3e6, LS_MAX = 3e5;
export const FRESH_MS = 10000; // a copy younger than this is served as current: no network at all
const mem = new Map();         // path -> { t, env, fresh: bool }
const flying = new Map();      // path -> Promise (concurrent identical GETs share one request)
export const NO_CACHE = /^\/api\/(health|tradecheck|update|search)/;

// This namespace excludes forecasts and ledger results predating input provenance.
const versioned = (path) => /^\/api\/(forecast|forward)(?:\?|$)/.test(path);
const lsKey = (path) => LS_P + (versioned(path) ? 'forecast-input-v2.' : '') + path;
const lsGet = (path) => { try { const v = JSON.parse(localStorage.getItem(lsKey(path))); return v && v.env ? v : null; } catch { return null; } };
const expired = (e) => {
  const until = e?.env?.data?.fresh_until_epoch;
  return Number.isFinite(until) && Date.now() >= until * 1000;
};
const withExpiry = (e) => expired(e) && !e.env.stale
  ? { ...e, env: { ...e.env, stale: true } } : e;
function lsPut(path, t, env) {
  try {
    const s = JSON.stringify({ t, env });
    if (s.length > LS_MAX) { localStorage.removeItem(lsKey(path)); return; }
    localStorage.setItem(lsKey(path), s);
    if (Math.random() > 0.15) return; // eviction scan is O(n): run on a sample of writes
    const rows = [];
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i); if (!k.startsWith(LS_P)) continue;
      const v = localStorage.getItem(k); let tt = 0; try { tt = JSON.parse(v).t; } catch { /* corrupt: evict first */ }
      rows.push({ k, t: tt, n: v.length });
    }
    let tot = rows.reduce((a, r) => a + r.n, 0);
    for (const r of rows.sort((a, b) => a.t - b.t)) { if (tot <= LS_CAP) break; localStorage.removeItem(r.k); tot -= r.n; }
  } catch { /* quota or private mode: caching is best effort */ }
}

/** Saved copy {t, env} or null: memory first, then localStorage. */
export function get(path) {
  const m = mem.get(path); if (m) return withExpiry(m);
  const c = lsGet(path); if (c) { const e = { t: c.t, env: c.env }; mem.set(path, e); return withExpiry(e); }
  return null;
}
export function put(path, env) {
  const t = Date.now(); mem.set(path, { t, env });
  if (mem.size > 150) mem.delete(mem.keys().next().value);
  lsPut(path, t, env); return t;
}
/** A copy younger than FRESH_MS (never a stale/offline envelope), else null. */
export function fresh(path) { const m = mem.get(path); return m && Date.now() - m.t < FRESH_MS && !m.env.stale && !m.env.offline && !expired(m) ? m : null; }
/** After a write or a manual reload: keep copies for instant paint but make the next read go to the network. */
export function bust() { for (const m of mem.values()) m.t = 0; }
/** Share one in-flight promise per key. */
export function once(key, make) {
  let p = flying.get(key); if (p) return p;
  p = make(); flying.set(key, p); const done = () => flying.delete(key); p.then(done, done); return p;
}
/** '12s ago', '5 min ago', '3 h ago' */
export function ago(t) {
  const s = Math.max(0, Math.round((Date.now() - t) / 1000));
  return s < 90 ? s + 's ago' : s < 5400 ? Math.round(s / 60) + ' min ago' : s < 129600 ? Math.round(s / 3600) + ' h ago' : Math.round(s / 86400) + ' d ago';
}

/* ---- idle work ---- */
export const idle = (f, timeout = 1500) => (window.requestIdleCallback ? requestIdleCallback(f, { timeout }) : setTimeout(f, 200));

/* ---- lazy modules: one dynamic import each, cached; preloaded when the browser is idle ---- */
const mods = {};
const SRC = { globe: './globe.js', tessera: './tessera.js', web: './web.js', calibration: './calibration.js', fan: './fan.js', ops: './ops.js', viz: './viz.js' };
export const lazy = (name) => (mods[name] ||= import(SRC[name]));
export const preloadModules = (names = ['viz', 'tessera', 'web', 'globe']) => names.forEach((n, i) => idle(() => lazy(n).catch(() => { delete mods[n]; }), 3000 + i * 400));

/* ---- prefetch: warm memory + localStorage for other views; low priority, at most 2 requests at a time, skipped when hidden ---- */
const asked = new Map(); // path -> time asked
let active = 0; const waiting = [];
export function prefetch(paths, fetcher, minGapMs = 15000) {
  for (const p of paths) {
    if (fresh(p) || NO_CACHE.test(p)) continue;
    if (Date.now() - (asked.get(p) || 0) < minGapMs) continue;
    asked.set(p, Date.now()); waiting.push(p);
  }
  pump(fetcher);
}
function pump(fetcher) {
  while (active < 2 && waiting.length) {
    const p = waiting.shift(); active++;
    Promise.resolve(fetcher(p)).catch(() => {}).finally(() => { active--; pump(fetcher); });
  }
}

/* ---- view transitions: hard cap (the stylesheet says 200 ms in, 120 ms out; we want <= 120 ms total) ---- */
export function capTransitions() {
  const st = document.createElement('style');
  st.textContent = '::view-transition-old(view){animation-duration:70ms!important}::view-transition-new(view){animation-duration:120ms!important}';
  document.head.appendChild(st);
}
