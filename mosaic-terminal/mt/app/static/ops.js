// Overview operations board: a fixed-viewport grid of dense, independently loading panels (ops.css).
// app.js hands in the helpers it owns (api, mount, go, state) so this file has no import cycle.
// Encoding rule (colour-blind user): every direction is an arrow plus an explicit sign, every bar has a value, losses are hatched.
import { html, raw, esc, num, pct, usd, int, delta, signed, cls, $, $$, clamp, fmtDate } from './util.js';
import { reduced, tween, easeOut } from './motion.js';
import { AS_OF } from './globe-data.js';

const SKEL = '<div class="skel" role="status" aria-label="Loading"><i></i><i></i><i></i><i></i></div>';
const ticked = new Set(); // panels whose numbers already ticked up once (never again on refresh)
const arrow = (x) => (x == null || Math.abs(x) < 1e-9 ? '' : x > 0 ? '▲' : '▼');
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

/** Count a number up from 0 once (first paint of a panel). Final text is always the server-rendered one. */
function tickIn(body, key) {
  if (ticked.has(key) || reduced()) { ticked.add(key); return; }
  ticked.add(key);
  $$('[data-tick]', body).forEach((el) => {
    const to = +el.dataset.tick, d = +(el.dataset.d || 2), pre = el.dataset.pre || '', suf = el.dataset.suf || '', sign = el.dataset.sign === '1', final = el.textContent;
    if (!isFinite(to)) return;
    tween(480, (t) => { el.textContent = t >= 1 ? final : pre + num(to * easeOut(t), d, { sign, suffix: suf }); });
  });
}

