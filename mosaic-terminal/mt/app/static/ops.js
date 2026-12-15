// Overview operations board: a fixed-viewport grid of dense, independently loading panels (ops.css).
// app.js hands in the helpers it owns (api, mount, go, state) so this file has no import cycle.
// Encoding rule (colour-blind user): every direction is an arrow plus an explicit sign, every bar has a value, losses are hatched.
import { html, raw, esc, num, pct, usd, int, delta, $, $$, clamp, fmtDate } from './util.js';
import { reduced, toast } from './motion.js';
import { getQuotes, peekQuote, dropQuote, qmeta } from './quotes.js';
import { MOCK } from './api.js';
import { AS_OF } from './globe-data.js';

const SKEL = '<div class="skel" role="status" aria-label="Loading"><i></i><i></i><i></i><i></i></div>';
/** coloured ▲/▼ + signed value, d decimals */
const chg = (x, d = 2, suffix = '%') => (x == null || !isFinite(x) ? html`<span class="flat">—</span>` : delta(x, d, { suffix }));
const none = (msg) => html`<div class="empty">${msg}</div>`;
const warnLine = (w) => { const a = (w || []).filter(Boolean); return a.length ? html`<div class="wn" title="${a.join(' | ')}"><b>!</b><span class="wt">${a[0]}${a.length > 1 ? ' (+' + (a.length - 1) + ' more)' : ''}</span></div>` : ''; };
const noteLine = (text, title) => html`<div class="wn dim" title="${title || text}"><span class="wt">${text}</span></div>`;
const wd = (d) => new Date(d + 'T12:00:00Z').toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' });
const compact = (v) => (v == null ? '' : v >= 1e9 ? num(v / 1e9, 1) + 'B' : v >= 1e6 ? num(v / 1e6, 1) + 'M' : v >= 1e3 ? num(v / 1e3, 0) + 'K' : num(v, 0));
function ago(t) {
  const d = typeof t === 'number' ? new Date(t > 1e12 ? t : t * 1000) : new Date(t), m = (Date.now() - d) / 6e4;
  if (isNaN(m)) return '—';
  if (m < 0) return 'now';
  if (m < 60) return Math.max(1, Math.round(m)) + 'm';
  if (m < 48 * 60) return Math.round(m / 60) + 'h';
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

const debounce = (f, ms = 120) => { let t = 0; const d = (...a) => { clearTimeout(t); t = setTimeout(() => f(...a), ms); }; d.cancel = () => clearTimeout(t); return d; };
const symOk = (x) => /^[A-Z0-9.^=\-]{1,12}$/.test(x);
const hash = (s) => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
/** "▲ +1.23%" / "▼ −1.23%" / "— 0.00%": arrow and sign always printed, colour is extra */
const dpct = (x, d = 2) => (x == null || !isFinite(x) ? '<span class="flat">—</span>' : Math.abs(x) < 0.5 * 10 ** -d ? `<span class="flat">• ${num(0, d)}%</span>` : `<span class="${x > 0 ? 'gain' : 'loss'}">${x > 0 ? '▲' : '▼'} ${num(x, d, { sign: true })}%</span>`);

/* ------------------------------------------------------------------------------------------------ */
export function opsBoard(X) {
  const { api, mount, go, S, save, setHead, newView, srcLine } = X;
  const store = (k, d) => { try { return JSON.parse(localStorage.getItem('mosaic.' + k)) ?? d; } catch { return d; } };
  const timers = [], offs = [];
  let stopGlobe = null;

  const densLabel = () => (S.density === 'compact' ? 'Compact' : 'Comfortable');
  setHead('Overview', `<button class="btn sm ghost" id="dens" type="button" title="Row density (Shift D)">Density · ${densLabel()}</button><button class="btn primary sm" id="refresh" type="button">Refresh</button>`);

  // panel shell: thin header bar (title left, controls + source/as-of right), body scrolls inside
  let n = 0;
  const op = (id, area, title, o = {}) => html`<section class="op" id="${id}" style="grid-area:${area};--i:${n++}" ${o.primary ? raw('data-primary') : ''} aria-label="${title}"><header class="ph"><h2 class="ot">${title}${o.tag ? raw(` <span class="otag">${o.tag}</span>`) : ''}</h2><span class="oc">${o.ctl ? raw(o.ctl) : ''}</span><span class="meta" data-meta></span><span class="osrc" data-src>&nbsp;</span><button type="button" class="pmax" aria-label="Expand ${title} (F)" title="Expand (F)">⤢</button></header><div class="pb ${o.cls || ''}" data-body>${raw(SKEL)}</div></section>`;
  const secSeg = (id, items, cur) => `<div class="seg sm" id="${id}" role="group">${items.map(([l, v]) => `<button type="button" data-v="${v}" aria-pressed="${v === cur}">${l}</button>`).join('')}</div>`;

  const secW = store('ov.secw', '1d'), movT = store('ov.mov', 'gainers'), calT = store('ov.calt', 'events'), heatS = store('ov.heats', 'all');
  const heatTitles = { held: 'Heatmap · day · size by weight', watch: 'Heatmap · day · equal area', all: 'Heatmap · day · mixed, equal area' };
  newView(html`<div class="ob" id="ob">
    ${op('p-s1', 's1', 'S1 state', { cls: 'flush' })}
    ${op('p-pos', 'pos', 'Holdings')}
    ${op('p-geo', 'geo', 'Supply web · company HQs', { cls: 'flush geo', ctl: '<button class="btn sm ghost" type="button" data-go="globe" title="Open the full Globe (5)">Globe ↗</button>' })}
    ${op('p-mac', 'mac', 'Macro · rates')}
    ${op('p-news', 'news', 'News and events', { cls: 'flush' })}
    ${op('p-watch', 'watch', 'Watchlist', { cls: 'flush wlbox', ctl: '<span class="wl-bar"><input class="in" id="wl-in" type="text" placeholder="Filter or add…" aria-label="Filter watchlist or add a ticker" autocomplete="off" spellcheck="false" maxlength="40"><span class="wl-hint" id="wl-hint" aria-live="polite"></span></span>' })}
    ${op('p-q', 'heat', heatTitles[heatS], { primary: true, cls: 'flush tessbox', ctl: secSeg('heats', [['All', 'all'], ['Held', 'held'], ['Watch', 'watch']], heatS) })}
    ${op('p-hud', 'hud', 'S1 HUD', { cls: 'flush hud' })}
    ${op('p-gau', 'gau', 'Drawdown gauge', { cls: 'flush hud' })}
    ${op('p-nod', 'nod', 'S1 rule graph', { cls: 'flush hud' })}
    ${op('p-stk', 'stk', 'Status', { cls: 'flush hud' })}
    ${op('p-sec', 'sec', 'Sectors', { ctl: secSeg('secw', [['1D', '1d'], ['5D', '5d'], ['1M', '1m']], secW) })}
    ${op('p-mov', 'mov', 'Movers', { cls: 'flush', ctl: secSeg('movt', [['Gain', 'gainers'], ['Lose', 'losers'], ['Vol', 'active'], ['Drops', 'drops']], movT) })}
    ${op('p-cal', 'cal', 'Calendar', { cls: 'flush', ctl: secSeg('calt', [['Events', 'events'], ['CFTC', 'cftc']], calT) })}
  </div>`);
  const board = $('#ob');

  // scroll affordance: panel bodies scroll inside the panel; `.more` (fade at the foot) shows while rows are hidden below
  let fadeRaf = 0;
  const fadeSync = () => { fadeRaf = 0; $$('.op:not(#p-q):not(#p-geo):not(#p-s1) .pb, .wl-scroll', board).forEach((el) => el.classList.toggle('more', el.scrollHeight - el.clientHeight - el.scrollTop > 4)); };
  const fadeSoon = () => { if (!fadeRaf) fadeRaf = requestAnimationFrame(fadeSync); };
  board.addEventListener('scroll', fadeSoon, { capture: true, passive: true });
  { const mo = new MutationObserver(fadeSoon), ro = new ResizeObserver(fadeSoon); mo.observe(board, { childList: true, subtree: true }); ro.observe(board); offs.push(() => { mo.disconnect(); ro.disconnect(); cancelAnimationFrame(fadeRaf); }); }

  /* ---------- S1 strip ---------- */
  function loadS1() {
    return mount('p-s1', (a) => (a || api)('/api/s1'), (env) => {
      const d = env.data, L = d.levels || {}, nc = d.next_check || {}, dc = d.data_check || {}, tw = d.target_weights || {};
      const out = d.state === 'OUT';
      const lo = Math.min(L.exit_line, L.close) * 0.97, hi = Math.max(L.hi12, L.reentry_line, L.close) * 1.02, P = (v) => clamp(((v - lo) / (hi - lo)) * 100, 0, 100);
      const dcOk = dc.status === 'OK';
      const dcWord = dcOk ? '✓ OK' : (dc.status === 'FAIL' ? '× ' : '! ') + (dc.status || 'unavailable');
      const cell = (l, v, sub, c = '') => html`<div class="sc ${c}"><span class="sl">${l}</span><span class="sv">${v}</span>${sub ? html`<span class="ss">${sub}</span>` : ''}</div>`;
      const mainL = out ? 'Move to re-entry' : 'Move to exit';
      const mainV = out ? chg(L.rise_to_reentry_pct) : chg(L.drop_to_exit_pct);
      const mainS = out ? html`${usd(L.reentry_line - L.close, 2, { sign: true })}/sh` : html`${usd(L.close - L.exit_line, 2)}/sh · margin ${pct(L.exit_margin_pct, 1, { sign: true })}`;
      return {
        html: html`<div class="s1s">
          <div class="sc st"><span class="stag ${out ? 'out' : ''}" title="Our model: strategy S1">S1 · ${d.state}</span><span class="ss">confirmed ${fmtDate(d.state_date)}${d.provisional ? html` · <b class="warn">! provisional ${d.provisional_month || ''}</b>` : ''}${d.asif_differs ? html` · <b class="warn">! as-if ${d.state_asif}</b>` : ''}</span></div>
          ${cell('QQQ ' + (d.bar_state === 'stale' ? 'STALE' : d.bar_state === 'intraday' ? 'intraday' : 'close'), html`<span class="num">${num(L.close, 2)}</span>`, fmtDate(d.as_of))}
          ${cell(mainL, mainV, mainS)}
          <div class="sc rl" aria-label="QQQ against the exit and re-entry lines"><div class="rtrk"><i class="fillx" style="left:${P(L.exit_line)}%;width:${Math.max(0, P(L.close) - P(L.exit_line))}%"></i>
            <b class="tk ex" style="left:${P(L.exit_line)}%"><u>EXIT ${num(L.exit_line, 2)}</u></b><b class="tk re" style="left:${P(L.reentry_line)}%"><u>RE-ENTRY ${num(L.reentry_line, 2)}</u></b>
            <b class="tk hi" style="left:${P(L.hi12)}%"><u>12M HIGH ${num(L.hi12, 2)}</u></b><b class="tk nw" style="left:${P(L.close)}%"><u>QQQ</u></b></div></div>
          ${cell('Re-entry line', html`<span class="num">${num(L.reentry_line, 2)}</span>`, html`${pct(L.reentry_margin_pct, 2, { sign: true })} close vs line`)}
          ${cell('Next check', html`<span class="num">${fmtDate(nc.date)}</span>`, html`${nc.weekday || ''} after ${nc.after_et || '—'} ET · ${nc.calendar_days ?? '—'}d${nc.due_now ? html` · <b class="warn">DUE NOW</b>` : ''}`)}
        </div>
        <div class="s1-checks">
          <span>Target weights · ${Object.entries(tw).map(([k, w]) => html`<b>${k === 'TBILL' ? 'T-bill' : k} ${pct(w * 100, 0)}</b> `)}${Object.keys(tw).length ? '' : 'unavailable'}</span>
          <b class="${dcOk ? '' : 'warn'}" title="${dc.message}">Validation · ${dcWord}</b>
          ${warnLine(d.warnings?.length ? d.warnings : env.warnings)}
        </div>`,
        src: '' + String(d.sources?.prices?.source || env.source || '—').split('(')[0].trim() + ' · as of ' + (d.sources?.prices?.as_of || d.as_of || '—'),
      };
    });
  }


  /* ---------- HUD panels (S1 readouts, drawdown gauge, rule graph, status cards): real /api/s1 + /api/positions fields only ---------- */
  const fin = (x) => Number.isFinite(x);
  const na = (why) => html`<span class="hna" title="${why || 'not returned by the API'}">n/a <b class="warn">! missing</b></span>`;
  const hudNote = (d, env) => warnLine(d.warnings?.length ? d.warnings : env.warnings);
  // exit threshold is derived from the data (1 - exit_line / hi12), never assumed
  const exitThr = (L) => (fin(L.exit_line) && fin(L.hi12) && L.hi12 > 0 ? (1 - L.exit_line / L.hi12) * 100 : null);
  const hudRead = (l, v, s) => html`<div class="hr"><span class="hl">${l}</span><span class="hv">${v}</span><span class="hs">${s || ''}</span></div>`;
  function loadHud() {
    return mount('p-hud', (a) => (a || api)('/api/s1'), (env) => {
      const d = env.data, L = d.levels || {}, nc = d.next_check || {}, out = d.state === 'OUT';
      const mv = out ? L.rise_to_reentry_pct : L.drop_to_exit_pct, arrow = (x) => (x > 0 ? '▲' : '▼');
      return {
        html: html`<div class="hudg">
          ${hudRead(out ? 'QQQ to re-entry line' : 'QQQ to exit line', fin(mv) ? html`<span class="${mv > 0 ? 'gain' : 'loss'}">${arrow(mv)} ${num(Math.abs(mv), 2)}%</span>` : na(), fin(out ? L.reentry_line : L.exit_line) ? html`${out ? 're-entry' : 'exit'} ${num(out ? L.reentry_line : L.exit_line, 2)} · close ${num(L.close, 2)}` : 'line n/a')}
          ${hudRead('Drawdown from 12M high', fin(L.dd_pct) ? html`<span class="loss">▼ ${num(Math.abs(L.dd_pct), 2)}%</span>` : na(), fin(L.hi12) ? html`12M high ${num(L.hi12, 2)}` : 'high n/a')}
          ${hudRead('Next month-end check', fin(nc.calendar_days) ? html`${int(nc.calendar_days)}<small>d</small>` : na(), nc.date ? html`${fmtDate(nc.date)}${fin(nc.sessions) ? ' · ' + int(nc.sessions) + ' sessions' : ''}${nc.due_now ? html` · <b class="warn">! DUE NOW</b>` : ''}` : 'date n/a')}
        </div>${hudNote(d, env)}`,
        src: String(d.sources?.prices?.source || env.source || '—').split('(')[0].trim() + ' · as of ' + (d.as_of || '—'),
      };
    });
  }
  function loadGauge() {
    return mount('p-gau', (a) => (a || api)('/api/s1'), (env) => {
      const d = env.data, L = d.levels || {}, thr = exitThr(L), dd = fin(L.dd_pct) ? Math.abs(L.dd_pct) : null;
      if (dd == null || thr == null || !(thr > 0)) return { html: html`<div class="gwrap"><span class="hna">${na('needs levels.dd_pct, hi12, exit_line')}</span></div>`, src: 'as of ' + (d.as_of || '—') };
      const max = Math.max(thr * 1.25, dd * 1.05), A0 = -120, A1 = 120, R = 46, C = 60;
      const pt = (v, r) => { const a = ((A0 + (clamp(v, 0, max) / max) * (A1 - A0)) - 90) * Math.PI / 180; return [C + r * Math.cos(a), C + r * Math.sin(a)]; };
      const arc = (v0, v1, r) => { const [x0, y0] = pt(v0, r), [x1, y1] = pt(v1, r); return `M${x0.toFixed(1)},${y0.toFixed(1)}A${r},${r} 0 ${((v1 - v0) / max) * (A1 - A0) > 180 ? 1 : 0} 1 ${x1.toFixed(1)},${y1.toFixed(1)}`; };
      const ticks = Array.from({ length: 26 }, (_, i) => { const v = (i / 25) * max, [a, b] = pt(v, R + 4), [c, e] = pt(v, R + (i % 5 ? 7 : 10)); return `<line x1="${a.toFixed(1)}" y1="${b.toFixed(1)}" x2="${c.toFixed(1)}" y2="${e.toFixed(1)}"/>`; }).join('');
      const [nx, ny] = pt(dd, R - 8), [t0x, t0y] = pt(thr, R - 6), [t1x, t1y] = pt(thr, R + 13), used = (dd / thr) * 100;
      return {
        html: html`<div class="gwrap"><svg class="gsv" viewBox="0 0 120 112" role="img" aria-label="QQQ drawdown ${num(dd, 1)} percent of 12 month high; exit threshold ${num(thr, 1)} percent; ${num(used, 0)} percent of the way to exit"><g class="gtk">${raw(ticks)}</g>
          <path class="gbg" d="${raw(arc(0, max, R))}"/><path class="gfg" pathLength="1" d="${raw(arc(0, dd, R))}"/>
          <line class="gth" x1="${t0x.toFixed(1)}" y1="${t0y.toFixed(1)}" x2="${t1x.toFixed(1)}" y2="${t1y.toFixed(1)}"/><line class="gnd" x1="${C}" y1="${C}" x2="${nx.toFixed(1)}" y2="${ny.toFixed(1)}"/><circle class="gcn" cx="${C}" cy="${C}" r="2.5"/>
          <text class="gnum" x="${C}" y="86" text-anchor="middle">▼ ${num(dd, 1)}%</text><text class="glab" x="${C}" y="97" text-anchor="middle">VS ${num(thr, 0)}% EXIT LINE</text><text class="glab" x="${C}" y="108" text-anchor="middle">${num(used, 0)}% USED</text></svg></div>`,
        src: 'as of ' + (d.as_of || '—'),
      };
    });
  }
  function loadGraph() {
    return mount('p-nod', (a) => (a || api)('/api/s1'), (env) => {
      const d = env.data, L = d.levels || {}, nc = d.next_check || {}, out = d.state === 'OUT', known = d.state === 'IN' || out, thr = exitThr(L);
      const node = (k, v, s) => html`<div class="nd"><span class="nk">${k}</span><b class="nv">${v}</b><span class="ns">${s}</span></div>`;
      const link = html`<svg class="nl" viewBox="0 0 20 8" aria-hidden="true"><path d="M0,4H17M13,1L17,4L13,7"/></svg>`;
      return {
        html: html`<div class="nodes">
          ${node('QQQ', fin(L.close) ? num(L.close, 2) : 'n/a', fin(L.hi12) ? '12M hi ' + num(L.hi12, 2) : 'hi n/a')}${link}
          ${node('S1 rule', fin(L.exit_line) ? num(L.exit_line, 2) : 'n/a', thr == null ? 'exit line' : 'exit −' + num(thr, 0) + '% of hi')}${link}
          ${node('State', known ? (out ? '▼ EXIT' : '▲ HOLD') : 'n/a', known ? 'S1 ' + d.state + (d.provisional ? ' · provisional' : '') : '! unknown')}${link}
          ${node('Next check', nc.date ? fmtDate(nc.date).slice(5) : 'n/a', nc.after_et ? 'after ' + nc.after_et + ' ET' : 'time n/a')}
        </div>${hudNote(d, env)}`,
        src: 'as of ' + (d.as_of || '—'),
      };
    });
  }
  function loadStack() {
    return mount('p-stk', async (a) => {
      const f = a || api, [s, p] = await Promise.allSettled([f('/api/s1'), f('/api/positions')]);
      if (s.status === 'rejected' && p.status === 'rejected') throw s.reason;
      return { data: { s1: s.value?.data, pos: p.value?.data, srcs: [s.value?.source, p.value?.source] }, source: s.value?.source || p.value?.source, warnings: [] };
    }, (env) => {
      const { s1, pos } = env.data, t = pos?.totals, nc = s1?.next_check, card = (k, v, s) => html`<div class="sk"><span class="hl">${k}</span><b class="hv2">${v}</b><span class="hs">${s || ''}</span></div>`;
      const st = s1?.state === 'IN' || s1?.state === 'OUT' ? s1.state : null;
      return {
        html: html`<div class="stk">
          ${card('Position value', fin(t?.value) ? usd(t.value, 2) : na(pos ? 'totals.value missing' : '/api/positions failed'), pos?.holdings?.origin === 's1-default' ? 'S1 default entry' : fin(t?.day_chg_pct) ? html`day ${dpct(t.day_chg_pct, 2)}` : '')}
          ${card('S1 state', st ? (st === 'IN' ? '▲ IN' : '▼ OUT') : na('/api/s1 failed'), s1 ? 'confirmed ' + fmtDate(s1.state_date) + (s1.provisional ? ' · provisional' : '') : '')}
          ${card('Next check', nc?.date ? fmtDate(nc.date) : na(), nc ? (nc.weekday || '') + ' after ' + (nc.after_et || '—') + ' ET' : '')}
          ${card('Data', s1?.as_of ? 'as of ' + s1.as_of : na(), String(s1?.sources?.prices?.source || env.source || '—').split('(')[0].trim())}
        </div>${s1 && pos ? '' : html`<div class="wn"><b>!</b><span class="wt">${s1 ? '/api/positions' : '/api/s1'} unavailable</span></div>`}`,
        src: 'S1 + holdings',
      };
    });
  }

  /* ---------- Holdings ---------- */
  // weight bar: one segment per position (labelled with its value), cash last
  const wbar = (rows, cash, total) => {
    if (rows.some((r) => !Number.isFinite(r.weight_pct))) return none('Weights unavailable');
    const segs = rows.map((r) => ({ l: r.symbol, w: r.weight_pct }));
    if (cash > 0 && total > 0) segs.push({ l: 'Cash', w: (cash / total) * 100 });
    const tot = segs.reduce((a, x) => a + x.w, 0) || 1;
    return html`<div class="wbar" role="img" aria-label="Weights: ${segs.map((x) => x.l + ' ' + num(x.w, 1) + '%').join(', ')}">${segs.map((x, i) => html`<span class="wseg s${i % 4}" style="flex:${(x.w / tot).toFixed(4)}" title="${x.l} ${num(x.w, 1)}%"><b>${x.l}</b> ${num(x.w, 1)}%</span>`)}</div>`;
  };
  // equity (shares x close over common dates, 3M) with an underwater drawdown band below it
  async function loadEquity(body, rows) {
    const host = $('[data-eqc]', body), sum = $('[data-eqs]', body); if (!host || !rows.length) return;
    const got = (await Promise.all(rows.map((r) => api('/api/bars?' + X.qs({ sym: r.symbol, range: '3mo' })).then((e) => ({ r, d: e.data })).catch(() => null)))).filter(Boolean);
    if (!host.isConnected) return;
    if (got.length !== rows.length) { host.innerHTML = none('Incomplete holdings history'); return; }
    const maps = got.map(({ r, d }) => ({ sh: r.shares, m: new Map(d.dates.map((x, i) => [x, d.close[i]])) }));
    const dates = got[0].d.dates.filter((x) => maps.every((o) => Number.isFinite(o.m.get(x))));
    if (dates.length < 3) { host.innerHTML = none('Not enough history'); return; }
    const eq = dates.map((x) => maps.reduce((a, o) => a + o.sh * o.m.get(x), 0));
    let pk = -Infinity; const dd = eq.map((v) => { pk = Math.max(pk, v); return (v / pk - 1) * 100; }), mdd = Math.min(...dd), tot = (eq[eq.length - 1] / eq[0] - 1) * 100;
    sum.innerHTML = html`<span class="vs">${chg(tot, 1)}</span><span class="vs"><b>max drawdown</b> ${mdd < -0.005 ? html`<span class="loss">▼ ${num(mdd, 1)}%</span>` : '0.0%'}</span>`.toString();
    const draw = () => {
      const W = host.clientWidth, H = host.clientHeight; if (W < 60 || H < 40) { host.replaceChildren(); return; }
      const T = 4, gap = 6, ddH = Math.max(14, Math.round(H * 0.3)), eqB = H - ddH - gap, lo = Math.min(...eq), hi = Math.max(...eq);
      const X_ = (i) => (i / (eq.length - 1)) * W, Y_ = (v) => T + (1 - (v - lo) / (hi - lo || 1)) * (eqB - T - 2), DY = (v) => eqB + gap + (v / (mdd || -1)) * (ddH - 2);
      const line = eq.map((v, i) => (i ? 'L' : 'M') + X_(i).toFixed(1) + ',' + Y_(v).toFixed(1)).join('');
      const ddl = dd.map((v, i) => 'L' + X_(i).toFixed(1) + ',' + DY(v).toFixed(1)).join('');
      host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Equity from ${num(eq[0], 0)} to ${num(eq[eq.length - 1], 0)} dollars, maximum drawdown ${num(mdd, 1)} percent">
        <defs><pattern id="eqh" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="5" stroke="var(--loss)" stroke-width="1.4" stroke-opacity=".7"/></pattern></defs>
        <path d="${line}L${W},${eqB}L0,${eqB}Z" class="ar"/><path d="${line}" class="ln"/>
        <line x1="0" x2="${W}" y1="${eqB + gap}" y2="${eqB + gap}" class="gl"/>
        <path d="M0,${eqB + gap}${ddl}L${W},${eqB + gap}Z" fill="url(#eqh)"/><path d="M0,${eqB + gap}${ddl}" class="dl"/>
        <text x="2" y="${T + 8}" class="ax">${usd(hi, 0)}</text><text x="2" y="${eqB - 2}" class="ax">${usd(lo, 0)}</text></svg>`;
    };
    draw(); const rd = debounce(draw, 120), ro = new ResizeObserver(rd); ro.observe(host); offs.push(() => { ro.disconnect(); rd.cancel(); });
  }
  function loadPos() {
    return mount('p-pos', (a) => (a || api)('/api/positions'), (env) => {
      const d = env.data, t = d.totals || {}, rows = d.positions || [], dd = (d.drawdown || {}).since_entry || {}, L = d.lots?.totals || {};
      const dayKnown = rows.every((r) => Number.isFinite(r.day_chg));
      const kpi = (l, v, s) => html`<div class="kp"><span class="sl">${l}</span><span class="kv">${v}</span><span class="ss">${s}</span></div>`;
      const vs = (nm, x) => (x ? html`<span class="vs"><b>${nm}</b> ${delta(x.ret_pct, 2, { suffix: '%' })}</span>` : '');
      return {
        html: html`<div class="kps">
            ${kpi(d.holdings?.origin === 's1-default' ? 'S1 default' : 'Value', html`<span class="num">${usd(t.value, 2)}</span>`, html`cash ${usd(t.cash, 2)}`)}
            ${kpi('P&L since entry', chg(t.pnl_pct, 2), delta(t.pnl, 2, { prefix: '$' }))}
            ${kpi('Day', chg(dayKnown ? t.day_chg_pct : null, 2), delta(dayKnown ? t.day_chg : null, 2, { prefix: '$' }))}</div>
          ${wbar(rows, t.cash, t.value)}
          <ul class="rows hold" style="--cols:minmax(34px,1fr) 54px 58px 66px 36px"><li class="rh"><span>Sym</span><span>Last</span><span>P&amp;L $</span><span>P&amp;L %</span><span>Wt</span></li>
          ${rows.map((r) => html`<li><button type="button" class="rw" data-sym="${r.symbol}" title="${r.symbol}: ${int(r.shares)} sh · day ${r.day_chg_pct == null ? '—' : num(r.day_chg_pct, 2, { sign: true }) + '%'}"><b class="sy">${r.symbol}</b><span class="num">${num(r.last, 2)}</span><span class="num">${delta(r.pnl, 2)}</span><span class="num">${chg(r.pnl_pct, 2)}</span><span class="num">${pct(r.weight_pct, 1)}</span></button></li>`)}</ul>
          <div class="vsl"><span class="sl">Since entry</span>${vs('Position', dd.pos)}${vs('QQQ', dd.QQQ)}${vs('SPY', dd.SPY)}${dd.gap_vs_qqq_pts == null ? '' : html`<span class="vs">gap vs QQQ ${delta(dd.gap_vs_qqq_pts, 2)} pt</span>`}</div>
          ${d.lots?.lots?.length ? html`<ul class="rows lots" style="--cols:minmax(34px,1fr) 44px 58px 58px 40px"><li class="rh"><span>Tax lot</span><span>Opened</span><span>Value</span><span>Unreal.</span><span>Term</span></li>${d.lots.lots.map((r) => html`<li><div class="rw" title="${int(r.shares)} sh · ${r.days_held}d held · LT from ${fmtDate(r.lt_date)} · tax if sold ${r.tax == null ? 'n/a' : usd(r.tax, 2)}"><b class="sy">${r.sym}</b><span class="num dim">${fmtDate(r.date).slice(5)}</span><span class="num">${num(r.value, 0)}</span><span class="num">${delta(r.pnl, 0)}</span><span class="num">${r.term === 'LT' ? 'LT' : 'ST ' + r.days_to_lt + 'd'}</span></div></li>`)}</ul>` : ''}
          ${L.tax != null ? html`<div class="vsl"><span class="sl">If sold today</span><span class="vs">tax ${L.tax < 0 ? usd(-L.tax, 2) + ' saved' : usd(L.tax, 2)}</span><span class="vs">net ${usd(L.net, 2)}</span><span class="dim">estimate</span></div>` : ''}
          ${warnLine(d.warnings || env.warnings)}
          <div class="eq" aria-label="Current shares replayed over 3 months, excluding cash"><div class="eqh"><span class="sl">Current shares · 3M</span><span class="eqs" data-eqs></span></div><div class="eqc" data-eqc></div></div>`,
        src: String(d.source || env.source || '—').split('(')[0].trim() + ' · as of ' + (d.as_of || '—'),
        after: (b) => loadEquity(b, rows),
      };
    });
  }

  /* ---------- Heatmap (tessera) ---------- */
  // Held uses positive reported weights. Watch and All use equal areas, even for held names.
  let heatScope = heatS, heatLast = null;
  const heatCap = (host) => clamp(Math.floor((host.clientWidth * host.clientHeight) / 5200), 8, 60);
  function heatItems(env, cap) {
    const weights = new Map(env.hold.map((h) => [h.symbol, h.weight_pct]));
    const held = heatScope === 'watch' ? [] : [...weights.keys()].filter((s) => heatScope === 'all' || weights.get(s) > 0);
    const watch = heatScope === 'held' ? [] : S.watch.filter((s) => heatScope === 'watch' || !weights.has(s));
    const move = (s) => Math.abs(env.rows.get(s)?.change_pct ?? 0);
    watch.sort((a, b) => Number(weights.has(b)) - Number(weights.has(a)) || move(b) - move(a));
    const items = [...held, ...watch.slice(0, Math.max(0, cap - held.length))].map((sym) => {
      const r = env.rows.get(sym) || {}, wt = weights.get(sym);
      return { sym, w: heatScope === 'held' ? wt : 1, wt, held: weights.has(sym), stale: r.stale,
        c: r.change_pct ?? null, p: r.price ?? null, name: r.name, lo52: r.wk52_low ?? null, hi52: r.wk52_high ?? null };
    });
    return { items, total: held.length + watch.length, shown: items.length };
  }
  function loadHeat() {
    // A cache-only mount peek must never populate the shared quote cache as fresh.
    return mount('p-q', async () => {
      const pos = await api('/api/positions').catch(() => null), positions = pos?.data;
      const hold = positions?.positions || [];
      const syms = [...new Set([...hold.map((r) => r.symbol), ...S.watch])];
      const rows = await getQuotes(api, syms, { maxAge: 20000 });
      return { ok: true, data: [], source: qmeta.source, as_of: qmeta.as_of, rows, hold, origin: positions?.holdings?.origin,
        holdingsNote: !positions ? 'holdings unavailable' : pos.offline || pos.stale ? 'STALE holdings' : '' };
    }, (env) => {
      heatLast = env;
      if (qmeta.market_state) X.setMarket(qmeta.market_state);
      return {
        html: $('.tess', $('#p-q')) ? null : '<div class="tess" role="group" aria-label="Market heatmap"></div>',
        src: srcLine({ source: qmeta.source || '—', as_of: qmeta.as_of }),
        after: (b) => {
          const host = $('.tess', b);
          if (!host._w) {
            host._w = 1;
            const redraw = debounce(() => { if (host.isConnected && heatLast) drawHeat(host); }, 140);
            let last = host.clientWidth + 'x' + host.clientHeight;
            const ro = new ResizeObserver(() => { const k = host.clientWidth + 'x' + host.clientHeight; if (k !== last) { last = k; redraw(); } }); ro.observe(host);
            const off = X.onTheme(() => drawHeat(host)); offs.push(() => { ro.disconnect(); off(); redraw.cancel(); });
          }
          drawHeat(host);
        },
      };
    });
  }
  function drawHeat(host) {
    if (!heatLast || host.clientWidth < 40) return;
    const { items, total, shown } = heatItems(heatLast, heatCap(host));
    const title = heatTitles[heatScope] + (heatLast.origin === 's1-default' ? ' · S1 default' : '') + (heatLast.holdingsNote ? ' · ' + heatLast.holdingsNote : '');
    $('#p-q .ot').textContent = title;
    $('#p-q').setAttribute('aria-label', title);
    host.setAttribute('aria-label', title);
    $('#p-q .pmax').setAttribute('aria-label', 'Expand ' + title + ' (F)');
    const meta = $('#p-q [data-meta]');
    meta.innerHTML = total > shown ? html`<span class="nw" title="${total - shown} more not drawn: the panel is sized for ${shown} labelled tiles, largest day moves after any reserved holdings. The whole list is in the Watchlist, or expand this panel (F).">${shown} of ${total}</span>`.toString() : total ? total + ' tiles' : '';
    if (!items.length) { host.innerHTML = `<div class="empty">${heatScope === 'held' ? 'No positive holding weights available. Switch to All or Watch.' : 'Nothing to show yet. Add tickers in the Watchlist.'}</div>`; return; }
    X.renderTessera(host, items, { open: (s) => go('chart', s), spark: (s) => api('/api/bars?' + X.qs({ sym: s, range: '3mo' })).then((e) => e.data.close) });
  }

  /* ---------- Watchlist: sortable, filterable, virtualised table ---------- */
  const WL = { sort: store('ov.wsort', 'order'), dir: store('ov.wdir', 1), q: '', cur: null, view: [], rh: 23, hover: null };
  const sparks = new Map(), sparkBusy = new Set();
  let disposed = false;
  const SPARK_TTL = 6e5, SPARK_N = 26;
  const wlRow = (sym) => ({ sym, r: peekQuote(sym) });
  const rangePos = (r) => (r && r.wk52_low != null && r.wk52_high > r.wk52_low && r.price != null ? clamp((r.price - r.wk52_low) / (r.wk52_high - r.wk52_low), 0, 1) : null);
  const SORTS = {
    order: null,
    sym: (a, b) => (a.sym < b.sym ? -1 : a.sym > b.sym ? 1 : 0),
    last: (a, b) => (a.r?.price ?? -1) - (b.r?.price ?? -1),
    day: (a, b) => (a.r?.change_pct ?? -1e9) - (b.r?.change_pct ?? -1e9),
    rng: (a, b) => (rangePos(a.r) ?? -1) - (rangePos(b.r) ?? -1),
  };
  function wlBuild() {
    const q = WL.q.trim().toLowerCase();
    let rows = S.watch.map(wlRow);
    if (q) rows = rows.filter((x) => x.sym.toLowerCase().includes(q) || (x.r?.name || '').toLowerCase().includes(q));
    const f = SORTS[WL.sort];
    if (f) rows = rows.slice().sort((a, b) => f(a, b) * WL.dir);
    WL.view = rows;
  }
  /** mock mode has no 5-day series per symbol: a deterministic walk that ends where the 1-week return says */
  function mockSpark(sym) {
    let seed = hash(sym) || 1; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const r = peekQuote(sym), end = (r?.ret_1w_pct ?? 0) / 100, v = [100];
    for (let i = 1; i < SPARK_N; i++) v.push(v[i - 1] * (1 + (rnd() - 0.5) * 0.02 + end / SPARK_N));
    return v;
  }
  async function sparkLoad(sym) {
    if (disposed || sparkBusy.has(sym)) return;
    sparkBusy.add(sym);
    let v = null;
    try {
      if (MOCK) v = mockSpark(sym);
      else {
        const bars = await api('/api/bars?' + X.qs({ sym, range: '5d' }));
        const c = bars.offline || bars.stale ? [] : bars.data.close.filter(Number.isFinite);
        const step = Math.max(1, Math.ceil((c.length - 1) / (SPARK_N - 1)));
        v = c.filter((_, i) => i === 0 || (c.length - 1 - i) % step === 0);
      }
      if (v.length < 3) v = null;
    } catch { /* retry unavailable series after 30 seconds */ }
    sparkBusy.delete(sym);
    if (disposed) return;
    sparks.set(sym, { retryAt: Date.now() + (v ? SPARK_TTL : 30000), v });
    const el = $(`.wl-r[data-sym="${CSS.escape(sym)}"] .sp`, board);
    if (el) { el.title = v ? sparkTitle(v) : ''; el.innerHTML = v ? sparkSvg(v) : 'N/A'; el.classList.add('go'); }
    wlPump();
  }
  let wlWin = [];
  function wlPump() {
    if (disposed) return;
    for (const sym of wlWin) {
      if (sparkBusy.size >= 4) return;
      const c = sparks.get(sym);
      if (!c || Date.now() >= c.retryAt) sparkLoad(sym);
    }
  }
  function sparkSvg(v) {
    const lo = Math.min(...v), hi = Math.max(...v), sp = hi - lo || 1, up = v[v.length - 1] > v[0], W = 52, H = 14;
    const pts = v.map((y, i) => [(i / (v.length - 1)) * (W - 3) + 1, H - 2 - ((y - lo) / sp) * (H - 4)]);
    const ch = (v[v.length - 1] / v[0] - 1) * 100;
    return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" class="${!ch ? 'flat' : up ? 'up' : 'dn'}" role="img" aria-label="5 day ${!ch ? 'flat' : up ? 'up' : 'down'} ${num(Math.abs(ch), 1)} percent"><polyline points="${pts.map((p) => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' ')}" vector-effect="non-scaling-stroke"/><circle cx="${pts[pts.length - 1][0].toFixed(1)}" cy="${pts[pts.length - 1][1].toFixed(1)}" r="1.6"/></svg>`;
  }
  const sparkTitle = (v) => '5D ' + pct((v.at(-1) / v[0] - 1) * 100, 2, { sign: true });
  const wlRowHtml = (x, k) => {
    const r = x.r, c = r?.change_pct, pos = rangePos(r), sp = sparks.get(x.sym)?.v, held = WL.held?.has(x.sym);
    const stale = r?.stale ? '<strong class="wl-stale warn">STALE</strong>' : '';
    const tip = `${x.sym}${r?.name ? ' · ' + r.name : ''}${r ? ' · 52w ' + num(r.wk52_low, 2) + ' to ' + num(r.wk52_high, 2) : ' · no quote'}`;
    return `<div class="wl-r${WL.cur === x.sym ? ' cur' : ''}" role="option" id="wr-${esc(x.sym)}" data-sym="${esc(x.sym)}" aria-selected="${WL.cur === x.sym}" title="${esc(tip)}" style="--k:${k}"><b class="sy">${esc(x.sym)}${held ? '<i class="hd" title="Held" aria-label="held">●</i>' : ''}</b><span class="wl-px">${r ? num(r.price, 2) : '—'}</span><span class="wl-dy">${dpct(c)}</span><span class="sp${sparks.has(x.sym) ? ' go' : ''}" title="${sp ? sparkTitle(sp) : ''}">${sp ? sparkSvg(sp) : sparks.has(x.sym) ? 'N/A' : ''}</span>${stale || `<span class="rg" role="img" aria-label="${pos == null ? 'no 52 week range' : 'at ' + Math.round(pos * 100) + ' percent of its 52 week range'}">${pos == null ? '' : `<i style="left:${(pos * 100).toFixed(1)}%"></i>`}</span>`}<button type="button" class="rm" tabindex="-1" aria-label="Remove ${esc(x.sym)}" title="Remove (x)">×</button></div>`;
  };
  function wlPaint(root) {
    const sc = $('.wl-scroll', root), box = $('.wl-rows', root), rh = WL.rh, n = WL.view.length;
    const top = sc.scrollTop, H = sc.clientHeight || 200, a = Math.max(0, Math.floor(top / rh) - 6), z = Math.min(n, Math.ceil((top + H) / rh) + 6);
    wlWin = WL.view.slice(Math.max(0, Math.floor(top / rh) - 1), Math.min(n, Math.ceil((top + H) / rh) + 1)).map((x) => x.sym);
    box.style.paddingTop = a * rh + 'px'; box.style.paddingBottom = (n - z) * rh + 'px';
    box.innerHTML = WL.view.slice(a, z).map((x, i) => wlRowHtml(x, wlFirst ? Math.min(i, 16) : 0)).join('');
    wlFirst = false;
    wlPump();
    const empty = $('.wl-empty', root);
    if (empty) {
      empty.hidden = n > 0;
      if (!n) empty.innerHTML = S.watch.length ? html`<b>No match for “${WL.q}”.</b><span>${symOk(WL.q.trim().toUpperCase()) ? 'Press Enter to add ' + WL.q.trim().toUpperCase() + '.' : 'Clear the filter to see all ' + S.watch.length + '.'}</span>`.toString() : '<b>Your watchlist is empty.</b><span>Type a ticker above and press Enter, or</span><button type="button" class="btn sm" data-seed>Add a starter set</button>';
    }
    const m = $('#p-watch [data-meta]'); if (m) m.textContent = WL.q.trim() ? n + ' of ' + S.watch.length : S.watch.length ? S.watch.length + (S.watch.length === 1 ? ' symbol' : ' symbols') : '';
    wlDetail(root);
    wlHead(root);
  }
  let wlFirst = true;
  const wlHead = (root) => $$('.wl-head button', root).forEach((b) => { const on = b.dataset.k === WL.sort; b.setAttribute('aria-sort', on ? (WL.dir > 0 ? 'ascending' : 'descending') : 'none'); b.dataset.on = on && WL.sort !== 'order' ? '1' : ''; b.dataset.d = on && WL.sort !== 'order' ? (WL.dir > 0 ? '↑' : '↓') : ''; });
  function wlDetail(root) {
    const el = $('.wl-detail', root), sym = WL.hover || WL.cur;
    if (!sym) { el.innerHTML = '<span class="dim">j k move · ↵ chart · x remove · a add or filter</span>'; return; }
    const r = peekQuote(sym);
    if (!r) { el.innerHTML = `<b>${esc(sym)}</b> <span class="dim">no quote yet</span>`; return; }
    const fh = r.pct_from_52w_high;
    el.innerHTML = `<div class="d1"><b>${esc(sym)}${r.stale ? ' STALE' : ''}</b><span class="wn-n">${esc(r.name || '')}</span></div><div class="d2"><span>52w ${num(r.wk52_low, 2)}–${num(r.wk52_high, 2)}</span>${fh == null ? '' : `<span>${dpct(fh, 1)} off high</span>`}${r.ret_1m_pct == null ? '' : `<span>1M ${dpct(r.ret_1m_pct, 1)}</span>`}${r.ret_ytd_pct == null ? '' : `<span>YTD ${dpct(r.ret_ytd_pct, 1)}</span>`}</div>`;
  }
  function loadWatch() {
    return mount('p-watch', async () => {
      const [rows, pos] = await Promise.all([getQuotes(api, S.watch), api('/api/positions').catch(() => null)]);
      const actual = pos && !pos.offline && !pos.stale && pos.data.holdings?.origin !== 's1-default';
      WL.held = new Set(actual ? (pos.data.positions || []).map((r) => r.symbol) : []);
      return { ok: true, data: [], source: qmeta.source, as_of: qmeta.as_of, rows };
    }, (env) => {
      const root0 = $('.wl', $('#p-watch'));
      return {
        html: root0 ? null : `<div class="wl">
          <div class="wl-head" role="group" aria-label="Sort"><button type="button" data-k="sym">Sym</button><button type="button" data-k="last">Last</button><button type="button" data-k="day">Day</button><button type="button" data-k="order" title="Original order">5D</button><button type="button" data-k="rng" title="Position inside the 52 week range">52W</button><span></span></div>
          <div class="wl-scroll" tabindex="0" role="listbox" aria-label="Watchlist" aria-describedby="wl-hint"><div class="wl-rows"></div><div class="wl-empty" hidden></div></div>
          <div class="wl-detail" aria-live="off"></div></div>`,
        src: srcLine({ source: qmeta.source || '—', as_of: qmeta.as_of }),
        after: (b) => { const root = $('.wl', b); if (!root._w) { root._w = 1; wlWire(root); } wlSync(root); },
      };
    });
  }
  function wlSync(root) {
    const sc = $('.wl-scroll', root), px = parseFloat(getComputedStyle(sc).getPropertyValue('--rh')); if (px) WL.rh = px;
    wlBuild(); wlPaint(root);
  }
  function wlMove(root, d, abs) {
    const v = WL.view; if (!v.length) return;
    let i = WL.cur ? v.findIndex((x) => x.sym === WL.cur) : -1;
    i = abs != null ? (abs < 0 ? v.length - 1 : abs) : clamp(i < 0 ? (d > 0 ? 0 : v.length - 1) : i + d, 0, v.length - 1);
    WL.cur = v[i].sym;
    const sc = $('.wl-scroll', root), y = i * WL.rh;
    if (y < sc.scrollTop) sc.scrollTop = y; else if (y + WL.rh > sc.scrollTop + sc.clientHeight) sc.scrollTop = y + WL.rh - sc.clientHeight;
    wlPaint(root); sc.setAttribute('aria-activedescendant', 'wr-' + WL.cur);
  }
  function wlRemove(root, sym) {
    const i = WL.view.findIndex((x) => x.sym === sym); S.removeWatch(sym); dropQuote(sym);
    WL.cur = WL.view[i + 1]?.sym || WL.view[i - 1]?.sym || null; if (WL.cur === sym) WL.cur = null;
    toast(sym + ' removed from the watchlist');
  }
  async function wlAdd(sym) {
    if (!symOk(sym)) { toast('“' + sym + '” is not a valid ticker', 'warn'); return; }
    if (S.watch.includes(sym)) { WL.cur = sym; WL.q = ''; const i = $('#wl-in'); if (i) i.value = ''; wlSync($('#p-watch .wl')); wlMove($('#p-watch .wl'), 0, WL.view.findIndex((x) => x.sym === sym)); toast(sym + ' is already on the list'); return; }
    S.addWatch(sym);
    try { const m = await getQuotes(api, [sym], { force: true }); if (!m.get(sym)) { S.removeWatch(sym); toast('No quote for ' + sym + ', not added', 'warn'); return; } } catch { /* offline: keep it, it will price later */ }
    const root = $('#p-watch .wl'); if (!root) return;
    WL.q = ''; const i = $('#wl-in'); if (i) i.value = ''; const hn = $('#wl-hint'); if (hn) hn.textContent = '';
    WL.sort = 'order'; WL.dir = 1; wlSync(root); wlMove(root, 0, WL.view.findIndex((x) => x.sym === sym));
    toast(sym + ' added to the watchlist');
  }
  const STARTER = ['NVDA', 'MSFT', 'AAPL', 'AMZN', 'GOOGL', 'META', 'TSLA', 'AVGO', 'TLT', 'GLD'];
  function wlWire(root) {
    const sc = $('.wl-scroll', root), inp = $('#wl-in'), hint = $('#wl-hint');
    let raf = 0; sc.addEventListener('scroll', () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; wlPaint(root); }); }, { passive: true });
    const ro = new ResizeObserver(debounce(() => { if (root.isConnected) wlSync(root); }, 100)); ro.observe(sc); offs.push(() => ro.disconnect());
    const setHint = () => {
      const t = inp.value.trim().toUpperCase();
      hint.textContent = !t ? '' : !WL.view.length ? (symOk(t) ? '↵ add ' + t : '') : '↵ open · ⇧↵ add';
      hint.classList.toggle('add', !!t && !WL.view.length && symOk(t));
    };
    inp.addEventListener('input', () => { WL.q = inp.value; sc.scrollTop = 0; wlBuild(); wlPaint(root); setHint(); });
    inp.addEventListener('keydown', (e) => {
      e.stopPropagation();
      const t = inp.value.trim().toUpperCase();
      if (e.key === 'Enter') {
        e.preventDefault(); if (!t) return;
        if (e.shiftKey || !WL.view.length) { if (symOk(t)) wlAdd(t); else toast('“' + t + '” is not a valid ticker', 'warn'); }
        else go('chart', (WL.view.find((x) => x.sym === t) || WL.view[0]).sym);
      } else if (e.key === 'ArrowDown') { e.preventDefault(); sc.focus(); wlMove(root, 1); }
      else if (e.key === 'Escape') { if (inp.value) { inp.value = ''; WL.q = ''; wlBuild(); wlPaint(root); setHint(); } else inp.blur(); }
    });
    root.addEventListener('click', (e) => {
      const seed = e.target.closest('[data-seed]'); if (seed) { S.setWatch([...new Set([...S.watch, ...STARTER])]); return; }
      const hb = e.target.closest('.wl-head button');
      if (hb) { const k = hb.dataset.k; if (k === 'order') { WL.sort = 'order'; WL.dir = 1; } else if (WL.sort !== k) { WL.sort = k; WL.dir = k === 'sym' ? 1 : -1; } else if (WL.dir === (k === 'sym' ? 1 : -1)) WL.dir = -WL.dir; else { WL.sort = 'order'; WL.dir = 1; } save('ov.wsort', WL.sort); save('ov.wdir', WL.dir); sc.scrollTop = 0; wlBuild(); wlPaint(root); return; }
      const row = e.target.closest('.wl-r'); if (!row) return;
      e.stopPropagation(); // the board's own [data-sym] handler is not involved; rows are handled here
      if (e.target.closest('.rm')) { wlRemove(root, row.dataset.sym); return; }
      WL.cur = row.dataset.sym; go('chart', row.dataset.sym);
    });
    root.addEventListener('pointerover', (e) => { const r = e.target.closest('.wl-r'); if (r && WL.hover !== r.dataset.sym) { WL.hover = r.dataset.sym; wlDetail(root); } });
    root.addEventListener('pointerleave', () => { WL.hover = null; wlDetail(root); });
    sc.addEventListener('focus', () => { if (!WL.cur && WL.view.length) wlMove(root, 1, 0); });
    // keys that work while the list has focus, or while nothing is focused on the Overview
    const onKey = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const t = e.target, typing = /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable;
      if (typing || $('#layer').children.length || !root.isConnected) return;
      const k = e.key;
      if (t !== sc && t !== document.body && t !== $('#view')) return;
      let used = true;
      if (k === 'j' || (k === 'ArrowDown' && t === sc)) wlMove(root, 1);
      else if (k === 'k' || (k === 'ArrowUp' && t === sc)) wlMove(root, -1);
      else if (k === 'PageDown' && t === sc) wlMove(root, Math.floor(sc.clientHeight / WL.rh));
      else if (k === 'PageUp' && t === sc) wlMove(root, -Math.floor(sc.clientHeight / WL.rh));
      else if (k === 'Home' && t === sc) wlMove(root, 0, 0);
      else if (k === 'End' && t === sc) wlMove(root, 0, -1);
      else if (k === 'Enter' && WL.cur && (t === sc || t === document.body)) go('chart', WL.cur);
      else if (k === 'x' && WL.cur) wlRemove(root, WL.cur);
      else if (k === 'a') { inp.focus(); inp.select(); }
      else used = false;
      if (used) { e.preventDefault(); e.stopPropagation(); }
    };
    document.addEventListener('keydown', onKey); offs.push(() => document.removeEventListener('keydown', onKey));
    const onDens = () => { wlSync(root); };
    window.addEventListener('mosaic:density', onDens); offs.push(() => window.removeEventListener('mosaic:density', onDens));
  }

  /* ---------- Sectors and indexes ---------- */
  const drawnSectors = new Set();
  let secWin = secW;
  function loadSec() {
    return mount('p-sec', (a) => (a || api)('/api/sectors?w=' + secWin), (env) => {
      const rows = env.data.rows || [], mx = Math.max(0.5, ...rows.map((r) => Math.abs(r.c ?? 0)));
      const first = !drawnSectors.has(secWin); drawnSectors.add(secWin);
      let k = 0;
      const grp = (g, title) => { const rs = rows.filter((r) => (r.grp || 'sector') === g).sort((a, b) => b.c - a.c); return rs.length ? html`<li class="gh">${title}</li>${rs.map((r) => html`<li><button type="button" class="rw sr" data-sym="${r.sym}" title="${r.name} (${r.sym}) ${secWin.toUpperCase()}"><span class="nm">${r.name}</span><span class="dbar" aria-hidden="true"><i class="ax"></i><b class="${r.c >= 0 ? 'up' : 'dn'} ${first && !reduced() ? 'gr' : ''}" style="--w:${(Math.abs(r.c) / mx * 100).toFixed(1)}%;--k:${k++}"></b></span><span class="num v">${chg(r.c, 2)}</span></button></li>`)}` : ''; };
      return { html: rows.length ? html`<ul class="rows sect">${grp('sector', 'Sectors')}${grp('idx', 'Indexes and assets')}</ul>${warnLine(env.data.warnings)}` : none('No sector data'), src: String(env.source || '').split('(')[0].trim() + ' · ' + secWin.toUpperCase() + ' · as of ' + (env.as_of || '—') };
    });
  }

  /* ---------- Macro ---------- */
  const MON = (t) => { const m = /^(\d+)\s*([MY])/i.exec(t || ''); return m ? +m[1] * (m[2].toUpperCase() === 'Y' ? 12 : 1) : null; };
  function drawCurve(host, curve) {
    const W = host.clientWidth, H = host.clientHeight; if (W < 60 || H < 36) { host.replaceChildren(); return; }
    const pts = curve.map((c) => ({ ...c, m: MON(c.t) })).filter((c) => c.m && c.y != null);
    if (pts.length < 2) { host.innerHTML = none('Curve unavailable'); return; }
    const L = 30, R = 10, T = 8, B = 14, xs = pts.map((p) => Math.log(p.m)), x0 = Math.min(...xs), x1 = Math.max(...xs);
    const ys = pts.map((p) => p.y), lo = Math.floor((Math.min(...ys) - 0.1) * 4) / 4, hi = Math.ceil((Math.max(...ys) + 0.1) * 4) / 4;
    const X_ = (v) => L + ((Math.log(v) - x0) / (x1 - x0)) * (W - L - R), Y_ = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
    const grid = [lo, (lo + hi) / 2, hi].map((v) => `<line x1="${L}" x2="${W - R}" y1="${Y_(v).toFixed(1)}" y2="${Y_(v).toFixed(1)}" class="gl"/><text x="${L - 4}" y="${(Y_(v) + 3).toFixed(1)}" text-anchor="end" class="ax">${v.toFixed(2)}</text>`).join('');
    const line = pts.map((p, i) => (i ? 'L' : 'M') + X_(p.m).toFixed(1) + ',' + Y_(p.y).toFixed(1)).join('');
    const key = new Set(['3M', '2Y', '10Y', '30Y']), lab = pts.filter((p) => key.has(p.t));
    const dots = pts.map((p) => `<circle cx="${X_(p.m).toFixed(1)}" cy="${Y_(p.y).toFixed(1)}" r="${key.has(p.t) ? 2.6 : 1.6}" class="dt"/>`).join('');
    const tl = lab.map((p) => `<text x="${X_(p.m).toFixed(1)}" y="${H - 3}" text-anchor="middle" class="ax">${p.t}</text><text x="${X_(p.m).toFixed(1)}" y="${(Y_(p.y) - 6).toFixed(1)}" text-anchor="middle" class="vl">${p.y.toFixed(2)}</text>`).join('');
    host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="US Treasury yield curve: ${pts.map((p) => p.t + ' ' + p.y.toFixed(2) + '%').join(', ')}">${grid}<path d="${line}L${X_(pts[pts.length - 1].m).toFixed(1)},${H - B}L${X_(pts[0].m).toFixed(1)},${H - B}Z" class="ar"/><path d="${line}" class="ln ${reduced() ? '' : 'draw'}" pathLength="1"/>${dots}${tl}</svg>`;
  }
  function loadMac() {
    return mount('p-mac', (a) => (a || api)('/api/macro'), (env) => {
      const d = env.data, sp = d.spreads || {}, r = d.rates || {}, v = d.vix || {}, f = d.fng;
      const bp = (x) => (x == null ? html`<span class="flat">—</span>` : delta(x, 0, { suffix: ' bp' }));
      const cell = (l, val, sub) => html`<div class="mc"><span class="sl">${l}</span><span class="mv">${val}</span>${sub ? html`<span class="ss">${sub}</span>` : ''}</div>`;
      const inv = sp['2s10s'] != null && sp['2s10s'] < 0;
      return {
        html: html`<div class="mstats">
          ${cell('VIX', html`<span class="num">${num(v.p, 2)}</span>`, chg(v.c, 2))}
          ${cell('Crypto F&G', f ? html`<span class="num">${int(f.v)}</span>` : '—', f ? html`${f.label || ''}<span class="gauge" aria-hidden="true"><i style="left:${clamp(f.v, 0, 100)}%"></i></span>` : 'unavailable')}
          ${cell('2s10s', bp(sp['2s10s']), sp['2s10s'] == null ? '' : inv ? '× inverted' : '✓ normal')}
          ${cell('3m10y', bp(sp['3m10y']), sp['3m10y'] == null ? '' : sp['3m10y'] < 0 ? '× inverted' : '✓ normal')}
          ${cell('Fed funds', html`<span class="num">${r.ff == null ? '—' : num(r.ff, 2) + '%'}</span>`, '')}
          ${cell('2Y / 10Y', html`<span class="num">${r.y2 == null ? '—' : num(r.y2, 2)} / ${r.y10 == null ? '—' : num(r.y10, 2)}</span>`, '%')}
        </div><div class="mcurve" role="group" aria-label="Yield curve"></div>${warnLine(d.warnings)}`,
        src: 'Treasury · FRED · Yahoo · as of ' + (env.as_of || d.as_of || '—'),
        after: (b) => {
          const host = $('.mcurve', b); drawCurve(host, d.curve || []);
          const dd = debounce(() => drawCurve(host, d.curve || []), 120), ro = new ResizeObserver(dd); ro.observe(host); offs.push(() => { ro.disconnect(); dd.cancel(); });
        },
      };
    });
  }

  /* ---------- News ---------- */
  function loadNews() {
    return mount('p-news', (a) => (a || api)('/api/news'), (env) => {
      const items = env.data.items || [];
      return {
        html: items.length ? html`<ul class="news">${items.slice(0, 40).map((it) => html`<li><time datetime="${it.t}" title="${it.t}">${ago(it.t)}</time><div class="nt"><a href="${it.url}" target="_blank" rel="noopener noreferrer">${it.title}</a><div class="nm"><span class="src">${it.src}</span>${(it.syms || []).slice(0, 4).map((s) => html`<button type="button" class="sy" data-sym="${s}" title="Open ${s} chart">${s}</button>`)}</div></div></li>`)}</ul>${warnLine(env.data.warnings)}` : none('No headlines right now'),
        meta: items.length ? items.length + ' items' : '',
        src: 'as of ' + (items[0] ? String(items[0].t).slice(0, 16).replace('T', ' ') : env.as_of || '—'),
      };
    });
  }

  /* ---------- Movers ---------- */
  let movEnv = null, movTab = movT, calTab = calT;
  const paintMov = (body) => {
    const rows = (movEnv.data?.[movTab] || []);
    body.innerHTML = rows.length ? html`<ul class="rows mv" style="--cols:54px minmax(0,1fr) 58px 74px"><li class="rh"><span>Sym</span><span class="l">Name</span><span>Last</span><span>${movTab === 'active' ? 'Day / Vol' : 'Day'}</span></li>${rows.map((r) => html`<li><button type="button" class="rw" data-sym="${r.sym}" title="${r.name}"><b class="sy">${r.sym}</b><span class="nm">${r.name}</span><span class="num">${num(r.p, 2)}</span><span class="num v">${chg(r.c, 2)}${movTab === 'active' && r.v ? html`<small>${compact(r.v)}</small>` : ''}</span></button></li>`)}</ul>${warnLine(movEnv.data.warnings)}`.toString() : none('Nothing in this list');
  };
  const resetBody = (id) => { const b = $('[data-body]', $('#' + id)); b.innerHTML = SKEL; delete b.dataset.ready; };
  function loadMov() {
    if (movTab === 'drops') return loadDrops();
    return mount('p-mov', (a) => (a || api)('/api/movers'), (env) => {
      movEnv = env;
      return { html: '<div class="mvh"></div>', src: String(env.source || '').split('(')[0].trim() + ' · as of ' + (env.as_of || '—'), after: (b) => paintMov($('.mvh', b)) };
    });
  }

  /* ---------- Calendar (next 14 days) ---------- */
  const loadCal = () => (calTab === 'cftc' ? loadCftc() : loadEvents());
  function loadEvents() {
    return mount('p-cal', (a) => (a || api)('/api/calendar'), (env) => {
      const ev = (env.data.events || []).slice().sort((x, y) => (x.date < y.date ? -1 : x.date > y.date ? 1 : 0)), today = new Date().toISOString().slice(0, 10);
      const dn = (d) => Math.round((Date.parse(d + 'T12:00:00Z') - Date.parse(today + 'T12:00:00Z')) / 864e5);
      const inD = (k) => (k === 0 ? 'today' : k > 0 ? 'in ' + k + 'd' : -k + 'd ago');
      const glyph = (e) => (e.importance === 'high' ? '◆' : '◇');
      // 14-day strip: one tick per day, a glyph per event (stacked when a day has several), today marked
      const byDay = new Map(); ev.forEach((e) => { const k = dn(e.date); if (k >= 0 && k <= 14) (byDay.get(k) || byDay.set(k, []).get(k)).push(e); });
      const strip = html`<div class="cstrip" role="img" aria-label="Events over the next 14 days: ${ev.length} total">
        ${Array.from({ length: 15 }, (_, k) => html`<span class="cday ${k === 0 ? 'td' : ''}" style="left:${(k / 14 * 100).toFixed(2)}%"><i></i>${(byDay.get(k) || []).slice(0, 3).map((e) => html`<b class="${e.importance}" title="${e.title}">${glyph(e)}</b>`)}</span>`)}
        <span class="clab" style="left:0">today</span><span class="clab" style="left:50%">+7d</span><span class="clab" style="left:100%">+14d</span></div>`;
      return {
        html: ev.length ? html`${strip}<ul class="cal">${ev.map((e) => { const k = dn(e.date), f = Math.max(0.06, 1 - Math.max(0, k) / 14); return html`<li class="${e.importance}" title="${e.title} · ${e.importance} importance · ${e.source || ''}${e.time_et ? ' · ' + e.time_et + ' ET' : ''}"><span class="cd">${wd(e.date)} ${e.date.slice(5)}</span><span class="ct"><b aria-hidden="true">${glyph(e)}</b> ${e.title}<span class="vh"> (${e.importance})</span></span><span class="cb" aria-hidden="true"><i style="width:${(f * 100).toFixed(0)}%"></i></span><span class="cr">${inD(k)}</span></li>`; })}</ul>${warnLine(env.data.warnings)}` : html`${none('No high or medium events in the next 14 days')}${warnLine(env.data.warnings)}`,
        meta: ev.length ? ev.length + ' events' : '', src: String(env.source || 'BLS · Fed').split('(')[0].trim() + ' · as of ' + (env.as_of || '—'),
      };
    });
  }

  /* ---------- CFTC ---------- */
  function loadCftc() {
    return mount('p-cal', (a) => (a || api)('/api/flows'), (env) => {
      const rows = env.data.cftc || [], mx = Math.max(10, ...rows.map((r) => Math.abs(r.net_pct_oi ?? 0)));
      return {
        html: rows.length ? html`<ul class="rows cf" style="--cols:minmax(0,1fr) minmax(54px,1.1fr) 62px 34px"><li class="rh"><span>Market</span><span class="l">Net % OI</span><span></span><span>Pctl</span></li>${rows.map((r) => html`<li><div class="rw" title="${r.market}: net ${int(r.net)} contracts (${r.group || 'speculators'}) · ${r.pctile == null ? 'n/a' : 'at the ' + num(r.pctile, 0) + 'th percentile of 3 years'} · ${r.date || ''}"><span class="nm">${r.market}</span><span class="dbar" aria-hidden="true"><i class="ax"></i><b class="${(r.net_pct_oi ?? 0) >= 0 ? 'up' : 'dn'}" style="--w:${(Math.abs(r.net_pct_oi ?? 0) / mx * 100).toFixed(1)}%"></b></span><span class="num v">${r.net_pct_oi == null ? '—' : chg(r.net_pct_oi, 1)}</span><span class="num dim">${r.pctile == null ? '—' : 'P' + num(r.pctile, 0)}</span></div></li>`)}</ul>${noteLine('▲ net long · ▼ net short · ' + (env.data.note ? env.data.note.split(';')[0] : ''), env.data.note || '')}${warnLine(env.data.warnings)}` : none('No positioning data'),
        src: 'CFTC · as of ' + (env.as_of || '—'),
      };
    });
  }

  /* ---------- Best drops ---------- */
  function loadDrops() {
    return mount('p-mov', (a) => (a || api)('/api/drops'), (env) => {
      const d = env.data, rows = d.rows || [], sg = { CALM: '✓', STRESS: '!', PANIC: '×' }[d.state] || '?';
      const f = (x) => (x == null ? html`<span class="flat">—</span>` : chg(x * 100, 1));
      const mx = Math.max(0.05, ...rows.map((r) => Math.abs(r.off_20d_high ?? 0))), br = d.breadth_panic == null ? null : clamp(d.breadth_panic * 100, 0, 100);
      return {
        html: html`<div class="mvh drp"><div class="dstate"><b>${d.state} ${sg}</b><span class="brd" ${br == null ? raw('hidden') : ''} title="Share of the universe more than 10% under its 60-day high"><i style="width:${br ?? 0}%"></i></span><span>${br == null ? '' : num(br, 1) + '% of ' + d.universe_n + ' names >10% under 60d high'}</span></div>
          ${rows.length ? html`<ul class="rows dr" style="--cols:32px 46px 46px minmax(40px,1fr) 52px"><li class="rh"><span>Sym</span><span>1d</span><span>5d</span><span class="l">Off 20d high</span><span></span></li>${rows.map((r) => html`<li><button type="button" class="rw" data-sym="${r.sym}" title="Rank ${r.rank} · ${r.above_200d ? 'above' : 'below'} 200d"><b class="sy">${r.sym}</b><span class="num">${f(r.drop_1d)}</span><span class="num">${f(r.drop_5d)}</span><span class="hbar" aria-hidden="true"><b style="width:${(Math.abs(r.off_20d_high ?? 0) / mx * 100).toFixed(1)}%"></b></span><span class="num">${f(r.off_20d_high)}</span></button></li>`)}</ul>` : none('No names pass the rule')}
          ${noteLine(d.evidence || 'UNPROVEN: a sort order, not a pick', (d.rule || '') + ' ' + (d.evidence || ''))}${warnLine(d.warnings)}</div>`,
        src: srcLine(env).replace(/^mock · /, ''),
      };
    });
  }

  /* ---------- Geo (globe.js, mini mode) ---------- */
  function loadGeo() {
    const p = $('#p-geo'), body = $('[data-body]', p);
    const start = () => {
      body.innerHTML = '<div class="geo-root" id="geo-root"></div>';
      try {
        stopGlobe = X.mountGlobe($('#geo-root', body), {
          mini: true, mark: new Set(S.watch),
          onChart: (sym, v) => go(v, sym),
          fetchQuote: (sym) => api('/api/quote?' + X.qs({ syms: sym })).then((r) => (Array.isArray(r.data) ? r.data[0] : r.data?.rows?.[0] || null)),
        });
        $('[data-meta]', p).textContent = AS_OF;
        $('[data-src]', p).textContent = 'click a company';
      } catch (e) {
        body.innerHTML = html`<div class="err"><span>Map unavailable: ${e.message}</span><button class="btn sm" data-retry type="button">Retry</button></div>`;
        $('[data-retry]', body).onclick = start;
      }
    };
    start();
  }

  /* ---------- wiring ---------- */
  const loaders = { s1: loadS1, hud: loadHud, gau: loadGauge, nod: loadGraph, stk: loadStack, pos: loadPos, watch: loadWatch, heat: loadHeat, sec: loadSec, mac: loadMac, news: loadNews, mov: loadMov, cal: loadCal };
  const loadAll = () => { Object.values(loaders).forEach((f) => f()); X.loadTape(); };
  const reload = (k) => (k && loaders[k] ? loaders[k]() : loadAll());
  S.onWatch = () => { loadWatch(); loadHeat(); };
  $('#refresh').onclick = loadAll;
  loadGeo(); loadAll();

  // symbol clicks anywhere on the board -> chart; header "expand" -> globe
  board.addEventListener('click', (e) => {
    const g = e.target.closest('[data-go]'); if (g) { go(g.dataset.go); return; }
    const s = e.target.closest('[data-sym]'); if (s) go('chart', s.dataset.sym);
  });
  $('#secw').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b || b.dataset.v === secWin) return; secWin = b.dataset.v; save('ov.secw', secWin); $$('#secw button').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); loadSec(); });
  const segClick = (id, cur, apply) => $('#' + id).addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b || b.dataset.v === cur()) return;
    $$('#' + id + ' button').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); apply(b.dataset.v);
  });
  segClick('movt', () => movTab, (v) => {
    const cross = (v === 'drops') !== (movTab === 'drops'); movTab = v; save('ov.mov', v);
    if (cross) { resetBody('p-mov'); loadMov(); } else { const h = $('#p-mov .mvh'); if (movEnv && h) paintMov(h); }
  });
  segClick('calt', () => calTab, (v) => { calTab = v; save('ov.calt', v); resetBody('p-cal'); loadCal(); });
  segClick('heats', () => heatScope, (v) => { heatScope = v; save('ov.heats', v); const h = $('#p-q .tess'); if (h) drawHeat(h); });
  $('#dens').onclick = () => cycleDensity();
  function cycleDensity() { S.setDensity(S.density === 'compact' ? 'comfortable' : 'compact'); const d = $('#dens'); if (d) d.textContent = 'Density · ' + densLabel(); toast('Density: ' + densLabel().toLowerCase()); }
  const onDensKey = () => { const d = $('#dens'); if (d) d.textContent = 'Density · ' + densLabel(); };
  window.addEventListener('mosaic:density', onDensKey); offs.push(() => window.removeEventListener('mosaic:density', onDensKey));

  /* ---------- panel expand (button or F; Esc closes) ---------- */
  let hot = null, maxed = null;
  board.addEventListener('pointerover', (e) => { const p = e.target.closest('.op'); if (p) hot = p; });
  board.addEventListener('focusin', (e) => { const p = e.target.closest('.op'); if (p) hot = p; });
  function toggleMax(p) {
    p = p || maxed || hot || $('#p-q'); if (!p) return;
    const apply = () => {
      if (maxed === p) { p.classList.remove('is-max'); maxed = null; board.classList.remove('has-max'); }
      else { maxed?.classList.remove('is-max'); p.classList.add('is-max'); maxed = p; board.classList.add('has-max'); }
      $('.pmax', p).textContent = p.classList.contains('is-max') ? '⤡' : '⤢';
      $('.pmax', p).setAttribute('title', p.classList.contains('is-max') ? 'Restore (F or Esc)' : 'Expand (F)');
    };
    if (reduced() || typeof document.startViewTransition !== 'function') apply();
    else {
      p.style.viewTransitionName = 'opmax';
      const vt = document.startViewTransition(apply); // the browser morphs the panel between its two boxes
      vt.finished.finally(() => { p.style.viewTransitionName = ''; });
    }
  }
  board.addEventListener('click', (e) => { const m = e.target.closest('.pmax'); if (m) { e.stopPropagation(); toggleMax(m.closest('.op')); } }, true);
  const onKeyMax = (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const t = e.target, typing = /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable;
    if ($('#layer').children.length) return;
    if (e.key === 'Escape' && maxed && !typing) { e.preventDefault(); toggleMax(maxed); }
    else if ((e.key === 'f' || e.key === 'F') && !typing && !e.shiftKey) { e.preventDefault(); toggleMax(); }
  };
  document.addEventListener('keydown', onKeyMax); offs.push(() => document.removeEventListener('keydown', onKeyMax));

  /* ---------- refresh: only while the tab is visible; one catch-up when it returns ---------- */
  let stamp = Date.now();
  const tick = (ms, fn) => timers.push(setInterval(() => { if (!document.hidden) { fn(); stamp = Date.now(); } }, ms));
  tick(30000, () => { loadWatch(); loadHeat(); });
  tick(120000, () => { loadSec(); loadMov(); });
  tick(300000, () => { loadNews(); loadMac(); });
  const onVis = () => { if (!document.hidden && Date.now() - stamp > 45000) { stamp = Date.now(); loadWatch(); loadHeat(); loadMov(); X.loadTape(); } };
  document.addEventListener('visibilitychange', onVis); offs.push(() => document.removeEventListener('visibilitychange', onVis));

  return { reload, dispose() { disposed = true; S.onWatch = null; timers.forEach(clearInterval); offs.forEach((f) => f()); stopGlobe?.(); } };
}
