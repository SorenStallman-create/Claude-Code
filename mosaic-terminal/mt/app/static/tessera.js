// Tessera heatmap: irregular binary-space-partition tiles, area = weight, colour = day return. Pure SVG, colours from CSS variables.
import { css } from './theme.js';
import { num, pct, esc, deltaPct } from './util.js';
import { reduced } from './motion.js';

let openSym = null, offDoc = null; // the expanded card survives the 60 s refresh redraw
const sparkCache = new Map();

const hx = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const mix = (a, b, t) => { a = hx(a); b = hx(b); return '#' + a.map((v, i) => Math.round(v + (b[i] - v) * t).toString(16).padStart(2, '0')).join(''); };
const area = (p) => { let a = 0; for (let i = 0; i < p.length; i++) { const [x1, y1] = p[i], [x2, y2] = p[(i + 1) % p.length]; a += x1 * y2 - x2 * y1; } return Math.abs(a) / 2; };
const clip = (p, n, d) => {
  const o = [];
  for (let i = 0; i < p.length; i++) {
    const a = p[i], b = p[(i + 1) % p.length], da = n[0] * a[0] + n[1] * a[1] - d, db = n[0] * b[0] + n[1] * b[1] - d;
    if (da <= 0) o.push(a);
    if (da * db < 0) { const t = da / (da - db); o.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]); }
  }
  return o;
};
function makeSplit(rnd) {
  const split = (poly, items) => {
    if (items.length === 1) return [{ poly, it: items[0] }];
    const tot = items.reduce((s, i) => s + i.w, 0), k = Math.max(1, Math.round(items.length / 2)), A = items.slice(0, k), B = items.slice(k), fa = A.reduce((s, i) => s + i.w, 0) / tot;
    const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]), w = Math.max(...xs) - Math.min(...xs), hh = Math.max(...ys) - Math.min(...ys);
    const ang = (w >= hh ? 0 : Math.PI / 2) + (rnd() - 0.5) * 0.3, n = [Math.cos(ang), Math.sin(ang)];
    const pr = poly.map((p) => n[0] * p[0] + n[1] * p[1]);
    let lo = Math.min(...pr), hi = Math.max(...pr);
    const T = area(poly);
    for (let i = 0; i < 40; i++) { const m = (lo + hi) / 2; if (area(clip(poly, n, m)) / T < fa) lo = m; else hi = m; }
    const d = (lo + hi) / 2;
    return split(clip(poly, n, d), A).concat(split(clip(poly, [-n[0], -n[1]], -d), B));
  };
  return split;
}
const d = (p) => 'M' + p.map((a) => a[0].toFixed(1) + ',' + a[1].toFixed(1)).join('L') + 'Z';

const add0 = (parent, tag, attrs = {}) => { const e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (const k in attrs) e.setAttribute(k, attrs[k]); parent.appendChild(e); return e; };

