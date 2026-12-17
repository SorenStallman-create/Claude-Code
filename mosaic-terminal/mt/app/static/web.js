// Two working views: a data-flow graph (can I trust the numbers?) and a correlation web (are my holdings and the market moving together?).
// Both read only what the app already serves (/api/quote, /api/s1, /api/macro, /api/flows, /api/calendar, /api/positions, /api/forecast, /api/bars).
// Colour-blind rule: state is always a glyph + a word + a border style; blue = gain/good, orange = loss/bad, yellow = warning.
import { html, raw, esc, num, delta, $, $$, fmtDate, MINUS } from './util.js';
import { MOCK } from './api.js';

const NOW = () => (MOCK ? Date.parse('2026-12-07T15:00:00Z') : Date.now()); // mock data is dated early Dec 2026
const DAY = 864e5;
const asDate = (s) => { const m = /(\d{4})-(\d\d)-(\d\d)/.exec(String(s || '')); return m ? Date.parse(m[0] + 'T00:00:00Z') : null; };
const ageDays = (s) => { const t = asDate(s); return t == null ? null : Math.floor((NOW() - t) / DAY); };
const ageText = (n) => (n == null ? '' : n <= 0 ? 'today' : n === 1 ? '1 day old' : n + ' days old');

/* ============================== data-flow graph ============================== */
const RANK = { fresh: 0, stale: 1, failed: 2 };
const worst = (...s) => s.reduce((a, b) => (RANK[b] > RANK[a] ? b : a), 'fresh');
const TAG = { fresh: ['●', 'FRESH'], stale: ['◐', 'STALE'], failed: ['✕', 'FAILED'] };

/** fresh | stale | failed from one API call: err = the call threw, maxDays = how old a daily as-of may be before it is stale */
function judge(env, err, maxDays) {
  if (err || !env) return { st: 'failed', why: err ? String(err.message || err) : 'no answer' };
  const age = ageDays(env.as_of);
  const w = (env.warnings || env.data?.warnings || []).find((x) => /^STALE|stale/i.test(String(x)));
  if (env.stale || env.offline) return { st: 'stale', why: 'server is showing saved data', age };
  if (age == null) return { st: 'stale', why: 'no as-of date in the answer', age };
  if (age > maxDays) return { st: 'stale', why: ageText(age) + ' (limit ' + maxDays + ')', age };
  if (w) return { st: 'stale', why: String(w).slice(0, 90), age };
  return { st: 'fresh', why: '', age };
}

