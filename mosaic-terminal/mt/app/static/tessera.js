// Tessera heatmap: irregular binary-space-partition tiles, area = weight, colour = day return. Pure SVG, colours from CSS variables.
import { css } from './theme.js';
import { num, pct, esc } from './util.js';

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

/** items: [{sym, w, c (day %), p (price), held, wt (weight %)}] ; opts: {open(sym), tip(el)} */
export function renderTessera(host, items, opts = {}) {
  const W = Math.max(40, Math.round(host.clientWidth)), H = Math.max(40, Math.round(host.clientHeight));
  let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const split = makeSplit(rnd);
  // interleave big and small so neighbours differ in size
  const srt = items.slice().sort((a, b) => b.w - a.w), order = [];
  while (srt.length) { order.push(srt.shift()); if (srt.length) order.push(srt.pop()); }
  const tiles = order.length ? split([[0, 0], [W, 0], [W, H], [0, H]], order) : [];
  const ground = css('bg'), panel = css('panel'), NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg'); svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.setAttribute('role', 'list'); svg.setAttribute('aria-label', 'Day return by holding and watchlist symbol; tile area is portfolio weight, watchlist tiles equal');
  const add = (parent, tag, attrs, text) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text != null) e.textContent = text; parent.appendChild(e); return e; };
  const tip = document.createElement('div'); tip.className = 'tip'; tip.hidden = true;
  tiles.forEach(({ poly, it }) => {
    const g = add(svg, 'g', { class: 'tile', tabindex: 0, role: 'listitem', 'aria-label': `${it.sym} ${it.c == null ? 'no quote' : pct(it.c, 2, { sign: true })}. Open chart` });
    const [lo, hi] = it.c == null ? [css('tile-none'), css('tile-none')] : it.c >= 0 ? [css('tile-up-lo'), css('tile-up-hi')] : [css('tile-dn-lo'), css('tile-dn-hi')], t = it.c == null ? 0 : Math.min(1, Math.abs(it.c) / 5) ** 0.6;
    const n = Math.max(3, Math.min(14, Math.round(area(poly) / 9000)));
    split(poly, Array.from({ length: n }, () => ({ w: 0.35 + rnd() * 1.3 }))).forEach(({ poly: p }) => {
      const j = (rnd() - 0.5) * 0.34;
      add(g, 'path', { d: d(p), fill: mix(lo, hi, Math.max(0, Math.min(1, 0.15 + 0.85 * t + j))), stroke: ground, 'stroke-width': 1.6, 'stroke-linejoin': 'miter' });
    });
    add(g, 'path', { class: 'edge', d: d(poly), fill: 'none', stroke: ground, 'stroke-width': 5 });
    const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]), bw = Math.max(...xs) - Math.min(...xs), bh = Math.max(...ys) - Math.min(...ys);
    const cx = poly.reduce((s, p) => s + p[0], 0) / poly.length, cy = poly.reduce((s, p) => s + p[1], 0) / poly.length;
    const a = area(poly), big = a > 14000, ew = Math.min(bw, (a / bh) * 1.15), fs = Math.max(10, Math.min(big ? 24 : 14, (ew * 0.85) / (it.sym.length * 0.85)));
    if (ew > 40 && bh > 28) {
      const lines = [[it.sym, fs, 'tsym'], ...(bh > 44 && ew > 62 ? [[it.c == null ? '—' : (it.c >= 0 ? '▲ +' : '▼ −') + Math.abs(it.c).toFixed(2) + '%', big ? 13 : 11, '']] : []), ...(bh > 70 && big ? [[num(it.p, 2), 11, '']] : [])];
      const tot = lines.reduce((s, l) => s + l[1] * 1.25, 0); let y = cy - tot / 2;
      lines.forEach(([tx, size, c]) => { y += size * 1.1; add(g, 'text', { x: cx, y, 'text-anchor': 'middle', 'font-size': size, class: c, 'font-family': c ? '' : 'Geist Mono, monospace' }, tx); y += size * 0.15; });
    }
    const show = (e) => {
      tip.innerHTML = `<div class="d">${esc(it.sym)}${it.held ? ' · held ' + num(it.wt, 1) + '%' : ' · watchlist'}</div><div class="r"><span>Last</span><span>${num(it.p, 2)}</span></div><div class="r"><span>Day</span><span>${it.c == null ? '—' : pct(it.c, 2, { sign: true })}</span></div>${it.name ? `<div class="d">${esc(it.name)}</div>` : ''}`;
      tip.hidden = false;
      const r = host.getBoundingClientRect(), x = (e.clientX ?? r.left + cx) - r.left, y = (e.clientY ?? r.top + cy) - r.top;
      let left = x + 14; if (left + tip.offsetWidth > W - 4) left = x - tip.offsetWidth - 14;
      tip.style.transform = `translate(${Math.round(Math.max(4, left))}px, ${Math.round(Math.min(Math.max(4, y - 20), H - tip.offsetHeight - 4))}px)`;
    };
    g.addEventListener('pointermove', show); g.addEventListener('focus', () => show({})); g.addEventListener('pointerleave', () => (tip.hidden = true)); g.addEventListener('blur', () => (tip.hidden = true));
    g.addEventListener('click', () => opts.open?.(it.sym)); g.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); opts.open?.(it.sym); } });
  });
  host.replaceChildren(svg, tip);
}
