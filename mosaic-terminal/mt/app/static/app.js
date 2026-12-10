import { api, MOCK, meta, onMeta, peek, savedLabel, cacheStats } from './api.js';
import { Chart, toMs, priceFmt, multFmt, ddFmt, col } from './charts.js';
import { THEMES, theme, setTheme, cycleTheme, onTheme } from './theme.js';
import { mountGlobe } from './globe.js';
import { COMPANIES as SEED } from './globe-data.js';
import { renderTessera } from './tessera.js';
import { play, toggleSound, soundOn, onSound } from './sounds.js';
import { toast, initSliders, snap, flashChanged, transitionView, reduced } from './motion.js';
import { esc, html, raw, num, pct, usd, int, delta, deltaPct, signed, cls, qs, $, $$, MINUS, fmtDate, clamp } from './util.js';

const VIEWS = ['overview', 'chart', 'forecast', 'lab', 'risk', 'about', 'scorecard', 'journal', 'globe'];
const TITLES = { overview: 'Overview', chart: 'Chart', forecast: 'Forecast', lab: 'Lab', risk: 'Risk', about: 'About', scorecard: 'Scorecard', journal: 'Journal', globe: 'Globe' };
const RANGES = [['1D', '1d'], ['5D', '5d'], ['1M', '1mo'], ['3M', '3mo'], ['6M', '6mo'], ['YTD', 'ytd'], ['1Y', '1y'], ['5Y', '5y'], ['MAX', 'max']];
const RKEY = { d: '1d', w: '5d', m: '1mo', q: '3mo', h: '6mo', x: 'ytd', y: '1y', f: 'max' }; // chart range hotkeys (D W M Q H X Y F; 5Y via ] )
const store = (k, d) => { try { return JSON.parse(localStorage.getItem('mosaic.' + k)) ?? d; } catch { return d; } };
const save = (k, v) => { try { localStorage.setItem('mosaic.' + k, JSON.stringify(v)); } catch { /* private mode */ } };

const S = {
  view: 'overview', sym: store('sym', 'QQQ'), range: store('range', '1y'), sma50: true, sma200: true, hz: 21, riskSym: null,
  watch: store('watch', ['NVDA', 'MSFT', 'TLT']), market: null,
  lab: { models: [], sel: null, params: { start: 2000, cost: 5, cash: true, tax: true }, res: {}, rob: {}, robPending: {}, robErr: {} },
  jr: { kind: '', sym: '' },
};
let disposers = [];
const wiped = new Set(); // hero numerals wipe in once per view entry, never on data refresh
const wipe = (id) => (wiped.has(id) ? '' : (wiped.add(id), 'wipe'));
const V = $('#view');
const MODS = navigator.platform.includes('Mac') ? '⌘K' : 'Ctrl K';
$('#kmod').textContent = MODS;

/* ---------------- shared bits ---------------- */
const panel = (id, label, o = {}) => html`<section class="panel ${o.cls || ''}" id="${id}" ${o.primary ? raw('data-primary') : ''}><div class="ph"><span class="lbl">${label}</span><span class="meta" data-meta>${o.meta || ''}</span></div><div class="pb ${o.flush ? 'flush' : ''}" data-body><div class="skel" role="status" aria-label="Loading"><i></i><i></i><i></i></div></div><div class="src" data-src>&nbsp;</div></section>`;
const srcLine = (env, extra) => '' + (env.source || '—') + ' · as of ' + (env.as_of || '—') + (extra ? ' · ' + extra : '');
const notes = (arr, c = 'warn') => (arr || []).map((w) => html`<div class="note ${c}">${w}</div>`);

/** Load into a panel: loader() -> env; render(env, body, panel) -> {html, after, src, meta}. Errors render inline with retry. */
async function mount(id, loader, render) {
  const p = document.getElementById(id); if (!p) return;
  const body = $('[data-body]', p);
  let base = '', shown = null;
  const paint = (env, note) => {
    const before = body.dataset.ready ? snap(body) : null, wasSkel = !!body.querySelector('.skel');
    const r = render(env, body, p) || {};
    if (r.html != null) body.innerHTML = r.html;
    body.dataset.ready = '1';
    if (wasSkel && !reduced()) { body.classList.add('in'); setTimeout(() => body.classList.remove('in'), 220); }
    base = r.src != null ? r.src : srcLine(env);
    setPanelSrc(base, note);
    if (r.meta != null) $('[data-meta]', p).innerHTML = r.meta;
    r.after?.(body);
    flashChanged(body, before);
    return env;
  };
  const setPanelSrc = (b, note) => {
    const st = b + (note ? ' · ' + note : '');
    $('[data-src]', p).textContent = st; const ph = $('.ph', p); if (ph && st) ph.title = st;
    if (p.dataset.primary != null) setSrc(st);
  };
  try {
    // stale-while-revalidate: paint the saved copy at once (if any), then replace it with the fresh one
    if (!body.dataset.ready) {
      const pk = await peek(loader);
      if (pk && p.isConnected) { try { paint(pk.value, 'saved ' + savedLabel(pk.saved) + ' · updating'); shown = pk; } catch { /* bad copy: wait for fresh */ } }
    }
    const hits0 = cacheStats.offlineHits;
    const env = await loader();
    if (!p.isConnected) return;
    const off = cacheStats.offlineHits > hits0, note = off ? 'offline · showing data saved ' + savedLabel(meta.offlineSaved) : meta.stale ? 'offline · server is showing saved data' : null;
    if (shown && JSON.stringify(env) === JSON.stringify(shown.value)) { setPanelSrc(base.replace(/ · (saved .*|offline .*)$/, ''), note); return env; }
    return paint(env, note);
  } catch (e) {
    if (!p.isConnected) return;
    if (shown) { setPanelSrc(base, 'offline · showing data saved ' + savedLabel(shown.saved) + ' (' + e.message + ')'); return; }
    body.innerHTML = html`<div class="err"><span>${e.message}</span><button class="btn sm" data-retry>Retry</button></div>`;
    $('[data-src]', p).textContent = '';
    $('[data-retry]', body).onclick = () => { body.innerHTML = '<div class="skel" role="status" aria-label="Loading"><i></i><i></i><i></i></div>'; mount(id, loader, render); };
  }
}
let srcText = '';
function setSrc(t) { srcText = t || ''; renderStatus(); }
function setHead(title, tools = '') { $('#vtitle').textContent = title; $('#vtools').innerHTML = tools; }
function newView(inner) { V.innerHTML = html`<div class="view">${inner}</div>`; V.scrollTop = 0; }
function track(c) { disposers.push(() => c.destroy()); return c; }
const symIn = (v) => html`<input class="in sym" id="symin" value="${v}" maxlength="12" spellcheck="false" autocomplete="off" aria-label="Symbol">`;
function bindSym(view) {
  const i = $('#symin'); if (!i) return;
  i.addEventListener('keydown', (e) => { if (e.key === 'Enter') { const s = i.value.trim().toUpperCase(); if (/^[A-Z0-9.^=\-]{1,12}$/.test(s)) go(view, s); } e.stopPropagation(); });
}
const tipRows = (head, rows) => html`<div class="d">${head}</div>${rows.map((r) => html`<div class="r"><span>${r.c ? raw(`<i style="background:${col(r.c)}"></i>`) : ''}${r.l}</span><span>${raw(r.v)}</span></div>`)}`.toString();
const seg = (id, items, cur) => html`<div class="seg" id="${id}" role="group">${items.map(([l, v]) => html`<button type="button" data-v="${v}" aria-pressed="${String(v === cur)}">${l}</button>`)}</div>`;

