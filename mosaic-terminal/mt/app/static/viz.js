// Node-link and dot-and-line graphs drawn from real Mosaic data (pure SVG). Each graph is {id, title, kind, desc, load, draw}.
// load(X) -> {data, src, as_of?, warnings?}; draw(data) -> svg html. Only the opened graph is loaded and drawn (lazy).
// Colour-blind rule: gain = var(--gain) blue, loss = var(--loss) orange, always with an arrow or sign; model = var(--model); dim = var(--dim).
import { api } from './api.js';
import { esc, num, MINUS, raw, $, $$ } from './util.js';
import { niceTicks } from './charts.js';
import { reduced } from './motion.js';

const W = 640, H = 340, M = { l: 50, r: 22, t: 20, b: 30 };
const R = (x) => (Math.round(x * 10) / 10);
const lin = (a, b, c, d) => { const k = (d - c) / ((b - a) || 1); return (v) => c + (v - a) * k; };
const tone = (x) => (x > 0 ? 'gain' : x < 0 ? 'loss' : 'dim');
const sp = (x, d = 1) => (x == null || !isFinite(x) ? '—' : (x > 0 ? '▲ +' : x < 0 ? '▼ ' + MINUS : '• ') + Math.abs(x).toFixed(d) + '%');
const pc = (v) => (v > 0 ? '+' : v < 0 ? MINUS : '') + Math.abs(+v.toFixed(1)) + '%';
const mean = (a) => a.reduce((x, y) => x + y, 0) / (a.length || 1);
const SECT = { XLK: 'Tech', XLF: 'Financials', XLE: 'Energy', XLV: 'Health', XLY: 'Discretionary', XLP: 'Staples', XLI: 'Industrials', XLB: 'Materials', XLU: 'Utilities', XLRE: 'Real estate', XLC: 'Comm.' };
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/* ---------- data (cached 5 min, failures never cached) ---------- */
const cache = new Map();
const get = (path) => {
  const c = cache.get(path); if (c && Date.now() - c.t < 3e5) return c.p;
  const p = api(path).catch((e) => { cache.delete(path); throw e; }); cache.set(path, { t: Date.now(), p }); return p;
};
const bars = (s, r = '1y') => get('/api/bars?sym=' + encodeURIComponent(s) + '&range=' + r).then((e) => ({ ...e.data, as_of: e.as_of }));
const tryAll = (ps) => Promise.all(ps.map((p) => p.then((v) => v, () => null)));
export const clearViz = () => cache.clear();
const rets = (b) => { const m = new Map(); for (let i = 1; i < b.close.length; i++) if (b.close[i] > 0 && b.close[i - 1] > 0) m.set(String(b.dates[i]).slice(0, 10), b.close[i] / b.close[i - 1] - 1); return m; };
/** returns for several bar sets on their common dates: {dates, r:[[...],...]} */
function align(list) {
  const ms = list.map(rets), dates = [...ms[0].keys()].filter((d) => ms.every((m) => m.has(d))).sort();
  return { dates, r: ms.map((m) => dates.map((d) => m.get(d))) };
}
function corr(a, b) {
  const n = a.length; if (n < 5) return null;
  const ma = mean(a), mb = mean(b); let sab = 0, saa = 0, sbb = 0;
  for (let i = 0; i < n; i++) { const x = a[i] - ma, y = b[i] - mb; sab += x * y; saa += x * x; sbb += y * y; }
  return saa < 1e-14 || sbb < 1e-14 ? null : sab / Math.sqrt(saa * sbb);
}
const warnOf = (...es) => es.flatMap((e) => (e && e.warnings) || []);

