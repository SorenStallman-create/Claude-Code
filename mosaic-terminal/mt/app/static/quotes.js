// Shared quote cache: one chunked, de-duplicated, cached fetch path for the watchlist, heatmap and ticker tape.
// The server answers at most 40 symbols per /api/quote call, so any list is split into CHUNK-sized calls that run in parallel.
// A symbol is re-fetched only when its cached row is older than maxAge; concurrent callers share in-flight requests.
const CHUNK = 40, LS = 'mosaic.qc', LS_MAX = 600;
const Q = new Map();        // symbol (as typed) -> { row, t }
const flying = new Map();   // symbol -> Promise
export const qmeta = { source: '', as_of: '', market_state: null, t: 0 };
const KEEP = ['symbol', 'query', 'name', 'price', 'change', 'change_pct', 'prev_close', 'volume', 'wk52_low', 'wk52_high', 'pct_from_52w_high', 'ret_1w_pct', 'ret_1m_pct', 'ret_ytd_pct', 'market_state', 'source', 'as_of'];
const slim = (r) => { const o = {}; for (const k of KEEP) if (r[k] != null) o[k] = r[k]; return o; };

// last good rows persist across reloads: instant paint (flagged stale: t = 0) and a usable offline fallback
try {
  const s = JSON.parse(localStorage.getItem(LS));
  if (s && s.rows) { for (const [k, r] of Object.entries(s.rows)) Q.set(k, { row: r, t: 0 }); Object.assign(qmeta, s.meta || {}, { t: 0 }); }
} catch { /* corrupt or private mode */ }
let saveT = 0;
function persist() {
  clearTimeout(saveT);
  saveT = setTimeout(() => {
    try {
      const rows = {}; let n = 0;
      for (const [k, v] of [...Q].sort((a, b) => b[1].t - a[1].t)) { if (n++ >= LS_MAX) break; rows[k] = slim(v.row); }
      localStorage.setItem(LS, JSON.stringify({ rows, meta: { source: qmeta.source, as_of: qmeta.as_of, market_state: qmeta.market_state } }));
    } catch { /* quota */ }
  }, 800);
}

export const peekQuote = (s) => Q.get(s)?.row || null;
export const hasQuote = (s) => Q.has(s);
/** previous price of a symbol (before the latest refresh), for flash-on-change */
export const prevPrice = (s) => Q.get(s)?.prev ?? null;

/** syms -> Map(sym -> row). Rows for symbols the server could not price are absent. Throws only if nothing at all could be had. */
export async function getQuotes(api, syms, { maxAge = 20000, force = false } = {}) {
  const want = [...new Set(syms)], now = Date.now();
  const need = want.filter((s) => !flying.has(s) && (force || !Q.has(s) || now - Q.get(s).t > maxAge));
  const calls = [];
  for (let i = 0; i < need.length; i += CHUNK) {
    const part = need.slice(i, i + CHUNK);
    const p = api('/api/quote?syms=' + encodeURIComponent(part.join(','))).then((env) => {
      const t = Date.now(), rows = Array.isArray(env.data) ? env.data : [], by = new Map();
      for (const r of rows) { if (r.price != null) by.set(r.query || r.symbol, r); }
      for (const s of part) {
        const row = by.get(s), old = Q.get(s);
        if (row) Q.set(s, { row, t, prev: old && old.row.price !== row.price ? old.row.price : old?.prev ?? null });
        else Q.delete(s);
      }
      const r0 = rows[0];
      if (r0) { qmeta.source = String(r0.source || env.source || '').split('(')[0].trim(); qmeta.as_of = r0.as_of || env.as_of || ''; qmeta.t = t; }
      const ms = rows.find((r) => r.symbol === 'QQQ' || r.symbol === 'SPY')?.market_state || r0?.market_state; if (ms) qmeta.market_state = ms;
      persist();
    }).finally(() => part.forEach((s) => flying.delete(s)));
    part.forEach((s) => flying.set(s, p));
    calls.push(p);
  }
  const wait = [...new Set(want.map((s) => flying.get(s)).filter(Boolean))];
  const res = await Promise.allSettled(wait.length ? wait : calls);
  const out = new Map(want.filter((s) => Q.has(s)).map((s) => [s, Q.get(s).row]));
  if (!out.size && want.length && res.length && res.every((r) => r.status === 'rejected')) throw res[0].reason;
  return out;
}
/** forget one symbol (removed from the watchlist) */
export const dropQuote = (s) => { Q.delete(s); };
