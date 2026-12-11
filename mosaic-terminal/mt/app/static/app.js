import { api, MOCK, meta, onMeta, peek, savedLabel, cacheStats } from './api.js';
import { Chart, toMs, priceFmt, multFmt, ddFmt, col } from './charts.js';
import { THEMES, theme, setTheme, cycleTheme, onTheme } from './theme.js';
import { mountGlobe } from './globe.js';
import { COMPANIES as SEED } from './globe-data.js';
import { renderTessera } from './tessera.js';
import { play, toggleSound, soundOn, onSound } from './sounds.js';
import { toast, initSliders, snap, flashChanged, transitionView, reduced } from './motion.js';
import { esc, html, raw, num, pct, usd, int, delta, deltaPct, signed, cls, qs, $, $$, MINUS, fmtDate, clamp, srcLine, notes } from './util.js';
import { calibrationView } from './calibration.js';

const VIEWS = ['overview', 'chart', 'forecast', 'scout', 'about', 'scorecard', 'globe', 'sees', 'picks', 'check'];
const TITLES = { overview: 'Overview', chart: 'Chart', forecast: 'Forecast', scout: 'Scout', about: 'About', scorecard: 'Scorecard', globe: 'Globe', sees: 'Claude sees', picks: 'Picks', check: 'Check' };
const RANGES = [['1D', '1d'], ['5D', '5d'], ['1M', '1mo'], ['3M', '3mo'], ['6M', '6mo'], ['YTD', 'ytd'], ['1Y', '1y'], ['5Y', '5y'], ['MAX', 'max']];
const RKEY = { d: '1d', w: '5d', m: '1mo', q: '3mo', h: '6mo', x: 'ytd', y: '1y', f: 'max' }; // chart range hotkeys (D W M Q H X Y F; 5Y via ] )
const store = (k, d) => { try { return JSON.parse(localStorage.getItem('mosaic.' + k)) ?? d; } catch { return d; } };
const save = (k, v) => { try { localStorage.setItem('mosaic.' + k, JSON.stringify(v)); } catch { /* private mode */ } };

const S = {
  view: 'overview', sym: store('sym', 'QQQ'), range: store('range', '1y'), sma50: true, sma200: true, hz: 21,
  watch: store('watch', ['NVDA', 'MSFT', 'TLT']), market: null,
  sees: { open: {} },
};
let disposers = [];
const wiped = new Set(); // hero numerals wipe in once per view entry, never on data refresh
const wipe = (id) => (wiped.has(id) ? '' : (wiped.add(id), 'wipe'));
const V = $('#view');
const MODS = navigator.platform.includes('Mac') ? '⌘K' : 'Ctrl K';
$('#kmod').textContent = MODS;

/* ---------------- shared bits ---------------- */
const panel = (id, label, o = {}) => html`<section class="panel ${o.cls || ''}" id="${id}" ${o.primary ? raw('data-primary') : ''}><div class="ph"><span class="lbl">${label}</span><span class="meta" data-meta>${o.meta || ''}</span></div><div class="pb ${o.flush ? 'flush' : ''}" data-body><div class="skel" role="status" aria-label="Loading"><i></i><i></i><i></i></div></div><div class="src" data-src>&nbsp;</div></section>`;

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
  if (s && ['chart', 'forecast'].includes(view)) { S.sym = s.toUpperCase(); save('sym', S.sym); }
  const prev = S.view, changed = routed && prev !== view;
  S.view = view; routed = true;
  $$('#nav a').forEach((a) => (a.dataset.view === view ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
  document.title = 'Mosaic · ' + TITLES[view];
  closeLayer();
  const swap = () => { disposers.forEach((d) => d()); disposers = []; wiped.clear(); srcText = ''; VIEW_FN[view](); };
  // pointer navigation slides 16 px with the nav order; keyboard navigation (1-8, G x) only fades, 100 ms (repeated actions stay fast)
  if (changed) transitionView(swap, lastIn === 'key' ? 0 : Math.sign(VIEWS.indexOf(view) - VIEWS.indexOf(prev))); else swap();
}
$$('#nav a').forEach((a) => a.addEventListener('click', (e) => { e.preventDefault(); play('tab'); go(a.dataset.view, ['chart', 'forecast'].includes(a.dataset.view) ? S.sym : null); }));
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
      <div class="stack">${panel('p-pos', 'Holdings', { cls: 'slab' })}${panel('p-dd', 'Drawdown vs QQQ / SPY')}${panel('p-drops', 'Best drops · UNPROVEN')}</div>
    </div>`);
  const loadAll = () => { loadQuotes(); loadTape(); loadS1(); loadPos(); loadCal(); loadDrops(); };
  $('#refresh').onclick = loadAll;
  $('#p-drops').addEventListener('click', (e) => { const tr = e.target.closest('tr[data-sym]'); if (tr) go('chart', tr.dataset.sym); });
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
    <div class="c4 stack">${panel('p-q', 'Quantiles')}${panel('p-pr', 'Probabilities')}${panel('p-vol', 'Volatility and drawdown')}${panel('p-cal', 'Calibration · next-day scores')}</div></div>`);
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
  mount('p-cal', (a) => (a || api)('/api/next'), calibrationView);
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