/* ---------- svg bits ---------- */
const svg = (label, inner, h = H) => `<svg class="vz-svg" viewBox="0 0 ${W} ${h}" role="img" aria-label="${esc(label)}"><defs><marker id="vzarr" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L8 4L0 8z"/></marker></defs>${inner}</svg>`;
const dot = (x, y, r, k, tip, o = '') => `<circle class="dot k-${k}${o}" cx="${R(x)}" cy="${R(y)}" r="${r}" data-tip="${esc(tip)}"/>`;
const sq = (x, y, r, k, tip) => `<rect class="dot k-${k}" x="${R(x - r)}" y="${R(y - r)}" width="${2 * r}" height="${2 * r}" data-tip="${esc(tip)}"/>`;
const line = (pts, k, o = '') => `<polyline class="ln k-${k}${o}" points="${pts.filter((p) => p && p[1] != null).map((p) => R(p[0]) + ',' + R(p[1])).join(' ')}"/>`;
const seg = (x1, y1, x2, y2, k = 'dim', o = '', tip = '', ed = '') => `<line class="ln k-${k}${o}"${ed ? ` data-e="${esc(ed)}"` : ''} x1="${R(x1)}" y1="${R(y1)}" x2="${R(x2)}" y2="${R(y2)}"${tip ? ` data-tip="${esc(tip)}"` : ''}/>`;
const txt = (x, y, s, o = '', cls = 'tk') => `<text class="${cls}" x="${R(x)}" y="${R(y)}"${o ? ' ' + o : ''}>${esc(s)}</text>`;
const gridY = (sy, lo, hi, fmt, n = 5) => niceTicks(lo, hi, n).map((v) => `<line class="grd" x1="${M.l}" x2="${W - M.r}" y1="${R(sy(v))}" y2="${R(sy(v))}"/>${txt(M.l - 6, sy(v) + 3, fmt(v), 'text-anchor="end"')}`).join('');
const gridX = (sx, lo, hi, fmt, n = 6, y0 = M.t, y1 = H - M.b) => niceTicks(lo, hi, n).map((v) => `<line class="grd" x1="${R(sx(v))}" x2="${R(sx(v))}" y1="${y0}" y2="${y1}"/>${txt(sx(v), y1 + 14, fmt(v), 'text-anchor="middle"')}`).join('');
/** month labels along a dates array (index scale sx), thinned to <= 7 */
function dateAxis(dates, sx, y) {
  const at = []; dates.forEach((d, i) => { if (i === 0 || d.slice(5, 7) !== dates[i - 1].slice(5, 7)) at.push(i); });
  const step = Math.ceil(at.length / 7);
  return at.filter((_, k) => k % step === 0).map((i) => `<line class="grd" x1="${R(sx(i))}" x2="${R(sx(i))}" y1="${M.t}" y2="${y}"/>${txt(sx(i), y + 14, MON[+dates[i].slice(5, 7) - 1] + (dates[i].slice(5, 7) === '01' ? ' ' + dates[i].slice(2, 4) : ''), 'text-anchor="middle"')}`).join('');
}
/** keep labels from overlapping: items [{y}] -> adjusted y in place */
function dodge(items, gap, lo, hi) {
  items.sort((a, b) => a.y - b.y);
  for (let i = 1; i < items.length; i++) if (items[i].y - items[i - 1].y < gap) items[i].y = items[i - 1].y + gap;
  for (let i = items.length - 1; i >= 0; i--) { if (items[i].y > hi) items[i].y = hi; if (i && items[i].y - items[i - 1].y < gap) items[i - 1].y = items[i].y - gap; }
  items.forEach((o) => { if (o.y < lo) o.y = lo; });
}
const empty = (msg) => `<p class="vz-empty">${esc(msg)}</p>`;
/** stress-minimising force layout from a distance matrix; returns coords scaled into the box */
function force(dist, box, iters = 300) {
  const n = dist.length; const p = dist.map((_, i) => [Math.cos(6.2832 * i / n), Math.sin(6.2832 * i / n)]);
  for (let it = 0; it < iters; it++) for (let i = 0; i < n; i++) {
    let fx = 0, fy = 0;
    for (let j = 0; j < n; j++) { if (i === j) continue; const dx = p[j][0] - p[i][0], dy = p[j][1] - p[i][1], d = Math.hypot(dx, dy) || 1e-3, k = (d - dist[i][j]) / d; fx += k * dx; fy += k * dy; }
    p[i][0] += 0.5 * fx / n; p[i][1] += 0.5 * fy / n;
  }
  const xs = p.map((q) => q[0]), ys = p.map((q) => q[1]), [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const s = Math.min((box.w) / ((x1 - x0) || 1), (box.h) / ((y1 - y0) || 1));
  return p.map(([x, y]) => [box.x + box.w / 2 + (x - (x0 + x1) / 2) * s, box.y + box.h / 2 + (y - (y0 + y1) / 2) * s]);
}

/* ================================ the graphs ================================ */
const GRAPHS = [];
const add = (g) => GRAPHS.push(g);
const MKT = ['SPY', 'QQQ', 'IWM', 'EFA', 'EEM', 'TLT', 'GLD', 'XLE', 'XLK', 'XLF', 'XLU', 'XLV'];

// 1. sector rotation: connected scatter (relative strength vs momentum, weekly trail)
add({ id: 'rrg', title: 'Sector rotation trail', kind: 'Connected scatter', desc: 'Each sector vs SPY: relative strength (x) and its 4-week momentum (y), last 6 weeks joined.',
  async load() {
    const syms = Object.keys(SECT), res = await tryAll([bars('SPY'), ...syms.map((s) => bars(s))]), spy = res[0];
    if (!spy) throw new Error('No SPY history');
    const sm = new Map(spy.dates.map((d, i) => [String(d).slice(0, 10), spy.close[i]])), out = [];
    syms.forEach((s, k) => {
      const b = res[k + 1]; if (!b) return;
      const rs = []; b.dates.forEach((d, i) => { const m = sm.get(String(d).slice(0, 10)); if (m) rs.push(b.close[i] / m); });
      const wk = []; for (let i = rs.length - 1; i >= 0 && wk.length < 31; i -= 5) wk.unshift(rs[i]);
      if (wk.length < 12) return;
      const mu = mean(wk), pts = []; for (let i = 4; i < wk.length; i++) pts.push([(wk[i] / mu - 1) * 100, (wk[i] / wk[i - 4] - 1) * 100]);
      out.push({ s, pts: pts.slice(-6) });
    });
    if (!out.length) throw new Error('No sector history');
    return { data: out, src: 'Yahoo daily closes via /api/bars, weekly samples, vs SPY', as_of: spy.as_of };
  },
  draw(d) {
    const all = d.flatMap((o) => o.pts), ext = (i) => Math.max(1, ...all.map((p) => Math.abs(p[i]))) * 1.15;
    const ex = ext(0), ey = ext(1), sx = lin(-ex, ex, M.l, W - M.r), sy = lin(-ey, ey, H - M.b, M.t);
    let o = gridY(sy, -ey, ey, pc) + gridX(sx, -ex, ex, pc) + seg(sx(0), M.t, sx(0), H - M.b, 'text') + seg(M.l, sy(0), W - M.r, sy(0), 'text');
    o += txt(W - M.r - 4, M.t + 12, 'strong, rising ▲', 'text-anchor="end"', 'qd') + txt(M.l + 4, H - M.b - 6, 'weak, falling ▼', '', 'qd') + txt(M.l + 4, M.t + 12, 'weak, improving', '', 'qd') + txt(W - M.r - 4, H - M.b - 6, 'strong, fading', 'text-anchor="end"', 'qd');
    const lab = [];
    for (const n of d) {
      const last = n.pts[n.pts.length - 1], k = tone(last[1]);
      o += line(n.pts.map((p) => [sx(p[0]), sy(p[1])]), k, ' thin');
      n.pts.slice(0, -1).forEach((p, i) => { o += dot(sx(p[0]), sy(p[1]), 2.4, k, `${n.s} ${SECT[n.s]}\nweek -${n.pts.length - 1 - i}\nstrength ${pc(p[0])}, momentum ${sp(p[1])}`, ' small'); });
      o += dot(sx(last[0]), sy(last[1]), 5.2, k, `${n.s} ${SECT[n.s]}\nnow: strength ${pc(last[0])}, momentum ${sp(last[1])}`);
      lab.push({ x: sx(last[0]) + 8, y: sy(last[1]) + 3, s: n.s });
    }
    dodge(lab, 11, M.t + 8, H - M.b);
    return svg('Sector rotation connected scatter: ' + d.length + ' sectors', o + lab.map((l) => txt(l.x, l.y, l.s, '', 'lb')).join(''));
  } });

// 2. correlation constellation (force layout)
add({ id: 'constellation', title: 'Correlation constellation', kind: 'Force layout', desc: 'Markets placed so that distance means correlation. Lines join pairs at 0.5 or more; dashed = opposite.',
  async load() {
    let held = [];
    try { held = ((await get('/api/positions')).data.positions || []).map((p) => p.symbol); } catch { /* none */ }
    const syms = [...new Set([...held, ...MKT])], res = await tryAll(syms.map((s) => bars(s))), ok = syms.filter((_, i) => res[i]);
    if (ok.length < 4) throw new Error('Need 4 symbols with history');
    const a = align(ok.map((s) => res[syms.indexOf(s)])), r = a.r.map((x) => x.slice(-120));
    const c = ok.map((_, i) => ok.map((_, j) => (i === j ? 1 : corr(r[i], r[j]) ?? 0)));
    return { data: { ok, c, held, n: r[0].length }, src: 'Yahoo daily returns, last ' + r[0].length + ' days', as_of: res.find(Boolean).as_of };
  },
  draw(d) {
    const dist = d.c.map((row) => row.map((r) => Math.sqrt(Math.max(0, 2 * (1 - r))))), p = force(dist, { x: 60, y: 28, w: W - 130, h: H - 56 });
    let o = '';
    d.ok.forEach((a, i) => d.ok.forEach((b, j) => { if (j <= i || Math.abs(d.c[i][j]) < 0.5) return; const r = d.c[i][j]; o += `<line class="ln k-${r > 0 ? 'model' : 'loss'}${r < 0 ? ' dash' : ''}" data-e="${esc(a + '|' + b)}" style="stroke-width:${R(0.6 + 3.4 * Math.abs(r))}px" x1="${R(p[i][0])}" y1="${R(p[i][1])}" x2="${R(p[j][0])}" y2="${R(p[j][1])}" data-tip="${esc(a + ' and ' + b + '\ncorrelation ' + (r > 0 ? '+' : MINUS) + Math.abs(r).toFixed(2))}"/>`; }));
    d.ok.forEach((s, i) => {
      const top = d.ok.map((t, j) => [t, d.c[i][j]]).filter(([t]) => t !== s).sort((x, y) => Math.abs(y[1]) - Math.abs(x[1])).slice(0, 3).map(([t, r]) => t + ' ' + (r > 0 ? '+' : MINUS) + Math.abs(r).toFixed(2));
      const h = d.held.includes(s); o += (h ? sq : dot)(p[i][0], p[i][1], h ? 6 : 5, h ? 'model' : 'dim', s + (h ? ' (you hold this)' : '') + '\nclosest: ' + top.join(', ')) + txt(p[i][0] + 9, p[i][1] + 4, s, '', 'lb');
    });
    return svg('Correlation constellation of ' + d.ok.length + ' markets', o);
  } });

// 3. equity + drawdown dots and line
add({ id: 'equity', title: 'Price and drawdown', kind: 'Line + point markers', sym: 'QQQ', desc: 'One year of closes with a point at each month end, the S1 exit line, and the drawdown from the high below.',
  async load(X, sym) {
    const [b, s1] = await tryAll([bars(sym), get('/api/s1')]); if (!b) throw new Error('No price history for ' + sym);
    return { data: { b, sym, s1: sym === 'QQQ' && s1 ? s1.data : null }, src: 'Yahoo daily closes via /api/bars (1y)', as_of: b.as_of };
  },
  draw({ b, sym, s1 }) {
    const c = b.close, n = c.length, dates = b.dates.map((x) => String(x).slice(0, 10)), top = 232, ex = s1 && s1.levels && s1.levels.exit_line;
    const lo = Math.min(...c, ex || Infinity), hi = Math.max(...c), sx = lin(0, n - 1, M.l, W - M.r), sy = lin(lo, hi, top - 6, M.t);
    let pk = -1e9; const dd = c.map((v) => ((pk = Math.max(pk, v)), (v / pk - 1) * 100)), dmin = Math.min(-1, ...dd), sd = lin(dmin, 0, H - 14, top + 34);
    let o = gridY(sy, lo, hi, (v) => num(v, 0)) + dateAxis(dates, sx, H - 14) + line(c.map((v, i) => [sx(i), sy(v)]), 'text');
    if (ex) o += seg(M.l, sy(ex), W - M.r, sy(ex), 'model', ' dash') + txt(W - M.r - 2, sy(ex) - 4, 'S1 exit ' + num(ex, 0), 'text-anchor="end"', 'qd');
    for (let i = n - 1, k = 0; i > 0 && k < 13; i -= 21, k++) { const ch = (c[i] / c[Math.max(0, i - 21)] - 1) * 100; o += dot(sx(i), sy(c[i]), 3.6, tone(ch), `${dates[i]}\nclose ${num(c[i], 2)}\n21 days ${sp(ch)}`); }
    o += txt(M.l - 6, top + 40, 'drawdown', 'text-anchor="end"') + seg(M.l, sd(0), W - M.r, sd(0), 'dim') + line(dd.map((v, i) => [sx(i), sd(v)]), 'loss');
    for (let i = n - 1, k = 0; i > 0 && k < 13; i -= 21, k++) o += dot(sx(i), sd(dd[i]), 3, dd[i] < -10 ? 'loss' : 'dim', `${dates[i]}\n${sp(dd[i])} from the high`);
    o += txt(sx(dd.indexOf(dmin)), sd(dmin) + 12, '▼ ' + pc(dmin), 'text-anchor="middle"', 'lb');
    return svg(sym + ' closes with monthly markers and drawdown', o);
  } });

// 4. forecast fan points
add({ id: 'fan', title: 'Forecast fan points', kind: 'Line + point markers', sym: 'QQQ', desc: 'Recent closes, then five forecast quantile paths for 21 days. Dots every 3 days; the spread is the risk, not a prediction.',
  async load(X, sym) {
    const [f, b] = await tryAll([get('/api/forecast?sym=' + encodeURIComponent(sym)), bars(sym, '3mo')]); if (!f) throw new Error('No forecast for ' + sym);
    return { data: { f: f.data, b }, src: 'Mosaic forecast (' + sym + '); direction has no proven edge', as_of: f.as_of, warnings: warnOf(f) };
  },
  draw({ f, b }) {
    const fan = f.fan, keys = ['p05', 'p25', 'p50', 'p75', 'p95'].filter((k) => fan[k]), hist = (b ? b.close.slice(-20) : []), nh = hist.length, days = fan.days.length;
    const all = [...hist, ...keys.flatMap((k) => fan[k])], lo = Math.min(...all), hi = Math.max(...all), sx = lin(-nh, days, M.l, W - M.r - 44), sy = lin(lo, hi, H - M.b, M.t);
    let o = gridY(sy, lo, hi, (v) => num(v, 0)) + gridX(sx, 0, days, (v) => '+' + v + 'd', 7) + seg(sx(0), M.t, sx(0), H - M.b, 'dim', ' dash');
    o += line(hist.map((v, i) => [sx(i - nh + 1), sy(v)]), 'text') + hist.map((v, i) => (i % 4 === 3 ? dot(sx(i - nh + 1), sy(v), 2.6, 'text', 'close ' + num(v, 2) + '\n' + (nh - 1 - i) + ' days ago') : '')).join('');
    const kk = { p05: 'loss', p25: 'loss', p50: 'model', p75: 'gain', p95: 'gain' };
    for (const k of keys) {
      const v = fan[k], pts = [[sx(0), sy(f.price)], ...v.map((y, i) => [sx(fan.days[i]), sy(y)])];
      o += line(pts, kk[k], k === 'p50' ? '' : ' thin');
      v.forEach((y, i) => { if (i % 3 === 2 || i === v.length - 1) o += dot(sx(fan.days[i]), sy(y), i === v.length - 1 ? 4.6 : 2.6, kk[k], `${k.toUpperCase()} day ${fan.days[i]}\n${num(y, 2)} ${sp((y / f.price - 1) * 100)}`); });
      o += txt(sx(days) + 8, sy(v[v.length - 1]) + 3, k.replace('p', 'P') + ' ' + sp((v[v.length - 1] / f.price - 1) * 100, 0), '', 'lb');
    }
    return svg('Forecast quantile fan for ' + f.symbol + ' over ' + days + ' days', o);
  } });

// 5. yield curve, today vs past
add({ id: 'yield', title: 'Yield curve, then and now', kind: 'Line + point markers', desc: 'Treasury curve by maturity (dots) with the 3M, 5Y, 10Y and 30Y yields from 3, 6 and 12 months ago as ghost lines.',
  async load() {
    const m = await get('/api/macro'), hist = await tryAll([bars('^IRX', '1y'), bars('^FVX', '1y'), bars('^TNX', '1y'), bars('^TYX', '1y')]);
    const ok = hist.every((h) => h && h.close.length > 200 && Math.max(...h.close) < 25);
    const back = ok ? [[63, '3 months ago'], [126, '6 months ago'], [250, '12 months ago']].map(([k, l]) => ({ l, y: hist.map((h) => h.close[Math.max(0, h.close.length - 1 - k)]) })) : [];
    return { data: { curve: m.data.curve, sp: m.data.spreads, back }, src: m.data.source || 'US Treasury, FRED, Yahoo', as_of: m.as_of, warnings: ok ? [] : ['Past curves unavailable: showing today only'] };
  },
  draw({ curve, sp: s, back }) {
    const n = curve.length, ys = curve.map((c) => c.y), lo = Math.min(...ys, ...back.flatMap((b) => b.y)) - 0.1, hi = Math.max(...ys, ...back.flatMap((b) => b.y)) + 0.1, sx = (i) => M.l + 10 + i * (W - M.l - M.r - 20) / (n - 1), sy = lin(lo, hi, H - M.b, M.t);
    let o = gridY(sy, lo, hi, (v) => v.toFixed(1) + '%') + curve.map((c, i) => txt(sx(i), H - M.b + 14, c.t, 'text-anchor="middle"')).join('');
    const idx = ['3M', '5Y', '10Y', '30Y'].map((t) => curve.findIndex((c) => c.t === t));
    back.forEach((b, k) => { const pts = b.y.map((y, i) => [sx(idx[i]), sy(y)]); o += line(pts, 'dim', k ? ' thin' : '') + b.y.map((y, i) => dot(sx(idx[i]), sy(y), 2.8, 'dim', `${curve[idx[i]].t} yield ${b.l}: ${y.toFixed(2)}%`)).join('') + txt(pts[3][0] - 4, pts[3][1] - 6, b.l.replace(' ago', ''), 'text-anchor="end"', 'qd'); });
    o += line(curve.map((c, i) => [sx(i), sy(c.y)]), 'model') + curve.map((c, i) => dot(sx(i), sy(c.y), 4.4, 'model', `${c.t} yield ${c.y.toFixed(2)}%${back.length ? '\n12 months ago ' + back[2].y[idx.indexOf(i)]?.toFixed?.(2) + '%' : ''}`)).join('');
    const sg = (k, l) => (s && s[k] != null ? `${l} ${s[k] >= 0 ? '▲ +' : '▼ ' + MINUS}${Math.abs(s[k]).toFixed(0)} bp${s[k] < 0 ? ' inverted' : ''}` : '');
    return svg('Treasury yield curve by maturity, ' + sg('2s10s', '2s10s'), o + txt(M.l + 8, M.t + 4, [sg('2s10s', '2s10s'), sg('3m10y', '3m10y')].filter(Boolean).join('   '), '', 'lb'));
  } });

// 6. S1 month-end timeline
add({ id: 's1', title: 'S1 month-end checks', kind: 'Timeline nodes', desc: 'QQQ closes at each S1 month-end check, joined in order, against today\'s exit and re-entry lines. The next check is the open node.',
  async load() { const e = await get('/api/s1'); return { data: e.data, src: 'Mosaic S1 rule (QQQ plain close)', as_of: e.as_of, warnings: warnOf(e) }; },
  draw(s) {
    const me = (s.month_ends || []).map(([d, c]) => ({ d, c })); if (me.length < 2) return empty('No month-end history');
    const lv = s.levels || {}, vals = [...me.map((m) => m.c), lv.exit_line, lv.reentry_line].filter((v) => v != null), lo = Math.min(...vals) * 0.98, hi = Math.max(...vals) * 1.02;
    const sx = (i) => M.l + 12 + i * (W - M.l - M.r - 24) / me.length, sy = lin(lo, hi, H - M.b, M.t);
    let o = gridY(sy, lo, hi, (v) => num(v, 0));
    if (lv.exit_line) o += seg(M.l, sy(lv.exit_line), W - M.r, sy(lv.exit_line), 'loss', ' dash') + txt(W - M.r - 2, sy(lv.exit_line) - 4, '▼ exit ' + num(lv.exit_line, 0), 'text-anchor="end"', 'qd');
    if (lv.reentry_line) o += seg(M.l, sy(lv.reentry_line), W - M.r, sy(lv.reentry_line), 'gain', ' dash') + txt(W - M.r - 2, sy(lv.reentry_line) - 4, '▲ re-entry ' + num(lv.reentry_line, 0), 'text-anchor="end"', 'qd');
    o += line(me.map((m, i) => [sx(i), sy(m.c)]), 'dim');
    me.forEach((m, i) => { const ch = i ? (m.c / me[i - 1].c - 1) * 100 : 0; o += dot(sx(i), sy(m.c), 5, i ? tone(ch) : 'dim', `${m.d}\nclose ${num(m.c, 2)}${i ? '\nvs prior month ' + sp(ch) : ''}`) + txt(sx(i), H - M.b + 14, MON[+m.d.slice(5, 7) - 1], 'text-anchor="middle"'); });
    const i = me.length, x = sx(i), y = sy(s.qqq_last_close ?? me[i - 1].c);
    o += seg(sx(i - 1), sy(me[i - 1].c), x, y, 'model', ' dash') + `<circle class="dot hollow k-model" cx="${R(x)}" cy="${R(y)}" r="6" data-tip="${esc('Next check ' + (s.next_check?.date || '') + '\nlast close ' + num(s.qqq_last_close, 2) + '\nstate ' + s.state)}"/>` + txt(x, H - M.b + 14, 'next', 'text-anchor="middle"');
    return svg('S1 month-end closes, state ' + s.state, o);
  } });

// 7. scout risk vs score scatter
add({ id: 'scatter', title: 'Screen: risk vs score', kind: 'Scatter', desc: 'Scout names by yearly volatility (x) and screen score (y); dot size = distance below the 52-week high. A sort order, not a forecast.',
  async load() { const e = await get('/api/scout'); const rows = e.data.scout || e.data.rows || []; if (!rows.length) throw new Error('Scout list is empty'); return { data: rows, src: 'Mosaic Scout screen (unproven)', as_of: e.as_of, warnings: warnOf(e) }; },
  draw(rows) {
    const xs = rows.map((r) => r.vol_ann_pct), ys = rows.map((r) => r.score), [x0, x1] = [Math.min(...xs) * 0.85, Math.max(...xs) * 1.1], [y0, y1] = [Math.min(...ys, 0) - 0.2, Math.max(...ys) + 0.3];
    const sx = lin(x0, x1, M.l, W - M.r - 24), sy = lin(y0, y1, H - M.b, M.t);
    let o = gridY(sy, y0, y1, (v) => (v > 0 ? '+' : v < 0 ? MINUS : '') + Math.abs(v).toFixed(1)) + gridX(sx, x0, x1, (v) => v.toFixed(0) + '%', 6) + txt(W / 2, H - 2, 'yearly volatility, more risk to the right', 'text-anchor="middle"', 'qd');
    if (y0 < 0) o += seg(M.l, sy(0), W - M.r, sy(0), 'text');
    const lab = rows.map((r) => ({ x: sx(r.vol_ann_pct) + 9, y: sy(r.score) + 3, s: r.symbol }));
    o += rows.map((r) => dot(sx(r.vol_ann_pct), sy(r.score), 4 + Math.min(8, Math.abs(r.dd_52w_pct || 0) / 3), tone(r.chg_1d_pct), `${r.symbol} ${r.name || ''}\nscore ${num(r.score, 1, { sign: true })} · volatility ${num(r.vol_ann_pct, 0)}%\n1 day ${sp(r.chg_1d_pct)} · from 52w high ${sp(r.dd_52w_pct)}`)).join('');
    dodge(lab, 11, M.t + 8, H - M.b);
    return svg('Scout names: volatility against score', o + lab.map((l) => txt(l.x, l.y, l.s, '', 'lb')).join('') + txt(M.l + 4, M.t + 2, 'colour = 1 day move, ▲ blue up, ▼ orange down', '', 'qd'));
  } });

// 8. rolling correlation lines
add({ id: 'rolling', title: 'Rolling correlation', kind: 'Line + point markers', sym: 'QQQ', desc: '60-day correlation of the chosen symbol against SPY, bonds, gold and energy. Lines meeting at the top means everything moves together.',
  async load(X, sym) {
    const oth = ['SPY', 'TLT', 'GLD', 'XLE'].filter((s) => s !== sym), res = await tryAll([bars(sym), ...oth.map((s) => bars(s))]); if (!res[0]) throw new Error('No history for ' + sym);
    const ok = oth.filter((_, i) => res[i + 1]), a = align([res[0], ...ok.map((s) => res[oth.indexOf(s) + 1])]), K = 60, series = ok.map((s, k) => ({ s, y: a.r[0].map((_, i) => (i < K ? null : corr(a.r[0].slice(i - K, i), a.r[k + 1].slice(i - K, i)))) }));
    return { data: { dates: a.dates, series, sym }, src: 'Yahoo daily returns, 60-day rolling', as_of: res[0].as_of };
  },
  draw({ dates, series, sym }) {
    const n = dates.length, from = Math.max(60, n - 200), sx = lin(from, n - 1, M.l, W - M.r - 36), sy = lin(-1, 1, H - M.b, M.t), KK = ['model', 'gain', 'loss', 'text'];
    let o = gridY(sy, -1, 1, (v) => v.toFixed(1), 4) + dateAxis(dates.slice(from), (i) => sx(i + from), H - M.b).replace(/>/g, '>') + seg(M.l, sy(0), W - M.r, sy(0), 'text');
    const lab = [];
    series.forEach((se, k) => {
      const pts = []; for (let i = from; i < n; i++) if (se.y[i] != null) pts.push([sx(i), sy(se.y[i]), i]);
      o += line(pts, KK[k], k ? ' thin' : '') + pts.filter((p, j) => j % 20 === 0 || j === pts.length - 1).map((p) => dot(p[0], p[1], p[2] === n - 1 ? 4.2 : 2.6, KK[k], `${sym} vs ${se.s}\n${dates[p[2]]}\ncorrelation ${se.y[p[2]] >= 0 ? '+' : MINUS}${Math.abs(se.y[p[2]]).toFixed(2)}`)).join('');
      const l = se.y[n - 1]; if (l != null) lab.push({ x: sx(n - 1) + 8, y: sy(l) + 3, s: se.s + ' ' + (l >= 0 ? '▲' : '▼') + Math.abs(l).toFixed(2) });
    });
    dodge(lab, 11, M.t + 8, H - M.b);
    return svg('Rolling 60-day correlation of ' + sym, o + lab.map((l) => txt(l.x, l.y, l.s, '', 'lb')).join(''));
  } });

// 9. lead/lag network
add({ id: 'leadlag', title: 'Lead / lag network', kind: 'Directed network', desc: 'Arrow A to B: A\'s daily move best predicts B\'s move 1 to 3 days later. Only the 9 strongest links; most are weak.',
  async load() {
    const syms = ['SPY', 'QQQ', 'IWM', 'EEM', 'EFA', 'TLT', 'GLD', 'XLE', 'XLF', 'XLU'], res = await tryAll(syms.map((s) => bars(s))), ok = syms.filter((_, i) => res[i]); if (ok.length < 4) throw new Error('Need 4 symbols');
    const a = align(ok.map((s) => res[syms.indexOf(s)])), E = [];
    ok.forEach((x, i) => ok.forEach((y, j) => { if (i === j) return; let best = null; for (let k = 1; k <= 3; k++) { const r = corr(a.r[i].slice(0, -k), a.r[j].slice(k)); if (r != null && (!best || Math.abs(r) > Math.abs(best.r))) best = { a: x, b: y, k, r }; } if (best) E.push(best); }));
    E.sort((p, q) => Math.abs(q.r) - Math.abs(p.r));
    return { data: { ok, E: E.slice(0, 9), n: a.dates.length }, src: 'Yahoo daily returns, ' + a.dates.length + ' days; correlation at lag 1-3 days', as_of: res.find(Boolean).as_of };
  },
  draw({ ok, E }) {
    const cx = W / 2, cy = H / 2, rx = 230, ry = 125, P = {}; ok.forEach((s, i) => { const t = -Math.PI / 2 + 2 * Math.PI * i / ok.length; P[s] = [cx + rx * Math.cos(t), cy + ry * Math.sin(t), Math.cos(t)]; });
    let o = '';
    for (const e of E) {
      const [x1, y1] = P[e.a], [x2, y2] = P[e.b], d = Math.hypot(x2 - x1, y2 - y1) || 1, ux = (x2 - x1) / d, uy = (y2 - y1) / d, mx = (x1 + x2) / 2 - uy * 14, my = (y1 + y2) / 2 + ux * 14;
      o += `<path class="ln arrow k-${e.r > 0 ? 'model' : 'loss'}${e.r < 0 ? ' dash' : ''}" data-e="${esc(e.a + '|' + e.b)}" style="stroke-width:${R(0.8 + 14 * Math.abs(e.r))}px" d="M${R(x1 + ux * 9)} ${R(y1 + uy * 9)} Q${R(mx)} ${R(my)} ${R(x2 - ux * 11)} ${R(y2 - uy * 11)}" marker-end="url(#vzarr)" data-tip="${esc(e.a + ' leads ' + e.b + ' by ' + e.k + ' day' + (e.k > 1 ? 's' : '') + '\ncorrelation ' + (e.r > 0 ? '+' : MINUS) + Math.abs(e.r).toFixed(2) + (e.r < 0 ? ' (opposite direction)' : ''))}"/>`;
    }
    const lead = Object.fromEntries(ok.map((s) => [s, E.filter((e) => e.a === s).length - E.filter((e) => e.b === s).length]));
    for (const s of ok) { const [x, y, c] = P[s]; o += dot(x, y, 6, lead[s] > 0 ? 'gain' : lead[s] < 0 ? 'loss' : 'dim', s + '\n' + (lead[s] > 0 ? '▲ mostly leads' : lead[s] < 0 ? '▼ mostly follows' : '• neutral') + ' (' + E.filter((e) => e.a === s).length + ' out, ' + E.filter((e) => e.b === s).length + ' in)') + txt(x + (c > 0.3 ? 10 : c < -0.3 ? -10 : 0), y + (Math.abs(c) <= 0.3 ? (y < cy ? -11 : 17) : 4), s, `text-anchor="${c > 0.3 ? 'start' : c < -0.3 ? 'end' : 'middle'}"`, 'lb'); }
    return svg('Lead and lag network between ' + ok.length + ' markets', o + txt(M.l - 30, H - 4, '▲ leads more than it follows · ▼ follows more than it leads', '', 'qd'));
  } });

// 10. peer network (ego graph)
add({ id: 'peers', title: 'Peer network', kind: 'Node-link', sym: 'NVDA', desc: 'A company in the centre, its peers around it (size = market cap). Peers in the same sector link to each other; colour = today\'s move.',
  async load(X, sym) {
    const c = await get('/api/company?sym=' + encodeURIComponent(sym)), peers = (c.data.peers || []).slice(0, 14), q = await get('/api/quote?syms=' + [sym, ...peers.map((p) => p.sym)].join(',')).catch(() => null);
    const ch = Object.fromEntries(((q && q.data) || []).map((r) => [r.symbol, r.change_pct]));
    return { data: { c: c.data.company, peers, ch }, src: 'Mosaic company graph + Yahoo quotes', as_of: c.as_of, warnings: warnOf(c) };
  },
  draw({ c, peers, ch }) {
    if (!peers.length) return empty('No peers listed for ' + c.sym);
    const cx = W / 2, cy = H / 2, n = peers.length, caps = peers.map((p) => p.cap || 0), mx = Math.max(1, ...caps, c.cap || 0), rad = (p) => 6 + 9 * Math.sqrt((p.cap || mx * 0.1) / mx);
    const P = peers.map((p, i) => { const t = -Math.PI / 2 + 2 * Math.PI * i / n; return [cx + 235 * Math.cos(t), cy + 125 * Math.sin(t), Math.cos(t)]; });
    let o = '';
    peers.forEach((p, i) => { o += seg(cx, cy, P[i][0], P[i][1], 'dim', ' thin', '', c.sym + '|' + p.sym); peers.forEach((q, j) => { if (j > i && p.sector && p.sector === q.sector) o += seg(P[i][0], P[i][1], P[j][0], P[j][1], 'model', ' thin dash', p.sym + ' and ' + q.sym + ': same sector (' + p.sector + ')', p.sym + '|' + q.sym); }); });
    const node = (s, name, sec, x, y, r, big) => { const v = ch[s]; return dot(x, y, r, v == null ? 'dim' : tone(v), `${s} ${name || ''}\n${sec || ''}\ntoday ${sp(v)}`, big ? ' big' : '') + (big ? '' : ''); };
    peers.forEach((p, i) => { const [x, y, co] = P[i]; o += node(p.sym, p.name, p.sector, x, y, rad(p)) + txt(x + (co > 0.3 ? rad(p) + 4 : co < -0.3 ? -rad(p) - 4 : 0), y + (Math.abs(co) <= 0.3 ? (y < cy ? -rad(p) - 4 : rad(p) + 12) : 4), p.sym + (ch[p.sym] != null ? ' ' + (ch[p.sym] > 0 ? '▲' : ch[p.sym] < 0 ? '▼' : '•') : ''), `text-anchor="${co > 0.3 ? 'start' : co < -0.3 ? 'end' : 'middle'}"`, 'lb'); });
    o += node(c.sym, c.name, c.sector, cx, cy, 15, true) + txt(cx, cy + 4, c.sym, 'text-anchor="middle"', 'lb on');
    return svg('Peer network of ' + c.sym + ' with ' + n + ' peers', o);
  } });

// 11. sector slope graph 1 month -> 1 day
const secWin = async () => { const [a, b, c] = await Promise.all(['1m', '5d', '1d'].map((w) => get('/api/sectors?w=' + w))); return { a, b, c }; };
const secRows = (e) => Object.fromEntries((e.data.rows || []).filter((r) => r.grp === 'sector').map((r) => [r.sym, r]));
add({ id: 'slope', title: 'Sector slope graph', kind: 'Slope graph', desc: 'Each sector\'s one-month return (left) against its one-day return (right). Steep drops mean yesterday reversed the month.',
  async load() { const w = await secWin(), A = secRows(w.a), C = secRows(w.c), rows = Object.keys(C).filter((s) => A[s]).map((s) => ({ s, name: C[s].name, m: A[s].c, d: C[s].c })); if (!rows.length) throw new Error('No sector data'); return { data: rows, src: w.c.data.source || 'Yahoo sector ETFs', as_of: w.c.as_of, warnings: warnOf(w.c) }; },
  draw(rows) {
    const xl = 150, xr = W - 150, vs = rows.flatMap((r) => [r.m, r.d]), lo = Math.min(...vs), hi = Math.max(...vs), sy = lin(lo, hi, H - 34, 34);
    const L = rows.map((r) => ({ y: sy(r.m), r })), Rr = rows.map((r) => ({ y: sy(r.d), r })); dodge(L, 12.5, 26, H - 22); dodge(Rr, 12.5, 26, H - 22);
    let o = txt(xl, 16, '1 MONTH', 'text-anchor="middle"', 'qd') + txt(xr, 16, '1 DAY', 'text-anchor="middle"', 'qd');
    for (const r of rows) {
      const k = tone(r.d - r.m), tip = `${r.name} (${r.s})\n1 month ${sp(r.m)}\n1 day ${sp(r.d)}`, a = L.find((l) => l.r === r), b = Rr.find((l) => l.r === r);
      o += seg(xl, sy(r.m), xr, sy(r.d), k, '', tip) + dot(xl, sy(r.m), 3.6, k, tip) + dot(xr, sy(r.d), 3.6, k, tip) + txt(xl - 9, a.y + 3, SECT[r.s] || r.s, 'text-anchor="end"', 'lb') + txt(xl - 9 - 0, a.y + 3, '', '') + txt(xr + 9, b.y + 3, (SECT[r.s] || r.s) + ' ' + sp(r.d, 1), '', 'lb');
    }
    return svg('Slope graph of sector returns, one month to one day', o);
  } });

// 12. bump chart: sector ranks across windows
add({ id: 'bump', title: 'Sector bump chart', kind: 'Bump chart', desc: 'Rank of each sector by return over 1 month, 5 days and 1 day (1 = best). Lines show who is rising or sinking in the ranking.',
  async load() { const w = await secWin(), r = [secRows(w.a), secRows(w.b), secRows(w.c)], syms = Object.keys(r[2]).filter((s) => r[0][s] && r[1][s]); if (!syms.length) throw new Error('No sector data'); const rank = r.map((m) => { const o = [...syms].sort((x, y) => m[y].c - m[x].c); return Object.fromEntries(o.map((s, i) => [s, i + 1])); }); return { data: { syms, rank, val: r }, src: w.c.data.source || 'Yahoo sector ETFs', as_of: w.c.as_of, warnings: warnOf(w.c) }; },
  draw({ syms, rank, val }) {
    const cols = ['1 month', '5 days', '1 day'], xs = [110, W / 2, W - 150], n = syms.length, sy = (k) => 34 + (k - 1) * (H - 62) / (n - 1 || 1);
    let o = cols.map((c, i) => txt(xs[i], 16, c.toUpperCase(), 'text-anchor="middle"', 'qd')).join('');
    for (const s of syms) {
      const d = rank[0][s] - rank[2][s], k = tone(d), pts = rank.map((r, i) => [xs[i], sy(r[s])]);
      o += line(pts, k, '') + pts.map((p, i) => dot(p[0], p[1], 8, k, `${SECT[s] || s} (${s})\n${cols[i]}: rank ${rank[i][s]} of ${n}, ${sp(val[i][s].c)}`) + txt(p[0], p[1] + 3.5, String(rank[i][s]), 'text-anchor="middle"', 'lb on')).join('');
      o += txt(xs[0] - 16, sy(rank[0][s]) + 4, SECT[s] || s, 'text-anchor="end"', 'lb') + txt(xs[2] + 16, sy(rank[2][s]) + 4, (SECT[s] || s) + ' ' + (d > 0 ? '▲' : d < 0 ? '▼' : '•') + (d ? Math.abs(d) : ''), '', 'lb');
    }
    return svg('Bump chart of ' + n + ' sector ranks across three windows', o);
  } });

// 13. lollipop: picks vs QQQ
add({ id: 'lollipop', title: 'Picks vs QQQ', kind: 'Lollipop', desc: 'Each pick\'s return relative to QQQ since its pick date, in percentage points. Stem from zero, dot at the result.',
  async load() { const e = await get('/api/picks'), rows = (e.data.batches || []).flatMap((b) => (b.picks || []).map((p) => ({ ...p, date: b.pick_date }))).filter((p) => p.vs_qqq_pts != null); if (!rows.length) throw new Error('No scored picks yet'); return { data: rows.slice(0, 18), src: 'Mosaic Picks ledger', as_of: e.as_of, warnings: warnOf(e) }; },
  draw(rows) {
    rows = [...rows].sort((a, b) => b.vs_qqq_pts - a.vs_qqq_pts); const m = Math.max(1, ...rows.map((r) => Math.abs(r.vs_qqq_pts))) * 1.2, sx = lin(-m, m, 120, W - M.r - 90), rh = Math.min(26, (H - 50) / rows.length), top = 24;
    let o = gridX(sx, -m, m, (v) => (v > 0 ? '+' : v < 0 ? MINUS : '') + Math.abs(v), 6, top - 6, top + rows.length * rh) + seg(sx(0), top - 6, sx(0), top + rows.length * rh, 'text');
    rows.forEach((r, i) => { const y = top + i * rh + rh / 2, k = tone(r.vs_qqq_pts); o += txt(112, y + 4, r.ticker, 'text-anchor="end"', 'lb') + seg(sx(0), y, sx(r.vs_qqq_pts), y, k, ' stem') + dot(sx(r.vs_qqq_pts), y, 5, k, `${r.ticker} picked ${r.date}\nvs QQQ ${sp(r.vs_qqq_pts)} points\nown return ${sp(r.ret_pct)}\n${r.status || ''}`) + txt(sx(r.vs_qqq_pts) + (r.vs_qqq_pts >= 0 ? 10 : -10), y + 4, (r.vs_qqq_pts > 0 ? '▲ +' : r.vs_qqq_pts < 0 ? '▼ ' + MINUS : '• ') + Math.abs(r.vs_qqq_pts).toFixed(1), `text-anchor="${r.vs_qqq_pts >= 0 ? 'start' : 'end'}"`, 'lb'); });
    return svg('Lollipop chart of ' + rows.length + ' picks against QQQ', o, Math.max(H, top + rows.length * rh + 34));
  } });

// 14. dumbbell: 21-day volatility band
add({ id: 'dumbbell', title: 'Volatility band dumbbell', kind: 'Dumbbell', desc: 'For each Scout name the 5th to 95th percentile of its 21-day move: orange end = bad tail, blue end = good tail. Wide bar = high risk.',
  async load() { const e = await get('/api/scout'), rows = (e.data.scout || e.data.rows || []).filter((r) => r.vol_band); if (!rows.length) throw new Error('No volatility bands'); return { data: rows, src: 'Mosaic Scout 21-day volatility band (1 sigma model)', as_of: e.as_of, warnings: warnOf(e) }; },
  draw(rows) {
    const lo = Math.min(...rows.map((r) => r.vol_band.p05_pct)) - 2, hi = Math.max(...rows.map((r) => r.vol_band.p95_pct)) + 2, sx = lin(lo, hi, 90, W - M.r), rh = Math.min(30, (H - 50) / rows.length), top = 24;
    let o = gridX(sx, lo, hi, pc, 7, top - 6, top + rows.length * rh) + seg(sx(0), top - 6, sx(0), top + rows.length * rh, 'text');
    rows.forEach((r, i) => { const y = top + i * rh + rh / 2, b = r.vol_band; o += txt(82, y + 4, r.symbol, 'text-anchor="end"', 'lb') + seg(sx(b.p05_pct), y, sx(b.p95_pct), y, 'dim', ' stem') + dot(sx(b.p05_pct), y, 5, 'loss', `${r.symbol} bad tail\n${sp(b.p05_pct)} over ${b.h} days (5th percentile)`) + dot(sx(b.p95_pct), y, 5, 'gain', `${r.symbol} good tail\n${sp(b.p95_pct)} over ${b.h} days (95th percentile)`) + sq(sx(0), y, 3.5, 'model', `${r.symbol} today\n1 day ${sp(r.chg_1d_pct)}`) + txt(sx(b.p05_pct) - 9, y + 4, '▼ ' + pc(b.p05_pct), 'text-anchor="end"', 'qd') + txt(sx(b.p95_pct) + 9, y + 4, '▲ ' + pc(b.p95_pct), '', 'qd'); });
    return svg('Dumbbell chart of 21-day volatility bands for ' + rows.length + ' names', o, Math.max(H, top + rows.length * rh + 34));
  } });

// 15. parallel coordinates
add({ id: 'parallel', title: 'Screen parallel coordinates', kind: 'Parallel coordinates', desc: 'Every Scout name as a line across score, volatility, 52-week drawdown, 1-day move and band width. Hover a dot to read the values.',
  async load() { const e = await get('/api/scout'), rows = e.data.scout || e.data.rows || []; if (rows.length < 2) throw new Error('Need 2 or more Scout names'); return { data: rows.slice(0, 20), src: 'Mosaic Scout screen (unproven)', as_of: e.as_of, warnings: warnOf(e) }; },
  draw(rows) {
    const A = [['score', 'Score', (r) => r.score, (v) => num(v, 1, { sign: true })], ['vol', 'Volatility', (r) => r.vol_ann_pct, (v) => num(v, 0) + '%'], ['dd', 'From 52w high', (r) => r.dd_52w_pct, pc], ['d1', '1-day move', (r) => r.chg_1d_pct, pc], ['bw', 'Band width', (r) => (r.vol_band ? r.vol_band.p95_pct - r.vol_band.p05_pct : null), (v) => num(v, 0) + ' pts']];
    const xs = A.map((_, i) => 70 + i * (W - 140) / (A.length - 1)), sc = A.map(([, , f]) => { const v = rows.map(f).filter((x) => x != null), lo = Math.min(...v), hi = Math.max(...v); return lin(lo, hi === lo ? lo + 1 : hi, H - 40, 44); });
    let o = A.map(([, l, f, fm], i) => { const v = rows.map(f).filter((x) => x != null); return seg(xs[i], 44, xs[i], H - 40, 'text') + txt(xs[i], 26, l, 'text-anchor="middle"', 'lb') + txt(xs[i], 38, fm(Math.max(...v)), 'text-anchor="middle"', 'qd') + txt(xs[i], H - 24, fm(Math.min(...v)), 'text-anchor="middle"', 'qd'); }).join('');
    for (const r of rows) {
      const k = tone(r.chg_1d_pct), pts = A.map(([, , f], i) => (f(r) == null ? null : [xs[i], sc[i](f(r))]));
      o += line(pts, k, '') + pts.map((p, i) => (p ? dot(p[0], p[1], 3.6, k, `${r.symbol}\n${A[i][1]}: ${A[i][3](A[i][2](r))}\nscore ${num(r.score, 1, { sign: true })} · 1 day ${sp(r.chg_1d_pct)}`) : '')).join('') + (pts[4] ? txt(xs[4] + 9, pts[4][1] + 3, r.symbol, '', 'lb') : '');
    }
    return svg('Parallel coordinates of ' + rows.length + ' Scout names', o);
  } });

// 16. radial ring: CFTC positioning percentile
add({ id: 'ring', title: 'Futures positioning ring', kind: 'Radial nodes', desc: 'Speculator net positioning percentile for each futures market, round the ring (centre = 0th, outer = 100th). Squares are net long, circles net short.',
  async load() { const e = await get('/api/flows'), rows = e.data.cftc || []; if (rows.length < 3) throw new Error('No CFTC rows'); return { data: rows, src: e.data.source || 'CFTC COT', as_of: e.as_of, warnings: warnOf(e) }; },
  draw(rows) {
    const cx = W / 2, cy = H / 2 + 4, Rr = 128, n = rows.length, P = rows.map((r, i) => { const t = -Math.PI / 2 + 2 * Math.PI * i / n, rr = Rr * r.pctile / 100; return { r, t, x: cx + rr * Math.cos(t), y: cy + rr * Math.sin(t) }; });
    let o = [25, 50, 75, 100].map((p) => `<circle class="grd" cx="${cx}" cy="${cy}" r="${Rr * p / 100}"/>` + txt(cx + 3, cy - Rr * p / 100 + 10, p + '%', '', 'qd')).join('');
    o += P.map((p) => seg(cx, cy, cx + Rr * Math.cos(p.t), cy + Rr * Math.sin(p.t), 'dim', ' thin')).join('');
    o += `<polygon class="area k-model" points="${P.map((p) => R(p.x) + ',' + R(p.y)).join(' ')}"/>` + line([...P, P[0]].map((p) => [p.x, p.y]), 'model');
    for (const p of P) { const k = p.r.net >= 0 ? 'gain' : 'loss', tip = `${p.r.market}\npercentile ${num(p.r.pctile, 0)}\nnet ${p.r.net >= 0 ? '▲ long' : '▼ short'} ${num(Math.abs(p.r.net), 0)} contracts (${sp(p.r.net_pct_oi)} of open interest)`; o += (p.r.net >= 0 ? sq : dot)(p.x, p.y, 5.5, k, tip) + txt(cx + (Rr + 14) * Math.cos(p.t), cy + (Rr + 14) * Math.sin(p.t) + 4, p.r.market + ' ' + (p.r.net >= 0 ? '▲' : '▼'), `text-anchor="${Math.cos(p.t) > 0.3 ? 'start' : Math.cos(p.t) < -0.3 ? 'end' : 'middle'}"`, 'lb'); }
    return svg('Radial ring of CFTC net positioning percentiles for ' + n + ' markets', o);
  } });

// 17. economic calendar timeline nodes
add({ id: 'calendar', title: 'Event timeline', kind: 'Timeline nodes', desc: 'Upcoming economic releases as nodes on a time line, lane and size by importance. High-importance events are named.',
  async load() { const e = await get('/api/calendar'), ev = (e.data.events || []).filter((x) => x.date); if (!ev.length) throw new Error('Calendar is empty'); return { data: ev.slice(0, 40), src: e.data.source || 'BLS, Fed calendars', as_of: e.as_of, warnings: warnOf(e) }; },
  draw(ev) {
    const L = { high: 0, medium: 1, low: 2 }, t = ev.map((e) => Date.parse(e.date + 'T00:00:00Z')), t0 = Math.min(...t), t1 = Math.max(...t, t0 + 864e5), sx = lin(t0, t1, M.l + 20, W - M.r - 30), ly = (e) => 70 + (L[e.importance] ?? 1) * 80;
    let o = ['High', 'Medium', 'Low'].map((l, i) => seg(M.l, 70 + i * 80, W - M.r, 70 + i * 80, 'dim', ' thin') + txt(M.l - 6, 74 + i * 80, l, 'text-anchor="end"')).join('');
    const ord = ev.map((e, i) => ({ e, x: sx(t[i]), y: ly(e) })).sort((a, b) => a.x - b.x);
    o += line(ord.map((p) => [p.x, p.y]), 'model', ' thin');
    let k = 0; ord.forEach((p, i) => { const hi = p.e.importance === 'high'; o += dot(p.x, p.y, hi ? 7 : p.e.importance === 'low' ? 3 : 4.6, hi ? 'model' : 'dim', `${p.e.title}\n${p.e.date} ${p.e.time_et || ''} ET\nimportance ${p.e.importance}`) + (hi ? txt(p.x, p.y + (k++ % 2 ? 22 : -14), p.e.title.replace(/ \(.*\)/, '').slice(0, 22), 'text-anchor="middle"', 'qd') : ''); });
    const d0 = new Date(t0), ticks = []; for (let d = t0; d <= t1; d += 2 * 864e5) ticks.push(d);
    o += ticks.map((d) => txt(sx(d), H - 10, MON[new Date(d).getUTCMonth()] + ' ' + new Date(d).getUTCDate(), 'text-anchor="middle"')).join('');
    return svg('Economic calendar timeline, ' + ev.length + ' events from ' + d0.toISOString().slice(0, 10), o);
  } });

/* ================================ rendering ================================ */
export const VIZ = GRAPHS;
const tipEl = () => { let t = document.getElementById('vz-tip'); if (!t) { t = document.createElement('div'); t.id = 'vz-tip'; t.className = 'vz-tip'; t.setAttribute('role', 'tooltip'); t.hidden = true; document.body.appendChild(t); } return t; };
function wireTips(root) {
  if (root.dataset.vzTips) return; root.dataset.vzTips = '1';
  const t = tipEl();
  root.addEventListener('mouseover', (e) => { const el = e.target.closest('[data-tip]'); if (!el) { t.hidden = true; return; } t.innerHTML = esc(el.dataset.tip).replace(/\n/g, '<br>'); t.hidden = false; });
  root.addEventListener('mousemove', (e) => { if (t.hidden) return; const w = t.offsetWidth, x = e.clientX + 14 + w > innerWidth ? e.clientX - w - 14 : e.clientX + 14; t.style.transform = `translate(${Math.max(4, x)}px,${Math.min(innerHeight - t.offsetHeight - 4, e.clientY + 14)}px)`; });
  root.addEventListener('mouseleave', () => { t.hidden = true; });
}

/* ============================ staged reveal + focus ============================ */
// Every graph fades its marks in over a few waves (~200 ms apart, eased) so a dense figure never lands all at once. The three networks (peers,
// constellation, lead/lag) also take a focus: click a node and its direct links and neighbours appear first, in waves, while the rest stays dim;
// at most NB_CAP neighbours are shown, with a "+N more" button. All timers belong to the element and are cleared on re-render or a new focus.
const WAVE = 200, FADE = 280, NB_CAP = 8, NETS = new Set(['peers', 'constellation', 'leadlag']);
const setO = (els, o, ms = FADE) => els.forEach((e) => { e.style.transition = `opacity ${ms}ms cubic-bezier(.2,.7,.2,1)`; e.style.opacity = String(o); });
const clearT = (el) => { (el._vzT || []).forEach(clearTimeout); el._vzT = []; };
const later = (el, fn, ms) => { (el._vzT ||= []).push(setTimeout(fn, ms)); };
function reveal(el, tok, svgEl) {
  const marks = [...svgEl.querySelectorAll('.ln:not(.grd), .dot, text.lb')];
  if (reduced() || marks.length < 6 || marks.length > 600) return;
  const waves = Math.min(5, Math.ceil(marks.length / 12)), per = Math.ceil(marks.length / waves);
  marks.forEach((m) => { m.style.opacity = '0'; });
  for (let w = 0; w < waves; w++) later(el, () => { if (el._vz !== tok) return; const part = marks.slice(w * per, (w + 1) * per); setO(part, ''); later(el, () => part.forEach((m) => { m.style.transition = ''; }), FADE + 30); }, 30 + w * WAVE);
}
function netFocus(el, tok, svgEl) {
  const nodes = new Map(), labels = new Map(), edges = [...svgEl.querySelectorAll('[data-e]')];
  svgEl.querySelectorAll('.dot[data-tip]').forEach((d) => { const n = d.dataset.tip.split(/[\s\n]/)[0]; nodes.set(n, d); const nx = d.nextElementSibling; if (nx && nx.classList.contains('lb')) labels.set(n, nx); d.setAttribute('tabindex', '0'); d.setAttribute('role', 'button'); d.setAttribute('aria-label', 'Focus ' + n); });
  const ends = (e) => e.dataset.e.split('|'), all = [...nodes.values(), ...labels.values(), ...edges];
  let cur = null;
  const note = el.querySelector('.vz-focus') || el.insertAdjacentElement('beforeend', Object.assign(document.createElement('div'), { className: 'vz-src sub vz-focus' }));
  const clear = () => { clearT(el); cur = null; setO(all, ''); note.innerHTML = 'Click a node to focus it: its direct links appear first, everything else dims.'; };
  const focus = (n, expanded) => {
    clearT(el); cur = n;
    const inc = edges.filter((e) => ends(e).includes(n)).sort((a, b) => Math.abs(parseFloat(b.style.strokeWidth) || 0) - Math.abs(parseFloat(a.style.strokeWidth) || 0));
    const nb = inc.map((e) => ends(e).find((x) => x !== n)), shown = expanded ? inc.length : Math.min(NB_CAP, inc.length), keepE = inc.slice(0, shown), keepN = new Set([n, ...nb.slice(0, shown)]);
    setO(all, 0.1, reduced() ? 0 : 160);
    const step = (list, w) => later(el, () => { if (el._vz === tok && cur === n) setO(list, ''); }, reduced() ? 0 : w * WAVE);
    step([nodes.get(n), labels.get(n)].filter(Boolean), 0);
    step(keepE, 1);
    step([...keepN].filter((x) => x !== n).flatMap((x) => [nodes.get(x), labels.get(x)]).filter(Boolean), 2);
    const hid = inc.length - shown;
    note.innerHTML = `Focus <b>${esc(n)}</b>: ${shown} of ${inc.length} link${inc.length === 1 ? '' : 's'} shown. ` + (inc.length === 0 ? 'No links at this threshold.' : '') + (hid > 0 ? `<button type="button" class="btn sm" data-more>+${hid} more</button> ` : '') + '<button type="button" class="btn sm ghost" data-clear>Clear</button>';
    const more = note.querySelector('[data-more]'); if (more) more.onclick = () => focus(n, true); note.querySelector('[data-clear]').onclick = clear;
  };
  svgEl.addEventListener('click', (e) => { const d = e.target.closest('.dot[data-tip]'); if (d) focus(d.dataset.tip.split(/[\s\n]/)[0]); else if (cur) clear(); });
  svgEl.addEventListener('keydown', (e) => { if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('.dot')) { e.preventDefault(); focus(e.target.dataset.tip.split(/[\s\n]/)[0]); } else if (e.key === 'Escape' && cur) clear(); });
  note.innerHTML = 'Click a node to focus it: its direct links appear first, everything else dims.';
}
const LEG = '<span class="vz-leg"><i class="k-gain">▲</i> up / good · <i class="k-loss">▼</i> down / bad · <i class="k-model">●</i> model · <i class="k-dim">•</i> neutral</span>';
/** Render one graph into el: loading text, then the svg, source line, warnings. opt: {sym, compact} */
export async function renderViz(id, el, opt = {}) {
  const g = GRAPHS.find((x) => x.id === id); if (!g) return;
  const sym = (opt.sym || g.sym || '').toUpperCase(), tok = (el._vz = (el._vz || 0) + 1);
  clearT(el); el.classList.add('vz-box'); wireTips(el);
  el.innerHTML = '<p class="vz-empty" role="status">Loading ' + esc(g.title.toLowerCase()) + '…</p>';
  try {
    const r = await g.load({ api }, sym); if (tok !== el._vz || !el.isConnected) return;
    el.innerHTML = '<div class="vz-fig">' + g.draw(r.data) + '</div>' + '<div class="vz-src sub">' + esc((r.src || '') + (r.as_of ? ' · as of ' + r.as_of : '')) + '</div>' + (opt.compact ? '' : '<div class="vz-src sub">' + LEG + '</div>') + (r.warnings || []).map((w) => `<div class="note warn">${esc(w)}</div>`).join('');
    const sv = el.querySelector('.vz-svg'); if (sv) { if (NETS.has(id)) netFocus(el, tok, sv); reveal(el, tok, sv); }
  } catch (e) {
    if (tok !== el._vz) return;
    el.innerHTML = `<div class="err"><span>${esc(e.message || 'failed')}</span><button class="btn sm" type="button" data-retry>Retry</button></div>`;
    $('[data-retry]', el).onclick = () => { clearViz(); renderViz(id, el, opt); };
  }
}