async function loadFlow(api) {
  const get = (path) => api(path).then((env) => ({ env }), (err) => ({ err }));
  const [q, s1, mac, fl, cal, pos, fc] = await Promise.all([
    get('/api/quote?syms=QQQ,QLD'), get('/api/s1'), get('/api/macro'), get('/api/flows'), get('/api/calendar'), get('/api/positions'), get('/api/forecast?sym=QQQ'),
  ]);
  const N = {};
  const add = (id, o) => { N[id] = o; };
  const row0 = q.env?.data?.[0];
  const j = judge(q.env && { ...q.env, stale: q.env.stale || q.env.data?.some?.((r) => r.stale) }, q.err, 5);
  add('yahoo', { col: 0, name: 'Yahoo Finance', kind: 'source', ...j, as_of: q.env?.as_of, detail: 'Prices: quotes and daily bars. Market ' + (row0?.market_state || 'state unknown') + '.' });
  const dc = s1.env?.data?.data_check;
  const dcs = dc?.sources || {};
  const bad = Object.entries(dcs).filter(([, v]) => v.status !== 'ok').map(([k]) => k);
  const nj = !dc ? { st: s1.err ? 'failed' : 'stale', why: s1.err ? String(s1.err.message) : 'no cross-check in the S1 answer' } : bad.length ? { st: 'stale', why: 'check not ok: ' + bad.join(', ') } : { st: 'fresh', why: '' };
  add('nasdaq', { col: 0, name: 'Nasdaq.com + local files', kind: 'source', ...nj, as_of: dc?.latest_bar, detail: 'Second opinion on QQQ closes. ' + Object.keys(dcs).map((k) => k.replace('_', ' ') + ' ' + (dcs[k].status || '?')).join(' · ') });
  const jm = judge(mac.env, mac.err, 5);
  add('treasury', { col: 0, name: 'Treasury · FRED', kind: 'source', ...jm, as_of: mac.env?.as_of, ctx: true, detail: 'Yield curve, spreads, VIX. Context on Overview; not an input to S1.' });
  const jf = judge(fl.env, fl.err, 10);
  add('cftc', { col: 0, name: 'CFTC', kind: 'source', ...jf, as_of: fl.env?.as_of, ctx: true, detail: 'Weekly futures positioning. Context only.' });
  const jc = judge(cal.env, cal.err, 3);
  add('cal', { col: 0, name: 'BLS · Fed · SEC EDGAR', kind: 'source', ...jc, as_of: cal.env?.as_of, ctx: true, detail: 'Release calendar, filings. Context only.' });
  const s = s1.env?.data;
  const js = judge(s1.env, s1.err, 5);
  const dcSt = dc && dc.status && dc.status !== 'OK' ? (dc.status === 'FAIL' ? 'failed' : 'stale') : null;
  add('s1', { col: 1, name: 'S1 rule', kind: 'model', st: worst(js.st, dcSt || 'fresh'), why: dcSt ? 'data check ' + dc.status : js.why, as_of: s?.as_of, ins: ['yahoo', 'nasdaq'],
    detail: s ? 'State ' + (s.state || '?') + (s.provisional ? ' (provisional)' : '') + ' · bar ' + (s.bar_state || '?') + ' · data check ' + (dc?.status || 'n/a') : '' });
  const jfc = judge(fc.env, fc.err, 5);
  add('forecast', { col: 1, name: 'Forecast (QQQ)', kind: 'model', ...jfc, as_of: fc.env?.as_of, ins: ['yahoo'], detail: fc.env?.data ? 'Return quantiles, 21 days. Direction has no proven edge.' : '' });
  const p = pos.env?.data;
  const jp = judge(pos.env, pos.err, 5);
  const dflt = p?.holdings?.origin === 's1-default';
  add('pos', { col: 2, name: 'Your position', kind: 'position', ...jp, as_of: pos.env?.as_of, ins: ['yahoo', 's1'],
    detail: p ? (p.positions || []).map((r) => r.symbol + ' ' + r.shares).join(' · ') + (p.totals?.value != null ? ' · $' + num(p.totals.value, 0) : '') + (dflt ? ' · built-in default, not your holdings file' : '') : '' });
  // trust = the node's own state combined with everything upstream of it
  const eff = (id, seen = new Set()) => { const n = N[id]; if (seen.has(id)) return n.st; seen.add(id); return worst(n.st, ...(n.ins || []).map((i) => eff(i, seen))); };
  for (const id of Object.keys(N)) { N[id].id = id; N[id].eff = eff(id); N[id].via = (N[id].ins || []).filter((i) => N[i].st !== 'fresh' || N[i].eff !== 'fresh').map((i) => N[i].name); }
  const edges = [['yahoo', 's1', 'prices'], ['nasdaq', 's1', 'cross-check'], ['yahoo', 'forecast', 'prices'], ['yahoo', 'pos', 'prices'], ['s1', 'pos', 'exit distance']];
  const counts = { fresh: 0, stale: 0, failed: 0 };
  Object.values(N).forEach((n) => counts[n.st]++);
  const asOfs = Object.values(N).map((n) => asDate(n.as_of)).filter(Boolean);
  return { ok: true, data: { N, edges, counts, warnings: [] }, source: 'each node reads its own API call', as_of: asOfs.length ? new Date(Math.max(...asOfs)).toISOString().slice(0, 10) : '—' };
}

const tagEl = (st) => html`<span class="df-tag ${st}"><b aria-hidden="true">${TAG[st][0]}</b> ${TAG[st][1]}</span>`;
function nodeEl(n) {
  const age = ageDays(n.as_of);
  const trust = n.ins ? html`<div class="df-trust ${n.eff}">Trust with inputs: ${tagEl(n.eff)}${n.eff !== 'fresh' && n.via.length ? html` <span class="df-via">because ${n.via.join(', ')}</span>` : ''}</div>` : '';
  return html`<div class="df-node ${n.st}${n.ctx ? ' ctx' : ''}" id="dfn-${n.id}" data-id="${n.id}" tabindex="0" role="group" aria-label="${n.name}: ${TAG[n.st][1]}">
    <div class="df-h"><span class="df-n">${n.name}</span>${tagEl(n.st)}</div>
    <div class="df-a">as of <b>${n.as_of ? fmtDate(n.as_of) : '—'}</b>${age != null ? html` <span class="df-age">· ${ageText(age)}</span>` : ''}</div>
    ${n.why ? html`<div class="df-w">${n.st === 'failed' ? '✕ ' : '! '}${n.why}</div>` : ''}
    <div class="df-d">${n.detail}</div>${trust}</div>`;
}