/* ------------------------------------------------------------------------------------------------ */
export function opsBoard(X) {
  const { api, mount, go, S, save, setHead, newView, srcLine } = X;
  const store = (k, d) => { try { return JSON.parse(localStorage.getItem('mosaic.' + k)) ?? d; } catch { return d; } };
  const timers = [], offs = [];
  let stopGlobe = null;

  setHead('Overview', '<button class="btn primary sm" id="refresh" type="button">Refresh</button>');

  // panel shell: thin header bar (title left, controls + source/as-of right), body scrolls inside
  let n = 0;
  const op = (id, area, title, o = {}) => html`<section class="op" id="${id}" style="grid-area:${area};--i:${n++}" ${o.primary ? raw('data-primary') : ''} aria-label="${title}"><header class="ph"><h2 class="ot">${title}${o.tag ? raw(` <span class="otag">${o.tag}</span>`) : ''}</h2><span class="oc">${o.ctl ? raw(o.ctl) : ''}</span><span class="meta" data-meta></span><span class="osrc" data-src>&nbsp;</span></header><div class="pb ${o.cls || ''}" data-body>${raw(SKEL)}</div></section>`;
  const secSeg = (id, items, cur) => `<div class="seg sm" id="${id}" role="group">${items.map(([l, v]) => `<button type="button" data-v="${v}" aria-pressed="${v === cur}">${l}</button>`).join('')}</div>`;

  const secW = store('ov.secw', '1d'), movT = store('ov.mov', 'gainers');
  newView(html`<div class="ob" id="ob">
    ${op('p-s1', 's1', 'S1 state', { cls: 'flush' })}
    ${op('p-pos', 'pos', 'Holdings')}
    ${op('p-geo', 'geo', 'Supply web · company HQs', { cls: 'flush geo', ctl: '<button class="btn sm ghost" type="button" data-go="globe" title="Open the full Globe (5)">Expand ⤢</button>' })}
    ${op('p-mac', 'mac', 'Macro · rates')}
    ${op('p-news', 'news', 'News and events', { cls: 'flush' })}
    ${op('p-sec', 'sec', 'Sectors', { ctl: secSeg('secw', [['1D', '1d'], ['5D', '5d'], ['1M', '1m']], secW) })}
    ${op('p-q', 'heat', 'Heatmap · day return · size = weight', { primary: true, cls: 'flush tessbox' })}
    ${op('p-mov', 'mov', 'Movers', { cls: 'flush', ctl: secSeg('movt', [['Gainers', 'gainers'], ['Losers', 'losers'], ['Active', 'active']], movT) })}
    ${op('p-cal', 'cal', 'Next 14 days', { cls: 'flush' })}
    ${op('p-cftc', 'cftc', 'CFTC positioning', { cls: 'flush' })}
    ${op('p-drops', 'drops', 'Best drops', { tag: 'UNPROVEN', cls: 'flush' })}
  </div>`);
  const board = $('#ob');

  /* ---------- S1 strip ---------- */
  function loadS1() {
    return mount('p-s1', (a) => (a || api)('/api/s1'), (env) => {
      const d = env.data, L = d.levels || {}, nc = d.next_check || {}, dc = d.data_check || {}, tw = d.target_weights || {};
      const out = d.state === 'OUT';
      const lo = Math.min(L.exit_line, L.close) * 0.97, hi = Math.max(L.hi12, L.reentry_line, L.close) * 1.02, P = (v) => clamp(((v - lo) / (hi - lo)) * 100, 0, 100);
      const dcOk = dc.status === 'OK', dcWord = dc.status ? (dcOk ? '✓ checks agree' : (dc.status === 'FAIL' ? '× data ' : '! data ') + dc.status.toLowerCase()) : '';
      const cell = (l, v, sub, c = '') => html`<div class="sc ${c}"><span class="sl">${l}</span><span class="sv">${v}</span>${sub ? html`<span class="ss">${sub}</span>` : ''}</div>`;
      const mainL = out ? 'Rise to re-entry' : 'Drop to exit';
      const mainV = out ? html`<span class="gain" data-tick="${L.rise_to_reentry_pct}" data-pre="▲ +" data-suf="%">▲ ${pct(L.rise_to_reentry_pct, 2, { sign: true })}</span>` : html`<span class="loss" data-tick="${Math.abs(L.drop_to_exit_pct)}" data-pre="▼ " data-suf="%">▼ ${pct(Math.abs(L.drop_to_exit_pct), 2)}</span>`;
      const mainS = out ? html`needs ${usd(L.reentry_line - L.close, 2)}/sh` : html`${usd(L.close - L.exit_line, 2)}/sh · margin ${pct(L.exit_margin_pct, 1, { sign: true })}`;
      return {
        html: html`<div class="s1s">
          <div class="sc st"><span class="stag ${out ? 'out' : ''}" title="Our model: strategy S1">S1 · ${d.state}</span><span class="ss">in since ${fmtDate(d.state_date)}${d.provisional ? html` · <b class="warn">! provisional ${d.provisional_month || ''}</b>` : ''}${d.asif_differs ? html` · <b class="warn">! as-if ${d.state_asif}</b>` : ''}</span></div>
          ${cell('QQQ ' + (d.bar_state === 'final' ? 'close' : 'live'), html`<span class="num">${num(L.close, 2)}</span>`, fmtDate(d.as_of))}
          ${cell(mainL, mainV, mainS)}
          <div class="sc rl" aria-label="QQQ against the exit and re-entry lines"><div class="rtrk"><i class="fillx" style="left:${P(L.exit_line)}%;width:${Math.max(0, P(L.close) - P(L.exit_line))}%"></i>
            <b class="tk ex" style="left:${P(L.exit_line)}%"><u>EXIT ${num(L.exit_line, 2)}</u></b><b class="tk re" style="left:${P(L.reentry_line)}%"><u>RE-ENTRY ${num(L.reentry_line, 2)}</u></b>
            <b class="tk hi" style="left:${P(L.hi12)}%"><u>12M HIGH ${num(L.hi12, 2)}</u></b><b class="tk nw" style="left:${P(L.close)}%"><u>NOW</u></b></div></div>
          ${cell('Re-entry line', html`<span class="num">${num(L.reentry_line, 2)}</span>`, html`${pct(L.reentry_margin_pct, 2, { sign: true })} vs close`)}
          ${cell('Next check', html`<span class="num">${fmtDate(nc.date)}</span>`, html`${nc.weekday || ''} after ${nc.after_et || '—'} ET · ${nc.calendar_days ?? '—'}d${nc.due_now ? html` · <b class="warn">DUE NOW</b>` : ''}`)}
          ${cell('Target weights', html`<span class="num">${Object.values(tw).map((w) => num(w * 100, 0)).join(' / ')}</span>`, Object.keys(tw).map((k) => (k === 'TBILL' ? 'T-bill' : k)).join(' / '))}
          ${cell('Data', html`<span class="${dcOk ? '' : 'warn'}">${dcWord || '—'}</span>`, '')}
        </div>${warnLine(d.warnings)}`,
        src: '' + String(d.sources?.prices?.source || env.source || '—').split('(')[0].trim() + ' · as of ' + (d.sources?.prices?.as_of || d.as_of || '—'),
        after: (b) => tickIn(b, 's1'),
      };
    });
  }

  /* ---------- Holdings ---------- */
  // weight bar: one segment per position (labelled with its value), cash last
  const wbar = (rows, cash, total) => {
    const segs = rows.map((r) => ({ l: r.symbol, w: r.weight_pct || 0 }));
    if (cash > 0 && total > 0) segs.push({ l: 'Cash', w: (cash / total) * 100 });
    const tot = segs.reduce((a, x) => a + x.w, 0) || 1;
    return html`<div class="wbar" role="img" aria-label="Weights: ${segs.map((x) => x.l + ' ' + num(x.w, 1) + '%').join(', ')}">${segs.map((x, i) => html`<span class="wseg s${i % 4}" style="flex:${(x.w / tot).toFixed(4)}" title="${x.l} ${num(x.w, 1)}%"><b>${x.l}</b> ${num(x.w, 1)}%</span>`)}</div>`;
  };
  // equity (shares x close over common dates, 3M) with an underwater drawdown band below it
  async function loadEquity(body, rows) {
    const host = $('[data-eqc]', body), sum = $('[data-eqs]', body); if (!host || !rows.length) return;
    const got = (await Promise.all(rows.map((r) => api('/api/bars?' + X.qs({ sym: r.symbol, range: '3mo' })).then((e) => ({ r, d: e.data })).catch(() => null)))).filter(Boolean);
    if (!host.isConnected) return;
    if (!got.length) { host.innerHTML = none('No price history'); return; }
    const maps = got.map(({ r, d }) => ({ sh: r.shares, m: new Map(d.dates.map((x, i) => [x, d.close[i]])) }));
    const dates = got[0].d.dates.filter((x) => maps.every((o) => o.m.has(x)));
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
    draw(); const ro = new ResizeObserver(draw); ro.observe(host); offs.push(() => ro.disconnect());
  }
  function loadPos() {
    return mount('p-pos', (a) => (a || api)('/api/positions'), (env) => {
      const d = env.data, t = d.totals || {}, rows = d.positions || [], dd = (d.drawdown || {}).since_entry || {}, L = d.lots?.totals || {};
      const kpi = (l, v, s) => html`<div class="kp"><span class="sl">${l}</span><span class="kv">${v}</span><span class="ss">${s}</span></div>`;
      const vs = (nm, x) => (x ? html`<span class="vs"><b>${nm}</b> ${signed(x.ret_pct, 2, { suffix: '%' })}</span>` : '');
      return {
        html: html`<div class="kps">
            ${kpi('Value', html`<span class="num" data-tick="${t.value}" data-d="2" data-pre="$">${usd(t.value, 2)}</span>`, html`cash ${usd(t.cash, 2)}`)}
            ${kpi('P&L since entry', chg(t.pnl_pct, 2), signed(t.pnl, 2, { prefix: '$' }))}
            ${kpi('Day', chg(t.day_chg_pct, 2), signed(t.day_chg, 2, { prefix: '$' }))}</div>
          ${wbar(rows, t.cash, t.value)}
          <ul class="rows hold" style="--cols:minmax(34px,1fr) 54px 58px 66px 36px"><li class="rh"><span>Sym</span><span>Last</span><span>P&amp;L $</span><span>P&amp;L %</span><span>Wt</span></li>
          ${rows.map((r) => html`<li><button type="button" class="rw" data-sym="${r.symbol}" title="${r.symbol}: ${int(r.shares)} sh · day ${r.day_chg_pct == null ? '—' : num(r.day_chg_pct, 2, { sign: true }) + '%'}"><b class="sy">${r.symbol}</b><span class="num">${num(r.last, 2)}</span><span class="num">${signed(r.pnl, 2)}</span><span class="num">${chg(r.pnl_pct, 2)}</span><span class="num">${num(r.weight_pct, 1)}%</span></button></li>`)}</ul>
          <div class="vsl"><span class="sl">Since entry</span>${vs('Position', dd.pos)}${vs('QQQ', dd.QQQ)}${vs('SPY', dd.SPY)}${dd.gap_vs_qqq_pts == null ? '' : html`<span class="vs">gap vs QQQ ${signed(dd.gap_vs_qqq_pts, 2)} pt</span>`}</div>
          ${d.lots?.lots?.length ? html`<ul class="rows lots" style="--cols:minmax(34px,1fr) 44px 58px 58px 40px"><li class="rh"><span>Tax lot</span><span>Opened</span><span>Value</span><span>Unreal.</span><span>Term</span></li>${d.lots.lots.map((r) => html`<li><div class="rw" title="${int(r.shares)} sh · ${r.days_held}d held · LT from ${fmtDate(r.lt_date)} · tax if sold ${r.tax == null ? 'n/a' : usd(r.tax, 2)}"><b class="sy">${r.sym}</b><span class="num dim">${fmtDate(r.date).slice(5)}</span><span class="num">${num(r.value, 0)}</span><span class="num">${signed(r.pnl, 0)}</span><span class="num">${r.term === 'LT' ? 'LT' : 'ST ' + r.days_to_lt + 'd'}</span></div></li>`)}</ul>` : ''}
          ${L.tax != null ? html`<div class="vsl"><span class="sl">If sold today</span><span class="vs">tax ${L.tax < 0 ? usd(-L.tax, 2) + ' saved' : usd(L.tax, 2)}</span><span class="vs">net ${usd(L.net, 2)}</span><span class="dim">estimate</span></div>` : ''}
          ${warnLine(d.warnings || env.warnings)}
          <div class="eq" aria-label="Portfolio equity and drawdown, 3 months"><div class="eqh"><span class="sl">Equity · 3M</span><span class="eqs" data-eqs></span></div><div class="eqc" data-eqc></div></div>`,
        src: String(d.source || env.source || '—').split('(')[0].trim() + ' · as of ' + (d.as_of || '—'),
        after: (b) => { tickIn(b, 'pos'); loadEquity(b, rows); },
      };
    });
  }

  /* ---------- Heatmap (tessera) ---------- */
  function loadHeat() {
    return mount('p-q', async (a) => {
      a = a || api;
      const hold = (await a('/api/positions').catch(() => null))?.data?.positions || [];
      const syms = [...new Set([...hold.map((r) => r.symbol), 'SPY', ...S.watch])];
      const env = await a('/api/quote?syms=' + syms.join(','));
      return { ...env, hold, syms };
    }, (env) => {
      const rows = env.data || [], by = new Map(rows.flatMap((r) => [[r.symbol, r], [r.query || r.symbol, r]])), q0 = by.get('QQQ') || rows[0];
      if (q0) X.setMarket(q0.market_state);
      const held = new Set(env.hold.map((h) => h.symbol));
      const items = [...env.hold.map((h) => ({ sym: h.symbol, w: Math.max(2, h.weight_pct || 0), wt: h.weight_pct, held: true })), ...env.syms.filter((s) => !held.has(s) && !held.has(by.get(s)?.symbol)).map((s) => ({ sym: s, w: 12, held: false }))]
        .map((it) => { const r = by.get(it.sym) || {}; return { ...it, c: r.change_pct ?? null, p: r.price ?? null, name: r.name, lo52: r.wk52_low ?? null, hi52: r.wk52_high ?? null }; });
      const mine = S.watch.filter((s) => !held.has(s) && !held.has(by.get(s)?.symbol));
      return {
        html: '<div class="tess" role="group" aria-label="Market heatmap"></div>',
        meta: html`${mine.map((s) => html`<button class="wchip" data-rm="${s}" type="button" title="Remove ${s} from the watchlist" aria-label="Remove ${s}">${s} ×</button>`)}<input class="in" id="qadd" placeholder="+ SYMBOL" maxlength="10" aria-label="Add symbol to watchlist">`.toString(),
        src: srcLine({ source: String((q0 && q0.source) || env.source || '—').split('(')[0].trim(), as_of: (q0 && q0.as_of) || env.as_of }),
        after: (b) => {
          const host = $('.tess', b), draw = () => X.renderTessera(host, items, { open: (s) => go('chart', s), spark: (s) => api('/api/bars?' + X.qs({ sym: s, range: '3mo' })).then((e) => e.data.close) });
          draw(); let last = host.clientWidth + 'x' + host.clientHeight;
          const ro = new ResizeObserver(() => { const k = host.clientWidth + 'x' + host.clientHeight; if (k !== last) { last = k; draw(); } }); ro.observe(host);
          const off = X.onTheme(draw); offs.push(() => { ro.disconnect(); off(); });
          const p = $('#p-q');
          $$('[data-rm]', p).forEach((c) => (c.onclick = () => { S.watch = S.watch.filter((x) => x !== c.dataset.rm); save('watch', S.watch); loadHeat(); X.loadTape(); }));
          const a = $('#qadd', p); a.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Enter') { const s = a.value.trim().toUpperCase(); if (/^[A-Z0-9.^=\-]{1,10}$/.test(s) && !S.watch.includes(s)) { S.watch.push(s); save('watch', S.watch); loadHeat(); X.loadTape(); } } };
        },
      };
    });
  }

  /* ---------- Sectors and indexes ---------- */
  let secWin = secW;
  function loadSec() {
    return mount('p-sec', (a) => (a || api)('/api/sectors?w=' + secWin), (env) => {
      const rows = env.data.rows || [], mx = Math.max(0.5, ...rows.map((r) => Math.abs(r.c ?? 0)));
      const first = !ticked.has('sec:' + secWin); ticked.add('sec:' + secWin);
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
          ${cell('VIX', html`<span class="num" data-tick="${v.p}" data-d="2">${num(v.p, 2)}</span>`, chg(v.c, 2))}
          ${cell('Crypto F&G', f ? html`<span class="num">${int(f.v)}</span>` : '—', f ? html`${f.label || ''}<span class="gauge" aria-hidden="true"><i style="left:${clamp(f.v, 0, 100)}%"></i></span>` : 'unavailable')}
          ${cell('2s10s', bp(sp['2s10s']), sp['2s10s'] == null ? '' : inv ? '× inverted' : '✓ normal')}
          ${cell('3m10y', bp(sp['3m10y']), sp['3m10y'] == null ? '' : sp['3m10y'] < 0 ? '× inverted' : '✓ normal')}
          ${cell('Fed funds', html`<span class="num">${r.ff == null ? '—' : num(r.ff, 2) + '%'}</span>`, '')}
          ${cell('2Y / 10Y', html`<span class="num">${r.y2 == null ? '—' : num(r.y2, 2)} / ${r.y10 == null ? '—' : num(r.y10, 2)}</span>`, '%')}
        </div><div class="mcurve" role="group" aria-label="Yield curve"></div>${warnLine(d.warnings)}`,
        src: 'Treasury · FRED · Yahoo · as of ' + (env.as_of || d.as_of || '—'),
        after: (b) => {
          const host = $('.mcurve', b); drawCurve(host, d.curve || []);
          const ro = new ResizeObserver(() => drawCurve(host, d.curve || [])); ro.observe(host); offs.push(() => ro.disconnect());
          tickIn(b, 'mac');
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
  let movEnv = null, movTab = movT;
  const paintMov = (body) => {
    const rows = (movEnv.data?.[movTab] || []);
    body.innerHTML = rows.length ? html`<ul class="rows mv" style="--cols:54px minmax(0,1fr) 58px 74px"><li class="rh"><span>Sym</span><span class="l">Name</span><span>Last</span><span>${movTab === 'active' ? 'Day / Vol' : 'Day'}</span></li>${rows.map((r) => html`<li><button type="button" class="rw" data-sym="${r.sym}" title="${r.name}"><b class="sy">${r.sym}</b><span class="nm">${r.name}</span><span class="num">${num(r.p, 2)}</span><span class="num v">${chg(r.c, 2)}${movTab === 'active' && r.v ? html`<small>${compact(r.v)}</small>` : ''}</span></button></li>`)}</ul>${warnLine(movEnv.data.warnings)}`.toString() : none('Nothing in this list');
  };
  function loadMov() {
    return mount('p-mov', (a) => (a || api)('/api/movers'), (env) => {
      movEnv = env;
      return { html: '<div class="mvh"></div>', src: String(env.source || '').split('(')[0].trim() + ' · as of ' + (env.as_of || '—'), after: (b) => paintMov($('.mvh', b)) };
    });
  }

  /* ---------- Calendar (next 14 days) ---------- */
  function loadCal() {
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
    return mount('p-cftc', (a) => (a || api)('/api/flows'), (env) => {
      const rows = env.data.cftc || [], mx = Math.max(10, ...rows.map((r) => Math.abs(r.net_pct_oi ?? 0)));
      return {
        html: rows.length ? html`<ul class="rows cf" style="--cols:minmax(0,1fr) minmax(54px,1.1fr) 62px 34px"><li class="rh"><span>Market</span><span class="l">Net % OI</span><span></span><span>Pctl</span></li>${rows.map((r) => html`<li><div class="rw" title="${r.market}: net ${int(r.net)} contracts (${r.group || 'speculators'}) · ${r.pctile == null ? 'n/a' : 'at the ' + num(r.pctile, 0) + 'th percentile of 3 years'} · ${r.date || ''}"><span class="nm">${r.market}</span><span class="dbar" aria-hidden="true"><i class="ax"></i><b class="${(r.net_pct_oi ?? 0) >= 0 ? 'up' : 'dn'}" style="--w:${(Math.abs(r.net_pct_oi ?? 0) / mx * 100).toFixed(1)}%"></b></span><span class="num v">${r.net_pct_oi == null ? '—' : chg(r.net_pct_oi, 1)}</span><span class="num dim">${r.pctile == null ? '—' : 'P' + num(r.pctile, 0)}</span></div></li>`)}</ul>${noteLine('▲ net long · ▼ net short · ' + (env.data.note ? env.data.note.split(';')[0] : ''), env.data.note || '')}${warnLine(env.data.warnings)}` : none('No positioning data'),
        src: 'CFTC · as of ' + (env.as_of || '—'),
      };
    });
  }

  /* ---------- Best drops ---------- */
  function loadDrops() {
    return mount('p-drops', (a) => (a || api)('/api/drops'), (env) => {
      const d = env.data, rows = d.rows || [], sg = { CALM: '✓', STRESS: '!', PANIC: '×' }[d.state] || '?';
      const f = (x) => (x == null ? html`<span class="flat">—</span>` : chg(x * 100, 1));
      const mx = Math.max(0.05, ...rows.map((r) => Math.abs(r.off_20d_high ?? 0))), br = d.breadth_panic == null ? null : clamp(d.breadth_panic * 100, 0, 100);
      return {
        html: html`<div class="dstate"><b>${d.state} ${sg}</b><span class="brd" ${br == null ? raw('hidden') : ''} title="Share of the universe more than 10% under its 60-day high"><i style="width:${br ?? 0}%"></i></span><span>${br == null ? '' : num(br, 1) + '% of ' + d.universe_n + ' names >10% under 60d high'}</span></div>
          ${rows.length ? html`<ul class="rows dr" style="--cols:32px 46px 46px minmax(40px,1fr) 52px"><li class="rh"><span>Sym</span><span>1d</span><span>5d</span><span class="l">Off 20d high</span><span></span></li>${rows.map((r) => html`<li><button type="button" class="rw" data-sym="${r.sym}" title="Rank ${r.rank} · ${r.above_200d ? 'above' : 'below'} 200d"><b class="sy">${r.sym}</b><span class="num">${f(r.drop_1d)}</span><span class="num">${f(r.drop_5d)}</span><span class="hbar" aria-hidden="true"><b style="width:${(Math.abs(r.off_20d_high ?? 0) / mx * 100).toFixed(1)}%"></b></span><span class="num">${f(r.off_20d_high)}</span></button></li>`)}</ul>` : none('No names pass the rule')}
          ${noteLine(d.evidence || 'UNPROVEN: a sort order, not a pick', (d.rule || '') + ' ' + (d.evidence || ''))}${warnLine(d.warnings)}`,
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
  const loaders = { s1: loadS1, pos: loadPos, heat: loadHeat, sec: loadSec, mac: loadMac, news: loadNews, mov: loadMov, cal: loadCal, cftc: loadCftc, drops: loadDrops };
  const loadAll = () => { Object.values(loaders).forEach((f) => f()); X.loadTape(); };
  const reload = (k) => (k && loaders[k] ? loaders[k]() : loadAll());
  $('#refresh').onclick = loadAll;
  loadGeo(); loadAll();

  // symbol clicks anywhere on the board -> chart; header "expand" -> globe
  board.addEventListener('click', (e) => {
    const g = e.target.closest('[data-go]'); if (g) { go(g.dataset.go); return; }
    const s = e.target.closest('[data-sym]'); if (s) go('chart', s.dataset.sym);
  });
  $('#secw').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b || b.dataset.v === secWin) return; secWin = b.dataset.v; save('ov.secw', secWin); $$('#secw button').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); loadSec(); });
  $('#movt').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b || b.dataset.v === movTab) return; movTab = b.dataset.v; save('ov.mov', movTab); $$('#movt button').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); const h = $('#p-mov .mvh'); if (movEnv && h) paintMov(h); });

  timers.push(setInterval(() => { if (!document.hidden) loadHeat(); }, 60000));
  timers.push(setInterval(() => { if (!document.hidden) { loadSec(); loadMov(); } }, 120000));
  timers.push(setInterval(() => { if (!document.hidden) { loadNews(); loadMac(); } }, 300000));

  return { reload, dispose() { timers.forEach(clearInterval); offs.forEach((f) => f()); stopGlobe?.(); } };
}