/* ---------------- router ---------------- */
function go(view, sym) {
  const h = '#' + view + (sym ? '/' + encodeURIComponent(sym) : '');
  if (location.hash === h) route(); else location.hash = h;
}
let lastIn = 'pointer';
document.addEventListener('keydown', () => { lastIn = 'key'; }, true);
document.addEventListener('pointerdown', () => { lastIn = 'pointer'; }, true);
let routed = false;
function route() {
  const [v, s] = decodeURIComponent(location.hash.slice(1)).split('/');
  const view = VIEWS.includes(v) ? v : 'overview';
  if (s && ['chart', 'forecast', 'risk'].includes(view)) { S.sym = s.toUpperCase(); save('sym', S.sym); }
  const prev = S.view, changed = routed && prev !== view;
  S.view = view; routed = true;
  $$('#nav a').forEach((a) => (a.dataset.view === view ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
  document.title = 'Mosaic · ' + TITLES[view];
  closeLayer();
  const swap = () => { disposers.forEach((d) => d()); disposers = []; wiped.clear(); srcText = ''; VIEW_FN[view](); };
  // pointer navigation slides 16 px with the nav order; keyboard navigation (1-8, G x) only fades, 100 ms (repeated actions stay fast)
  if (changed) transitionView(swap, lastIn === 'key' ? 0 : Math.sign(VIEWS.indexOf(view) - VIEWS.indexOf(prev))); else swap();
}
$$('#nav a').forEach((a) => a.addEventListener('click', (e) => { e.preventDefault(); play('tab'); go(a.dataset.view, ['chart', 'forecast', 'risk'].includes(a.dataset.view) ? S.sym : null); }));
$('#kbtn').onclick = () => openPalette();
const sbtn = $('#sbtn'); if (sbtn) { const syncS = () => { sbtn.setAttribute('aria-pressed', String(soundOn())); sbtn.querySelector('span').textContent = soundOn() ? 'Sound' : 'Muted'; }; sbtn.onclick = toggleSound; onSound(syncS); syncS(); }

/* ---------------- ticker tape (global, under the view header) ---------------- */
const tapeEl = $('#tape');
const tapeSyms = () => [...new Set(['QQQ', 'SPY', ...S.watch])];
const tapeItem = (r, dup) => { const c = r.change_pct, up = c >= 0; return `<button type="button" class="tq" data-sym="${esc(r.symbol)}" ${dup ? 'tabindex="-1" aria-hidden="true"' : ''} aria-label="Open chart ${esc(r.symbol)}"><b>${esc(r.symbol)}</b><span class="px">${num(r.price, 2)}</span><small class="${cls(c)}">${c == null ? '' : (up ? '▲ ' : '▼ ') + pct(Math.abs(c), 2)}</small></button>`; };
let tapeKey = '';
function paintTape(rows) {
  const key = rows.map((r) => r.symbol).join();
  if (key === tapeKey && tapeEl.firstChild) { // same symbols: update numbers in place so the scroll never jumps
    const old = new Map($$('.tq', tapeEl).map((b) => [b.dataset.sym, $('.px', b)?.textContent]));
    rows.forEach((r) => $$(`.tq[data-sym="${r.symbol}"]`, tapeEl).forEach((b) => { b.outerHTML = tapeItem(r, b.getAttribute('aria-hidden') === 'true'); }));
    if (!reduced()) $$('.tq', tapeEl).forEach((b) => { const px = $('.px', b); if (px && old.has(b.dataset.sym) && old.get(b.dataset.sym) !== px.textContent) { px.classList.add('flash'); setTimeout(() => px.classList.remove('flash'), 650); } });
    return;
  }
  tapeKey = key;
  const group = (dup) => rows.map((r) => tapeItem(r, dup)).join('');
  const build = (n) => { tapeEl.innerHTML = `<div class="row">${Array.from({ length: 2 * n }, (_, i) => `<span class="${i >= n ? 'dup' : ''}" style="display:flex">${group(i >= n)}</span>`).join('')}</div>`; };
  build(1);
  requestAnimationFrame(() => {
    const row = $('.row', tapeEl); if (!row) return;
    const g = row.firstElementChild.getBoundingClientRect().width, n = Math.max(1, Math.ceil(tapeEl.clientWidth / (g || 1)));
    if (n > 1) build(n);
    tapeEl.style.setProperty('--dur', ($('.row', tapeEl).scrollWidth / 2 / 36).toFixed(1) + 's'); // 36 px/s
  });
}
tapeEl.addEventListener('click', (e) => { const b = e.target.closest('.tq'); if (b) go('chart', b.dataset.sym); });
async function loadTape() {
  try { const env = await api('/api/quote?syms=' + tapeSyms().join(',')); const rows = (env.data || []).filter((r) => r.price != null); tapeEl.hidden = !rows.length; if (rows.length) paintTape(rows); } catch { tapeEl.hidden = true; }
}
setInterval(() => { if (!document.hidden) loadTape(); }, 60000);

/* ---------------- OVERVIEW ---------------- */
function overview() {
  setHead('Overview', '<button class="btn primary" id="refresh" type="button">Refresh</button>');
  newView(html`
    <div class="grid two ov">
      <div class="stack">${panel('p-s1', 'S1 state')}
        <section class="panel" id="p-q" data-primary><div class="ph"><span class="lbl">Mosaic <span class="dim">· day return, tile area = weight</span></span><span class="meta tw" data-meta></span></div><div class="pb flush tessbox" data-body><div class="skel" role="status" aria-label="Loading"><i></i><i></i><i></i></div></div><div class="src" data-src>&nbsp;</div></section>${panel('p-cal', 'Next 14 days · BLS and FOMC')}</div>
      <div class="stack">${panel('p-pos', 'Holdings', { cls: 'slab' })}${panel('p-dd', 'Drawdown vs QQQ / SPY')}</div>
    </div>`);
  const loadAll = () => { loadQuotes(); loadTape(); loadS1(); loadPos(); loadCal(); };
  $('#refresh').onclick = loadAll;
  loadAll();
  const t = setInterval(() => { if (!document.hidden) loadQuotes(); }, 60000);
  disposers.push(() => clearInterval(t));
}
function loadQuotes() {
  return mount('p-q', async (a) => {
    a = a || api;
    const hold = (await a('/api/positions').catch(() => null))?.data?.positions || [];
    const syms = [...new Set([...hold.map((r) => r.symbol), 'SPY', ...S.watch])];
    const env = await a('/api/quote?syms=' + syms.join(','));
    return { ...env, hold, syms };
  }, (env) => {
    const rows = env.data || [], by = new Map(rows.flatMap((r) => [[r.symbol, r], [r.query || r.symbol, r]])), q0 = by.get('QQQ') || rows[0];
    if (q0) { S.market = q0.market_state; renderStatus(); }
    const held = new Set(env.hold.map((h) => h.symbol));
    const items = [...env.hold.map((h) => ({ sym: h.symbol, w: Math.max(2, h.weight_pct || 0), wt: h.weight_pct, held: true })), ...env.syms.filter((s) => !held.has(s) && !held.has(by.get(s)?.symbol)).map((s) => ({ sym: s, w: 12, held: false }))]
      .map((it) => { const r = by.get(it.sym) || {}; return { ...it, c: r.change_pct ?? null, p: r.price ?? null, name: r.name, lo52: r.wk52_low ?? null, hi52: r.wk52_high ?? null }; });
    const mine = S.watch.filter((s) => !held.has(s) && !held.has(by.get(s)?.symbol));
    return {
      html: html`<div class="tess" role="group"></div>`,
      meta: html`${mine.map((s) => html`<button class="wchip" data-rm="${s}" type="button" title="Remove ${s} from the watchlist" aria-label="Remove ${s}">${s} ×</button>`)}<input class="in" id="qadd" placeholder="+ SYMBOL" maxlength="10" aria-label="Add symbol to watchlist">`.toString(),
      src: srcLine({ source: (q0 && q0.source) || env.source, as_of: (q0 && q0.as_of) || env.as_of }),
      after: (b) => {
        const host = $('.tess', b), draw = () => renderTessera(host, items, { open: (s) => go('chart', s), spark: (s) => api('/api/bars?' + qs({ sym: s, range: '3mo' })).then((e) => e.data.close) });
        draw(); let last = host.clientWidth + 'x' + host.clientHeight;
        const ro = new ResizeObserver(() => { const k = host.clientWidth + 'x' + host.clientHeight; if (k !== last) { last = k; draw(); } }); ro.observe(host);
        const off = onTheme(draw); disposers.push(() => { ro.disconnect(); off(); });
        const p = $('#p-q');
        $$('[data-rm]', p).forEach((c) => (c.onclick = () => { S.watch = S.watch.filter((x) => x !== c.dataset.rm); save('watch', S.watch); loadQuotes(); loadTape(); }));
        const a = $('#qadd', p); a.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Enter') { const s = a.value.trim().toUpperCase(); if (/^[A-Z0-9.^=\-]{1,10}$/.test(s) && !S.watch.includes(s)) { S.watch.push(s); save('watch', S.watch); loadQuotes(); loadTape(); } } };
      },
    };
  });
}
function loadS1() {
  return mount('p-s1', (a) => (a || api)('/api/s1'), (env) => {
    const d = env.data, L = d.levels || {}, nc = d.next_check || {}, dc = d.data_check || {}, tw = d.target_weights || {};
    const lo = Math.min(L.exit_line, L.close) * 0.965, hi = Math.max(L.hi12, L.reentry_line, L.close) * 1.025, P = (v) => clamp(((v - lo) / (hi - lo)) * 100, 0, 100);
    const mk = (v, lab, c) => html`<div class="m ${c}" style="left:${P(v)}%"><span>${lab}<b>${num(v, 2)}</b></span></div>`;
    const dcCls = dc.status === 'OK' ? 'ok' : dc.status === 'FAIL' ? 'fail' : 'warn';
    const out = d.state === 'OUT';
    const heroV = out ? L.rise_to_reentry_pct : L.exit_margin_pct;
    const heroCap = out
      ? html`Below the re-entry line <span>${num(L.reentry_line, 2)} · needs ${pct(L.rise_to_reentry_pct, 2, { sign: true })} to re-enter</span>`
      : html`Above the exit line <span>${num(L.exit_line, 2)} · ${usd(L.close - L.exit_line, 2)}/sh of room · 12M high ${num(L.hi12, 2)}, dd ${pct(L.dd_pct, 2)}</span>`;
    const cm = ((dc.message || '').replace(/^DATA CHECK \w+:\s*/, '').split(' agree')[0].replace(/close\(s\) on .*$/, '') + (dc.message ? 'closes agree' : '')).slice(0, 60);
    return {
      html: html`
        <div class="s1tag"><span class="stag ${out ? 'out' : ''}" title="Our model: strategy S1">S1 · ${d.state}</span>
          ${d.provisional ? html`<span class="warn-t" title="The rule decides on the month-end close; this month is not closed yet">! Provisional ${d.provisional_month || ''}</span>` : ''}
          ${d.asif_differs ? html`<span class="warn-t">! As-if ${d.state_asif}</span>` : ''}
          ${dc.status && dc.status !== 'OK' ? html`<span class="badge ${dcCls}" title="${dc.message || ''}">Data ${dc.status}</span>` : ''}
          <span class="lbl">QQQ ${num(L.close, 2)} ${d.bar_state === 'final' ? 'close' : 'live'} · ${fmtDate(d.as_of)} · in since ${fmtDate(d.state_date)}${dc.status === 'OK' ? ' · data checks agree' : ''}</span></div>
        <div class="hero-num s1hero ${wipe('s1')}" aria-label="${out ? 'Rise needed to re-entry' : 'Distance to exit'}">${pct(heroV, 1, { sign: !out || true })}</div>
        <div class="s1cap">${heroCap}</div>
        <div class="ruler" aria-label="Price relative to exit and re-entry lines">
          <div class="trk"></div><div class="fill" style="left:${P(L.exit_line)}%;width:${Math.max(0, P(L.close) - P(L.exit_line))}%"></div>
          ${mk(L.exit_line, 'Exit', 'ex')}${mk(L.reentry_line, 'Re-entry', 're')}${mk(L.hi12, '12M high', 'hi')}
          <div class="px ${P(L.close) < 14 ? 'at-left' : ''}" style="left:${P(L.close)}%">QQQ ${num(L.close, 2)}</div></div>
        <div class="facts">
          <div><span class="lbl">Drop to exit</span><span class="v loss">▼ ${pct(L.drop_to_exit_pct, 2)}</span><small>${usd(L.close - L.exit_line, 2)} per share</small></div>
          <div><span class="lbl">Re-entry line</span><span class="v">${num(L.reentry_line, 2)}</span><small>${pct(L.reentry_margin_pct, 2, { sign: true })} vs close · needs ${pct(L.rise_to_reentry_pct, 2, { sign: true })}</small></div>
          <div><span class="lbl">Next check</span><span class="v">${fmtDate(nc.date)}</span><small>${nc.weekday || ''} after ${nc.after_et || '—'} ET · ${nc.calendar_days ?? '—'}d · fill ${nc.fill_weekday || ''} ${fmtDate(nc.fill_date)} ${nc.fill_at || ''}${nc.due_now ? ' · DUE NOW' : ''}</small></div>
          <div><span class="lbl">Target weights</span><span class="v">${Object.entries(tw).map(([k, w]) => num(w * 100, 0)).join(' / ')}</span><small>${Object.keys(tw).map((k) => (k === 'TBILL' ? 'T-bill' : k)).join(' / ')} · ${cm}</small></div></div>
        ${notes(d.warnings)}`,
      src: '' + (d.sources?.prices?.source || env.source || '—').slice(0, 120) + ' · as of ' + (d.sources?.prices?.as_of || d.as_of || '—'),
    };
  });
}
function loadPos() {
  return mount('p-pos', (a) => (a || api)('/api/positions'), (env) => {
    const d = env.data, t = d.totals || {}, rows = d.positions || [];
    const tr = (r) => html`<tr class="clk" data-sym="${r.symbol}"><td class="sym">${r.symbol}</td><td class="num hide-n">${int(r.shares)}</td><td class="num">${num(r.last, 2)}</td><td class="num">${num(r.value, 2)}</td><td class="num">${signed(r.pnl, 2)}</td><td class="num">${signed(r.pnl_pct, 2, { suffix: '%' })}</td><td class="num hide-n">${signed(r.day_chg_pct, 2, { suffix: '%' })}</td><td class="num">${num(r.weight_pct, 1)}%</td></tr>`;
    const st = (l, a, b) => html`<div><div class="lbl">${l}</div><div class="num" style="font-size:15px;line-height:20px;margin-top:2px">${a}</div><div class="sub" style="font-size:11px;line-height:16px">${b}</div></div>`;
    return {
      html: html`
        <div class="lbl">Total value</div>
        <div class="hero-num" style="font-size:clamp(32px,3vw,44px);margin:6px 0 16px -1px">${usd(t.value, 2)}</div>
        <div style="display:grid;grid-template-columns:repeat(4,auto);justify-content:space-between;gap:12px;padding-bottom:14px">
          ${st('P&L since entry', deltaPct(t.pnl_pct, 2), signed(t.pnl, 2, { prefix: '$' }))}${st('Day', deltaPct(t.day_chg_pct, 2), signed(t.day_chg, 2, { prefix: '$' }))}${st('Cost', usd(t.cost, 2), 'cash basis')}${st('Cash', usd(t.cash, 2), 'uninvested')}</div>
        <table class="tbl"><thead><tr><th>Sym</th><th class="hide-n">Sh</th><th>Last</th><th>Value</th><th>P&amp;L $</th><th>P&amp;L %</th><th class="hide-n">Day %</th><th>Wt</th></tr></thead>
        <tbody>${rows.map(tr)}<tr class="tot"><td>Total</td><td class="hide-n"></td><td></td><td class="num">${num(t.value, 2)}</td><td class="num">${signed(t.pnl, 2)}</td><td class="num">${signed(t.pnl_pct, 2, { suffix: '%' })}</td><td class="num hide-n">${signed(t.day_chg_pct, 2, { suffix: '%' })}</td><td class="num">100.0%</td></tr></tbody></table>
        ${lotsBlock(d.lots)}
        ${notes(d.warnings || env.warnings)}`,
      after: (b) => $$('tr.clk', b).forEach((r) => (r.onclick = () => go('chart', r.dataset.sym))),
      src: '' + String(d.source || env.source || '—').slice(0, 110) + ' · as of ' + (d.as_of || '—'),
    };
  }).then((env) => env && renderDD(env));
}
const taxCell = (t) => (t == null ? '—' : t < 0 ? html`<span class="gain">${usd(-t, 2)} saved</span>` : usd(t, 2));
function lotsBlock(L) {
  if (!L || !L.lots?.length) return '';
  const t = L.totals || {};
  return html`<div class="lbl" style="margin:14px 0 2px">Tax lots <span class="dim">· ST ${num(L.rates.short_pct, 2)}% / LT ${num(L.rates.long_pct, 2)}%</span></div>
    <table class="tbl lots"><thead><tr><th>Lot</th><th>Value</th><th>Unrealized</th><th title="short-term, days until long-term">Term · to LT</th><th>Tax if sold</th></tr></thead>
    <tbody>${L.lots.map((r) => html`<tr><td class="sym">${r.sym} <span class="dim">${int(r.shares)} · ${fmtDate(r.date).slice(5)} · ${r.days_held}d</span></td><td class="num">${num(r.value, 2)}</td>
      <td class="num">${signed(r.pnl, 2)} <span class="dim">${pct(r.pnl_pct, 1, { sign: true })}</span></td>      <td class="num" title="long-term after more than 365 days (from ${fmtDate(r.lt_date)})">${r.term === 'LT' ? 'LT' : html`ST <span class="dim">${r.days_to_lt}d</span>`}</td><td class="num">${taxCell(r.tax)}</td></tr>`)}</tbody></table>
    <div class="sub" style="margin-top:6px">If sold today: ${t.tax == null ? 'tax unknown (no cost basis)' : html`tax <b>${t.tax < 0 ? usd(-t.tax, 2) + ' saved' : usd(t.tax, 2)}</b>, net <b>${usd(t.net, 2)}</b>`} <span class="dim">· estimate, ${L.note ? 'per lot' : ''}</span></div>
    ${notes(L.warnings)}`;
}
function loadCal() {
  return mount('p-cal', (a) => (a || api)('/api/calendar'), (env) => {
    const ev = env.data.events || [];
    const wd = (d) => new Date(d + 'T12:00:00Z').toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' });
    return { html: ev.length ? html`<div class="calstrip">${ev.map((e) => html`<span class="ce ${e.importance}" title="${e.source}${e.time_et ? ' · ' + e.time_et + ' ET' : ''}"><b>${wd(e.date)} ${e.date.slice(5)}</b> ${e.title}</span>`)}</div>${notes(env.data.warnings)}` : html`<div class="sub">No high or medium events in the next 14 days.</div>${notes(env.data.warnings)}`,
      meta: env.data.earnings_note ? 'earnings: no calendar in mt' : '', src: srcLine(env) };
  });
}
function renderDD(env) {
  mount('p-dd', async () => env, (e) => {
    const dd = e.data.drawdown || {};
    const block = (k, title) => {
      const b = dd[k]; if (!b) return '';
      const row = (n, x) => x ? html`<tr><td class="sym">${n}</td><td class="num">${signed(x.ret_pct, 2, { suffix: '%' })}</td><td class="num">${pct(x.dd_pct, 2)}</td><td class="num">${pct(x.max_dd_pct, 2)}</td><td style="width:70px;text-align:left"><span class="bar" style="width:${clamp(Math.abs(x.max_dd_pct) * 2.8, 0, 66)}px"></span></td></tr>` : '';
      return html`<div class="lbl" style="margin:4px 0">${title} <span class="dim">from ${fmtDate(b.start)}</span></div>
        <table class="tbl"><thead><tr><th>&nbsp;</th><th>Return</th><th>DD now</th><th>Max DD</th><th></th></tr></thead><tbody>${row('Position', b.pos)}${row('QQQ', b.QQQ)}${row('SPY', b.SPY)}</tbody></table>
        <div class="sub" style="margin:4px 0 10px">Gap vs QQQ ${signed(b.gap_vs_qqq_pts, 2)} pt · vs SPY ${signed(b.gap_vs_spy_pts, 2)} pt</div>`;
    };
    return { html: html`${block('since_entry', 'Since entry')}`, src: 'adjusted daily closes · as of ' + (e.data.as_of || '—') };
  });
}

/* ---------------- CHART ---------------- */
const sma = (arr, n) => arr.map((_, i) => (i < n - 1 ? null : arr.slice(i - n + 1, i + 1).reduce((a, b) => a + b, 0) / n));
function chartView() {
  setHead('Chart', html`${symIn(S.sym)}${seg('rng', RANGES, S.range)}<button class="chip" id="s50" aria-pressed="${String(S.sma50)}" type="button" style="color:var(--sma50)"><span class="sw"></span>SMA 50</button><button class="chip" id="s200" aria-pressed="${String(S.sma200)}" type="button" style="color:var(--sma200)"><span class="sw"></span>SMA 200</button>`);
  bindSym('chart');
  newView(html`<section class="panel grow" id="p-ch" style="min-height:420px">
    <div class="herorow" style="padding-top:12px"><div style="display:flex;gap:24px;align-items:flex-end;flex-wrap:wrap"><div><span class="lbl" id="ch-sym">${S.sym}</span><div class="hero-num chhero" id="ch-px" style="color:var(--dim)">—</div></div><div class="num" id="ch-d" style="font-size:15px;padding-bottom:6px"></div></div>
    <div class="hstats" id="ch-stats" style="padding-bottom:6px"></div></div>
    <div class="pb" style="padding:12px 0 4px;display:flex;flex-direction:column"><div id="chart-host" style="flex:1;min-height:320px"></div></div>
    <div class="src" data-src>&nbsp;</div><div class="sub dim" id="ch-cal" style="padding:2px 0 6px" title="Triangles on the axis: CPI, jobs, PCE, GDP, FOMC (BLS and Fed schedules). Diamonds: earnings (SEC 8-K item 2.02) for single stocks."></div></section>`);
  const cur = { dates: [], c: [], bench: null, bsym: '' };
  const readout = (i) => {
    const c = cur.c, bi = cur.bench?.[i], rel = bi != null ? (c[i] / c[0] - bi / cur.bench0) * 100 : null;
    return html`<div class="d">${cur.dates[i]}</div><div class="r"><span>Price</span><b>${num(c[i], 2)}</b></div><div class="r"><span>From start</span><b>${deltaPct((c[i] / c[0] - 1) * 100, 2)}</b></div><div class="r"><span>vs ${cur.bsym}</span><b>${rel == null ? '—' : delta(rel, 2, { suffix: ' pt' })}</b></div>`.toString();
  };
  const chart = track(new Chart($('#chart-host'), { yFmt: (v) => (v >= 100 ? v.toFixed(0) : v.toFixed(2)), padR: 56, zoom: true, readout }));
  const upd = () => { const r = $('#rng'); $$('button', r).forEach((b) => b.setAttribute('aria-pressed', b.dataset.v === S.range)); $('#s50').setAttribute('aria-pressed', S.sma50); $('#s200').setAttribute('aria-pressed', S.sma200); };
  $('#rng').onclick = (e) => { const b = e.target.closest('button'); if (b) { S.range = b.dataset.v; save('range', S.range); upd(); load(); } };
  $('#s50').onclick = () => { S.sma50 = !S.sma50; upd(); load(); };
  $('#s200').onclick = () => { S.sma200 = !S.sma200; upd(); load(); };
  let seq = 0;
  async function load() {
    const my = ++seq, src = $('[data-src]', $('#p-ch'));
    try {
      const env = await api('/api/bars?' + qs({ sym: S.sym, range: S.range }));
      const b = env.data; let base = b;
      if ((S.sma50 || S.sma200) && ['1mo', '3mo', '6mo', '1y'].includes(S.range)) { try { base = (await api('/api/bars?' + qs({ sym: S.sym, range: '5y' }))).data; } catch { base = b; } }
      if (my !== seq || !$('#chart-host')) return;
      const x = toMs(b.dates), c = b.close, m = new Map(base.dates.map((d, i) => [d, i]));
      const s50 = sma(base.close, 50), s200 = sma(base.close, 200), pick = (arr) => b.dates.map((d) => (m.has(d) ? arr[m.get(d)] : null));
      const series = [{ key: 'close', label: 'CLOSE', y: c, color: '@text', width: 1, tag: true, tick: true, fill: { color: '@fill/.10' } }];
      if (S.sma50) series.push({ key: 's50', label: 'SMA 50', y: pick(s50), color: '@sma50', width: 1, noDot: false });
      if (S.sma200) series.push({ key: 's200', label: 'SMA 200', y: pick(s200), color: '@sma200', width: 1, dash: [5, 4] });
      cur.dates = b.dates; cur.c = c; cur.bench = null; cur.bsym = S.sym === 'SPY' ? 'QQQ' : 'SPY';
      api('/api/bars?' + qs({ sym: cur.bsym, range: S.range })).then((be) => { if (my !== seq) return; const bm = new Map(be.data.dates.map((d, k) => [d, be.data.close[k]])), arr = b.dates.map((d) => bm.get(d) ?? null); const f = arr.find((v) => v != null); if (f) { cur.bench = arr; cur.bench0 = f; } }).catch(() => {});
      chart.set({ x, series }, { key: S.sym + '|' + S.range, axisMarks: [], tooltip: (i) => tipRows(b.dates[i], [...series.map((s) => ({ c: s.color, l: s.label, v: s.y[i] == null ? '—' : num(s.y[i], 2) })), { l: 'FROM START', v: pct((c[i] / c[0] - 1) * 100, 2, { sign: true }) }]) });
      loadMarks(chart, b, my);
      const last = c[c.length - 1], first = c[0], hi = Math.max(...c), lo = Math.min(...c);
      $('#ch-sym').textContent = S.sym; const pxEl = $('#ch-px'); pxEl.textContent = num(last, 2); pxEl.style.color = ''; if (!wiped.has('ch')) pxEl.classList.add(wipe('ch'));
      $('#ch-d').innerHTML = delta((last / first - 1) * 100, 2, { suffix: '%' }) + ' <span class="dim">' + S.range.toUpperCase() + '</span>';
      $('#ch-stats').innerHTML = [['High', hi], ['Low', lo], ['From high', (last / hi - 1) * 100]].map(([l, v], k) => `<div><span class="lbl">${l}</span><span class="v">${k === 2 ? pct(v, 2) : num(v, 2)}</span></div>`).join('') + `<div><span class="lbl">Bars</span><span class="v">${int(c.length)}</span></div>`;
      setSrc(srcLine(env, 'close prices'));
    } catch (e) {
      if (my !== seq) return;
      chart.set({ x: [0, 1], series: [] }); $('#ch-px').textContent = '—';
      src.innerHTML = '';
      $('#chart-host').insertAdjacentHTML('beforeend', html`<div class="err" style="position:absolute;left:0;right:0;top:40%;justify-content:center"><span>${S.sym}: ${e.message}</span></div>`);
    }
  }
  const loadMarks = (ch, b, my) => {
    const to = new Date(Date.now() + 14 * 864e5).toISOString().slice(0, 10);
    api('/api/calendar?' + qs({ from: b.dates[0], to, sym: S.sym, imp: 'high' })).then((env) => {
      if (my !== seq || !$('#chart-host')) return;
      const lastMs = Date.parse(b.dates[b.dates.length - 1] + 'T00:00:00Z');
      const marks = (env.data.events || []).map((e) => ({ x: Date.parse(e.date + 'T00:00:00Z'), kind: e.kind, tip: tipRows(e.date + (e.est ? ' (est.)' : ''), [{ l: e.kind === 'earnings' ? 'EARNINGS' : e.source.toUpperCase(), v: esc(e.title) }]) })).filter((m) => m.x <= lastMs);
      ch.set(ch.data, { axisMarks: marks });
      $('#ch-cal').textContent = marks.length ? marks.length + ' events marked (' + (env.data.events.some((e) => e.kind === 'earnings') ? 'macro + earnings' : 'macro; ' + (env.data.earnings_note || '').replace(/^.*?: /, '')) + ')' : '';
    }).catch(() => {});
  };
  load();
}

/* ---------------- FORECAST ---------------- */
function forecastView() {
  setHead('Forecast', html`${symIn(S.sym)}${seg('hz', [['5D', 5], ['21D', 21], ['63D', 63]], S.hz)}`);
  bindSym('forecast');
  $('#hz').onclick = (e) => { const b = e.target.closest('button'); if (b) { S.hz = +b.dataset.v; forecastView(); } };
  newView(html`<div class="grid">
    <div class="c8 stack">${panel('p-fan', 'Return distribution', { primary: 1 })}${panel('p-rec', 'Tested record', {})}${panel('p-fwd', 'Forward record (live, leak-proof)')}</div>
    <div class="c4 stack">${panel('p-q', 'Quantiles')}${panel('p-pr', 'Probabilities')}${panel('p-vol', 'Volatility and drawdown')}</div></div>`);
  let env0;
  const fpath = '/api/forecast?' + qs({ sym: S.sym, h: S.hz });
  // a = cache-only api during the instant-paint peek; never memoise that promise
  const load = (a) => (a ? a(fpath) : (env0 ||= api(fpath)));
  mount('p-fan', async (a) => {
    const env = await load(a), g = a || api;
    const [bars, pos] = await Promise.all([g('/api/bars?' + qs({ sym: S.sym, range: '3mo' })).catch(() => null), g('/api/positions').catch(() => null)]);
    return { ...env, bars: bars?.data, pos: pos?.data };
  }, (env) => {
    const d = env.data, f = d.fan, tr = d.track_record || {}, H = d.horizon_days;
    // holdings: QQQ forecast maps to the S1 book as QQQ weight x1 + QLD weight x2 (approximation: ignores leverage path decay); other symbols only if held
    const P = env.pos, rows = P?.positions || [], tot = P?.totals?.value ?? rows.reduce((a, r) => a + (r.value || 0), 0);
    let held = null;
    if (tot > 0) {
      if (d.symbol === 'QQQ') { const w = (k) => (rows.find((r) => r.symbol === k)?.value || 0) / tot; held = { beta: w('QQQ') + 2 * w('QLD'), base: tot, note: 'QLD counted as 2x QQQ (approximation)' }; }
      else { const r = rows.find((x) => x.symbol === d.symbol); if (r) held = { beta: 1, base: r.value, note: d.symbol + ' position only' }; }
    }
    const hv = (p) => (held ? held.base * (1 + (held.beta * (p / d.price - 1))) : null);
    const oneIn = (p) => (p > 0 ? '1 in ' + Math.max(1, Math.round(100 / p)) : '');
    const bd = (n) => { let dt = new Date(d.as_of + 'T00:00:00Z'), k = 0; while (k < n) { dt = new Date(dt.getTime() + 864e5); const w = dt.getUTCDay(); if (w && w < 6) k++; } return dt.toISOString().slice(5, 10); };
    const PN = Math.max(15, Math.round(H * 1.2)) + 1, past = (env.bars?.close || []).slice(-PN), pd = (env.bars?.dates || []).slice(-PN);
    const np = past.length, scale = past.length ? d.price / past[np - 1] : 1;
    const xs = [...Array.from({ length: np - 1 }, (_, i) => i - (np - 1)), 0, ...f.days];
    const nul = (n) => Array(n).fill(null);
    const arr = (k) => [...nul(np - 1), d.price, ...f[k]];
    const band = (lo, hi, a) => ({ lo: arr(lo), hi: arr(hi), color: `@model/${a}` });
    const med = { key: 'p50', label: 'MEDIAN', y: arr('p50'), color: '@model', width: 1.5 };
    const real = { key: 'real', label: 'REALIZED', y: [...past.map((v) => v * scale), ...nul(f.days.length)], color: '@text', width: 1.25 };
    const q = d.quantiles, qp = d.quantiles_pct, cov = tr.coverage_90_pct;
    const card = (lbl, big, sub) => html`<div class="fcard"><div class="lbl">${lbl}</div><div class="fbig">${raw(big)}</div><div class="sub">${sub}</div></div>`;
    const hrow = held ? html`<div class="fhold"><div class="lbl">Your holdings, ${usd(held.base, 0)} today · ${held.note}</div><table class="tbl"><thead><tr><th>If ${d.symbol} ends in ${H} days at</th><th>Bad (5%)</th><th>Low (25%)</th><th>Median</th><th>High (75%)</th><th>Great (95%)</th></tr></thead><tbody>
        <tr><td class="sym">${d.symbol} price</td>${['p05', 'p25', 'p50', 'p75', 'p95'].map((k) => html`<td class="num">${num(q[k], 2)}</td>`)}</tr>
        <tr><td class="sym">Holdings value</td>${['p05', 'p25', 'p50', 'p75', 'p95'].map((k) => html`<td class="num"><b>${usd(hv(q[k]), 0)}</b></td>`)}</tr>
        <tr><td class="sym">Change</td>${['p05', 'p25', 'p50', 'p75', 'p95'].map((k) => html`<td class="num">${signed(hv(q[k]) - held.base, 0, { prefix: '$' })}</td>`)}</tr></tbody></table></div>` : '';
    return {
      html: html`<div class="fcards">
          ${card(`90% of the time, ${H} days out`, `${num(q.p05, 0)}<span class="fto"> – </span>${num(q.p95, 0)}`, html`${d.symbol} ends between these (${signed(qp.p05, 1, { suffix: '%' })} to ${signed(qp.p95, 1, { suffix: '%' })}) · by ${bd(H)}`)}
          ${card('Half the time', `${num(q.p25, 0)}<span class="fto"> – </span>${num(q.p75, 0)}`, html`middle 50% range (${signed(qp.p25, 1, { suffix: '%' })} to ${signed(qp.p75, 1, { suffix: '%' })}) · median ${num(q.p50, 0)}`)}
          ${card('Ends down 10% or more', pct(d.p_drop10_pct, 1), html`about ${oneIn(d.p_drop10_pct)} · touches −10% at some point ${pct(d.p_touch10_pct, 1)} (${oneIn(d.p_touch10_pct)})`)}
          ${card('Ends up', pct(d.p_up_pct, 1), html`history base rate ${pct(d.base_rate_up_pct, 1)} · direction is <b>unproven</b>`)}
        </div>
        <div id="fan-host" style="height:340px;margin-top:14px"></div>
        <div class="legend" style="margin-top:8px"><span><i style="border-color:var(--text)"></i>Realized, last ${np ? np - 1 : 0} days</span><span style="color:var(--model)"><i style="border-color:var(--model)"></i>Median</span><span><i style="border-color:rgba(var(--model-rgb),.6)"></i>50% band</span><span><i style="border-color:rgba(var(--model-rgb),.35)"></i>80% band</span><span><i style="border-color:rgba(var(--model-rgb),.18)"></i>90% band</span><span class="dim">hover any date to read the bands</span></div>
        ${hrow}
        <div class="statement"><b>Tested: </b>${tr.n ? html`the 90% range held ${pct(cov, 1)} of the time over ${tr.n} monthly starts since ${tr.first_origin}${cov < 87 ? html` (it should be 90%, so treat the 90% range as <b>about ${num(cov, 0)}%</b>). ` : '. '}The 50% range held ${pct(tr.coverage_50_pct, 1)}. Volatility skill ${tr.vol_skill ? 'is real' : 'is not proven'} (${signed(tr.vol_skill_pct, 0, { suffix: '%' })} vs naive).` : 'no tested record yet.'} <b>Direction: no proven edge. These are ranges, not a call.</b></div>`,
      after: () => {
        const ch = track(new Chart($('#fan-host'), { xKind: 'num', xFmt: (x) => (x === 0 ? 'now' : x < 0 ? x + 'd' : '+' + x + 'd'), yFmt: (v) => v.toFixed(0), ref: d.price, padR: 52 }));
        const tip = (i) => {
          const x = xs[i];
          if (x < 0) return tipRows(pd[pd.length - 1 + x] || x + 'd', [{ l: 'REALIZED', v: num(real.y[i], 2) }]);
          const R = [['p95', 'P95'], ['p75', 'P75'], ['p50', 'P50'], ['p25', 'P25'], ['p05', 'P05']];
          return tipRows(x === 0 ? 'NOW · ' + d.as_of : '+' + x + ' TRADING DAYS · ~' + bd(x), R.map(([k, l]) => ({ l, v: num(arr(k)[i], 2) + ' <span class="dim">' + pct((arr(k)[i] / d.price - 1) * 100, 1, { sign: true }) + '</span>' + (held ? ' <span class="dim">· ' + usd(hv(arr(k)[i]), 0) + '</span>' : '') })));
        };
        ch.set({ x: xs, series: [real, med], bands: [band('p05', 'p95', 0.08), band('p10', 'p90', 0.12), band('p25', 'p75', 0.2)] }, { tooltip: tip });
      },
      src: '' + (d.method || '').slice(0, 130) + ' · as of ' + d.as_of,
    };
  });
  const sec = (id, fn) => mount(id, load, fn);
  sec('p-q', (env) => {
    const d = env.data;
    return { html: html`<div><table class="tbl"><thead><tr><th>Pctl</th><th>Price</th><th>Return</th></tr></thead><tbody>${['p95', 'p75', 'p50', 'p25', 'p05'].map((k) => html`<tr><td class="sym">${k.toUpperCase()}</td><td class="num">${num(d.quantiles[k], 2)}</td><td class="num">${signed(d.quantiles_pct[k], 2, { suffix: '%' })}</td></tr>`)}</tbody></table></div>`, src: 'horizon ' + d.horizon_days + 'D · as of ' + d.as_of };
  });
  sec('p-pr', (env) => {
    const d = env.data, r = (l, v) => html`<tr><td>${l}</td><td class="num">${pct(v, 1)}</td><td style="width:90px;text-align:left"><span class="pbar" style="width:${clamp(v, 0, 100) * 0.8}px"></span></td></tr>`;
    return { html: html`<div><table class="tbl"><tbody>${r('Up at horizon', d.p_up_pct)}${r('Drop ≥ 10% at end', d.p_drop10_pct)}${r('Drop ≥ 20% at end', d.p_drop20_pct)}${r('Touch −10% any day', d.p_touch10_pct)}${r('Touch −20% any day', d.p_touch20_pct)}</tbody></table></div>`, src: d.n_history_windows ? int(d.n_history_windows) + ' overlapping windows (~319 independent)' : '' };
  });
  sec('p-vol', (env) => {
    const d = env.data, m = d.max_drawdown_pct || {}, vc = d.vol_components || {};
    return { html: html`<div class="kv"><div class="lbl">Vol (ann.)</div><div class="v">${pct(d.vol_ann_pct, 2)}</div><div class="lbl">EWMA 0.94</div><div class="v">${pct(vc.ewma_ann_pct, 2)}</div><div class="lbl">Realized 1Y</div><div class="v">${pct(vc.realized_1y_ann_pct, 2)}</div>
      <div class="lbl">Max DD mean</div><div class="v">${pct(m.mean, 2)}</div><div class="lbl">Max DD P50 / P95</div><div class="v">${pct(m.p50, 1)} / ${pct(m.p95, 1)}</div></div>`, src: 'drift ' + pct(d.drift_ann_pct, 2) + ' ann. · dividend drag ' + pct(d.dividend_drag_ann_pct, 2) };
  });
  mount('p-fwd', (a) => (a || api)('/api/forward'), (env) => {
    const d = env.data, g = (nom, lo, hi, obs) => html`<div class="cov"><div class="t"></div><div class="ok" style="left:${lo}%;width:${hi - lo}%"></div><div class="nom" style="left:${nom}%"></div><div class="obs" style="left:calc(${clamp(obs, 0, 100)}% - 1px)"></div></div>`;
    const head = html`<div class="sub" style="margin-bottom:8px"><b class="${d.too_early ? 'warn' : ''}">${d.n_matured} matured</b> of ${d.n_logged} logged${d.n_pending ? ' · ' + d.n_pending + ' pending' : ''}${d.symbols?.length ? ' · ' + d.symbols.join(', ') : ''}${d.first_as_of ? ' · from ' + fmtDate(d.first_as_of) : ''} <span class="${d.too_early ? 'warn' : 'dim'}">· ${d.label}</span></div>`;
    if (!d.n_matured) return { html: html`${head}${notes(d.warnings)}`, src: srcLine(env) };
    const h9 = d.hit90, h5 = d.hit50, b = d.brier;
    return { html: html`${head}<div class="rec">
      <div class="cell"><div class="row"><span class="lbl">90% band hit-rate</span><span class="val ${d.too_early ? 'dim' : ''}">${pct(h9.pct, 0)}</span></div>${g(90, 87, 93, h9.pct)}<div class="sub dim">${h9.k} of ${h9.n} · nominal 90 · 95% range ${num(h9.ci95[0], 0)}–${num(h9.ci95[1], 0)}</div></div>
      <div class="cell"><div class="row"><span class="lbl">50% band hit-rate</span><span class="val ${d.too_early ? 'dim' : ''}">${pct(h5.pct, 0)}</span></div>${g(50, 45, 55, h5.pct)}<div class="sub dim">${h5.k} of ${h5.n} · nominal 50 · 95% range ${num(h5.ci95[0], 0)}–${num(h5.ci95[1], 0)}</div></div></div>
      <div class="sub" style="margin-top:10px">P(up) Brier ${num(b.model, 3)} vs 0.5 baseline ${num(b.coin, 3)} (lower is better) · skill ${signed(b.skill_vs_coin_pct, 1, { suffix: '%' })} · ${d.too_early ? 'not meaningful yet' : 'read with the overlap caveat'}</div>
      <div style="margin-top:6px">${notes(d.warnings)}</div>`, src: srcLine(env) };
  });
  mount('p-rec', load, (env) => {
    const d = env.data, r = d.record, tr = d.track_record;
    const rec = r || (tr ? { cov90: tr.coverage_90_pct, cov50: tr.coverage_50_pct, n: tr.n, label: d.useful?.tails?.calibrated === false ? 'miscalibrated' : 'calibrated', as_of: tr.last_origin, fallback: true } : null);
    const gauge = (nom, lo, hi, obs) => { const bad = obs < lo || obs > hi; return html`<div class="cov"><div class="t"></div><div class="ok" style="left:${lo}%;width:${hi - lo}%"></div><div class="nom" style="left:${nom}%"></div><div class="obs ${bad ? 'bad' : ''}" style="left:calc(${clamp(obs, 0, 100)}% - 1px)"></div></div>`; };
    if (!rec) return { html: html`<div class="pending">No tested record for ${d.symbol}</div>${notes(d.warnings)}`, src: 'track.lookup returned none' };
    const good = String(rec.label).toLowerCase() === 'calibrated';
    return {
      html: html`<div class="rec">
        <div class="cell"><div class="row"><span class="lbl">90% band coverage</span><span class="val ${rec.cov90 >= 87 && rec.cov90 <= 93 ? '' : 'warn'}">${pct(rec.cov90, 1)}</span></div>${gauge(90, 87, 93, rec.cov90)}<div class="sub dim">nominal 90 · accepted 87–93</div></div>
        <div class="cell"><div class="row"><span class="lbl">50% band coverage</span><span class="val ${rec.cov50 >= 45 && rec.cov50 <= 55 ? '' : 'warn'}">${pct(rec.cov50, 1)}</span></div>${gauge(50, 45, 55, rec.cov50)}<div class="sub dim">nominal 50 · accepted 45–55</div></div></div>
        <div style="display:flex;gap:24px;align-items:center;margin-top:12px;flex-wrap:wrap"><span class="badge ${good ? 'ok' : 'warn'}">${String(rec.label).toUpperCase()}</span><span class="sub">n = ${int(rec.n)} monthly origins${tr ? ' · ' + fmtDate(tr.first_origin) + ' to ' + fmtDate(tr.last_origin) : ''}</span>
        ${tr ? html`<span class="sub">vol skill ${signed(tr.vol_skill_pct, 1, { suffix: '%' })} vs naive${tr.vol_skill_ci_pct ? ' [' + num(tr.vol_skill_ci_pct[0], 1) + ', ' + num(tr.vol_skill_ci_pct[1], 1) + ']' : ''}</span><span class="sub">direction Brier skill ${signed(tr.brier_skill_pct, 1, { suffix: '%' })} · ${tr.direction_edge ? 'edge' : 'no edge'}</span>` : ''}</div>
        <div style="margin-top:8px">${notes(d.warnings)}</div>`,
      src: 'walk-forward test, ' + (r && !rec.fallback ? 'track.lookup cache' : 'forecast track record') + ' · as of ' + (rec.as_of || '—'),
    };
  });
}

/* ---------------- RISK ---------------- */
function riskView() {
  setHead('Risk', symIn(S.sym)); bindSym('risk');
  newView(html`<div class="grid">${panel('p-held', 'Held now · risk, not direction', { cls: 'c12', primary: 1 })}${panel('p-mdd', 'Drawdown probability · ' + S.sym, { cls: 'c7' })}${panel('p-reg', 'Volatility regime · ' + S.sym, { cls: 'c5' })}</div>`);
  const rpath = '/api/risk?' + qs({ sym: S.sym });
  const load = (() => { let p; return (a) => (a ? a(rpath) : (p ||= api(rpath))); })();
  mount('p-held', (a) => (a || api)('/api/risk_held'), (env) => {
    const d = env.data, rows = (d.rows || []).filter((r) => !r.error), bad = (d.rows || []).filter((r) => r.error), lead = rows[0];
    if (!lead) return { html: html`<div class="pending">No held-symbol risk available</div>${bad.map((r) => html`<div class="note warn">${r.label}: ${r.error}</div>`)}`, src: srcLine(env) };
    const tg = (k) => [...new Set(rows.map((r) => k(r)).filter(Boolean))].join(' / ') || '—';
    const sz = (r) => (r.sizing?.scale == null ? '—' : num(r.sizing.scale, 2) + '× gross' + (r.sizing.capped ? ' (cap)' : ''));
    return { html: html`<div class="herorow" style="margin-bottom:12px"><div><span class="lbl">${lead.label} · chance of a 10% drawdown inside 21 days</span><div class="hero-num rkhero ${wipe('rk')}">${lead.p21_10 == null ? '—' : pct(lead.p21_10 * 100, 1)}</div></div>
        <div class="sub" style="padding-bottom:6px;flex:1;min-width:240px">${lead.label === 'Portfolio' ? 'today’s weights, rebalanced daily' : ''} · vol ${pct(lead.vol_ann_pct, 1)} annualised · regime <b>${lead.regime || '—'}</b> · sizing hint ${sz(lead)}</div></div>
      <table class="tbl"><thead><tr><th>Holding</th><th>≥10% drop, 21D</th><th>Unconditional</th><th>≥20% drop, 63D</th><th>Vol (ann.)</th><th>Vol regime</th><th>Sizing hint</th></tr></thead>
      <tbody>${rows.map((r) => html`<tr class="${r.label === lead.label ? 'hl' : ''}"><td class="sym">${r.label}</td><td class="num">${pct((r.p21_10 ?? NaN) * 100, 1)}</td><td class="num dim">${pct((r.base21_10 ?? NaN) * 100, 1)}</td><td class="num">${pct((r.p63_20 ?? NaN) * 100, 1)}</td><td class="num">${pct(r.vol_ann_pct, 1)}</td><td class="num">${r.regime || '—'} <span class="dim">${r.regime_pct == null ? '' : num(r.regime_pct, 0) + 'th pct'}</span></td><td class="num">${sz(r)}</td></tr>`)}</tbody></table>
      <div class="sub dim" style="margin-top:8px">Tested labels: drawdown odds <b>${tg((r) => r.prob_tag)}</b> · vol regime <b>${tg((r) => r.regime_tag)}</b> · sizing <b>${tg((r) => r.sizing?.tag)}</b> out of sample. Risk only: no direction call is made anywhere in Mosaic (direction: ${d.direction || 'UNPROVEN'}).</div>
      ${bad.map((r) => html`<div class="note warn">${r.label}: ${r.error}</div>`)}${notes(rows.flatMap((r) => (r.note ? [r.note] : [])))}`, src: srcLine(env) };
  });
  mount('p-mdd', load, (env) => {
    const d = env.data, c = d.cells || {};
    const tags = new Set(['5', '10', '20'].flatMap((th) => [c[`21d_${th}pct`]?.tag, c[`63d_${th}pct`]?.tag]));
    const one = tags.size === 1 ? [...tags][0] : null, tag = (t) => (one ? '' : html`<td><span class="tag ${t === 'NO-EDGE' ? 'warn' : ''}">${t || '—'}</span></td>`);
    const row = (th) => { const a = c[`21d_${th}pct`], b = c[`63d_${th}pct`]; const p = (x) => (x ? pct(x.p * 100, 1) : '—'), bs = (x) => (x ? pct(x.base * 100, 1) : '—'); return html`<tr><td class="sym">≥ ${th}% drop</td><td class="num">${p(a)}</td><td class="num dim">${bs(a)}</td>${tag(a?.tag)}<td class="num">${p(b)}</td><td class="num dim">${bs(b)}</td>${tag(b?.tag)}</tr>`; };
    return {
      html: html`<div class="herorow" style="margin-bottom:16px"><div><span class="lbl">${d.symbol} · chance of a 10% drawdown inside 21 days</span><div class="hero-num rkhero ${wipe('rk2')}" style="font-size:32px;line-height:1">${c['21d_10pct'] ? pct(c['21d_10pct'].p * 100, 1) : '—'}</div></div><div class="sub" style="padding-bottom:6px;flex:1;min-width:220px">base rate ${c['21d_10pct'] ? pct(c['21d_10pct'].base * 100, 1) : '—'} · forecast vol ${pct(d.vol_ann_pct, 1)} ann. · spot ${num(d.price, 2)} · direction <span class="warn">${String(d.direction || 'unproven').toLowerCase()}</span>${one ? html` · <span class="warn">${one.toLowerCase()} out of sample</span>` : ''}</div></div>
        <div><table class="tbl"><thead><tr><th>Max drawdown</th><th>21D P</th><th>Base</th>${one ? '' : raw('<th>Tag</th>')}<th>63D P</th><th>Base</th>${one ? '' : raw('<th>Tag</th>')}</tr></thead><tbody>${[5, 10, 20].map(row)}</tbody></table></div>
        <div class="sub dim" style="margin-top:8px">P = model probability of a peak-to-trough fall of at least that size inside the window. Base = unconditional historical frequency. Tag is the out-of-sample verdict.</div>
        <div style="margin-top:12px">${notes(d.warnings)}</div>`,
      src: '' + (d.method || '') + ' · as of ' + d.as_of,
    };
  });
  mount('p-reg', load, (env) => {
    const d = env.data, r = d.regime || {}, h = r.history || {}, z = d.sizing || {};
    return {
      html: html`<div style="display:flex;gap:16px;align-items:center;margin-bottom:8px"><span class="badge lg warn">${String(r.label || '—').toUpperCase()}</span><span class="sub">percentile ${num(r.percentile, 1)} of history</span><span class="tag warn">${r.tag || ''}</span></div>
        <div><table class="tbl"><thead><tr><th>Regime</th><th>n</th><th>Fwd vol</th><th>Fwd MDD 21D</th><th>P(MDD≥10)</th></tr></thead><tbody>${['low', 'normal', 'high', 'crisis'].filter((k) => h[k]).map((k) => html`<tr class="${k === r.label ? 'hl' : ''}"><td class="sym">${k.toUpperCase()}</td><td class="num">${int(h[k].n)}</td><td class="num">${pct(h[k].fwd_vol_ann_pct, 1)}</td><td class="num">${pct(h[k].fwd_mdd21_mean_pct, 1)}</td><td class="num">${pct(h[k].p_mdd21_ge10 * 100, 1)}</td></tr>`)}</tbody></table></div>
        <div class="lbl" style="margin:12px 0 4px">Sizing hint <span class="tag warn" style="margin-left:8px">${z.tag || ''}</span></div><div class="help">${z.text || '—'}</div>
        ${d.record ? html`<div class="lbl" style="margin:12px 0 4px">Record</div><div class="help">${d.record}</div>` : ''}`,
      src: '' + (d.version || 'risk') + ' · as of ' + d.as_of,
    };
  });
}

/* ---------------- LAB ---------------- */
const TEMPLATE = `NAME = "My model"
DESCRIPTION = "one line"
SYMBOL = "QQQ"
import numpy as np

def signal(d):
    # d["dates"] datetime64[D]; d["close"] price; d["adj"] total-return adjusted close (numpy arrays)
    # Return an array of len(d["adj"]): target exposure 0..1.5 (1 = fully invested, >1 = margin), NaN = warm-up.
    # The value at bar t may use data up to bar t's close; it is traded and earns from bar t+1.
    adj = d["adj"]
    out = np.full(len(adj), np.nan)
    for t in range(200, len(adj)):
        out[t] = 1.0 if adj[t] > adj[t - 199:t + 1].mean() else 0.0
    return out
`;
function labView() {
  setHead('Lab', '<button class="btn" id="addm" type="button">Add model</button>');
  $('#addm').onclick = () => openAddModel();
  newView(html`<div class="lab"><section class="panel" id="p-models"><div class="ph"><span class="lbl">Models</span><span class="meta" data-meta></span></div><div class="pb flush" data-body><div class="skel" role="status" aria-label="Loading"><i></i><i></i><i></i></div></div><div class="src" data-src>&nbsp;</div></section><div class="stack" id="lab-main"></div></div>`);
  loadModels();
}
function loadModels(selectId) {
  return mount('p-models', (a) => (a || api)('/api/models'), (env) => {
    const ms = env.data || []; S.lab.models = ms;
    if (selectId) S.lab.sel = selectId;
    if (!ms.find((m) => m.id === S.lab.sel)) S.lab.sel = (ms.find((m) => m.id === 's1') || ms[0])?.id;
    const grp = (k, t) => { const l = ms.filter((m) => m.kind === k); return l.length ? html`<div class="mgroup lbl dim">${t}</div>${l.map((m) => html`<li class="mrow" role="option" tabindex="0" data-id="${m.id}" aria-selected="${String(m.id === S.lab.sel)}" title="${m.description || ''}"><span class="nm">${m.name}</span>${S.lab.res[m.id] ? html`<span class="badge ${vcls(S.lab.res[m.id].env.data.verdict)}" style="height:18px;padding:0 5px;font-size:10px">${vshort(S.lab.res[m.id].env.data.verdict)}</span>` : ''}<button class="btn sm ghost code" data-code="${m.id}" aria-label="View code of ${m.name}" type="button">Code</button></li>`)}` : ''; };
    return {
      html: html`<ul class="mlist" role="listbox" aria-label="Models">${grp('plugin', 'Plugins')}${grp('builtin', 'Built-in')}</ul>`,
      meta: ms.length + ' models',
      src: 'plugins from the models dir ' + (meta.health?.models_dir ? '· ' + meta.health.models_dir : ''),
      after: (b) => {
        $$('.mrow', b).forEach((r) => {
          const pick = (e) => { if (e.target.closest('[data-code]')) { openCode(e.target.closest('[data-code]').dataset.code); return; } S.lab.sel = r.dataset.id; $$('.mrow', b).forEach((x) => x.setAttribute('aria-selected', x === r)); renderLabMain(); };
          r.onclick = pick; r.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(e); } };
        });
        renderLabMain();
      },
    };
  });
}
const vcls = (v) => (v === 'PASS' ? 'pass' : v === 'FAIL' ? 'fail' : v === 'INCONCLUSIVE' ? 'warn' : '');
const vtxt = (v) => v;
const vshort = (v) => (v === 'INCONCLUSIVE' ? 'INCONCL.' : v);
function renderLabMain() {
  const m = S.lab.models.find((x) => x.id === S.lab.sel), host = $('#lab-main'); if (!m || !host) return;
  const P = S.lab.params;
  host.innerHTML = html`<section class="panel"><div class="ph"><span class="lbl">Run ${m.name}</span><span class="meta">trades the next bar · 60/40 develop/unseen split</span></div>
    <div class="runform">
      <label class="fld"><span class="lbl">Symbol</span><input class="in sym" id="f-sym" value="${m.default_symbol || 'QQQ'}" maxlength="10" spellcheck="false"></label>
      <label class="fld"><span class="lbl">Start year</span><input class="in n" id="f-start" type="number" min="1990" max="2025" value="${P.start}"></label>
      <label class="fld"><span class="lbl">Cost bps</span><input class="in n" id="f-cost" type="number" min="0" max="200" step="1" value="${P.cost}"></label>
      <label class="sw-toggle"><input type="checkbox" id="f-cash" ${P.cash ? 'checked' : ''}>T-bill cash</label>
      <label class="sw-toggle"><input type="checkbox" id="f-tax" ${P.tax ? 'checked' : ''}>After-tax</label>
      <button class="btn primary" id="f-run" type="button" style="margin-left:auto">Run test</button></div>
    <div id="runbar"></div>
    <div class="foot">${m.description || ''} ${m.file ? '· ' + m.file : ''}</div></section><div class="stack" id="lab-res"></div>`;
  const run = () => runBacktest(m);
  $('#f-run').onclick = run;
  $$('.runform .in').forEach((i) => i.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Enter') run(); }));
  const r = S.lab.res[m.id];
  if (r) renderResult(r.env, m); else $('#lab-res').innerHTML = html`<section class="panel"><div class="pending">No run yet. Every run counts as a trial in the multiple-testing ledger.</div></section>`;
}
async function runBacktest(m) {
  const P = S.lab.params;
  P.start = +$('#f-start').value || 2000; P.cost = +$('#f-cost').value; P.cash = $('#f-cash').checked; P.tax = $('#f-tax').checked;
  const sym = $('#f-sym').value.trim().toUpperCase() || 'QQQ', btn = $('#f-run'), bar = $('#runbar'), res = $('#lab-res');
  btn.disabled = true; btn.classList.add('busy'); btn.setAttribute('aria-busy', 'true'); btn.textContent = 'Running'; bar.innerHTML = '<div class="rail-load"></div>';
  try {
    const env = await api('/api/backtest?' + qs({ model: m.id, sym, start: P.start, cost_bps: P.cost, cash: P.cash ? 'tbill' : 'none', tax: P.tax ? 1 : 0 }));
    S.lab.res[m.id] = { env }; S.lab.rob = {}; S.lab.robErr = {}; if (S.view !== 'lab') return;
    $$('.mrow', $('#p-models')).forEach((r) => { if (r.dataset.id === m.id && !$('.badge', r)) r.querySelector('.nm').insertAdjacentHTML('afterend', `<span class="badge ${vcls(env.data.verdict)}" style="height:18px;padding:0 5px;font-size:10px">${esc(vshort(env.data.verdict))}</span>`); });
    disposers.filter((d) => d.lab).forEach((d) => d()); disposers = disposers.filter((d) => !d.lab);
    renderResult(env, m);
  } catch (e) {
    if (S.view === 'lab' && res.isConnected) res.innerHTML = html`<section class="panel"><div class="err"><span>${e.message}</span></div></section>`;
  } finally { if (btn.isConnected) { btn.disabled = false; btn.classList.remove('busy'); btn.removeAttribute('aria-busy'); btn.textContent = 'Run test'; bar.innerHTML = ''; } }
}
let labSeq = 0;
function renderResult(env, m) {
  labSeq++;
  const d = env.data, res = $('#lab-res'); if (!res) return;
  const st = d.stats, un = st.unseen, v = d.verdict, leakBad = d.leak_check && !d.leak_check.ok, p = d.params || {};
  const vc = vcls(v), pw = d.power;
  const ex = un.excess_vs_matched_pt;
  const STAT = [['CAGR', 'cagr_pct', 2, 0], ['Volatility', 'vol_pct', 2, 0], ['Sharpe', 'sharpe', 2, 1], ['Max drawdown', 'max_dd_pct', 2, 0], ['Time in market', 'time_in_market_pct', 1, 0], ['Trades / yr', 'trades_per_year', 1, 1], ['Bench CAGR', 'bench_cagr_pct', 2, 0], ['Bench max DD', 'bench_max_dd_pct', 2, 0], ['Excess vs bench', 'excess_vs_bench_pt', 2, 2], ['Excess vs matched', 'excess_vs_matched_pt', 2, 2]];
  const cell = (x, k, dp, kind) => (kind === 1 ? num(x[k], dp) : kind === 2 ? signed(x[k], dp, { suffix: ' pt' }) : pct(x[k], dp));
  const at = d.after_tax, tr = d.trials || {}, lc = d.leak_check || {};
  const ys = d.yearly || [], per = Math.ceil(ys.length / 3);
  const sg = (x) => (x == null ? '—' : raw((x < 0 ? '▼ ' : '') + signed(x, 2, { suffix: '%' })));
  const fu = st.full || {}, cmpRows = [{ n: 'Model', c: fu.cagr_pct, a: at?.cagr_pct, dd: fu.max_dd_pct, uc: un.cagr_pct, udd: un.max_dd_pct }]
    .concat([['QQQ', 'qqq'], ['SPY', 'spy']].filter(([, k]) => fu[k + '_cagr_pct'] != null).map(([n, k]) => ({ n: n + ' buy & hold', c: fu[k + '_cagr_pct'], a: at?.[k + '_cagr_pct'], dd: fu[k + '_max_dd_pct'], uc: un[k + '_cagr_pct'], udd: un[k + '_max_dd_pct'] })));
  const ycol = (rows) => html`<div><div class="yr yh"><span>Year</span><span>Strat</span><span>Bench</span><span>Diff</span></div>${rows.map((y) => html`<div class="yr"><span>${y.year}</span><span>${signed(y.strat_pct, 1)}</span><span class="muted">${num(y.bench_pct, 1)}</span><span>${signed(y.strat_pct - y.bench_pct, 1)}</span></div>`)}</div>`;
  res.innerHTML = html`
    <section class="panel slab"><div class="verdict">
      <div><span class="lbl">Unseen excess vs exposure-matched</span><div class="hero-num vnum ${wipe('lab')}" aria-label="Unseen excess, points per year">${ex == null ? '—' : num(ex, 2, { sign: true })}<small>pt/yr</small></div></div>
      <div class="vside"><span class="stamp ${vc}">${vtxt(v)}</span>${leakBad ? html` <span class="stamp leak">LEAK</span>` : ''}<div class="reason">${d.verdict_reason}</div>
        ${pw ? html`<div class="pw ${pw.unseen_decisions < pw.min_needed ? 'warn' : ''}">Power: ${int(pw.unseen_decisions)} position changes in the unseen period (need ${int(pw.min_needed)})</div>` : ''}
        <div class="pw">Needs +1.0 pt/yr and bootstrap p &lt; 0.05 · p = ${num(d.p_value, 3)}</div><div style="margin-top:10px"><button class="btn sm" id="f-log" type="button">Log decision</button></div></div>
      <div class="eng">${d.model?.name || m.name} · ${d.sym} · ${fmtDate(d.window?.first)} to ${fmtDate(d.window?.last)} · ${int(d.window?.bars)} bars · cost ${p.cost_bps} bps · cash ${p.cash === 'tbill' ? 'T-bill' : 'zero'} · margin ${pct((p.margin_rate ?? 0) * 100, 1)} above 1× · split ${fmtDate(d.split_date)}</div></div>
      <div class="foot">Only PASS supports calling a model predictive. INCONCLUSIVE = too few decisions to confirm or reject. Unseen-period numbers decide the verdict.</div></section>
    <section class="panel"><div class="ph"><span class="lbl">Equity · log scale</span><span class="meta">start = 1.00×</span></div><div class="pb" style="padding-bottom:4px">
      <div class="legend" id="lg-eq" style="margin-bottom:4px"></div>
      <div id="c-eq" style="height:250px"></div><div class="lbl" style="margin:6px 0 0">Drawdown</div><div id="c-dd" style="height:76px"></div><div class="lbl" style="margin:6px 0 0">Exposure</div><div id="c-ex" style="height:56px"></div></div>
      <div class="src">${srcLine(env)}</div></section>
    <section class="panel"><div class="ph"><span class="lbl">Model vs buy &amp; hold</span><span class="meta">after tax · QQQ and SPY</span></div><div class="pb flush"><table class="tbl" id="t-cmp"><thead><tr><th></th><th>CAGR<br><span class="dim">pre-tax</span></th><th>CAGR<br><span class="dim">after tax</span></th><th>Max DD<br><span class="dim">full</span></th><th class="hlcol">CAGR unseen<br><span class="dim">pre-tax</span></th><th class="hlcol">Max DD unseen</th></tr></thead>
      <tbody>${cmpRows.map((r) => html`<tr><td class="sym">${r.n}</td><td class="num">${sg(r.c)}</td><td class="num">${sg(r.a)}</td><td class="num">${sg(r.dd)}</td><td class="num hlcol">${sg(r.uc)}</td><td class="num hlcol">${sg(r.udd)}</td></tr>`)}</tbody></table></div><div class="src">${at ? 'after tax: ' + at.method + '; buy &amp; hold taxed once at the end' : 'pre-tax only'} · ▼ = loss</div></section>
    <section class="panel" id="p-robust"></section>
    <div class="statgrid">
      <section class="panel"><div class="ph"><span class="lbl">Performance</span><span class="meta">unseen first</span></div><div class="pb flush"><table class="tbl"><thead><tr><th></th><th class="hlcol">Unseen<br><span class="dim">${fmtDate(d.split_date).slice(0, 4)}–${fmtDate(d.window?.last).slice(0, 4)}</span></th><th>Develop<br><span class="dim">${fmtDate(d.window?.first).slice(0, 4)}–${fmtDate(d.split_date).slice(0, 4)}</span></th><th>Full</th></tr></thead>
      <tbody>${STAT.map(([l, k, dp, kind]) => html`<tr><td>${l}</td><td class="num hlcol">${cell(un, k, dp, kind)}</td><td class="num">${cell(st.develop, k, dp, kind)}</td><td class="num">${cell(st.full, k, dp, kind)}</td></tr>`)}</tbody></table></div><div class="src">window ${fmtDate(d.window?.first)} to ${fmtDate(d.window?.last)}</div></section>
      <section class="panel"><div class="ph"><span class="lbl">Significance</span></div><div class="pb">
                <div class="kv"><div class="lbl">p-value</div><div class="v">${num(d.p_value, 3)}</div>
        <div class="lbl">Trials</div><div class="v">${int(tr.n)} <span class="sub">runs counted in the ledger</span></div>
        <div class="lbl">Bonferroni p</div><div class="v">${num(tr.p_bonferroni, 3)}</div>
        <div class="lbl">Leak check</div><div class="v">${leakBad ? html`<span class="badge leak">LEAK</span><span class="sub">${lc.mismatches.length} of ${lc.checked} sampled bars changed</span>` : html`<span class="badge ok">OK</span><span class="sub">${lc.checked} bars re-run on truncated data</span>`}</div>
        ${at ? html`<div class="lbl">After-tax CAGR</div><div class="v">${pct(at.cagr_pct, 2)} <span class="sub">bench ${pct(at.bench_cagr_pct, 2)} · tax ${pct(at.tax_paid_pct_of_final, 1)} of final</span></div>` : ''}</div>
        ${leakBad ? html`<div style="margin-top:8px">${lc.mismatches.slice(0, 4).map((x) => html`<div class="note bad">${x.date}: full ${num(x.full, 2)} vs truncated ${num(x.truncated, 2)}</div>`)}</div>` : ''}
        <div style="margin-top:8px">${notes(d.warnings)}</div></div>
        <div class="foot">${at ? at.method : 'pre-tax'}</div></section></div>
    <section class="panel"><div class="ph"><span class="lbl">Yearly returns</span><span class="meta">% · diff in pt</span></div><div class="pb flush"><div class="yearly">${ycol(ys.slice(0, per))}${ycol(ys.slice(per, 2 * per))}${ycol(ys.slice(2 * per))}</div></div><div class="src">calendar years in the tested window</div></section>`;
  setSrc(srcLine(env));
  renderRobustPanel(m, d, true);
  $('#f-log').onclick = () => openLog(m, d);
  // charts
  const s = d.series, x = toMs(s.dates), g = 'lab', splitMs = Date.parse(d.split_date + 'T00:00:00Z'), reg = [{ x0: splitMs, x1: x[x.length - 1], color: '@text/.06' }];
  const mk = [{ x: splitMs, label: 'UNSEEN →' }];
  const atS = s.equity_after_tax;
  const eq = [{ key: 'eq', label: 'STRATEGY', y: s.equity, color: '@model', width: 1.75, tag: true, tick: true, fill: { color: '@fill/.10' } }, { key: 'bn', label: 'BENCHMARK', y: s.bench, color: '@bench', width: 1.25, dash: [5, 4] }];
  if (s.spy) eq.push({ key: 'spy', label: 'SPY', y: s.spy, color: '@dim', width: 1.25, dash: [2, 3] });
  if (atS) eq.push({ key: 'at', label: 'AFTER-TAX', y: atS, color: '@model/.55', width: 1, dash: [2, 3] });
  const last = (a) => a[a.length - 1];
  $('#lg-eq').innerHTML = eq.map((e) => `<span style="color:${e.key === 'bn' ? 'var(--bench)' : 'var(--model)'}"><i class="${e.dash ? 'dash' : ''}" style="border-color:${col(e.color)}"></i>${e.label}<b>${multFmt(last(e.y))}</b></span>`).join('');
  const mkc = (id, o) => { const c = new Chart($(id), { group: g, regions: reg, padR: 60, zoom: true, key: 'run' + labSeq, ...o }); const dsp = () => c.destroy(); dsp.lab = true; disposers.push(dsp); return c; };
  mkc('#c-eq', { logY: true, yFmt: multFmt, showX: false, markers: mk, noHLine: false, readout: (i) => html`<div class="d">${s.dates[i]}</div><div class="r"><span>Strategy</span><b>${multFmt(s.equity[i])}</b></div><div class="r"><span>Benchmark</span><b>${multFmt(s.bench[i])}</b></div><div class="r"><span>From start</span><b>${deltaPct((s.equity[i] / s.equity[0] - 1) * 100, 1)}</b></div><div class="r"><span>vs benchmark</span><b>${delta((s.equity[i] / s.bench[i] - 1) * 100, 1, { suffix: '%' })}</b></div>`.toString(), tooltip: (i) => tipRows(s.dates[i], eq.map((e) => ({ c: col(e.color), l: e.label, v: multFmt(e.y[i]) }))) }).set({ x, series: eq });
  const dmin = Math.min(...s.drawdown, ...(s.bench_drawdown || [0]));
  mkc('#c-dd', { yFmt: ddFmt, showX: false, yDomain: [Math.floor(dmin / 10) * 10, 0], markers: [{ x: splitMs }], noHLine: true, tooltip: (i) => tipRows(s.dates[i], [{ c: col('@model'), l: 'STRATEGY', v: pct(s.drawdown[i], 1) }, { c: col('@bench'), l: 'BENCHMARK', v: pct(s.bench_drawdown[i], 1) }]) })
    .set({ x, series: [{ key: 'bd', y: s.bench_drawdown, color: '@bench', width: 1, dash: [5, 4], noDot: true }, { key: 'dd', y: s.drawdown, color: '@model', width: 1.75, fill: { color: '@fill/.5', to: 0 }, noDot: true }] });
  mkc('#c-ex', { yFmt: (v) => v.toFixed(1) + '×', yDomain: [0, 1.5], markers: [{ x: splitMs }], noHLine: true, tooltip: (i) => tipRows(s.dates[i], [{ l: 'EXPOSURE', v: num(s.exposure[i], 2) + '×' }]) })
    .set({ x, series: [{ key: 'ex', y: s.exposure, color: '@model/.8', width: 1, step: true, fill: { color: '@fill/.14', to: 0 }, noDot: true }] });
}

/* ---------------- Lab: robustness (on demand) ---------------- */
function robustBody(r) {
  const k = r.rule, rl = r.real, B = Object.keys(r.synthetic);
  const sy = (b) => r.synthetic[b], yn = (ok) => html`<span class="badge ${ok ? 'ok' : 'fail'}" style="height:18px;padding:0 5px;font-size:10px">${ok ? 'YES' : 'NO'}</span>`;
  const row = (l, f) => html`<tr><td>${l}</td>${B.map((b) => html`<td class="num">${f(sy(b))}</td>`)}</tr>`;
  const cg = (c) => num(c.p5, 1) + ' / ' + num(c.p50, 1) + ' / ' + num(c.p95, 1);
  const hist = (b) => { const h = sy(b).gap_hist, mx = Math.max(...h.counts, 1), zi = h.edges.findIndex((e) => e >= 0);
    return html`<div class="rhist" aria-label="Histogram of CAGR gap vs benchmark, block ${b}">${h.counts.map((c, i) => html`<i class="${h.edges[i + 1] <= 0 ? 'neg' : 'pos'}" style="--i:${i};height:${Math.max(2, Math.round(c / mx * 100))}%" title="${num(h.edges[i], 1)} to ${num(h.edges[i + 1], 1)} pt/yr: ${c} paths"></i>`)}</div>
      <div class="rhist-ax"><span>${signed(h.edges[0], 0)}</span><span>0</span><span>${signed(h.edges[h.edges.length - 1], 0)} pt/yr</span></div>`; };
  return html`<div class="pb">
    <div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:10px"><span class="badge lg ${k.robust ? 'pass' : 'fail'}">${k.robust ? 'ROBUST' : 'NOT ROBUST'}</span>
      <span class="sub">beats ${r.benchmark} in ≥ ${Math.round(k.min_beat * 100)}% of block-20 paths and 5th-worst max drop inside ${num(k.max_drop_ok, 0)}% in both</span></div>
    <div class="rstat"><div><div class="lbl">P(model beats ${r.benchmark}) · block ${B[0]}d</div><div class="big ${sy(B[0]).p_beat >= k.min_beat ? 'gain' : 'loss'}" style="margin-top:6px">${pct(sy(B[0]).p_beat * 100, 0)}</div></div>${B[1] ? html`<div><div class="lbl">Block ${B[1]}d</div><div class="big" style="margin-top:6px;font-size:40px">${pct(sy(B[1]).p_beat * 100, 0)}</div></div>` : ''}<div class="cap">${sy(B[0]).p_beat >= k.min_beat ? '▲ clears' : '▼ below'} the ≥ ${Math.round(k.min_beat * 100)}% bar for robust</div></div>
    ${k.robust ? '' : html`<div style="margin-bottom:8px">${k.failed.map((f) => html`<div class="note warn">${f}</div>`)}</div>`}
    <div class="kv" style="margin-bottom:10px"><div class="lbl">Real history</div><div class="v">${fmtDate(rl.from)} to ${fmtDate(rl.to)}: CAGR ${pct(rl.model_cagr, 2)} vs ${pct(rl.bench_cagr, 2)} <span class="sub">(${signed(rl.gap, 2, { suffix: ' pt' })})</span> · max drop ${pct(rl.model_maxdd, 1)} vs ${pct(rl.bench_maxdd, 1)} · Sharpe ${num(rl.model_sharpe, 2)} vs ${num(rl.bench_sharpe, 2)}</div></div>
    <div><table class="tbl"><thead><tr><th>${int(r.paths)} synthetic paths</th>${B.map((b) => html`<th>Block ${b}d<br><span class="dim">robust ${k['block' + b] ? 'yes' : 'no'}</span></th>`)}</tr></thead><tbody>
      ${row('Model CAGR 5 / 50 / 95 %', (s) => cg(s.model_cagr))}${row('Benchmark CAGR 5 / 50 / 95 %', (s) => cg(s.bench_cagr))}
      ${row('P(model beats benchmark)', (s) => pct(s.p_beat * 100, 0))}${row('Median CAGR gap', (s) => signed(s.gap_median, 2, { suffix: ' pt' }))}
      ${row('Max drop, median', (s) => pct(s.model_maxdd.median, 1))}${row('Max drop, 5th worst', (s) => pct(s.model_maxdd.p5, 1))}
      ${row('Sharpe, median (bench)', (s) => num(s.model_sharpe_median, 2) + ' (' + num(s.bench_sharpe_median, 2) + ')')}${row('Decisions per path, median', (s) => num(s.decisions_median, 0))}</tbody></table></div>
    <div class="rh-wrap">${B.map((b) => html`<div><div class="lbl" style="margin:10px 0 4px">CAGR gap vs benchmark, block ${b}d</div>${hist(b)}</div>`)}</div>
    <div style="margin-top:8px">${notes(r.warnings)}</div></div>
    <div class="foot">seed ${r.seed} · signal re-run on every synthetic price path · ${r.source}</div>`;
}
function robKey(m, d) { return m.id + '|' + d.sym; }
function robRun(m, d, paths) {
  const key = robKey(m, d), L = S.lab;
  if (L.robPending[key]) return;
  L.robPending[key] = paths; delete L.robErr[key];
  renderRobustPanel(m, d);
  api('/api/robust?' + qs({ model: m.id, sym: d.sym, start: L.params.start, cash: L.params.cash ? 'tbill' : 'none', paths }))
    .then((env) => { L.rob[key] = { env, paths }; })
    .catch((e) => { L.robErr[key] = e.message; })
    .finally(() => { delete L.robPending[key]; if (S.view === 'lab' && $('#p-robust')) renderRobustPanel(m, d); });
}
function renderRobustPanel(m, d, auto) {
  const host = $('#p-robust'); if (!host) return;
  const key = robKey(m, d), L = S.lab, cur = L.rob[key], pend = L.robPending[key], err = L.robErr[key];
  const meta = pend ? 'running ' + pend + ' paths' : cur ? cur.paths + ' paths · seed ' + cur.env.data.seed : 'not run';
  const btns = html`<div style="display:flex;gap:8px;align-items:center;margin:2px 0 10px"><button class="btn sm" id="f-rob" type="button" ${pend ? raw('disabled') : ''}>${cur ? 'Re-run' : 'Run'} 500 paths</button><button class="btn sm" id="f-rob2" type="button" ${pend ? raw('disabled') : ''}>2000 paths</button>
    <span class="sub dim">${pend ? 'Running in the background' : 'Runs automatically with 200 paths after each test; block 20 and 60 days'}</span></div>${pend ? raw('<div class="rail-load"></div>') : ''}`;
  host.innerHTML = html`<div class="ph"><span class="lbl">Robustness</span><span class="meta">${meta}</span></div>
    <div class="sub" style="padding:4px 0">Robustness (synthetic reshuffles of real history, not a forecast)</div>${btns}
    ${err ? html`<div class="err"><span>${err}</span></div>` : ''}${cur ? robustBody(cur.env.data) : ''}`;
  $('#f-rob').onclick = () => robRun(m, d, 500);
  $('#f-rob2').onclick = () => robRun(m, d, 2000);
  if (auto && !cur && !pend && !err) robRun(m, d, 200);
}

/* ---------------- Journal helpers ---------------- */
const KINDS = ['note', 'decision', 'trade', 'review'];
function logForm(pref = {}) {
  return html`<div class="jform">
    <div class="jrow"><label class="fld"><span class="lbl">Kind</span><select class="in" id="j-kind">${KINDS.map((k) => html`<option value="${k}" ${k === (pref.kind || 'note') ? raw('selected') : ''}>${k}</option>`)}</select></label>
    <label class="fld"><span class="lbl">Symbol</span><input class="in sym" id="j-sym" value="${pref.sym || ''}" maxlength="12" spellcheck="false" autocomplete="off"></label>
    <label class="fld" style="flex:1"><span class="lbl">Model</span><input class="in" id="j-model" value="${pref.model || ''}" style="width:100%" spellcheck="false" autocomplete="off"></label></div>
    <label class="fld"><span class="lbl">Text</span><textarea class="in" id="j-text" rows="${pref.rows || 4}" spellcheck="false" style="white-space:pre-wrap;font-family:var(--ui)">${pref.text || ''}</textarea></label>
    <label class="fld"><span class="lbl">Tags (comma separated, optional)</span><input class="in" id="j-tags" value="${pref.tags || ''}" style="width:100%" spellcheck="false" autocomplete="off"></label></div>`;
}
async function submitLog(root, extra = {}) {
  const g = (id) => $(id, root).value.trim();
  return api('/api/journal', { method: 'POST', body: { kind: g('#j-kind'), sym: g('#j-sym'), model: g('#j-model'), text: g('#j-text'), tags: g('#j-tags'), ...extra } });
}
function openLog(m, d) {
  const p = d.params || {}, text = `${d.model?.name || m.name} on ${d.sym} (${d.window?.first?.slice(0, 4)}–, ${p.cost_bps} bp, cash ${p.cash}): verdict ${d.verdict}. ${d.verdict_reason}\n\nDecision: `;
  const n = sheet('Log decision', logForm({ kind: 'decision', sym: d.sym, model: m.id, text, rows: 7 }).toString(),
    '<span class="err" id="j-err" hidden></span><button class="btn" data-x2 type="button">Cancel</button><button class="btn primary" id="j-save" type="button">Save to journal</button>');
  $('[data-x2]', n).onclick = closeLayer;
  $$('.in', n).forEach((i) => i.addEventListener('keydown', (e) => { if (e.key === 'Tab' && i.tagName === 'TEXTAREA') return; e.stopPropagation(); }));
  const t = $('#j-text', n); t.focus(); t.setSelectionRange(t.value.length, t.value.length);
  $('#j-save', n).onclick = async () => {
    const err = $('#j-err', n), b = $('#j-save', n); err.hidden = true; b.disabled = true;
    try { await submitLog(n); closeLayer(); toast('Decision saved to the journal'); const lb = $('#f-log'); if (lb) { lb.textContent = 'Logged'; lb.disabled = true; } } catch (e) { err.textContent = e.message; err.hidden = false; b.disabled = false; }
  };
}

/* ---------------- SCORECARD ---------------- */
function scorecardView() {
  setHead('Scorecard');
  newView(html`<div class="stack">${panel('p-frec', 'Forecast record')}${panel('p-sc', 'Live month by month vs ES and NQ', { primary: 1 })}${panel('p-scbt', 'Backtest context · S1 since 2000')}</div>`);
  mount('p-frec', (a) => (a || api)('/api/forward'), (env) => {
    const d = env.data, by = Object.entries(d.issued_by_symbol || {}).map(([s, c]) => s + ' ' + c).join(' · ');
    if (!(d.n_scored >= (d.min_show || 10))) {
      return { html: html`<div class="sub">No scored forecasts yet. First results around ${d.first_scorable ? fmtDate(d.first_scorable) : 'a month after the first forecast'}; n issued so far: ${d.n_issued}${d.n_scored ? ' · ' + d.n_scored + ' scored, too few to read' : ''}</div>${by ? html`<div class="sub dim" style="margin-top:6px">Issued by symbol: ${by}</div>` : ''}`, src: srcLine(env) };
    }
    const cell = (lbl, nom, h, w) => html`<div class="cell"><div class="row"><span class="lbl">${lbl}</span><span class="val">${pct(h.pct, 0)}</span></div><div class="sub">target ${nom} · ${w.sign} ${w.word}</div><div class="sub dim">${h.k} of ${h.n} · 95% range ${num(h.ci95[0], 0)}–${num(h.ci95[1], 0)}</div></div>`;
    const wk = d.by_week || [];
    return { html: html`<div class="rec">${cell('90% band hit-rate', 90, d.hit90, d.hit90_word)}${cell('50% band hit-rate', 50, d.hit50, d.hit50_word)}</div>
      ${wk.length ? html`<div class="sub dim" style="margin-top:10px">By issue week, 90% / 50% hit-rate (n)</div><div style="display:flex;gap:6px;align-items:flex-end;height:48px;margin-top:4px">${wk.map((w) => html`<div title="week of ${w.week}: 90% band ${w.hit90_pct}%, 50% band ${w.hit50_pct}%, n ${w.n}" style="flex:1;max-width:44px;text-align:center"><div style="height:${Math.max(2, w.hit90_pct * 0.3)}px;background:currentColor;opacity:.55"></div><div class="sub dim" style="font-size:10px">${num(w.hit90_pct, 0)}/${num(w.hit50_pct, 0)} (${w.n})</div></div>`)}</div>` : ''}
      <div class="sub dim" style="margin-top:8px">${d.n_scored} scored of ${d.n_issued} issued${by ? ' · ' + by : ''}. Forecasts of one symbol overlap in time, so the effective n is smaller.</div>
      <div style="margin-top:6px">${notes(d.warnings)}</div>`, src: srcLine(env) };
  });
  mount('p-sc', (a) => (a || api)('/api/scorecard'), (env) => {
    const d = env.data, sm = d.summary, ms = d.months || [];
    if (!sm) return { html: html`<div class="pending">No live record yet</div>${notes(d.warnings)}`, src: srcLine(env) };
    const mname = (r) => new Date(r.month + '-15T12:00:00Z').toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' }) + (r.partial ? ' (to date)' : '');
    return {
      html: html`<div class="herorow" style="margin-bottom:12px"><div><span class="lbl">Position since ${fmtDate(d.entry)}</span><div class="hero-num schero ${wipe('sc')}" style="color:var(--model)">${pct(sm.cum_pos_pct, 1, { sign: true })}</div></div>
        <div class="sub" style="padding-bottom:6px;flex:1;min-width:260px">SPY (ES) ${pct(sm.cum_spy_pct, 1, { sign: true })} · gap ${signed(sm.cum_gap_spy_pt, 1, { suffix: ' pt' })} &nbsp; QQQ (NQ) ${pct(sm.cum_qqq_pct, 1, { sign: true })} · gap ${signed(sm.cum_gap_qqq_pt, 1, { suffix: ' pt' })} · through ${fmtDate(sm.through)}</div></div>
        <table class="tbl"><thead><tr><th>Month</th><th>Position</th><th>SPY (ES)</th><th>QQQ (NQ)</th><th>Gap vs ES</th><th>Gap vs NQ</th><th>Cum. position</th><th>Cum. gap ES</th><th>Cum. gap NQ</th></tr></thead>
        <tbody>${ms.map((r) => html`<tr><td class="sym">${mname(r)}</td><td class="num" style="color:var(--model)">${signed(r.pos_pct, 2, { suffix: '%' })}</td><td class="num">${signed(r.spy_pct, 2, { suffix: '%' })}</td><td class="num">${signed(r.qqq_pct, 2, { suffix: '%' })}</td>
          <td class="num">${signed(r.gap_spy_pt, 2, { suffix: ' pt' })}</td><td class="num">${signed(r.gap_qqq_pt, 2, { suffix: ' pt' })}</td><td class="num">${signed(r.cum_pos_pct, 2, { suffix: '%' })}</td><td class="num">${signed(r.cum_gap_spy_pt, 2, { suffix: ' pt' })}</td><td class="num">${signed(r.cum_gap_qqq_pt, 2, { suffix: ' pt' })}</td></tr>`)}</tbody></table>
        <div class="sub dim" style="margin-top:8px">${sm.closed_months} closed month${sm.closed_months === 1 ? '' : 's'}. Position = current lots replayed from the entry open (cost basis); benchmarks from the entry-day open; adjusted closes; pre-tax.</div>
        <div style="margin-top:6px">${notes(d.warnings)}</div>`,
      src: srcLine(env),
    };
  });
  mount('p-scbt', (a) => (a || api)('/api/scorecard_bt'), (env) => {
    const d = env.data, st = d.stats || {};
    const row = (l, x) => (x ? html`<tr><td class="sym">${l}</td><td class="num">${int(x.n)}</td><td class="num">${signed(x.avg_gap_pt, 2, { suffix: ' pt' })}</td><td class="num">${signed(x.median_gap_pt, 2, { suffix: ' pt' })}</td><td class="num">${pct(x.pct_ahead, 0)}</td><td class="num">${signed(x.worst_gap_pt, 1, { suffix: ' pt' })} <span class="dim">${x.worst_month}</span></td><td class="num">${signed(x.best_gap_pt, 1, { suffix: ' pt' })} <span class="dim">${x.best_month}</span></td></tr>` : '');
    return { html: html`<table class="tbl"><thead><tr><th>S1 minus</th><th>Months</th><th>Avg gap</th><th>Median gap</th><th>Months ahead</th><th>Worst month</th><th>Best month</th></tr></thead><tbody>${row('QQQ (NQ)', st.vs_qqq)}${row('SPY (ES)', st.vs_spy)}</tbody></table>
      <div class="sub dim" style="margin-top:8px">Monthly history from ${d.since}, after costs and before tax: context for how lumpy a month can be, not a forecast. S1 leads or lags by single points most months, so a short live record says little.</div><div style="margin-top:6px">${notes(d.warnings)}</div>`, src: srcLine(env) };
  });
}

/* ---------------- JOURNAL ---------------- */
function journalView() {
  setHead('Journal', html`<select class="in" id="jf-kind" aria-label="Filter by kind"><option value="">all kinds</option>${KINDS.map((k) => html`<option value="${k}" ${k === S.jr.kind ? raw('selected') : ''}>${k}</option>`)}</select><input class="in sym" id="jf-sym" placeholder="SYM" value="${S.jr.sym}" maxlength="12" spellcheck="false" aria-label="Filter by symbol">`);
  const load = () => mount('p-jl', (a) => (a || api)('/api/journal?' + qs({ kind: S.jr.kind, sym: S.jr.sym, limit: 200 })), (env) => {
    const es = env.data.entries || [];
    return { html: es.length ? html`<ul class="jlist">${es.map((e) => html`<li><div class="jmeta"><span class="num">${fmtDate(e.ts_utc)} ${String(e.ts_utc || '').slice(11, 16)}</span><span class="jk">${e.kind}</span>${e.sym ? html`<a class="sym" href="#chart/${e.sym}">${e.sym}</a>` : ''}${e.model ? html`<span class="jm">${e.model}</span>` : ''}<span class="jau">${e.author || ''}</span></div>
      <div class="jtx">${e.text}</div>${(e.tags || []).length || e.link ? html`<div class="jtg dim">${(e.tags || []).map((t) => '#' + t).join(' ')} ${e.link || ''}</div>` : ''}</li>`)}</ul>` : html`<div class="pending">No entries${S.jr.kind || S.jr.sym ? ' for this filter' : ' yet'}.</div>`,
      meta: es.length + ' shown', src: srcLine(env) };
  });
  newView(html`<div class="grid"><div class="c8">${panel('p-jl', 'Timeline', { primary: 1 })}</div><section class="panel c4" id="p-ja"><div class="ph"><span class="lbl">Quick add</span></div><div class="pb">${logForm({ sym: S.sym === 'QQQ' ? '' : '' })}<div style="display:flex;gap:8px;align-items:center;margin-top:10px"><span class="err" id="j-err" hidden></span><button class="btn primary" id="j-save" type="button" style="margin-left:auto">Add entry</button></div></div></section></div>`);
  const sync = () => { S.jr.kind = $('#jf-kind').value; S.jr.sym = $('#jf-sym').value.trim().toUpperCase(); load(); };
  $('#jf-kind').onchange = sync;
  $('#jf-sym').addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Enter') sync(); });
  $$('#p-ja .in').forEach((i) => i.addEventListener('keydown', (e) => e.stopPropagation()));
  $('#j-save').onclick = async () => {
    const root = $('#p-ja'), err = $('#j-err'), b = $('#j-save'); err.hidden = true; b.disabled = true;
    try { await submitLog(root); toast('Journal entry saved'); $('#j-text').value = ''; $('#j-tags').value = ''; load(); } catch (e) { err.textContent = e.message; err.hidden = false; } finally { b.disabled = false; }
  };
  load();
}

/* ---------------- GLOBE ---------------- */
function globeView() {
  setHead('Globe');
  newView(html`<div id="gl-root" class="gl-wrap"></div>`);
  const initial = S.pendingSpawn ? { spawn: S.pendingSpawn } : decodeURIComponent(location.hash.slice(1)).split('/')[1];
  S.pendingSpawn = null;
  const off = mountGlobe($('#gl-root'), {
    initial,
    onChart: (sym, v) => go(v, sym),
    fetchGroups: () => api('/api/globe/groups').then((r) => r.data),
    fetchBatch: (kind, key) => api('/api/globe/batch?' + qs({ kind, key })).then((r) => r.data),
    fetchCompany: (sym) => api('/api/company?' + qs({ sym })).then((r) => r.data),
    fetchQuote: (sym) => api('/api/quote?' + qs({ syms: sym })).then((r) => (Array.isArray(r.data) ? r.data[0] : r.data?.rows?.[0] || null)),
  });
  disposers.push(off);
}

/* ---------------- RISK done; ABOUT ---------------- */
function aboutView() {
  setHead('About');
  const themeBtns = () => THEMES.map(([id, name]) => html`<button class="th" type="button" data-t="${id}" aria-pressed="${String(theme() === id)}"><i data-theme="${id}" style="background:var(--bg);outline:1px solid var(--strong)"><u style="background:var(--panel)"></u><u style="background:var(--text)"></u><u style="background:var(--model)"></u><u style="background:var(--fill)"></u><u style="background:var(--accent)"></u><u style="background:var(--gain)"></u><u style="background:var(--loss)"></u><u style="background:var(--warn)"></u></i>${name}</button>`);
  newView(html`<div class="grid"><section class="panel c12"><div class="ph"><span class="lbl">Theme</span><span class="meta">press <kbd>T</kbd> to cycle · saved in this browser</span></div><div class="pb"><div class="themes" id="themes">${themeBtns()}</div></div></section>${panel('p-ab', 'Installation', { cls: 'c6' })}
    <section class="panel c6"><div class="ph"><span class="lbl">Sources</span></div><div class="pb"><div class="kv">
      <div class="lbl">Quotes, bars</div><div class="v">Yahoo Finance chart API (unofficial, ~15 min delay)</div>
      <div class="lbl">Price cross-check</div><div class="v">Nasdaq.com historical, local QQQ files</div>
      <div class="lbl">Cash rate</div><div class="v">FRED DGS3MO, strictly prior observation</div>
      <div class="lbl">Fundamentals</div><div class="v">SEC EDGAR XBRL</div></div></div><div class="foot">keyless sources only · read-only, no orders</div></section>
    <section class="panel c6"><div class="ph"><span class="lbl">Engine rules</span></div><div class="pb"><div class="kv">
      <div class="lbl">Timing</div><div class="v">signal at close t, trade and earn from t+1</div>
      <div class="lbl">Costs</div><div class="v">bps per unit of turnover, default 5</div>
      <div class="lbl">Exposure</div><div class="v">clipped to 0 – 1.5×; borrowed part pays T-bill + 11.3%</div>
      <div class="lbl">Split</div><div class="v">60% develop / 40% unseen</div>
      <div class="lbl">Verdict</div><div class="v">unseen excess vs matched ≥ +1 pt/yr, bootstrap p &lt; 0.05, develop sign holds</div>
      <div class="lbl">Trials</div><div class="v">every run counts; Bonferroni shown</div>
      <div class="lbl">Leak check</div><div class="v">signal re-run on truncated data at ~24 bars</div>
      <div class="lbl">Tax</div><div class="v">VA + federal 29.75% short / 20.75% long, avg-cost</div></div></div><div class="src">fixed; shown so results can be read honestly</div></section>
    <section class="panel c6" id="p-upd"><div class="ph"><span class="lbl">Update</span><span class="meta" id="upd-st"></span></div><div class="pb"><button class="btn primary" id="upd-go" type="button">Update Mosaic</button><pre class="updlog" id="upd-log" hidden></pre></div><div class="foot">fetches the latest version, keeps your holdings and ledgers; quit and reopen when it says done</div></section>
    <section class="panel c6"><div class="ph"><span class="lbl">Keys</span></div><div class="pb"><div class="kv">
      <div class="lbl">1 – 9</div><div class="v">Overview, Chart, Forecast, Lab, Risk, About, Scorecard, Journal, Globe</div>
      <div class="lbl">${MODS}</div><div class="v">Jump to symbol or view</div>
      <div class="lbl">T</div><div class="v">Cycle colour theme</div>
      <div class="lbl">Esc</div><div class="v">Close palette or sheet</div><div class="lbl">?</div><div class="v">All keyboard shortcuts</div></div></div><div class="src">Mosaic reads and computes; it never places orders</div></section></div>`);
  const updPaint = (d) => { const st = $('#upd-st'), lg = $('#upd-log'), b = $('#upd-go'); if (!st) return; st.textContent = d.running ? 'running…' : d.rc == null ? '' : d.rc === 0 ? '✓ done, quit and reopen Mosaic' : '✗ failed (see log)'; lg.hidden = !(d.log || []).length; lg.textContent = (d.log || []).join('\n'); lg.scrollTop = lg.scrollHeight; b.disabled = !!d.running || d.available === false; };
  let updT = 0; const updPoll = async () => { try { const r = await api('/api/update'); updPaint(r.data); if (r.data.running) updT = setTimeout(updPoll, 1500); } catch (e) { const st = $('#upd-st'); if (st) st.textContent = e.message; } };
  disposers.push(() => clearTimeout(updT));
  $('#upd-go').onclick = async () => { try { await api('/api/update', { method: 'POST', body: {} }); } catch (e) { toast(e.message, 'err'); } updPoll(); };
  updPoll();
  const th = $('#themes');
  th.onclick = (e) => { const b = e.target.closest('.th'); if (b) setTheme(b.dataset.t); };
  const sync = () => $$('.th', th).forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.t === theme())));
  const off = onTheme(sync); disposers.push(off);
  mount('p-ab', async () => ({ data: meta.health || (await api('/api/health')).data, as_of: null }), (env) => {
    const h = env.data; meta.health = h;
    return { html: html`<div class="hero-num ${wipe('ab')}" style="font-size:clamp(44px,5vw,64px);margin:4px 0 16px -2px;text-transform:none">v${h.version}</div><div class="kv"><div class="lbl">Version</div><div class="v">${h.version}</div><div class="lbl">Build</div><div class="v">${h.build}</div><div class="lbl">Data dir</div><div class="v" style="word-break:break-all">${h.data_dir}</div><div class="lbl">Models dir</div><div class="v" style="word-break:break-all">${h.models_dir}</div><div class="lbl">Mode</div><div class="v">${MOCK ? html`<span class="badge warn">! Mock data</span>` : 'live'}</div></div>`, src: 'GET /api/health' };
  });
}