export function flowView(X) {
  const { api, mount, panel, setHead, newView, disposers } = X;
  setHead('Data flow', '<button class="btn primary sm" id="df-refresh" type="button">Refresh</button>');
  newView(html`<div class="grid">${panel('p-flow', 'Data flow · where every number comes from', { cls: 'c12', primary: 1 })}</div>`);
  let draw = () => {};
  const run = () => mount('p-flow', () => loadFlow(api), (env) => {
    const { N, edges, counts } = env.data;
    const col = (c, title) => html`<div class="df-col"><div class="df-ct">${title}</div>${Object.values(N).filter((n) => n.col === c).map(nodeEl)}</div>`;
    const bad = Object.values(N).filter((n) => n.st !== 'fresh');
    const trustLine = bad.length
      ? html`<b>Check before trusting:</b> ${bad.map((n) => TAG[n.st][0] + ' ' + n.name + ' ' + TAG[n.st][1]).join(' · ')}`
      : html`<b>All sources fresh.</b> Numbers below can be trusted as of their dates.`;
    return { html: html`<div class="df-sum" role="status"><span class="df-cnt">${tagEl('fresh')} ${counts.fresh}</span><span class="df-cnt">${tagEl('stale')} ${counts.stale}</span><span class="df-cnt">${tagEl('failed')} ${counts.failed}</span><span class="df-line">${trustLine}</span></div>
      <div class="df-wrap" id="df-wrap"><svg class="df-svg" id="df-svg" aria-hidden="true"></svg><div class="df-cols">${col(0, 'Data sources')}${col(1, 'Models')}${col(2, 'Position')}</div></div>
      <div class="df-key sub">Line from A to B means B reads A. ${raw('<span class="df-kl s"></span>')} solid = upstream fresh · ${raw('<span class="df-kl t"></span>')} dashed = upstream stale · ${raw('<span class="df-kl f"></span>')} dotted = upstream failed. Dimmed sources are context only and feed no model. Stale limit: 5 days for daily prices (weekends and holidays), 10 for weekly CFTC, 3 for the calendar.</div>`,
      after: () => { draw = () => paintFlow(N, edges); draw(); } };
  });
  run();
  $('#df-refresh').onclick = run;
  const onR = () => draw();
  window.addEventListener('resize', onR);
  disposers.push(() => window.removeEventListener('resize', onR));
}

function paintFlow(N, edges) {
  const wrap = $('#df-wrap'), svg = $('#df-svg'); if (!wrap || !svg) return;
  const wr = wrap.getBoundingClientRect();
  svg.setAttribute('width', wr.width); svg.setAttribute('height', wr.height); svg.setAttribute('viewBox', `0 0 ${wr.width} ${wr.height}`);
  const at = (id, side) => { const el = $('#dfn-' + id); if (!el) return null; const r = el.getBoundingClientRect(); return [(side === 'r' ? r.right : r.left) - wr.left, r.top + r.height / 2 - wr.top]; };
  svg.innerHTML = edges.map(([a, b, lab]) => {
    const p = at(a, 'r'), q = at(b, 'l'); if (!p || !q) return '';
    const st = N[a].st, mx = (p[0] + q[0]) / 2;
    return `<path class="df-edge ${st}" d="M${p[0]},${p[1]} C${mx},${p[1]} ${mx},${q[1]} ${q[0]},${q[1]}"><title>${esc(N[a].name)} → ${esc(N[b].name)} (${esc(lab)}): ${TAG[st][1]}</title></path><circle class="df-dot ${st}" cx="${q[0]}" cy="${q[1]}" r="3"/>`;
  }).join('');
}

/* ============================== correlation web ============================== */
const HELD_FALLBACK = ['QQQ', 'QLD'];
const MARKET = [['SPY', 'S&P 500'], ['XLK', 'Tech'], ['XLF', 'Financials'], ['XLE', 'Energy'], ['XLV', 'Health care'], ['XLU', 'Utilities'], ['GLD', 'Gold'], ['BIL', 'T-bills']];
const NAMES = Object.fromEntries([['QQQ', 'Nasdaq-100'], ['QLD', '2x Nasdaq-100'], ...MARKET]);

