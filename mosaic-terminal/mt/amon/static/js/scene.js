// The view from the tower. Every line is data: the near ridge is this person's money, the pale one behind it is the
// same money in the S&P 500, and each beacon stands on the ridge at the day it happened. Past today there is only fog.
import { esc, day, month, still, signed, usd } from './core.js';
import { daysBetween, addDays } from './math.js';

const FLAME = 'M0 -9C1 -5.6 5 -4 5 0.6A5 5 0 0 1 -5 0.6C-5 -1.6 -3.8 -2.8 -3 -4.4C-2.2 -3.4 -1.8 -3 -1.4 -2.4C-1.6 -5 -1.2 -7 0 -9Z';
export const flame = (cls = '') => `<svg class="flame ${cls}" viewBox="-8 -11 16 18" width="16" height="18" aria-hidden="true"><path d="${FLAME}"/></svg>`;
/** The hill before there is anything to watch. */
export const bare = (W, H) => `<svg class="scene" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" aria-hidden="true"><path class="far" d="M0 ${H * 0.72}C${W * 0.2} ${H * 0.6} ${W * 0.34} ${H * 0.86} ${W * 0.52} ${H * 0.66}S${W * 0.86} ${H * 0.5} ${W} ${H * 0.62}V${H}H0Z"/><path class="near" d="M0 ${H * 0.94}C${W * 0.3} ${H * 0.98} ${W * 0.5} ${H * 0.74} ${W * 0.74} ${H * 0.62}S${W * 0.92} ${H * 0.8} ${W} ${H * 0.84}V${H}H0Z"/><path class="crest" d="M0 ${H * 0.94}C${W * 0.3} ${H * 0.98} ${W * 0.5} ${H * 0.74} ${W * 0.74} ${H * 0.62}S${W * 0.92} ${H * 0.8} ${W} ${H * 0.84}"/><path class="tower" d="${TOWER}" transform="translate(${W * 0.745} ${H * 0.625}) scale(2)"/></svg>`;
export const ring = () => '<svg class="flame ring" viewBox="-8 -11 16 18" width="16" height="18" aria-hidden="true"><circle cy="-1" r="4.2"/></svg>';
// A ring of broken stones on a hill: where the watcher stands.
const TOWER = 'M-17 1L-16 -9L-12.500 -11L-11 1ZM-9.500 1L-9.500 -16L-6 -18.500L-4 -15L-3.500 1ZM-2 1L-2 -12L1.500 -13L2.500 1ZM4 1L4.500 -20L8 -17.500L10 -18L10 1ZM11.500 1L12 -7L15 -8.500L17 1Z';
let ruler;
function widthOf(text, font) { ruler ??= document.createElement('canvas').getContext('2d'); ruler.font = font; return ruler.measureText(text).width; }

/**
 * @param el     container; its width is used
 * @param o.ridge {dates, own, market|null, value|null}
 * @param o.marks [{date, level, name, text, key}]   o.ahead [{date, name, text}]
 * @param o.clear {w, h}: the headline's box, kept free of labels
 */