/* ---------------- floating layers ---------------- */
const layer = $('#layer');
let layerOpen = null;
function closeLayer() {
  if (layerOpen) play('close');
  if (!layerOpen) return;
  layerOpen.onclose?.(); layerOpen = null;
  const old = [...layer.children];
  if (reduced()) { layer.replaceChildren(); return; }
  old.forEach((n) => n.classList.add('out')); // sheets and scrim fade out in 120 ms; the palette just goes (opened 100+ times a day)
  setTimeout(() => old.forEach((n) => n.remove()), 140);
}
function openLayer(node, onclose) {
  closeLayer();
  const sc = document.createElement('div'); sc.className = 'scrim'; sc.onclick = closeLayer;
  layer.append(sc, node); layerOpen = { onclose };
}
/** Subsequence match: returns {score, idx} or null. A plain substring wins over a scattered match. */
function fuzzy(q, text) {
  if (!q) return { score: 0, idx: [] };
  const t = text.toLowerCase(), p = t.indexOf(q);
  if (p >= 0) return { score: 40 + (p === 0 ? 12 : 0) - p * 0.2, idx: Array.from({ length: q.length }, (_, i) => p + i) };
  let ti = 0, score = 0, last = -2; const idx = [];
  for (const ch of q) { const j = t.indexOf(ch, ti); if (j < 0) return null; idx.push(j); score += (j === last + 1 ? 5 : 1) + (j === 0 || ' :-/'.includes(t[j - 1]) ? 4 : 0) - (j - ti) * 0.1; last = j; ti = j + 1; }
  return { score, idx };
}
const marked = (text, idx) => { const set = new Set(idx); let o = '', on = false; [...text].forEach((ch, i) => { const m = set.has(i); if (m && !on) o += '<mark>'; if (!m && on) o += '</mark>'; on = m; o += esc(ch); }); return o + (on ? '</mark>' : ''); };
function openPalette() {
  play('open');
  const n = document.createElement('div'); n.className = 'pop glass palette'; n.setAttribute('role', 'dialog'); n.setAttribute('aria-label', 'Jump to');
  n.innerHTML = '<input id="pin" placeholder="Symbol or view" autocomplete="off" spellcheck="false" aria-label="Jump to"><div class="pl"><i class="hbar" aria-hidden="true"></i><ul id="plist" role="listbox"></ul></div>';
  const opener = document.activeElement;
  openLayer(n, () => opener?.focus?.());
  const inp = $('#pin', n), list = $('#plist', n), bar = $('.hbar', n); let items = [], sel = 0, first = true;
  const items_for = (q) => {
    const t = q.trim(), up = t.toUpperCase(), low = t.toLowerCase(), out = [];
    VIEWS.forEach((v, i) => out.push({ k: 'View ' + (i + 1), pre: 'Go to', nm: TITLES[v], run: () => go(v, ['chart', 'forecast', 'risk'].includes(v) ? S.sym : null) }));
    S.lab.models.forEach((m) => out.push({ k: 'Lab', pre: 'Lab:', nm: m.name, run: () => { S.lab.sel = m.id; go('lab'); } }));
    if (/^[A-Z^][A-Z0-9.\-=^]{0,11}$/.test(up) && t) {
      out.push({ k: 'Symbol', pre: 'Chart', nm: up, fixed: 1, run: () => go('chart', up) }, { k: 'Symbol', pre: 'Forecast', nm: up, fixed: 1, run: () => go('forecast', up) }, { k: 'Symbol', pre: 'Risk', nm: up, fixed: 1, run: () => go('risk', up) });
      if (!S.watch.includes(up)) out.push({ k: 'Watchlist', pre: 'Add', nm: up + ' to watchlist', fixed: 1, run: () => { S.watch.push(up); save('watch', S.watch); if (S.view === 'overview') loadQuotes(); toast(up + ' added to the watchlist'); } });
    }
    SH.actions().forEach((a) => out.push({ k: a.keys, nm: a.l, kbd: true, run: a.run }));
    if (!low) SH.recent().forEach((r) => out.push({ k: 'Recent', pre: 'Chart', nm: r, run: () => go('chart', r) }));
    if (!t) [...new Set(['QQQ', 'SPY', 'QLD', ...S.watch])].forEach((s2) => out.push({ k: 'Symbol', pre: 'Chart', nm: s2, run: () => go('chart', s2) }));
    if (!low) return out.filter((o) => !(o.pre === 'Lab:' && false));
    return out.map((o) => { const f = o.fixed ? { score: 25, idx: [] } : fuzzy(low, o.nm); return f ? { ...o, score: f.score, hit: f.idx } : null; }).filter(Boolean).sort((x, y) => y.score - x.score);
  };
  const place = () => { bar.style.transform = `translateY(${sel * 32}px)`; bar.style.opacity = items.length ? 1 : 0; };
  const setSel = (i) => { sel = i; $$('li', list).forEach((x, j) => x.setAttribute('aria-selected', j === sel)); place(); $$('li', list)[sel]?.scrollIntoView({ block: 'nearest' }); };
  const draw = () => {
    items = items_for(inp.value); sel = Math.min(sel, Math.max(0, items.length - 1));
    list.innerHTML = items.length ? items.map((it, i) => `<li role="option" aria-selected="${i === sel}" data-i="${i}"${first && i < 6 ? ` class="st" style="--i:${i}"` : ''}><span>${it.pre ? `<span class="pre">${esc(it.pre)}</span> ` : ''}<b>${marked(it.nm, it.hit || [])}</b></span><span class="k">${it.kbd ? SH.kbds(it.k) : esc(it.k)}</span></li>`).join('') : '<div class="none">No match</div>';
    first = false;
    $$('li', list).forEach((li) => { li.onmousemove = () => { if (sel !== +li.dataset.i) setSel(+li.dataset.i); }; li.onclick = () => run(+li.dataset.i); });
    place(); $$('li', list)[sel]?.scrollIntoView({ block: 'nearest' });
    if (!bar.classList.contains('go')) requestAnimationFrame(() => bar.classList.add('go'));
  };
  const run = (i) => { const it = items[i]; if (!it) return; closeLayer(); it.run(); };
  inp.oninput = () => { sel = 0; draw(); };
  inp.onkeydown = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setSel(Math.min(items.length - 1, sel + 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setSel(Math.max(0, sel - 1)); }
    else if (e.key === 'Enter') { e.preventDefault(); run(sel); }
    else if (e.key === 'Escape') closeLayer();
  };
  draw(); inp.focus();
}
function sheet(title, bodyHtml, footHtml) {
  const n = document.createElement('div'); n.className = 'pop glass sheet'; n.setAttribute('role', 'dialog'); n.setAttribute('aria-label', title);
  n.innerHTML = html`<header><span class="lbl">${title}</span><button class="btn sm ghost" data-x type="button">Close</button></header><div class="body">${raw(bodyHtml)}</div><footer>${raw(footHtml || '')}</footer>`;
  const opener = document.activeElement; openLayer(n, () => opener?.focus?.());
  $('[data-x]', n).onclick = closeLayer; return n;
}
function highlight(code) {
  const re = /(#.*$)|("""[\s\S]*?"""|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|\b(def|return|import|from|for|in|if|else|elif|while|None|True|False|and|or|not|as|lambda|class|with|try|except|pass|break|continue)\b|\b(\d+(?:\.\d+)?)\b/gm;
  let out = '', last = 0, m;
  while ((m = re.exec(code))) { out += esc(code.slice(last, m.index)); const c = m[1] ? 'c' : m[2] ? 's' : m[3] ? 'k' : 'n'; out += `<span class="tk-${c}">${esc(m[0])}</span>`; last = m.index + m[0].length; }
  return out + esc(code.slice(last));
}
async function openCode(id) {
  const m = S.lab.models.find((x) => x.id === id);
  const n = sheet('Code · ' + (m?.name || id), '<div class="skel" role="status" aria-label="Loading"><i></i><i></i><i></i></div>', '<span class="help" style="margin-right:auto">' + esc(m?.file || 'built-in: source of the signal function') + '</span><button class="btn" data-copy type="button">Copy</button>');
  try {
    const code = (await api('/api/models/' + encodeURIComponent(id) + '/code')).data.code;
    $('.body', n).innerHTML = '<pre class="codeview">' + code.replace(/\n$/, '').split('\n').map((l) => `<span class="ln">${highlight(l) || ' '}</span>`).join('') + '</pre>';
    $('[data-copy]', n).onclick = (e) => { navigator.clipboard?.writeText(code); e.target.textContent = 'Copied'; toast('Code copied'); };
  } catch (e) { $('.body', n).innerHTML = html`<div class="err">${e.message}</div>`; }
}
function openAddModel() {
  const dir = meta.health?.models_dir || '<models_dir>';
  const n = sheet('Add model', html`<div class="help">Claude: write a file to <code>${dir}</code> or run <code>mt model add FILE</code>. Or paste code below. It must define <code>signal(d)</code>; every run is counted as a trial.</div>
    <label class="fld"><span class="lbl">Name</span><input class="in" id="am-name" value="My model" style="width:100%"></label>
    <label class="fld"><span class="lbl">Plugin code</span><textarea class="in" id="am-code" rows="16" spellcheck="false">${TEMPLATE}</textarea></label>`.toString(),
    '<span class="err" id="am-err" hidden></span><button class="btn" data-x2 type="button">Cancel</button><button class="btn primary" id="am-save" type="button">Save model</button>');
  $('[data-x2]', n).onclick = closeLayer;
  $('#am-name', n).focus();
  $('#am-code', n).addEventListener('keydown', (e) => { if (e.key === 'Tab') { e.preventDefault(); const t = e.target, s = t.selectionStart; t.setRangeText('    ', s, t.selectionEnd, 'end'); } e.stopPropagation(); });
  $('#am-name', n).addEventListener('keydown', (e) => e.stopPropagation());
  $('#am-save', n).onclick = async () => {
    const err = $('#am-err', n), b = $('#am-save', n); err.hidden = true; b.disabled = true;
    try {
      const row = (await api('/api/models', { method: 'POST', body: { name: $('#am-name', n).value.trim(), code: $('#am-code', n).value } })).data;
      closeLayer(); toast('Model added: ' + row.name); if (S.view === 'lab') loadModels(row.id);
    } catch (e) { err.textContent = e.message; err.hidden = false; b.disabled = false; }
  };
}

/* ---------------- status bar ---------------- */
function renderStatus() {
  const open = S.market && S.market !== 'closed';
  $('#status').innerHTML = html`<span><i class="${open ? 'on' : ''}"></i>Market <b>${(S.market || '—').toUpperCase()}</b></span><span>Data as of <b>${meta.asOf || '—'}</b></span><span>API <b>${meta.latency == null ? '—' : meta.latency + ' ms'}</b></span><span>Build <b>${meta.health?.build || '—'}</b></span>${MOCK ? html`<span class="warn">! Mock data</span>` : ''}${meta.offline || meta.stale ? html`<span class="warn">Offline: cached data</span>` : ''}<span class="srcs" title="${srcText}">${srcText ? 'Source: ' + srcText : ''}</span><span class="sp">Read-only · no orders</span>`;
}
onMeta(renderStatus);

/* ---------------- shortcuts (self-contained; a restyle must keep this section and the SH.* calls in the palette) ---------------- */
const SH = (() => {
  const MAC = navigator.platform.includes('Mac'), MOD = MAC ? '⌘' : 'Ctrl';
  const SYMV = ['chart', 'forecast', 'risk'];
  const goView = (v) => go(v, SYMV.includes(v) ? S.sym : null);
  const click = (sel) => { const el = document.querySelector(sel); if (el && !el.disabled) { el.click(); return true; } return false; };
  const recentKey = 'recent';
  let pending = null, pendingT = 0;
  const kbds = (k) => String(k).split(' ').map((p) => `<kbd>${esc(p)}</kbd>`).join('');
  const rangeStep = (d) => {
    if (S.view !== 'chart') return;
    const i = RANGES.findIndex((r) => r[1] === S.range), n = RANGES[clamp(i + d, 0, RANGES.length - 1)];
    click(`#rng button[data-v="${n[1]}"]`);
  };
  const focusSym = () => { const el = $('#gsearch') || $('#symin') || $('#qadd'); if (el) { el.focus(); el.select?.(); } else openPalette(); };
  const GO = { o: 'overview', c: 'chart', f: 'forecast', l: 'lab', r: 'risk', a: 'about', s: 'scorecard', j: 'journal', g: 'globe' };
  const VNAME = { overview: 'Overview', chart: 'Chart', forecast: 'Forecast', lab: 'Lab', risk: 'Risk', about: 'About', scorecard: 'Scorecard', journal: 'Journal', globe: 'Globe' };
  const actions = () => [
    ...VIEWS.map((v, i) => ({ l: 'Go to ' + VNAME[v], keys: `G ${Object.keys(GO).find((k) => GO[k] === v).toUpperCase()}`, run: () => goView(v) })),
    { l: 'Refresh data', keys: 'R', run: () => click('#refresh') || route() },
    { l: 'Focus symbol search', keys: '/', run: focusSym },
    { l: 'Lab: run test', keys: `${MOD} ↵`, run: () => { if (S.view !== 'lab') go('lab'); setTimeout(() => click('#f-run'), 300); } },
    { l: 'Lab: new model', keys: 'N', run: () => { if (S.view !== 'lab') go('lab'); setTimeout(() => click('#addm'), 300); } },
    { l: 'Lab: run robustness', keys: 'B', run: () => click('#f-rob') },
    { l: 'Chart: shorter range', keys: '[', run: () => rangeStep(-1) },
    { l: 'Chart: longer range', keys: ']', run: () => rangeStep(1) },
    { l: 'Chart: toggle SMA', keys: 'S', run: () => { click('#s50'); click('#s200'); } },
    { l: 'Sound: ' + (soundOn() ? 'turn off' : 'turn on'), keys: '⇧ M', run: toggleSound },
    { l: 'Update Mosaic', keys: '', run: () => { go('about'); setTimeout(() => click('#upd-go'), 400); } },
    { l: 'Theme: next', keys: 'T', run: cycleTheme },
    ...THEMES.map(([id, name]) => ({ l: 'Theme: ' + name, keys: theme() === id ? 'active' : '', run: () => setTheme(id) })),
    { l: 'Keyboard shortcuts', keys: '?', run: () => help() },
  ];
  const recent = () => store(recentKey, []);
  const noteRecent = (sym) => { if (sym) save(recentKey, [sym, ...recent().filter((x) => x !== sym)].slice(0, 6)); };
  function help() {
    const rows = [['1 – 9', 'Switch view (7 Scorecard, 8 Journal, 9 Globe)'], ['G then O C F L R A S J', 'Go to Overview, Chart, Forecast, Lab, Risk, About, Scorecard, Journal, Globe (G G)'], ['/', 'Focus symbol search'], [MOD + ' K', 'Command palette'], ['R', 'Refresh'],
      [MOD + ' ↵', 'Lab: run test'], ['N', 'Lab: new model'], ['B', 'Lab: run robustness'], ['[  ]', 'Chart: change range'], ['S', 'Chart: toggle SMA'], ['D W M Q H X Y F', 'Chart range: 1D 5D 1M 3M 6M YTD 1Y MAX'], ['T', 'Cycle colour theme'], ['⇧ M', 'Sound on/off'], ['?', 'This sheet'], ['Globe: ← ↑ → ↓', 'Rotate'], ['Globe: + / -', 'Zoom in / out'], ['Globe: 0', 'Reset view'], ['Globe: Space', 'Spin on / off'], ['Globe: F', 'Cycle sector filter'], ['Globe: N / P', 'Next / previous company in the web'], ['Search: bank, australia', 'Search an industry or place to add its companies to the Globe'], ['Globe: Shift+click', 'Add companies near the clicked spot'], ['Globe: Esc', 'Clear focus'], ['Esc', 'Close sheet or palette']];
    sheet('Keyboard shortcuts', '<div class="kv">' + rows.map(([k, v]) => `<div class="lbl">${kbds(k.replace(/ then | /g, ' ').replace(/\s+/g, ' '))}</div><div class="v">${esc(v)}</div>`).join('') + '</div>', '<span class="help">Letter keys are ignored while typing in a field.</span>');
  }
  document.addEventListener('keydown', (e) => {
    const mod = e.metaKey || e.ctrlKey, k = e.key, t = e.target, typing = /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable;
    if (mod && k.toLowerCase() === 'k') { e.preventDefault(); layerOpen ? closeLayer() : openPalette(); return; }
    if (k === 'Escape') { if (layerOpen) closeLayer(); else if (typing) t.blur(); return; }
    if (mod && k === 'Enter') { if (S.view === 'lab' && !layerOpen) { e.preventDefault(); click('#f-run'); } return; }
    if (layerOpen || mod || e.altKey || typing) return;
    if (pending) { const p = pending; pending = null; if (p === 'g' && Date.now() - pendingT < 1500 && GO[k.toLowerCase()]) { e.preventDefault(); goView(GO[k.toLowerCase()]); return; } }
    if (k.length === 1 && '123456789'.includes(k)) { e.preventDefault(); play('tab'); goView(VIEWS['123456789'.indexOf(k)]); return; }
    const l = k.toLowerCase();
    if (S.view === 'chart' && RKEY[l] && !e.shiftKey) { e.preventDefault(); click(`#rng button[data-v="${RKEY[l]}"]`); play('key'); return; }
    if (e.shiftKey && l === 'm') { e.preventDefault(); toggleSound(); return; }
    if (k.length === 1 || k === '[' ) e.preventDefault();
    if (k === '/') { e.preventDefault(); focusSym(); }
    else if (k === '?') { e.preventDefault(); help(); }
    else if (l === 'g') { pending = 'g'; pendingT = Date.now(); }
    else if (l === 'r') click('#refresh') || route();
    else if (l === 'n' && S.view === 'lab') click('#addm');
    else if (l === 'b' && S.view === 'lab') click('#f-rob');
    else if (k === '[') rangeStep(-1);
    else if (k === ']') rangeStep(1);
    else if (l === 't') cycleTheme();
    else if (l === 's' && S.view === 'chart') { click('#s50'); click('#s200'); }
  });
  window.addEventListener('hashchange', () => { if (SYMV.includes(S.view)) noteRecent(S.sym); });
  /* tooltips: kbd hints on controls */
  const TIPS = { '#kbtn': MOD + ' K', '#refresh': 'R', '#f-run': MOD + ' ↵', '#f-rob': 'B', '#addm': 'N', '#s50': 'S', '#s200': 'S', '#symin': '/' };
  new MutationObserver(() => Object.entries(TIPS).forEach(([sel, k]) => { const el = document.querySelector(sel); if (el && !el.dataset.tip) { el.dataset.tip = '1'; el.title = (el.title || el.textContent.trim() || 'Focus') + ' (' + k + ')'; } })).observe(document.body, { childList: true, subtree: true });
  return { actions, recent, kbds, help };
})();
/* ---------------- global company search (every view): name or ticker ---------------- */
(function gsearch() {
  const inp = $('#gsearch'), ul = $('#gres'); if (!inp) return;
  let rows = [], sel = -1, seq = 0, t = 0, idx = null;
  const loadIdx = () => (idx ||= api('/api/globe/groups').then((r) => r.data).catch(() => ({ industries: [], hubs: [] })));
  inp.addEventListener('focus', loadIdx, { once: true });
  const close = () => { ul.hidden = true; inp.setAttribute('aria-expanded', 'false'); sel = -1; };
  const paint = () => {
    ul.innerHTML = rows.length ? rows.map((r, i) => `<li role="option" id="gr${i}" aria-selected="${i === sel}" data-i="${i}"><b class="${r.kind ? 'k' : ''}">${esc(r.kind ? (r.kind === 'ind' ? 'Industry' : 'Place') : r.sym)}</b><span class="n">${esc(r.name)}</span><span class="t">${esc(r.tag)}</span></li>`).join('') + '<li class="hint" aria-hidden="true"><kbd>↵</kbd> open (industries and places add to the globe) <kbd>⇧↵</kbd> show on globe <kbd>Esc</kbd> close</li>' : '<li class="hint">No match</li>';
    ul.hidden = false; inp.setAttribute('aria-expanded', 'true');
  };
  let gdata = { industries: [], hubs: [] };
  const norm = (s) => String(s).toLowerCase().replace(/[^a-z0-9]/g, '');
  const groups = (q) => { const k = norm(q); if (k.length < 3) return []; const kk = q.toLowerCase().trim();
    const inds = gdata.industries.filter((x) => norm(x.name).includes(k)).slice(0, 3).map((x) => ({ kind: 'ind', key: x.name, name: x.name, tag: x.n + ' companies', sym: '' }));
    const hubs = gdata.hubs.filter((x) => x.q.includes(kk)).slice(0, 3).map((x) => ({ kind: 'hub', key: x.id, name: x.name, tag: x.n + ' companies', sym: '' }));
    return [...hubs, ...inds]; };
  const local = (q) => { const k = q.toLowerCase(); return SEED.filter((c) => c.sym.toLowerCase().startsWith(k) || c.name.toLowerCase().includes(k)).sort((a, b) => (b.sym.toLowerCase() === k) - (a.sym.toLowerCase() === k) || b.cap - a.cap).slice(0, 6).map((c) => ({ sym: c.sym, name: c.name, tag: 'seed' })); };
  const run = async () => {
    const q = inp.value.trim(); if (!q) { close(); return; }
    loadIdx().then((d) => { gdata = d; });
    rows = [...groups(q), ...local(q)]; sel = rows.length ? 0 : -1; paint();
    const my = ++seq;
    try {
      const r = await api('/api/search?' + qs({ q })); if (my !== seq) return;
      const have = new Set(rows.map((x) => x.sym));
      gdata = await loadIdx(); const gr = groups(q); if (gr.length && !rows.some((x) => x.kind)) { rows = [...gr, ...rows]; sel = 0; }
      rows = rows.concat((r.data.results || []).filter((x) => !have.has(x.sym)).map((x) => ({ sym: x.sym, name: x.name, tag: x.exch || x.type || '' })));
      if (sel < 0 && rows.length) sel = 0; paint();
    } catch (e) { /* offline: seed matches only */ }
  };
  const open = (r, globe) => {
    if (!r) return; close(); inp.value = ''; inp.blur();
    if (r.kind) { const d = { kind: r.kind === 'ind' ? 'industry' : 'hub', key: r.key, label: r.name }; if (S.view === 'globe') window.dispatchEvent(new CustomEvent('mosaic:spawn', { detail: d })); else { S.pendingSpawn = d; go('globe'); } return; }
    if (S.view === 'globe' || globe) { if (S.view === 'globe') window.dispatchEvent(new CustomEvent('mosaic:globe', { detail: { sym: r.sym } })); else go('globe', r.sym); }
    else go('chart', r.sym);
  };
  inp.addEventListener('input', () => { clearTimeout(t); t = setTimeout(run, 160); });
  inp.addEventListener('focus', () => { if (inp.value.trim()) run(); });
  inp.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (rows.length) { sel = (sel + (e.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length; paint(); $('#gr' + sel)?.scrollIntoView({ block: 'nearest' }); } }
    else if (e.key === 'Enter') { e.preventDefault(); const q = inp.value.trim().toUpperCase(); open(rows[sel] || (q ? { sym: q } : null), e.shiftKey); }
    else if (e.key === 'Escape') { if (!ul.hidden) { close(); } else { inp.value = ''; inp.blur(); } }
  });
  ul.addEventListener('mousedown', (e) => { const li = e.target.closest('li[data-i]'); if (li) { e.preventDefault(); open(rows[+li.dataset.i], e.shiftKey); } });
  inp.addEventListener('blur', () => setTimeout(close, 120));
})();

const VIEW_FN = { overview, chart: chartView, forecast: forecastView, lab: labView, risk: riskView, about: aboutView, scorecard: scorecardView, journal: journalView, globe: globeView };
window.addEventListener('hashchange', route);
window.addEventListener('error', (e) => { const el = $('#status'); if (el) el.insertAdjacentHTML('beforeend', `<span class="loss">! ${esc(e.message)}</span>`); });
renderStatus();
initSliders();
loadTape();
api('/api/health').then((r) => { meta.health = r.data; renderStatus(); }).catch(() => {});
route();