function returnsByDate(b) {
  const m = new Map();
  for (let i = 1; i < b.close.length; i++) if (b.close[i] > 0 && b.close[i - 1] > 0) m.set(String(b.dates[i]).slice(0, 10), b.close[i] / b.close[i - 1] - 1);
  return m;
}
function corr(a, b) {
  const n = a.length; if (n < 5) return null;
  const ma = a.reduce((x, y) => x + y, 0) / n, mb = b.reduce((x, y) => x + y, 0) / n;
  let sab = 0, saa = 0, sbb = 0;
  for (let i = 0; i < n; i++) { const x = a[i] - ma, y = b[i] - mb; sab += x * y; saa += x * x; sbb += y * y; }
  return saa < 1e-14 || sbb < 1e-14 ? null : sab / Math.sqrt(saa * sbb);
}

async function loadWeb(api) {
  let held = HELD_FALLBACK, heldNote = 'holdings unavailable: showing QQQ and QLD';
  try { const p = (await api('/api/positions')).data; const h = (p.positions || []).map((r) => r.symbol).filter(Boolean); if (h.length) { held = h; heldNote = p.holdings?.origin === 's1-default' ? 'holdings: built-in S1 default (6 QQQ + 10 QLD), not your file' : ''; } } catch { /* fall back */ }
  const syms = [...new Set([...held, ...MARKET.map((m) => m[0])])];
  const res = await Promise.all(syms.map((s) => api('/api/bars?sym=' + s + '&range=1y').then((e) => ({ s, e }), (err) => ({ s, err }))));
  const bars = {}, warnings = [], failed = [];
  for (const r of res) {
    if (r.err || !r.e?.data?.close?.length) { failed.push(r.s); continue; }
    bars[r.s] = r.e.data;
    if (r.e.data.stale || r.e.stale) warnings.push('STALE: ' + r.s + ' bars are saved data');
  }
  if (failed.length) warnings.push('No data for ' + failed.join(', ') + ': left out');
  if (heldNote) warnings.push(heldNote);
  const ok = Object.keys(bars);
  if (ok.length < 3) throw new Error('Need at least 3 symbols with price history');
  const rets = Object.fromEntries(ok.map((s) => [s, returnsByDate(bars[s])]));
  let dates = [...rets[ok[0]].keys()].filter((d) => ok.every((s) => rets[s].has(d))).sort();
  const last = ok.map((s) => String(bars[s].dates[bars[s].dates.length - 1]).slice(0, 10)).sort()[0];
  return { ok: true, data: { syms: ok, held: held.filter((h) => ok.includes(h)), rets, dates, bars, warnings }, source: 'Yahoo Finance daily closes via /api/bars (1y, price returns)', as_of: last, warnings };
}

function windowCorr(d, n) {
  const dates = d.dates.slice(-n), out = {};
  for (let i = 0; i < d.syms.length; i++) for (let j = i + 1; j < d.syms.length; j++) {
    const a = d.syms[i], b = d.syms[j];
    out[a + '|' + b] = corr(dates.map((x) => d.rets[a].get(x)), dates.map((x) => d.rets[b].get(x)));
  }
  return { n: dates.length, from: dates[0], to: dates[dates.length - 1], c: out };
}
const mean = (a) => { const v = a.filter((x) => x != null); return v.length ? v.reduce((x, y) => x + y, 0) / v.length : null; };
const sg = (x, d = 2) => (x == null ? '—' : num(x, d, { sign: true }));