export function draw(el, o) {
  const W = el.clientWidth, H = o.height, g = o.gutter, small = W < 720, R = o.ridge, n = R.dates.length;
  const today = R.dates[n - 1], first = R.dates[0], aheadDays = o.ahead ? (small ? 24 : 62) : 0;
  const span = daysBetween(first, today) + aheadDays, L = g, right = W - g;
  const X = (d) => L + (right - L) * daysBetween(first, d) / span;
  const all = R.market ? [...R.own, ...R.market] : R.own, lo = Math.min(...all), hi = Math.max(...all);
  const top = H * (o.top ?? 0.56), base = H - 42, Y = (v) => base - (base - top) * (hi === lo ? 0.5 : (v - lo) / (hi - lo));
  const xs = R.dates.map(X), ys = R.own.map(Y), xt = xs[n - 1], yt = ys[n - 1];
  const line = (yy) => yy.map((y, i) => (i ? 'L' : 'M') + xs[i].toFixed(1) + ' ' + y.toFixed(1)).join('');
  const near = line(ys), far = R.market ? line(R.market.map(Y)) : '';
  const lead = (d, y0, y1) => `M0 ${y0.toFixed(1)}L${d.slice(1)}${aheadDays ? '' : `L${W} ${y1.toFixed(1)}`}`, edge = aheadDays ? xt : W;

  // Hachures, as on old hill maps: strokes run down the falling slopes, longer where the fall was steeper.
  let hatch = '';
  for (let x = xs[0] + 3, i = 1; x < xt - 2; x += small ? 4 : 5) {
    while (i < n - 1 && xs[i] < x) i++;
    const t = (x - xs[i - 1]) / Math.max(1e-6, xs[i] - xs[i - 1]), y = ys[i - 1] + (ys[i] - ys[i - 1]) * t;
    const a = Math.max(0, i - 3), b = Math.min(n - 1, i + 2), slope = (ys[b] - ys[a]) / Math.max(1, xs[b] - xs[a]);
    if (slope > 0.12) { const len = Math.min(46, 9 + slope * 30); if (y + 4 + len < H - 34) hatch += `M${x.toFixed(1)} ${(y + 3).toFixed(1)}l${(len * 0.16).toFixed(1)} ${len.toFixed(1)}`; }
  }

  // Labels hang to the right of their pole, or to the left near the edge. A label must sit above every pole that passes
  // under it, so no pole ever crosses a label; when that can't be done the least important label is left out.
  const ROW = small ? 34 : 38, peak = Math.min(...ys), floor = Math.min(top, peak) - 18, most = small ? 3 : 6;
  const F1 = '650 13.5px "Encode Sans"', F2 = '450 12.5px "Encode Sans"';
  const cand = [...(o.marks || []).map((m) => ({ ...m, x: X(m.date), foot: ys[Math.max(0, R.dates.findLastIndex((d) => d <= m.date))] })),
    ...(o.ahead || []).filter((m) => daysBetween(today, m.date) <= aheadDays - 2).map((m) => ({ ...m, x: X(m.date), foot: base + 4, soon: true, level: m.level ?? 1.5 }))]
    .filter((m) => m.x >= L - 1).map((m) => ({ ...m, w: Math.max(widthOf(m.name, F1), widthOf(m.text, F2)) + 20 }));
  const solve = (set) => {
    const s = [...set].sort((a, b) => b.x - a.x);
    for (const m of s) { m.left = m.x + m.w > W - 6; m.a = m.left ? m.x - m.w : m.x - 9; m.b = m.left ? m.x + 9 : m.x + m.w; m.row = 0; }
    let moved = true;
    for (let pass = 0; moved && pass < 30; pass++) {
      moved = false;
      for (const m of s) for (const k of s) {
        if (k === m || m.row > k.row) continue;
        const under = k.x > m.a - 3 && k.x < m.b + 3 && Math.abs(k.x - m.x) > 0.5, touching = m.row === k.row && k.a < m.b + 8 && k.b > m.a - 8;
        if (under || touching && (m.x < k.x || m.x === k.x && s.indexOf(m) > s.indexOf(k))) { m.row = k.row + 1; moved = true; }
      }
    }
    if (moved) return null;
    for (const m of s) { m.y = floor - m.row * ROW; if (m.y < 34 + (o.head ?? 0) || (m.a < (o.clear?.w ?? 0) && m.y - 16 < (o.clear?.h ?? 0))) return null; }
    return s;
  };
  let placed = [];
  const put = (rows, room) => { let left = room; for (const m of rows) { if (left <= 0) break; const s = solve([...placed, m]); if (s) { placed = s; left--; } else if (placed.length) solve(placed); } };
  put(cand.filter((m) => !m.cold && !m.soon).sort((a, b) => b.level - a.level || (a.date < b.date ? 1 : -1)), most);     // lit ones first, so the drawing agrees with the sentence
  put(cand.filter((m) => m.soon).sort((a, b) => (a.date < b.date ? -1 : 1)), small ? 1 : 3);
  put(cand.filter((m) => m.cold).sort((a, b) => b.level - a.level || (a.date < b.date ? 1 : -1)), Math.max(0, most - placed.filter((m) => !m.soon).length));

  const months = [];
  for (let d = first.slice(0, 8) + '01'; d <= addDays(today, aheadDays); ) { if (d > first) months.push(d); const [y, m] = d.split('-').map(Number); d = m === 12 ? `${y + 1}-01-01` : `${y}-${String(m + 1).padStart(2, '0')}-01`; }
  const step = Math.ceil(months.length * (span > 480 ? 84 : 58) / (right - L)), keep = months.filter((d, i) => i % step === 0 && X(d) < right - 20 && Math.abs(X(d) - xt) > (o.end ? 150 : 44));
  const stepV = [0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5].find((s) => (hi - lo) / s <= 4.2) || 10, ticks = [];
  for (let k = Math.ceil((lo - 1) / stepV); 1 + k * stepV <= hi + 1e-9; k++) ticks.push(k * stepV);
  const move = !still() && o.animate, T = (x) => `style="--t:${Math.round(150 + 800 * (x - L) / (right - L))}ms"`;

  el.innerHTML = `<svg class="scene${move ? ' enter' : ''}" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="slider" tabindex="0" aria-label="${esc(o.label)} Left and right arrows read each day." aria-valuemin="1" aria-valuemax="${n}" aria-valuenow="${n}" aria-valuetext="${esc(day(today, true))}">
    <defs><linearGradient id="fog" x1="0" x2="1" y1="0" y2="0"><stop offset="0" stop-color="var(--ground)"/><stop offset="1" stop-color="var(--ground)" stop-opacity="0"/></linearGradient>
      <radialGradient id="glow"><stop offset="0" stop-color="var(--beacon)" stop-opacity=".55"/><stop offset="1" stop-color="var(--beacon)" stop-opacity="0"/></radialGradient>
      <clipPath id="sweep"><rect class="sweep" x="0" y="0" width="${W}" height="${H}"/></clipPath></defs>
    <g clip-path="url(#sweep)">
      ${far ? `<path class="far" d="${lead(far, Y(R.market[0]), Y(R.market[n - 1]))}L${edge} ${H}L0 ${H}Z"/>` : ''}
      <path class="near" d="${lead(near, ys[0], yt)}L${edge} ${H}L0 ${H}Z"/>
      ${aheadDays ? `<path d="M${xt - 0.5} ${yt}L${W} ${Math.min(base, yt + 30)}L${W} ${H}L${xt - 0.5} ${H}Z" fill="url(#fog)"/><rect x="${xt - 0.5}" y="${H - 34}" width="${W - xt + 1}" height="34" fill="var(--ground)"/>` : ''}
      <path class="hatch" d="${hatch}"/>${far ? `<path class="behind" d="${far}"/>` : ''}<path class="crest" d="${lead(near, ys[0], yt)}"/></g>
    <g class="ticks">${ticks.map((t) => `<g transform="translate(${W - 12} ${Y(1 + t).toFixed(1)})"><path d="M0 0h12"/><text x="-5" text-anchor="end" dy="4">${Math.abs(t) < 1e-9 ? '0%' : signed(t * 100, 0) + '%'}</text></g>`).join('')}</g>
    <g class="months">${keep.map((d) => `<text x="${X(d).toFixed(1)}" y="${H - 11}">${span > 480 ? month(d).slice(0, 3) + ' ' + d.slice(0, 4) : month(d)}</text>`).join('')}<text class="now" x="${xt.toFixed(1)}" y="${H - 11}" text-anchor="${aheadDays ? 'middle' : 'end'}">${o.end || day(today)}</text></g>
    ${o.tower === false ? '' : `<path class="tower" ${T(xt)} d="${TOWER}" transform="translate(${xt.toFixed(1)} ${(yt + 1).toFixed(1)}) scale(${small ? 0.85 : 1.25})"/>`}
    ${placed.map((m) => { const s = m.left ? -1 : 1, tag = m.key ? 'a' : 'g';
      return `<${tag} class="mark ${m.soon ? 'soon' : 'l' + m.level}${m.cold ? ' cold' : ''}" ${m.key ? `href="${esc(m.key)}" aria-label="${esc(`${m.name}, ${m.text}, ${day(m.date)}`)}"` : ''} ${T(m.x)}><path class="pole" d="M${m.x.toFixed(1)} ${m.foot.toFixed(1)}V${(m.y - 2).toFixed(1)}"/>
        ${m.level === 3 ? `${m.cold ? '' : `<circle class="halo" cx="${m.x}" cy="${m.y - 8}" r="26" fill="url(#glow)"/>`}<path class="fire" d="${FLAME}" transform="translate(${m.x} ${m.y - 7}) scale(1.25)"/>` : `<circle class="bead" cx="${m.x}" cy="${m.y - 6}" r="${m.soon ? 3 : 4}"/>`}
        <rect class="hit" x="${(m.left ? m.x - m.w : m.x - 8).toFixed(1)}" y="${m.y - 22}" width="${m.w + 8}" height="${ROW - 2}"/>
        <text class="who" x="${m.x + s * 12}" y="${m.y - 6}" ${m.left ? 'text-anchor="end"' : ''}>${esc(m.name)}</text><text class="what" x="${m.x + s * 12}" y="${m.y + 9}" ${m.left ? 'text-anchor="end"' : ''}>${esc(m.text)}</text></${tag}>`; }).join('')}
    <g class="probe" visibility="hidden"><path/><circle class="p-far" r="3.500"/><circle class="p-near" r="4.500"/></g></svg><output class="reading" hidden></output>`;

  const svg = el.firstElementChild, probe = svg.querySelector('.probe'), out = el.querySelector('.reading');
  let at = n - 1;
  const show = (i) => {
    at = Math.max(0, Math.min(n - 1, i));
    const x = xs[at], y = ys[at];
    probe.setAttribute('visibility', 'visible'); probe.children[0].setAttribute('d', `M${x} ${Math.min(y, far ? Y(R.market[at]) : y) - 14}V${H - 34}`);
    probe.children[2].setAttribute('cx', x); probe.children[2].setAttribute('cy', y);
    if (far) { probe.children[1].setAttribute('cx', x); probe.children[1].setAttribute('cy', Y(R.market[at])); } else probe.children[1].setAttribute('r', 0);
    const words = o.read ? o.read(at) : `${day(R.dates[at], true)}${R.value ? ' · ' + usd(R.value[at]) : ''} · ${o.nearName} ${signed((R.own[at] - 1) * 100)}%${far ? ` · ${o.farName} ${signed((R.market[at] - 1) * 100)}%` : ''}`;
    out.hidden = false; out.textContent = words; svg.setAttribute('aria-valuenow', at + 1); svg.setAttribute('aria-valuetext', words);
    const w = out.offsetWidth; out.style.left = Math.max(8, Math.min(W - w - 8, x - w / 2)) + 'px'; out.style.top = H - 30 + 'px';
  };
  const hide = () => { probe.setAttribute('visibility', 'hidden'); out.hidden = true; };
  svg.addEventListener('pointermove', (e) => { const px = e.clientX - svg.getBoundingClientRect().left; if (px > xt + 12) return hide(); let i = 0, d = 1e9; xs.forEach((x, k) => { const q = Math.abs(x - px); if (q < d) { d = q; i = k; } }); show(i); });
  svg.addEventListener('pointerleave', hide); svg.addEventListener('blur', hide);
  svg.addEventListener('keydown', (e) => { const k = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: n - 1, PageUp: at - 21, PageDown: at + 21 }[e.key]; if (k === undefined || e.target !== svg) return; e.preventDefault(); show(k); });
}