/* ---------------- SCOUT ---------------- */
const TREND = (r) => (r.above_200d == null ? '—' : r.above_200d ? '▲ above 200d' : '▼ below 200d');
function scoutView() {
  setHead('Scout');
  newView(html`<div class="grid">${panel('p-scout', 'Best stocks to consider · ranked screen', { cls: 'c12', primary: 1 })}</div>`);
  mount('p-scout', (a) => (a || api)('/api/scout'), (env) => {
    const d = env.data, rows = d.rows || [];
    if (!rows.length) return { html: html`<div class="pending">No ranked names available</div>${notes(d.warnings)}`, src: srcLine(env) };
    const acct = d.account_usd;
    return { html: html`<div class="note warn" role="note"><b>UNPROVEN</b> · ${d.evidence}. Screener out-of-sample: ${d.screen_oos_tag}. A sort order by factors, not a forecast; direction is not claimed.</div>
      <div class="tblwrap"><table class="tbl scout"><thead><tr><th>#</th><th>Symbol</th><th>Name</th><th>Score</th><th class="l">Reason</th><th title="From 52-week high">52w DD</th><th>Trend</th><th title="21-day 5th to 95th percentile return">21d band</th><th title="${d.sizing_rule}">Size ${acct ? '(acct ' + num(acct, 0) + ')' : '(1% rule)'}</th><th>Evidence</th></tr></thead>
      <tbody>${rows.map((r) => html`<tr data-sym="${r.symbol}" tabindex="0"><td class="num dim">${r.rank}</td><td class="sym">${r.symbol}</td><td class="l dim nm">${r.name}</td><td class="num">${num(r.score, 2, { sign: true })}</td>
        <td class="l rs">${r.reason}<div class="sub dim">after-tax: ${r.after_tax}</div></td><td class="num ${cls(r.dd_52w_pct)}">${pct(r.dd_52w_pct, 1, { sign: true })}</td><td class="num ${r.above_200d ? 'gain' : 'loss'}">${TREND(r)}</td>
        <td class="num">${r.vol_band ? pct(r.vol_band.p05_pct, 0, { sign: true }) + ' to ' + pct(r.vol_band.p95_pct, 0, { sign: true }) : '—'}<div class="sub dim">vol ${pct(r.vol_ann_pct, 0)}</div></td>
        <td class="num">${r.sizing.usd != null ? '$' + num(r.sizing.usd, 0) : pct(r.sizing.size_pct_of_account, 1) + ' of acct'}<div class="sub dim">stop −${num(r.sizing.stop_pct, 1)}%</div></td><td><span class="tag warn">UNPROVEN</span></td></tr>`)}</tbody></table></div>
      <div class="sub dim" style="margin-top:8px">Size = ${d.sizing_rule}. ${acct ? '' : 'No holdings file: shown as a share of the account. '}Click a row to open its chart. Not advice; you place any order by hand.</div>${notes(d.warnings)}`, src: srcLine(env) };
  });
  const v = $('#view'); v.onclick = (e) => { const tr = e.target.closest('tr[data-sym]'); if (tr) go('chart', tr.dataset.sym); };
  v.onkeydown = (e) => { if (e.key === 'Enter') { const tr = e.target.closest('tr[data-sym]'); if (tr) go('chart', tr.dataset.sym); } };
  disposers.push(() => { v.onclick = null; v.onkeydown = null; });
}
function loadDrops() {
  return mount('p-drops', (a) => (a || api)('/api/drops'), (env) => {
    const d = env.data, rows = d.rows || [], sg = { CALM: '\u2713', STRESS: '!', PANIC: '\u2212' }[d.state] || '?';
    const f = (x) => (x == null ? '\u2014' : pct(x * 100, 1, { sign: true }));
    return { html: html`<div class="sub" style="margin-bottom:6px"><b>Panic: ${d.state} ${sg}</b> <span class="dim">${d.breadth_panic == null ? '' : num(d.breadth_panic * 100, 1) + '% of ' + d.universe_n + ' names more than 10% under their 60d high'}</span></div>
      ${rows.length ? html`<table class="tbl"><thead><tr><th>Symbol</th><th>1d</th><th>5d</th><th>Off 20d high</th><th>Tag</th></tr></thead><tbody>${rows.map((r) => html`<tr class="lnk" data-sym="${r.sym}" tabindex="0"><td class="sym">${r.sym}</td><td class="num ${cls(r.drop_1d)}">${f(r.drop_1d)}</td><td class="num ${cls(r.drop_5d)}">${f(r.drop_5d)}</td><td class="num ${cls(r.off_20d_high)}">${f(r.off_20d_high)}</td><td><span class="tag warn">${d.tag || 'UNPROVEN'}</span></td></tr>`)}</tbody></table>` : html`<div class="pending">No name above its 200d average fell on the last session</div>`}
      <div class="sub dim" style="margin-top:8px">${d.rule} ${d.evidence || ''}</div>${notes(d.warnings)}`, src: srcLine(env) };
  });
}