function webSvg(d, W, ref, opt, label) {
  const S = 460, cx = S / 2, cy = S / 2, R = 168, syms = d.syms;
  // held names on the left arc, market names on the right: they never overlap and the held cluster reads as one block
  const held = syms.filter((s) => d.held.includes(s)), mkt = syms.filter((s) => !d.held.includes(s));
  const pos = {};
  held.forEach((s, i) => { const a = Math.PI + (i - (held.length - 1) / 2) * 0.5; pos[s] = [cx + R * 0.55 * Math.cos(a), cy + R * 0.55 * Math.sin(a)]; });
  mkt.forEach((s, i) => { const a = -Math.PI / 2 + ((i + 0.5) / mkt.length) * Math.PI * 2 * 0.8 + 0.1 - 0.2; pos[s] = [cx + R * Math.cos(a), cy + R * Math.sin(a)]; });
  const links = [], show = opt.min;
  for (const k of Object.keys(W.c)) {
    const r = W.c[k]; if (r == null || Math.abs(r) < show) continue;
    const [a, b] = k.split('|'), rr = ref ? ref.c[k] : null, dl = ref && rr != null ? r - rr : null;
    const tone = dl == null ? '' : dl >= opt.tight ? ' tight' : dl <= -opt.tight ? ' loose' : '';
    links.push({ a, b, r, dl, tone, w: 0.6 + 5.4 * Math.abs(r) });
  }
  links.sort((x, y) => Math.abs(x.r) - Math.abs(y.r));
  const tip = (l) => `${l.a}–${l.b}: ${sg(l.r)}${l.dl != null ? ` (${l.dl >= 0 ? '▲' : '▼'} ${sg(l.dl)} vs long window)` : ''}`;
  return `<svg class="cw-svg" viewBox="0 0 ${S} ${S}" role="img" aria-label="${esc(label)} correlation web: ${links.length} links at or above ${show}">
    ${links.map((l) => `<line class="cw-l${l.tone}${l.r < 0 ? ' neg' : ''}" data-a="${esc(l.a)}" data-b="${esc(l.b)}" x1="${pos[l.a][0].toFixed(1)}" y1="${pos[l.a][1].toFixed(1)}" x2="${pos[l.b][0].toFixed(1)}" y2="${pos[l.b][1].toFixed(1)}" stroke-width="${l.w.toFixed(2)}"><title>${esc(tip(l))}</title></line>`).join('')}
    ${syms.map((s) => { const [x, y] = pos[s], h = d.held.includes(s); return `<g class="cw-n${h ? ' held' : ''}" data-s="${esc(s)}" tabindex="0" role="button" aria-label="Focus ${esc(s)}" transform="translate(${x.toFixed(1)},${y.toFixed(1)})"><title>${esc(s + ' · ' + (NAMES[s] || s) + (h ? ' · you hold this' : ''))}</title>${h ? '<rect x="-9" y="-9" width="18" height="18"/>' : '<circle r="8"/>'}<text y="${h ? 26 : -14}" text-anchor="middle">${esc(s)}${h ? ' ■' : ''}</text></g>`; }).join('')}
  </svg>`;
}


// Focus: click (or Enter on) a name and its direct links appear first, in waves ~200 ms apart with an eased fade, while every other link stays dim.
// At most CW_CAP links are shown per focus (strongest first) with a "+N more" button. Timers are dropped on re-render or a new focus.
const CW_CAP = 8, CW_WAVE = 200;
let cwTimers = [];
function wireFocus(body) {
  if (!body) return;
  cwTimers.forEach(clearTimeout); cwTimers = [];
  const reduce = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  const note = document.createElement('div'); note.className = 'cw-key sub cw-focus'; note.setAttribute('role', 'status'); note.textContent = 'Click a name to focus it: its strongest links appear first, the rest dims.'; body.appendChild(note);
  const setO = (els, o) => els.forEach((e) => { e.style.transition = reduce ? '' : 'opacity 280ms cubic-bezier(.2,.7,.2,1)'; e.style.opacity = o; });
  const clear = () => { cwTimers.forEach(clearTimeout); cwTimers = []; setO($$('.cw-l, .cw-n', body), ''); note.textContent = 'Click a name to focus it: its strongest links appear first, the rest dims.'; };
  const focus = (sym, all) => {
    cwTimers.forEach(clearTimeout); cwTimers = [];
    $$('.cw-svg', body).forEach((svg) => {
      const lines = $$('.cw-l', svg), inc = lines.filter((l) => l.dataset.a === sym || l.dataset.b === sym).sort((a, b) => parseFloat(b.getAttribute('stroke-width')) - parseFloat(a.getAttribute('stroke-width'))), keep = all ? inc : inc.slice(0, CW_CAP);
      const names = new Set([sym, ...keep.flatMap((l) => [l.dataset.a, l.dataset.b])]), nodes = $$('.cw-n', svg), by = (n) => nodes.filter((g) => g.dataset.s === n);
      setO([...lines, ...nodes], '0.1');
      const at = (list, w) => { const go = () => { if (body.isConnected) setO(list, ''); }; if (reduce || !w) go(); else cwTimers.push(setTimeout(go, w * CW_WAVE)); };
      at(by(sym), 0); at(keep, 1); at([...names].filter((n) => n !== sym).flatMap(by), 2);
    });
    const total = Math.max(...$$('.cw-svg', body).map((svg) => $$('.cw-l', svg).filter((l) => l.dataset.a === sym || l.dataset.b === sym).length), 0), hid = all ? 0 : Math.max(0, total - CW_CAP);
    note.innerHTML = `Focus <b>${esc(sym)}</b>: ${Math.min(total, all ? total : CW_CAP)} of ${total} links shown. ${hid ? `<button type="button" class="btn sm" data-more>+${hid} more</button> ` : ''}<button type="button" class="btn sm ghost" data-clear>Clear</button>`;
    const m = note.querySelector('[data-more]'); if (m) m.onclick = () => focus(sym, true); note.querySelector('[data-clear]').onclick = clear;
  };
  const host = $('.cw-pair', body) || body; // re-created on every render, so listeners never stack
  host.addEventListener('click', (e) => { const n = e.target.closest('.cw-n'); if (n) focus(n.dataset.s); });
  host.addEventListener('keydown', (e) => { const n = e.target.closest && e.target.closest('.cw-n'); if (n && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); focus(n.dataset.s); } else if (e.key === 'Escape') clear(); });
}

