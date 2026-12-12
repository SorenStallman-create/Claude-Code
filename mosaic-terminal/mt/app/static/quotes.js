// Shared quote cache: one chunked, de-duplicated, cached fetch path for the watchlist, heatmap and ticker tape.
// The server answers at most 40 symbols per /api/quote call, so any list is split into CHUNK-sized calls that run in parallel.
// Refresh stale or expired rows. Concurrent callers share in-flight requests.
import { MOCK } from './api.js';

// Ignore the legacy shared key: its origin cannot be verified.
const CHUNK = 40, LS = MOCK ? 'mosaic.qc.mock' : 'mosaic.qc.live', LS_MAX = 600;
const Q = new Map();        // symbol (as typed) -> { row, t }
const flying = new Map();   // symbol -> Promise
export const qmeta = { source: '', as_of: '', market_state: null, t: 0 };
const KEEP = ['symbol', 'query', 'name', 'price', 'change', 'change_pct', 'prev_close', 'volume', 'wk52_low', 'wk52_high', 'pct_from_52w_high', 'ret_1w_pct', 'ret_1m_pct', 'ret_ytd_pct', 'market_state', 'source', 'as_of'];
const slim = (r) => { const o = {}; for (const k of KEEP) if (r[k] != null) o[k] = r[k]; return o; };

// last good rows persist across reloads: instant paint (flagged stale: t = 0) and a usable offline fallback
try {
  const s = JSON.parse(localStorage.getItem(LS));
  if (s && s.rows) { for (const [k, r] of Object.entries(s.rows)) Q.set(k, { row: { ...r, stale: true }, t: 0 }); Object.assign(qmeta, s.meta || {}, { t: 0 }); }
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
function markStale(s) {
  const old = Q.get(s);
  if (old) Q.set(s, { row: { ...old.row, stale: true }, t: 0 });
}

/** Keep the last known price marked stale on a partial or failed refresh. */
export async function getQuotes(api, syms, { maxAge = 20000, force = false } = {}) {
  const want = [...new Set(syms)], now = Date.now();
  const need = want.filter((s) => !flying.has(s) && (force || !Q.get(s)?.t || now - Q.get(s).t > maxAge));
  const calls = [];
  for (let i = 0; i < need.length; i += CHUNK) {
    const part = need.slice(i, i + CHUNK);
    const p = api('/api/quote?syms=' + encodeURIComponent(part.join(','))).then((env) => {
      const t = Date.now(), rows = Array.isArray(env.data) ? env.data : [], by = new Map();
      for (const r of rows) { if (r.price != null) by.set(r.query || r.symbol, r); }
      for (const s of part) {
        const row = by.get(s);
        if (!row) { markStale(s); continue; }
        const stale = !!(env.offline || env.stale || row.stale || row.warnings?.some((w) => /^(STALE:|last trade )/i.test(w)));
        Q.set(s, { row: { ...row, stale }, t: stale ? 0 : t });
      }
      const r0 = rows[0];
      if (r0) { qmeta.source = String(r0.source || env.source || '').split('(')[0].trim(); qmeta.as_of = r0.as_of || env.as_of || ''; qmeta.t = t; }
      const ms = rows.find((r) => r.symbol === 'QQQ' || r.symbol === 'SPY')?.market_state || r0?.market_state; if (ms) qmeta.market_state = ms;
      persist();
    }).catch((err) => {
      part.forEach(markStale);
      throw err;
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
