import { get as cGet, put as cPut, fresh as cFresh, bust, once, NO_CACHE } from './cache.js';
// API client. ?mock=1 serves ./mock/*.json so the UI runs without the Python server.
export const MOCK = new URLSearchParams(location.search).get('mock') === '1';
export const meta = { latency: null, asOf: null, health: null };
const listeners = new Set();
export const onMeta = (f) => listeners.add(f);
const ping = () => listeners.forEach((f) => f());

const MOCK_DELAY = +new URLSearchParams(location.search).get('delay') || 0; // ?mock=1&delay=150: simulate a slow backend (adds ms to each call, no per-file memo)
const cache = {};
const mj = (name) => { if (MOCK_DELAY) delete cache[name]; return (cache[name] ||= fetch('./mock/' + name + '.json').then((r) => { if (!r.ok) throw new Error('mock/' + name + '.json missing'); return r.json(); })); };
const hash = (s) => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
const extraModels = [];
const RANGE_N = { '1mo': 21, '3mo': 63, '6mo': 126, '1y': 252, '5y': 1260, max: 1e9 };

// Mock-only: a distinct, repeatable series per symbol built from QQQ's (beta, own noise); the last 20 days get a selloff-style tightening so the Correlation web has something to show.
const MOCK_BETA = { QLD: [2, 0.0004], SPY: [0.85, 0.003], XLK: [0.95, 0.004], XLF: [0.55, 0.007], XLE: [0.3, 0.012], XLV: [0.3, 0.007], XLU: [0.15, 0.007], GLD: [0.0, 0.009], BIL: [0, 0.00012] };
function mockSeries(sym, qc) {
  const m = MOCK_BETA[sym]; if (!m) return qc.map((v) => +v.toFixed(2));
  let s = hash(sym) || 1; const rnd = () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296 - 0.5) * 3.46;
  let p = 100; const out = [p];
  for (let i = 1; i < qc.length; i++) {
    const tail = i >= qc.length - 20, r = qc[i] / qc[i - 1] - 1;
    p *= 1 + (tail && sym !== 'GLD' && sym !== 'BIL' ? m[0] * 1.15 : m[0]) * r + rnd() * m[1] * (tail ? 0.45 : 1); out.push(+p.toFixed(4));
  }
  return out;
}
async function mockApi(path, method, body) {
  const u = new URL(path, location.href), p = u.pathname, q = u.searchParams;
  await new Promise((r) => setTimeout(r, 25 + (hash(p) % 40) + MOCK_DELAY));
  const ok = (data, extra = {}) => ({ ok: true, data, warnings: data?.warnings && Array.isArray(data.warnings) ? data.warnings : [], source: data?.source, as_of: data?.as_of, ...extra });
  if (p === '/api/globe/groups') return ok({ industries: [{ name: 'Airlines', n: 5 }, { name: 'Banks—Diversified', n: 6 }], hubs: [{ id: 'london', name: 'London', lat: 51.5, lon: -0.12, n: 8, q: 'london uk united kingdom' }, { id: 'australia', name: 'Australia', lat: -33.9, lon: 151.2, n: 3, q: 'australia sydney' }] });
  if (p === '/api/globe/links') return ok({ built: 'mock', stats: { mock: true }, filings: { NVDA: { s: 'ok', f: '10-K', d: '2026-02-25', u: '' } }, named: { PLD: [{ name: 'Amazon', rel: 'cus', q: 'mock sentence' }] }, supply: [{ a: 'TSM', b: 'NVDA', t: 's', disclosed_by: ['NVDA'], src: '10-K filed mock', url: '', q: 'mock: we rely on third-party foundries such as TSMC' }], peers: [{ a: 'NVDA', b: 'AMD', t: 'c', tier: 'peer', src: 'mock group' }] });
  if (p === '/api/globe/batch') { const k = q.get('key'); return ok({ companies: ['AAA', 'BBB', 'CCC'].map((s, i) => ({ sym: s + (k || '').slice(0, 1).toUpperCase(), name: s + ' Corp (mock)', sector: 'Industrials', city: 'Somewhere', lat: 40 + i * 4, lon: -75 + i * 6, cap: 20 + i * 30, us: true })), hub: k === 'london' ? { lat: 51.5, lon: -0.12 } : null, warnings: [] }); }
  if (p === '/api/search') { const k = (q.get('q') || '').toLowerCase(); return ok({ results: k.length > 1 ? [{ sym: 'PLTR', name: 'Palantir Technologies Inc. (mock)', exch: 'NASDAQ', type: 'EQUITY' }].filter((r) => (r.sym + r.name).toLowerCase().includes(k)) : [] }); }
  if (p === '/api/company') { const s = (q.get('sym') || '').toUpperCase(), h = hash(s); return ok({ company: { sym: s, name: s + ' (mock)', sector: 'Software', city: 'Miami', lat: 25.77, lon: -80.19, cap: null, us: true }, peers: [{ sym: 'AMD' }, { sym: 'NVDA' }, { sym: 'NEWCO', name: 'Newco (mock)', sector: 'Software', city: 'Denver', lat: 39.7 + (h % 3), lon: -105, cap: 40, us: true }], warnings: ['mock data'] }); }
  if (p === '/api/update') return ok({ running: false, available: true, rc: null, log: [] });
  if (p === '/api/health') return ok(await mj('health'));
  if (p === '/api/s1') return ok(await mj('s1'));
  if (p === '/api/forward') return ok(await mj('forward'));
  if (p === '/api/next') return ok(await mj('next'));
  if (p === '/api/positions') return ok(await mj('positions'));
  if (p === '/api/quote') {
    const rows = await mj('quote'), want = (q.get('syms') || '').split(',').filter(Boolean), base = rows[0];
    return ok(want.map((s) => {
      const r = rows.find((x) => x.symbol === s); if (r) return r;
      const h = hash(s), px = 40 + (h % 400), c = ((h % 700) - 330) / 100;
      return { ...base, symbol: s, name: s + ' (mock)', price: px, change: px * c / 100, change_pct: c, wk52_low: px * 0.7, wk52_high: px * 1.18, pct_from_52w_high: -((h % 150) / 10) };
    }), { source: base.source, as_of: base.as_of });
  }
  if (p === '/api/bars') {
    const b = await mj('bars'), n = Math.min(RANGE_N[q.get('range') || '1y'] || 252, b.dates.length), sym = q.get('sym') || 'QQQ';
    return ok({ sym, dates: b.dates.slice(-n), close: mockSeries(sym, b.close).slice(-n) }, { source: 'mock', as_of: b.dates[b.dates.length - 1] });
  }
  if (p === '/api/forecast') { const d = await mj('forecast'); return ok({ ...d, symbol: q.get('sym') || d.symbol, record: d.record ?? { cov90: d.track_record.coverage_90_pct, cov50: d.track_record.coverage_50_pct, n: d.track_record.n, label: 'miscalibrated', as_of: '2026-12-04' } }); }
  if (p === '/api/scout' || p === '/api/drops') { const d = await mj('scout'); return ok(p === '/api/drops' ? { rows: d.drops.map((r, i) => ({ sym: r.symbol, drop_1d: (r.chg_1d_pct || -1) / 100, drop_5d: r.drop_pct / 200, off_20d_high: r.drop_pct / 100, above_200d: true, vol_60d: 0.3, rank: i + 1 })), state: 'STRESS', breadth_panic: 0.2, universe_n: 100, tag: 'UNPROVEN', evidence: 'UNPROVEN: no edge found (mock data)', rule: d.drops_rule, as_of: d.as_of, warnings: [], source: 'mock' } : { ...d, rows: d.scout, source: 'mock' }); }
  if (p === '/api/calendar') {
    const day = (k) => new Date(Date.now() + k * 864e5).toISOString().slice(0, 10);
    return ok({ events: [[1, 'Initial jobless claims', 'medium', '08:30'], [2, 'CPI (Consumer Price Index)', 'high', '08:30'], [3, 'Producer price index', 'medium', '08:30'], [5, 'Retail sales', 'medium', '08:30'], [6, 'FOMC rate decision', 'high', '14:00'], [8, 'Housing starts', 'medium', '08:30'], [9, 'PCE price index', 'high', '08:30'], [11, 'Consumer sentiment', 'medium', '10:00'], [13, 'GDP (advance)', 'high', '08:30']].map(([k, title, importance, time_et]) => ({ date: day(k), title, importance, time_et, source: 'mock' })), warnings: [], source: 'mock calendar', as_of: day(0) });
  }
  if (p === '/api/macro') return ok(await mj('macro'));
  if (p === '/api/sectors') { const d = await mj('sectors'), w = q.get('w') || '1d'; return ok({ ...(d[w] || d['1d']), warnings: d.warnings, source: d.source, as_of: d.as_of }); }
  if (p === '/api/news') return ok(await mj('news'));
  if (p === '/api/flows') return ok(await mj('flows'));
  if (p === '/api/movers') return ok(await mj('movers'));
  if (p === '/api/picks') return ok(await mj('picks'));
  if (p === '/api/models' && method === 'GET') return ok([...(await mj('models')), ...extraModels]);
  if (p === '/api/models' && method === 'POST') {
    if (!body?.code?.includes('def signal')) throw new Error('validation failed: code must define signal(d)');
    const id = (body.name || 'model').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || 'model';
    const row = { id, name: body.name, description: 'user plugin (mock)', kind: 'plugin', file: '/Users/soren/.mosaic/models/' + id + '.py', default_symbol: 'QQQ' };
    extraModels.push(row); return ok(row);
  }
  let m = p.match(/^\/api\/models\/([^/]+)\/code$/);
  if (m) { const c = await mj('code'); return ok({ id: m[1], code: c[m[1]] || c._default }); }
  if (p === '/api/backtest') {
    const id = q.get('model'), file = id === 's1' ? 'backtest_s1' : id === 'leaky' ? 'backtest_leaky' : 'backtest_example_trend_vol';
    const d = JSON.parse(JSON.stringify(await mj(file)));
    const ms = [...(await mj('models')), ...extraModels]; const mm = ms.find((x) => x.id === id);
    d.model = { id, name: mm ? mm.name : id }; d.sym = q.get('sym') || 'QQQ'; d.params.cost_bps = +q.get('cost_bps') || 5; d.params.cash = q.get('cash') || 'tbill';
    if (q.get('tax') === '0') { delete d.series.equity_after_tax; delete d.after_tax; }
    return ok(d, { source: 'mock backtest (synthetic series)', as_of: d.window.last });
  }
  if (p === '/api/robust') {
    const d = JSON.parse(JSON.stringify(await mj('robust'))), id = q.get('model'); d.model = { id, name: ([...(await mj('models')), ...extraModels].find((x) => x.id === id) || { name: id }).name };
    await new Promise((r) => setTimeout(r, 400)); return ok(d, { source: 'mock robustness (illustrative numbers)', as_of: d.as_of });
  }
  throw new Error('no mock for ' + p);
}