export function webView(X) {
  const { api, mount, panel, setHead, newView, go, disposers } = X;
  const store = (k, d) => { try { return JSON.parse(localStorage.getItem('mosaic.' + k)) ?? d; } catch { return d; } };
  const st = { short: store('cw.short', 20), long: store('cw.long', 120), min: store('cw.min', 0.4) };
  const segH = (id, items, cur) => `<div class="seg" id="${id}" role="group">${items.map(([l, v]) => `<button type="button" data-v="${v}" aria-pressed="${v === cur}">${l}</button>`).join('')}</div>`;
  setHead('Correlation web', '<button class="btn primary sm" id="cw-refresh" type="button">Refresh</button>');
  newView(html`<div class="grid">${panel('p-web', 'Correlation web · your holdings vs the market, short vs long window', { cls: 'c12', primary: 1 })}${panel('p-webt', 'Biggest changes, short vs long', { cls: 'c12' })}</div>`);
  let data = null;
  const render = () => {
    if (!data) return;
    const d = data, L = windowCorr(d, st.long), Sw = windowCorr(d, st.short);
    const opt = { min: st.min, tight: 0.15 };
    const keys = Object.keys(Sw.c).filter((k) => Sw.c[k] != null && L.c[k] != null && k !== 'QQQ|QLD' && k !== 'QLD|QQQ');
    const avgL = mean(keys.map((k) => L.c[k])), avgS = mean(keys.map((k) => Sw.c[k])), dv = avgL != null && avgS != null ? avgS - avgL : null;
    const verdict = dv == null ? ['•', 'NO READ'] : dv >= 0.1 ? ['▲', 'TIGHTENING'] : dv <= -0.1 ? ['▼', 'LOOSENING'] : ['•', 'STEADY'];
    const q = d.bars.QQQ, qc = q?.close || [], ns = st.short;
    const qRet = qc.length > ns ? (qc[qc.length - 1] / qc[qc.length - 1 - ns] - 1) * 100 : null;
    const qDD = qc.length ? (qc[qc.length - 1] / Math.max(...qc) - 1) * 100 : null;
    const heldAvg = (W) => mean(d.held.flatMap((h) => d.syms.filter((s) => !d.held.includes(s)).map((s) => W.c[h + '|' + s] ?? W.c[s + '|' + h])));
    const hL = heldAvg(L), hS = heldAvg(Sw);
    const html1 = `<div class="cw-ctl"><span class="lbl">Short window</span>${segH('cw-short', [['10d', 10], ['20d', 20], ['40d', 40]], st.short)}<span class="lbl">Long window</span>${segH('cw-long', [['60d', 60], ['120d', 120], ['250d', 250]], st.long)}<span class="lbl">Show links at or above</span>${segH('cw-min', [['0.2', 0.2], ['0.4', 0.4], ['0.6', 0.6]], st.min)}</div>
      <div class="cw-sum" role="status"><div class="cw-k"><span class="lbl">Average link (market pairs)</span><b class="num">${num(avgL, 2)} → ${num(avgS, 2)}</b><span>${dv == null ? '' : dv >= 0 ? '<span class="loss">' : '<span class="gain">'}${verdict[0]} ${verdict[1]} ${sg(dv)}${dv == null ? '' : '</span>'}</span></div>
        <div class="cw-k"><span class="lbl">Your holdings vs market, average</span><b class="num">${num(hL, 2)} → ${num(hS, 2)}</b><span>${hL != null && hS != null ? (hS - hL >= 0 ? '▲ ' : '▼ ') + sg(hS - hL) : ''}</span></div>
        <div class="cw-k"><span class="lbl">QQQ last ${ns}d · from 12-month high</span><b class="num">${qRet == null ? '—' : (qRet < 0 ? '<span class="loss">▼ ' : '<span class="gain">▲ ') + num(qRet, 1, { sign: true }) + '%</span>'} · ${qDD == null ? '—' : '<span class="' + (qDD < 0 ? 'loss' : 'flat') + '">' + (qDD < 0 ? '▼ ' : '') + num(qDD, 1) + '%</span>'}</b></div></div>
      <div class="cw-pair"><figure class="cw-fig"><figcaption><b>Long</b> · last ${L.n} days · ${fmtDate(L.from)} to ${fmtDate(L.to)}</figcaption>${webSvg(d, L, null, opt, 'Long window')}</figure>
      <figure class="cw-fig"><figcaption><b>Short</b> · last ${Sw.n} days · ${fmtDate(Sw.from)} to ${fmtDate(Sw.to)}</figcaption>${webSvg(d, Sw, L, opt, 'Short window')}</figure></div>
      <div class="cw-key sub">Link thickness = size of the correlation (thin 0.2, thick 1.0). ${raw('<span class="cw-kl"></span>')} solid = moves together · ${raw('<span class="cw-kl neg"></span>')} dashed = moves opposite. In the short web: ${raw('<span class="cw-kl tight"></span>')} <b class="loss">orange ▲ = at least 0.15 tighter than the long window</b> (less diversification) · ${raw('<span class="cw-kl loose"></span>')} <b class="gain">blue ▼ = at least 0.15 looser</b> · grey = about the same. ■ = you hold it. QQQ–QLD is left out of the averages (QLD is 2x QQQ, so it always links). T-bills barely move, so their links are noisy and near zero. Correlation is not causation, and a short window is noisy.</div>
      ${d.warnings.map((w) => `<div class="note warn">${esc(w)}</div>`).join('')}`;
    const body = $('#p-web [data-body]'); if (body) body.innerHTML = html1;
    // table: biggest |change|
    const rows = keys.map((k) => ({ k, l: L.c[k], s: Sw.c[k], dl: Sw.c[k] - L.c[k] })).sort((a, b) => Math.abs(b.dl) - Math.abs(a.dl)).slice(0, 10);
    const tb = $('#p-webt [data-body]');
    if (tb) tb.innerHTML = `<div class="tblwrap"><table class="tbl"><caption class="sr">Pairs whose correlation changed most</caption><thead><tr><th class="l">Pair</th><th>Long ${L.n}d</th><th>Short ${Sw.n}d</th><th>Change</th><th class="l">Read</th></tr></thead><tbody>${rows.map((r) => `<tr><td class="l sym">${esc(r.k.replace('|', ' – '))}</td><td class="num">${sg(r.l)}</td><td class="num">${sg(r.s)}</td><td class="num ${r.dl > 0 ? 'loss' : 'gain'}">${r.dl >= 0 ? '▲' : '▼'} ${sg(r.dl)}</td><td class="l rs">${r.dl >= opt.tight ? 'tighter: diversifies less' : r.dl <= -opt.tight ? 'looser: diversifies more' : 'about the same'}</td></tr>`).join('')}</tbody></table></div>`;
    const set = (id, key) => { $$('#' + id + ' button').forEach((b) => { b.onclick = () => { st[key] = +b.dataset.v; try { localStorage.setItem('mosaic.cw.' + key, JSON.stringify(st[key])); } catch { /* private mode */ } render(); }; }); };
    set('cw-short', 'short'); set('cw-long', 'long'); set('cw-min', 'min');
    wireFocus($('#p-web [data-body]'));
    return html1;
  };
  const run = () => mount('p-web', () => loadWeb(api), (env) => { data = env.data; return { html: '', after: render, src: 'Yahoo Finance daily closes · ' + st.long + 'd and ' + st.short + 'd windows · as of ' + (env.as_of || '—') }; });
  run();
  $('#cw-refresh').onclick = run;
}