/** The 'graphs' view: a list of graph titles; clicking one opens it large (only that graph loads). */
export function graphsView(X) {
  const { setHead, newView, disposers } = X, key = 'mosaic.viz.open', symKey = 'mosaic.viz.sym.';
  let cur = ''; try { cur = localStorage.getItem(key) || ''; } catch { /* private mode */ }
  if (!GRAPHS.some((g) => g.id === cur)) cur = GRAPHS[0].id;
  setHead('Graphs', '<button class="btn sm" id="vz-refresh" type="button">Refresh</button>');
  newView(raw(`<div class="vz-wrap"><nav class="vz-list" aria-label="Graph list"><ul>${GRAPHS.map((g, i) => `<li><button type="button" class="vz-item" data-id="${g.id}" aria-pressed="false"><span class="vz-n">${i + 1}</span><span class="vz-t">${esc(g.title)}</span><span class="vz-k">${esc(g.kind)}</span></button></li>`).join('')}</ul></nav><section class="panel vz-stage" aria-live="polite"><div class="ph"><span class="lbl" id="vz-h"></span><span class="meta" id="vz-ctl"></span></div><div class="pb"><p class="sub" id="vz-d"></p><div id="vz-out"></div></div></section></div>`));
  const out = $('#vz-out');
  const open = (id) => {
    const g = GRAPHS.find((x) => x.id === id); if (!g) return; cur = id; try { localStorage.setItem(key, id); } catch { /* ignore */ }
    $$('.vz-item').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.id === id)));
    $('#vz-h').textContent = g.title + ' · ' + g.kind; $('#vz-d').textContent = g.desc;
    let sym = g.sym || ''; if (g.sym) { try { sym = localStorage.getItem(symKey + id) || g.sym; } catch { /* ignore */ } }
    $('#vz-ctl').innerHTML = g.sym ? `<input class="in sym" id="vz-sym" value="${esc(sym)}" maxlength="12" spellcheck="false" autocomplete="off" aria-label="Symbol for ${esc(g.title)}">` : '';
    const run = () => renderViz(id, out, { sym });
    if (g.sym) $('#vz-sym').onchange = (e) => { const v = e.target.value.trim().toUpperCase(); if (/^[A-Z0-9.^=\-]{1,12}$/.test(v)) { sym = v; try { localStorage.setItem(symKey + id, v); } catch { /* ignore */ } run(); } };
    run();
  };
  $$('.vz-item').forEach((b) => { b.onclick = () => open(b.dataset.id); });
  const kd = (e) => {
    if (e.target.closest('input,textarea') || e.ctrlKey || e.metaKey || e.altKey) return;
    const i = GRAPHS.findIndex((g) => g.id === cur), d = e.key === 'j' || e.key === 'ArrowDown' ? 1 : e.key === 'k' || e.key === 'ArrowUp' ? -1 : 0;
    if (d && !e.target.closest('button')) { e.preventDefault(); open(GRAPHS[(i + d + GRAPHS.length) % GRAPHS.length].id); }
  };
  document.addEventListener('keydown', kd); disposers.push(() => document.removeEventListener('keydown', kd));
  $('#vz-refresh').onclick = () => { clearViz(); open(cur); };
  open(cur);
}