/* ---- stale-while-revalidate: memory + localStorage copy per GET path (cache.js); fresh copies (< 10 s) skip the network, identical in-flight GETs share one request ---- */
export const cacheStats = { offlineHits: 0 };
export { bust as bustCache };
export const savedLabel = (t) => new Date(t).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
const clone = (x) => (typeof structuredClone === 'function' ? structuredClone(x) : JSON.parse(JSON.stringify(x)));
// Instant paint: runs loader(cacheApi) where cacheApi answers from the saved copy only (no network).
// Only loaders that take that argument are peeked, so a peek never touches a real api() call
// (an earlier global 'peek mode' made concurrent real calls fail with 'no saved copy').
// Resolves {value, saved} (saved = ms epoch of the oldest copy used) or null on any miss.
export async function peek(fn) {
  if (fn.length < 1) return null;
  let saved = null;
  const cacheApi = async (path) => {
    const c = cGet(path); if (!c) throw new Error('no saved copy');
    saved = Math.min(saved ?? c.t, c.t); return clone(c.env);
  };
  try { const value = await fn(cacheApi); return saved ? { value, saved } : null; } catch { return null; }
}

async function net(path, { method = 'GET', body, quiet } = {}, cacheable) {
  const t0 = performance.now();
  let env;
  try {
    if (MOCK) env = await mockApi(path, method, body);
    else {
      const r = await fetch(path, { method, headers: method === 'POST' ? { 'X-Mosaic': '1', 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
      env = await r.json().catch(() => ({ ok: false, error: 'HTTP ' + r.status + ': response was not JSON' }));
    }
  } catch (e) {
    const c = e instanceof TypeError && cacheable && cGet(path);
    if (c) { cacheStats.offlineHits++; meta.offline = true; meta.offlineSaved = c.t; ping(); return { ...clone(c.env), offline: c.t }; }
    if (e instanceof TypeError) e = new Error('server unreachable');
    throw e;
  }
  if (!quiet) { meta.latency = Math.round(performance.now() - t0); if (env.as_of) meta.asOf = env.as_of; }
  if (cacheable && env.ok) { if (!quiet) { meta.offline = false; meta.stale = !!env.stale; } if (!env.stale) cPut(path, clone(env)); }
  ping();
  if (!env.ok) throw new Error(env.error || 'request failed');
  return env;
}

export async function api(path, o = {}) {
  const method = o.method || 'GET';
  // never cache or replay a trade check / health / update poll: a stale price or position would look current
  const cacheable = method === 'GET' && !NO_CACHE.test(path);
  if (method !== 'GET') bust(); // a write: every saved copy stays for instant paint but is no longer 'fresh'
  if (!cacheable) return net(path, o, false);
  const f = cFresh(path); if (f) return clone(f.env);
  return clone(await once(path, () => net(path, { ...o, method }, true)));
}