/** items: [{sym, w, c (day %), p (price), held, wt (weight %), lo52, hi52, name}] ; opts: {open(sym), spark(sym) -> Promise<number[]>} */
export function renderTessera(host, items, opts = {}) {
  const W = Math.max(40, Math.round(host.clientWidth)), H = Math.max(40, Math.round(host.clientHeight));
  let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const split = makeSplit(rnd);
  // interleave big and small so neighbours differ in size
  const srt = items.slice().sort((a, b) => b.w - a.w), order = [];
  while (srt.length) { order.push(srt.shift()); if (srt.length) order.push(srt.pop()); }
  const tiles = order.length ? split([[0, 0], [W, 0], [W, H], [0, H]], order) : [];
  const ground = css('bg'), panel = css('panel'), NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg'); svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  // loss tiles get a quiet diagonal hatch on top of the fill: direction is never colour alone
  const defs = add0(svg, 'defs'), pat = add0(defs, 'pattern', { id: 'tess-hatch', width: 6, height: 6, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' });
  add0(pat, 'rect', { width: 6, height: 6, fill: 'none' }); add0(pat, 'line', { x1: 0, y1: 0, x2: 0, y2: 6, stroke: css('bg'), 'stroke-width': 1.6, 'stroke-opacity': 0.28 }); svg.setAttribute('role', 'list'); svg.setAttribute('aria-label', host.getAttribute('aria-label') || 'Day return');
  const add = (parent, tag, attrs, text) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text != null) e.textContent = text; parent.appendChild(e); return e; };
  const tip = document.createElement('div'); tip.className = 'tip'; tip.hidden = true;
  const bbox = new Map(), gs = new Map();
  let lift, liftUse;
  tiles.forEach(({ poly, it }, idx) => {
    const stale = it.stale ? ' STALE' : '';
    const g = add(svg, 'g', { id: 'tl' + idx, class: 'tile', style: `--ti:${Math.min(idx, 40)}`, tabindex: 0, 'aria-haspopup': 'dialog', role: 'listitem', 'aria-label': `${it.sym}${stale} ${it.c == null ? 'no quote' : pct(it.c, 2, { sign: true })}. Enter for details` });
    gs.set(it.sym, g);
    const flat = it.c == null || Math.abs(it.c) < 0.005;
    const [lo, hi] = flat ? [css('tile-none'), css('tile-none')] : it.c >= 0 ? [css('tile-up-lo'), css('tile-up-hi')] : [css('tile-dn-lo'), css('tile-dn-hi')], t = it.c == null ? 0 : Math.min(1, Math.abs(it.c) / 5) ** 0.6;
    const n = Math.max(3, Math.min(14, Math.round(area(poly) / 9000)));
    split(poly, Array.from({ length: n }, () => ({ w: 0.35 + rnd() * 1.3 }))).forEach(({ poly: p }) => {
      const j = (rnd() - 0.5) * 0.22;
      add(g, 'path', { d: d(p), fill: mix(mix(lo, hi, Math.max(0, Math.min(1, 0.15 + 0.85 * t + j))), panel, 0.5), stroke: panel, 'stroke-width': 0.6, 'stroke-linejoin': 'miter' });
    });
    if (!flat && it.c < 0) add(g, 'path', { class: 'hatch', d: d(poly), fill: 'url(#tess-hatch)', stroke: 'none', 'pointer-events': 'none' });
    add(g, 'path', { class: 'edge', d: d(poly), fill: 'none', stroke: ground, 'stroke-width': 2 });
    const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]), bw = Math.max(...xs) - Math.min(...xs), bh = Math.max(...ys) - Math.min(...ys);
    const cx = poly.reduce((s, p) => s + p[0], 0) / poly.length, cy = poly.reduce((s, p) => s + p[1], 0) / poly.length;
    const a = area(poly), big = a > 14000, ew = Math.min(bw, (a / bh) * 1.15), fs = Math.min(big ? 22 : 13, (ew * 0.8) / (it.sym.length * 0.95), bh * 0.6);
    if (fs >= 9.5 && ew > 34 && bh > 22 && a > 1400) { // a label that would need < 9.5px is left off; the tile still has its tooltip
      const dir = it.c == null ? '?' : flat ? '=' : it.c > 0 ? '▲' : '▼';
      const full = bh > (it.stale ? 54 : 44) && ew > 62;
      const lines = [[full ? it.sym : dir + it.sym, fs, 'tsym']];
      if (it.stale) lines.push(['STALE', 10, '']);
      if (full) lines.push([it.c == null ? 'N/A' : flat ? '0.00%' : dir + ' ' + pct(it.c, 2, { sign: true }), big ? 13 : 11, '']);
      if (bh > 70 && big && !it.stale) lines.push([num(it.p, 2), 11, '']);
      const tot = lines.reduce((s, l) => s + l[1] * 1.25, 0); let y = cy - tot / 2;
      lines.forEach(([tx, size, c]) => { y += size * 1.1; add(g, 'text', { x: cx, y, 'text-anchor': 'middle', 'font-size': size, class: c, 'font-family': c ? '' : 'Geist Mono, monospace' }, tx); y += size * 0.15; });
    }
    const show = (e) => {
      tip.innerHTML = `<div class="d">${esc(it.sym)}${stale}${it.held ? ' · held ' + pct(it.wt, 1) : ' · watchlist'}</div><div class="r"><span>Last</span><span>${num(it.p, 2)}</span></div><div class="r"><span>Day</span><span>${deltaPct(it.c)}</span></div>${it.name ? `<div class="d">${esc(it.name)}</div>` : ''}`;
      tip.hidden = false;
      const r = host.getBoundingClientRect(), x = (e.clientX ?? r.left + cx) - r.left, y = (e.clientY ?? r.top + cy) - r.top;
      let left = x + 14; if (left + tip.offsetWidth > W - 4) left = x - tip.offsetWidth - 14;
      tip.style.transform = `translate(${Math.round(Math.max(4, left))}px, ${Math.round(Math.min(Math.max(4, y - 20), H - tip.offsetHeight - 4))}px)`;
    };
    bbox.set(it.sym, { x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys), cx, cy });
    const hoverOn = () => { host.classList.add('hov'); gs.forEach((o) => o.classList.toggle('on', o === g)); liftUse.setAttribute('href', '#tl' + idx); lift.classList.remove('on'); void lift.getBoundingClientRect(); lift.classList.add('on'); };
    const hoverOff = () => { tip.hidden = true; host.classList.remove('hov'); lift.classList.remove('on'); g.classList.remove('on'); };
    g.addEventListener('pointerenter', hoverOn); g.addEventListener('pointermove', show); g.addEventListener('pointerleave', hoverOff);
    g.addEventListener('focus', () => { hoverOn(); show({}); }); g.addEventListener('blur', hoverOff);
    g.addEventListener('click', () => toggle(it)); g.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(it); } else if (e.key === 'Escape' && card) { e.stopPropagation(); close(true); } });
  });
  lift = add(svg, 'g', { class: 'lift', 'pointer-events': 'none', 'aria-hidden': 'true' }); liftUse = add(lift, 'use', {});
  if (!host.dataset.drawn && !reduced()) svg.classList.add('first');
  host.dataset.drawn = '1';
  host.replaceChildren(svg, tip);

  /* ---- inline mini card: click or Enter on a tile; Esc / outside click closes; "Open chart" goes on ---- */
  let card = null;
  const close = (refocus) => { const s = openSym; openSym = null; card?.remove(); card = null; if (refocus && s) gs.get(s)?.focus({ preventScroll: true }); };
  const toggle = (it) => { if (openSym === it.sym) close(true); else show1(it, true); };
  function show1(it, animate) {
    card?.remove(); openSym = it.sym;
    const stale = it.stale ? ' STALE' : '';
    const b = bbox.get(it.sym), cw = 264, ch = 168;
    const range = it.lo52 != null && it.hi52 != null && it.hi52 > it.lo52 ? Math.max(0, Math.min(1, (it.p - it.lo52) / (it.hi52 - it.lo52))) : null;
    const fromHigh = it.hi52 ? (it.p / it.hi52 - 1) * 100 : null;
    card = document.createElement('div'); card.className = 'mini glass' + (animate && !reduced() ? ' pop-in' : ''); card.setAttribute('role', 'dialog'); card.setAttribute('aria-label', it.sym + ' summary');
    card.innerHTML = `<div class="mh"><b>${esc(it.sym)}${stale}</b><span class="mn">${esc(it.name || (it.held ? 'held' : 'watchlist'))}</span><button type="button" class="x" aria-label="Close">\u00d7</button></div>
      <div class="mr"><span class="mp">${num(it.p, 2)}</span><span class="md">${it.c == null ? '<span class="flat">no quote</span>' : deltaPct(it.c, 2) + ' <span class="dim">day</span>'}</span></div>
      <svg class="spark" viewBox="0 0 200 36" preserveAspectRatio="none" aria-hidden="true"><path pathLength="1"/></svg>
      <div class="m52"><div class="trk"><i style="left:${range == null ? 0 : (range * 100).toFixed(1)}%" ${range == null ? 'hidden' : ''}></i></div><div class="mt"><span>52w ${num(it.lo52, 2)}</span><span>${fromHigh == null ? '' : deltaPct(fromHigh, 1) + ' from high'}</span><span>${num(it.hi52, 2)}</span></div></div>
      <div class="mf"><span>${it.held ? 'Held <b>' + pct(it.wt, 1) + '</b> of portfolio' : 'On watchlist'}</span><button type="button" class="btn sm primary" data-open>Open chart</button></div>`;
    host.appendChild(card);
    let left = b.x1 + 8; if (left + cw > W) left = b.x0 - 8 - cw; if (left < 0) left = Math.max(0, Math.min(W - cw, b.cx - cw / 2));
    const top = Math.max(0, Math.min(H - ch, b.cy - ch / 2));
    card.style.left = Math.round(left) + 'px'; card.style.top = Math.round(top) + 'px'; card.style.transformOrigin = `${Math.round(b.cx - left)}px ${Math.round(b.cy - top)}px`;
    card.querySelector('.x').onclick = () => close(true);
    const op = card.querySelector('[data-open]'); op.onclick = () => opts.open?.(it.sym);
    card.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(true); } });
    if (animate) op.focus({ preventScroll: true });
    const draw = (cl) => {
      if (!card || openSym !== it.sym || !cl || cl.length < 3) return;
      const lo = Math.min(...cl), hi = Math.max(...cl), sp = hi - lo || 1;
      card.querySelector('.spark path').setAttribute('d', 'M' + cl.map((v, i) => ((i / (cl.length - 1)) * 200).toFixed(1) + ',' + (34 - ((v - lo) / sp) * 32).toFixed(1)).join('L'));
      card.querySelector('.spark').classList.add('go');
    };
    if (sparkCache.has(it.sym)) draw(sparkCache.get(it.sym));
    else opts.spark?.(it.sym).then((cl) => { sparkCache.set(it.sym, cl); draw(cl); }).catch(() => {});
  }
  if (offDoc) document.removeEventListener('pointerdown', offDoc);
  offDoc = (e) => { if (!host.isConnected) { document.removeEventListener('pointerdown', offDoc); return; } if (card && !card.contains(e.target) && !e.target.closest?.('.tile')) close(false); };
  document.addEventListener('pointerdown', offDoc);
  if (openSym) { const it = items.find((x) => x.sym === openSym); if (it && bbox.has(openSym)) show1(it, false); else openSym = null; }
}