/* ---------------- PICKS ---------------- */
const PSIGN = (x, d = 2) => (x == null ? '\u2014' : pct(x, d, { sign: true }));
const PWORD = { AHEAD: 'AHEAD \u25B2', BEHIND: 'BEHIND \u25BC', LEVEL: 'LEVEL =', 'NO DATA': 'NO DATA' };
function picksScore(sc, h) {
  const r = (sc || {})[h];
  if (!r) return html`<span class="dim">\u2014</span>`;
  if (r.status !== 'matured') return html`<b>PENDING</b> <span class="dim">matures ${fmtDate(r.matures)}</span>`;
  const w = r.excess_qqq_pts > 0 ? 'AHEAD \u25B2' : r.excess_qqq_pts < 0 ? 'BEHIND \u25BC' : 'LEVEL';
  return html`<b>${w}</b> picks ${PSIGN(r.picks_pct)} \u00B7 QQQ ${PSIGN(r.qqq_pct)} \u00B7 SPY ${PSIGN(r.spy_pct)} \u00B7 <span class="${cls(r.excess_qqq_pts)}">excess ${PSIGN(r.excess_qqq_pts)} pts vs QQQ</span>`;
}
function picksView() {
  setHead('Picks');
  newView(html`<div class="grid">${panel('p-picks', 'Weekly picks \u00B7 paper ledger', { cls: 'c12', primary: 1 })}</div>`);
  mount('p-picks', (a) => (a || api)('/api/picks'), (env) => {
    const d = env.data, bs = d.batches || [], ev = d.evidence || { horizons: {} };
    if (!bs.length) return { html: html`<div class="pending">No picks recorded</div>${notes(d.warnings)}`, src: srcLine(env) };
    const evh = (h) => { const x = ev.horizons[h] || {}; return html`<span class="strip-c"><b>+${h}d</b> ${x.matured || 0} of ${ev.min_batches} batches matured \u00B7 mean excess vs QQQ ${x.mean_excess_qqq_pts == null ? 'n/a' : PSIGN(x.mean_excess_qqq_pts) + ' pts'} \u00B7 t ${x.t == null ? 'n/a' : num(x.t, 2)}</span>`; };
    return { html: html`<div class="note warn" role="note"><b>UNPROVEN</b> \u00B7 ${d.caveat}. Not advice; you place any order by hand.</div>
      <div class="strip" role="group" aria-label="Scorecard summary">${evh('5')}${evh('10')}</div>
      ${bs.map((b) => html`<h2 class="picks-h">${b.latest ? 'This week' : 'Earlier batch'} \u00B7 entry ${fmtDate(b.pick_date)} <span class="dim">\u00B7 avg ${PSIGN(b.avg_pct)} \u00B7 QQQ ${PSIGN(b.qqq_pct)} \u00B7 SPY ${PSIGN(b.spy_pct)}</span></h2>
      <div class="strip" role="group" aria-label="Batch scorecard"><span class="strip-c"><b>+5d</b> ${picksScore(b.score, '5')}</span><span class="strip-c"><b>+10d</b> ${picksScore(b.score, '10')}</span></div>
      <div class="tblwrap"><table class="tbl picks"><caption class="sr">Picks entered ${b.pick_date}</caption><thead><tr><th>Ticker</th><th>Entry</th><th class="l">Why</th><th class="l">Risk</th><th>Price</th><th title="Since close of entry date">Since entry</th><th>vs QQQ</th></tr></thead>
      <tbody>${b.picks.map((r) => html`<tr data-sym="${r.ticker}" tabindex="0"><td class="sym">${r.ticker}</td><td class="num dim">${fmtDate(r.pick_date)}</td><td class="l rs">${r.why}</td><td class="l rs">${r.risk || '\u2014'}</td>
        <td class="num">${r.price == null ? '\u2014' : num(r.price, 2)}</td><td class="num ${cls(r.ret_pct)}">${PSIGN(r.ret_pct)}</td><td class="num ${cls(r.vs_qqq_pts)}">${PSIGN(r.vs_qqq_pts)} pts <b>${PWORD[r.status] || ''}</b></td></tr>`)}</tbody></table></div>`)}
      <div class="sub dim" style="margin-top:8px">${d.rule} Source: ${d.origin === 'bundled' ? 'bundled copy of picks.csv' : 'Mosaic folder picks.csv'}. Click a row to open its chart.</div>${notes(d.warnings)}`, src: srcLine(env) };
  });
  const v = $('#view'); v.onclick = (e) => { const tr = e.target.closest('tr[data-sym]'); if (tr) go('chart', tr.dataset.sym); };
  v.onkeydown = (e) => { if (e.key === 'Enter') { const tr = e.target.closest('tr[data-sym]'); if (tr) go('chart', tr.dataset.sym); } };
  disposers.push(() => { v.onclick = null; v.onkeydown = null; });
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

/* ---------------- CLAUDE SEES: what the MCP server returns to Claude Code ---------------- */
function seesView() {
  setHead('Claude sees', html`<button class="btn sm" id="sees-r" type="button">Refresh <kbd>R</kbd></button>`);
  newView(html`<div class="grid"><div class="c6 stack">${panel('p-st', 'Snapshot · live tool results', { primary: 1 })}</div><div class="c6 stack">${panel('p-sc2', 'Recent tool calls')}${panel('p-tl', 'Tools')}</div></div>`);
  $('#sees-r').onclick = () => route();
  const q = qs({ watch: S.watch.join(','), sym: S.sym, h: S.hz });
  const load = (a) => (a || api)('/api/claude_sees?' + q);
  const kb = (n) => (n < 1024 ? n + ' B' : (n / 1024).toFixed(1) + ' kB');
  mount('p-st', load, (env) => {
    const sn = env.data.snapshot, keys = [['holdings', 'Holdings'], ['watchlist', 'Watchlist'], ['forecast', 'Forecast ' + S.sym]];
    setTimeout(() => $$('#p-st .sees-d').forEach((d) => d.addEventListener('toggle', () => { S.sees.open[d.dataset.k] = d.open; })), 0);
    return { html: html`<div class="sub dim" style="margin-bottom:8px">The text each tool returns to Claude, unedited (JSON). Open a row to read it.</div>${keys.map(([k, lbl]) => { const x = sn[k]; return html`<details class="sees-d" ${S.sees.open[k] ? raw('open') : ''} data-k="${k}"><summary><b>${lbl}</b> <span class="dim">${x.tool}${x.args ? ' ' + x.args : ''}</span> <span class="tag ${x.ok ? '' : 'warn'}">${x.ok ? 'OK' : '✗ ERROR'}</span> <span class="num dim">${kb(x.bytes)}</span></summary><pre class="sees-pre">${x.text}</pre></details>`; })}`, src: srcLine(env) };
  });
  mount('p-sc2', load, (env) => {
    const cs = env.data.calls;
    return { html: cs.length ? html`<table class="tbl"><thead><tr><th>Time (UTC)</th><th>Tool</th><th>Args</th><th>ms</th><th>Result</th></tr></thead><tbody>${cs.map((c) => html`<tr><td class="num">${c.ts_utc.slice(11, 19)}</td><td class="sym">${c.tool.replace('mosaic_', '')}</td><td class="dim">${c.args || '—'}</td><td class="num">${int(c.ms)}</td><td class="${c.ok ? '' : 'loss'}">${c.ok ? '✓ OK' : '✗ FAIL'}</td></tr>`)}</tbody></table>` : html`<div class="pending">No tool calls recorded yet. They appear here when Claude Code calls the Mosaic MCP server.</div>`,
      meta: cs.length + ' shown' };
  });
  mount('p-tl', load, (env) => {
    const ts = env.data.tools;
    return { html: html`<table class="tbl sees-tools"><tbody>${ts.map((t) => html`<tr><td class="sym">${t.name.replace('mosaic_', '')}</td><td class="dim">${t.description.split(/\. (?=[A-Z])/)[0].slice(0, 160)}</td><td class="num">${t.read_only ? 'read' : 'writes'}</td></tr>`)}</tbody></table>`, meta: ts.length + ' tools' };
  });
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

/* ---------------- ABOUT ---------------- */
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
      <div class="lbl">1 – 9</div><div class="v">Overview, Chart, Forecast, Scout, About, Scorecard, Globe, Claude sees, Check</div>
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
    VIEWS.forEach((v, i) => out.push({ k: 'View ' + (i + 1), pre: 'Go to', nm: TITLES[v], run: () => go(v, ['chart', 'forecast'].includes(v) ? S.sym : null) }));
    if (/^[A-Z^][A-Z0-9.\-=^]{0,11}$/.test(up) && t) {
      out.push({ k: 'Symbol', pre: 'Chart', nm: up, fixed: 1, run: () => go('chart', up) }, { k: 'Symbol', pre: 'Forecast', nm: up, fixed: 1, run: () => go('forecast', up) });
      if (!S.watch.includes(up)) out.push({ k: 'Watchlist', pre: 'Add', nm: up + ' to watchlist', fixed: 1, run: () => { S.watch.push(up); save('watch', S.watch); if (S.view === 'overview') loadQuotes(); toast(up + ' added to the watchlist'); } });
    }
    SH.actions().forEach((a) => out.push({ k: a.keys, nm: a.l, kbd: true, run: a.run }));
    if (!low) SH.recent().forEach((r) => out.push({ k: 'Recent', pre: 'Chart', nm: r, run: () => go('chart', r) }));
    if (!t) [...new Set(['QQQ', 'SPY', 'QLD', ...S.watch])].forEach((s2) => out.push({ k: 'Symbol', pre: 'Chart', nm: s2, run: () => go('chart', s2) }));
    if (!low) return out;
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
/* ---------------- status bar ---------------- */
function renderStatus() {
  const open = S.market && S.market !== 'closed';
  $('#status').innerHTML = html`<span><i class="${open ? 'on' : ''}"></i>Market <b>${(S.market || '—').toUpperCase()}</b></span><span>Data as of <b>${meta.asOf || '—'}</b></span><span>API <b>${meta.latency == null ? '—' : meta.latency + ' ms'}</b></span><span>Build <b>${meta.health?.build || '—'}</b></span>${MOCK ? html`<span class="warn">! Mock data</span>` : ''}${meta.offline || meta.stale ? html`<span class="warn">Offline: cached data</span>` : ''}<span class="srcs" title="${srcText}">${srcText ? 'Source: ' + srcText : ''}</span><span class="sp">Read-only · no orders</span>`;
}
onMeta(renderStatus);

/* ---------------- shortcuts (self-contained; a restyle must keep this section and the SH.* calls in the palette) ---------------- */
const SH = (() => {
  const MAC = navigator.platform.includes('Mac'), MOD = MAC ? '⌘' : 'Ctrl';
  const SYMV = ['chart', 'forecast'];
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
  const GO = { o: 'overview', c: 'chart', f: 'forecast', u: 'scout', a: 'about', s: 'scorecard', g: 'globe', k: 'sees', p: 'picks', e: 'check' };
  const VNAME = { overview: 'Overview', chart: 'Chart', forecast: 'Forecast', scout: 'Scout', about: 'About', scorecard: 'Scorecard', globe: 'Globe', sees: 'Claude sees', picks: 'Picks', check: 'Check' };
  const actions = () => [
    ...VIEWS.map((v, i) => ({ l: 'Go to ' + VNAME[v], keys: `G ${Object.keys(GO).find((k) => GO[k] === v).toUpperCase()}`, run: () => goView(v) })),
    { l: 'Refresh data', keys: 'R', run: () => click('#refresh') || route() },
    { l: 'Focus symbol search', keys: '/', run: focusSym },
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
    const rows = [['1 – 0', 'Switch view (7 Globe, 8 Claude sees, 9 Picks, 0 Check)'], ['G then O C F U A S G K P E', 'Go to Overview, Chart, Forecast, Scout, About, Scorecard, Globe, Claude sees, Picks, Check'], ['/', 'Focus symbol search'], [MOD + ' K', 'Command palette'], ['R', 'Refresh'],
      ['[  ]', 'Chart: change range'], ['S', 'Chart: toggle SMA'], ['D W M Q H X Y F', 'Chart range: 1D 5D 1M 3M 6M YTD 1Y MAX'], ['T', 'Cycle colour theme'], ['⇧ M', 'Sound on/off'], ['?', 'This sheet'], ['Globe: ← ↑ → ↓', 'Rotate'], ['Globe: + / -', 'Zoom in / out'], ['Globe: 0', 'Reset view'], ['Globe: Space', 'Spin on / off'], ['Globe: F', 'Cycle sector filter'], ['Globe: N / P', 'Next / previous company in the web'], ['Search: bank, australia', 'Search an industry or place to add its companies to the Globe'], ['Globe: Shift+click', 'Add companies near the clicked spot'], ['Globe: Esc', 'Clear focus'], ['Esc', 'Close sheet or palette']];
    sheet('Keyboard shortcuts', '<div class="kv">' + rows.map(([k, v]) => `<div class="lbl">${kbds(k.replace(/ then | /g, ' ').replace(/\s+/g, ' '))}</div><div class="v">${esc(v)}</div>`).join('') + '</div>', '<span class="help">Letter keys are ignored while typing in a field.</span>');
  }
  document.addEventListener('keydown', (e) => {
    const mod = e.metaKey || e.ctrlKey, k = e.key, t = e.target, typing = /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable;
    if (mod && k.toLowerCase() === 'k') { e.preventDefault(); layerOpen ? closeLayer() : openPalette(); return; }
    if (k === 'Escape') { if (layerOpen) closeLayer(); else if (typing) t.blur(); return; }
    if (layerOpen || mod || e.altKey || typing) return;
    if (pending) { const p = pending; pending = null; if (p === 'g' && Date.now() - pendingT < 1500 && GO[k.toLowerCase()]) { e.preventDefault(); goView(GO[k.toLowerCase()]); return; } }
    // 0 opens Check, except on the Globe where 0 resets the view (globe.js handles it)
    if (k.length === 1 && '1234567890'.includes(k) && !(k === '0' && S.view === 'globe')) { e.preventDefault(); play('tab'); goView(VIEWS['1234567890'.indexOf(k)]); return; }
    const l = k.toLowerCase();
    if (S.view === 'chart' && RKEY[l] && !e.shiftKey) { e.preventDefault(); click(`#rng button[data-v="${RKEY[l]}"]`); play('key'); return; }
    if (e.shiftKey && l === 'm') { e.preventDefault(); toggleSound(); return; }
    if (k.length === 1 || k === '[' ) e.preventDefault();
    if (k === '/') { e.preventDefault(); focusSym(); }
    else if (k === '?') { e.preventDefault(); help(); }
    else if (l === 'g') { pending = 'g'; pendingT = Date.now(); }
    else if (l === 'r') click('#refresh') || route();
    else if (k === '[') rangeStep(-1);
    else if (k === ']') rangeStep(1);
    else if (l === 't') cycleTheme();
    else if (l === 's' && S.view === 'chart') { click('#s50'); click('#s200'); }
  });
  window.addEventListener('hashchange', () => { if (SYMV.includes(S.view)) noteRecent(S.sym); });
  /* tooltips: kbd hints on controls */
  const TIPS = { '#kbtn': MOD + ' K', '#refresh': 'R', '#s50': 'S', '#s200': 'S', '#symin': '/' };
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

/* ---------------- CHECK: pre-trade checklist (you place any order by hand; nothing is sent) ---------------- */
function checkView() {
  setHead('Check');
  const d = { symbol: 'QQQ', side: 'buy', shares: '', price: '', hold_days: '0', stop_pct: '8', account_usd: '', ...store('check', {}) };
  const field = (id, label, v, o = {}) => html`<label class="ck-f"><span class="lbl">${label}</span><input class="in" id="ck-${id}" name="${id}" value="${v}" inputmode="${o.mode || 'decimal'}" maxlength="${o.max || 12}" autocomplete="off" spellcheck="false" aria-describedby="ck-help-${id}"${o.ph ? raw(` placeholder="${esc(o.ph)}"`) : ''}><span class="sub dim" id="ck-help-${id}">${o.help || ''}</span></label>`;
  newView(html`<div class="grid">
    <section class="panel c5" id="p-ck-form"><div class="ph"><span class="lbl">Order to check</span><span class="meta">you place it by hand · nothing is sent</span></div>
      <div class="pb"><form id="ck-form" class="ck-form">
        ${field('symbol', 'Symbol', d.symbol, { mode: 'text', max: 10, help: 'ticker, e.g. NVDA' })}
        <label class="ck-f"><span class="lbl">Side</span><select class="in" id="ck-side" name="side" aria-describedby="ck-help-side"><option value="buy"${raw(d.side !== 'sell' ? ' selected' : '')}>buy</option><option value="sell"${raw(d.side === 'sell' ? ' selected' : '')}>sell</option></select><span class="sub dim" id="ck-help-side">sell checks the wash-sale rule</span></label>
        ${field('shares', 'Shares', d.shares, { help: 'shares to buy' })}
        ${field('price', 'Price', d.price, { ph: 'last quote', help: 'blank = last quote' })}
        ${field('hold_days', 'Days held', d.hold_days, { mode: 'numeric', help: '0 for a new buy' })}
        ${field('stop_pct', 'Stop %', d.stop_pct, { help: 'planned stop, 8 = −8%' })}
        ${field('account_usd', 'Account $', d.account_usd, { ph: 'from holdings file', help: 'used only when there is no holdings file' })}
        <div class="ck-go"><button class="btn primary" type="submit" id="ck-run">Run check</button><span class="sub dim">Enter runs it · Esc leaves a field</span></div>
      </form></div><div class="src">CHECKLIST, not advice · the 1% rule and the 10% caps are your rules as written in the terminal docs</div></section>
    <section class="panel c7" id="p-ck-out"><div class="ph"><span class="lbl">Result</span><span class="meta" id="ck-meta"></span></div>
      <div class="pb" id="ck-out" aria-live="polite"><div class="pending">Fill the form and run the check</div></div><div class="src" id="ck-src">&nbsp;</div></section></div>`);
  const form = $('#ck-form');
  form.onsubmit = (e) => { e.preventDefault(); runCheck(); };
  if (d.symbol && d.shares) runCheck();
}
let checkRun = 0;   // a newer run supersedes one still in flight, so a slow answer never overwrites a newer result
async function runCheck() {
  const run = ++checkRun;
  const get = (id) => $('#ck-' + id).value.trim();
  const v = { symbol: get('symbol').toUpperCase(), side: get('side') || 'buy', shares: get('shares'), price: get('price'), hold_days: get('hold_days'), stop_pct: get('stop_pct'), account_usd: get('account_usd') };
  save('check', v);
  const out = $('#ck-out'), src = $('#ck-src'), meta = $('#ck-meta');
  out.innerHTML = '<div class="skel" role="status" aria-label="Checking"><i></i><i></i><i></i></div>';
  try {
    const q = Object.fromEntries(Object.entries(v).filter(([, x]) => x !== ''));
    const r = await api('/api/tradecheck?' + qs(q));
    if (run !== checkRun) return;
    out.innerHTML = renderCheck(r.data);
    meta.textContent = r.data.overall + ' · ' + (r.data.symbol || 'no symbol');
    src.textContent = srcLine(r) + (r.data.price_source === 'quote' ? ' · price: last quote' : '');
  } catch (e) {
    if (run !== checkRun) return;
    out.innerHTML = html`<div class="err"><span>${e.message}</span></div>`;
    src.textContent = '';
  }
}
const CK_CLS = { PASS: 'gain', WARN: 'warn', FAIL: 'loss' };
function renderCheck(d) {
  const sign = { PASS: '\u2713', WARN: '!', FAIL: '\u2717' };
  const at = d.after_tax, sz = d.size, lev = d.leverage;
  const row = (l, v) => html`<div class="lbl">${l}</div><div class="v">${v}</div>`;
  const summary = `<div class="ck-sum"><span class="tag ${CK_CLS[d.overall] || ''}">${sign[d.overall] || '?'} ${d.overall}</span> <b>${esc(d.symbol || 'no symbol')}</b>${d.shares != null ? ' · ' + num(d.shares, Number.isInteger(d.shares) ? 0 : 2) + ' sh' : ''}${d.price != null ? ' @ ' + usd(d.price, 2) : ''}</div>`;
  const kv = d.position_usd == null ? '' : `<div class="kv">${row('Position', usd(d.position_usd, 0) + (d.pct_of_account != null ? ' · ' + pct(d.pct_of_account, 2) + ' of account' : ' · account size unknown'))}${row('After tax, +10%', 'net ' + pct(at.net_pct, 2, { sign: true }) + ' of position · ' + (at.term === 'long' ? 'long-term ' + pct(at.rate * 100, 2) : 'short-term ' + pct(at.rate * 100, 2)) + (at.days_to_long_term != null && at.term === 'short' ? ' · ' + at.days_to_long_term + ' days to long-term' : ''))}${sz ? row('Max shares, 1% rule', num(sz.max_shares, 0) + ' sh at −' + num(sz.stop_pct, 1) + '% stop · budget ' + usd(sz.risk_budget_usd, 0)) : ''}${lev ? row('Gross exposure', num(lev.gross_pct / 100, 2) + '× (cap 1.5×)') : ''}</div>`;
  const list = `<ul class="ck-list" aria-label="Checks">${d.checks.map((c) => `<li><span class="ck-s ${CK_CLS[c.status]}"><b aria-hidden="true">${sign[c.status]}</b> ${c.status}</span><span class="ck-l">${esc(c.label)}</span><span class="ck-d dim">${esc(c.detail)}</span></li>`).join('')}</ul>`;
  const warns = (d.warnings || []).map((w) => `<div class="note warn">${esc(w)}</div>`).join('');
  const s1 = d.s1_sleeve && d.s1_sleeve.line ? `<div class="sub">${esc(d.s1_sleeve.line)}</div>` : '';
  return summary + s1 + kv + list + warns + `<div class="sub dim" style="margin-top:8px">Account: ${esc(d.account_source || 'none')} · ${esc(d.tag || '')}. Each line is arithmetic on your inputs; you place any order by hand.</div>`;
}

const VIEW_FN = { overview, chart: chartView, forecast: forecastView, scout: scoutView, about: aboutView, scorecard: scorecardView, globe: globeView, sees: seesView, picks: picksView, check: checkView };
window.addEventListener('hashchange', route);
window.addEventListener('error', (e) => { const el = $('#status'); if (el) el.insertAdjacentHTML('beforeend', `<span class="loss">! ${esc(e.message)}</span>`); });
renderStatus();
initSliders();
loadTape();
api('/api/health').then((r) => { meta.health = r.data; renderStatus(); }).catch(() => {});
route();
