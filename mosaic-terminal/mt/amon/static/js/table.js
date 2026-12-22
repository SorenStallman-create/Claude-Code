// The orientation table. At a mountain lookout, an engraved disc names every peak in its true direction and distance.
// This one stands at a supplier's home. Every projection used here keeps bearings from the centre true, so each line to a
// company that relies on it is straight. It opens as a globe and unrolls flat: one formula, r = sin(n c), from n = 1 to 0.
import { esc, still, share, num } from './core.js';
const RAD = Math.PI / 180, EARTH = 6371;

export function bearing([la0, lo0], [la, lo]) {
  const a = la0 * RAD, b = la * RAD, d = (lo - lo0) * RAD;
  const c = Math.acos(Math.max(-1, Math.min(1, Math.sin(a) * Math.sin(b) + Math.cos(a) * Math.cos(b) * Math.cos(d))));
  return { c, az: Math.atan2(Math.sin(d) * Math.cos(b), Math.cos(a) * Math.sin(b) - Math.sin(a) * Math.cos(b) * Math.cos(d)), km: c * EARTH };
}
function dense(flat) {
  const out = [];
  for (let i = 0; i < flat.length; i += 2) {
    const x = flat[i], y = flat[i + 1], j = (i + 2) % flat.length, dx = ((flat[j] - x + 540) % 360) - 180, dy = flat[j + 1] - y, k = Math.min(60, Math.max(1, Math.ceil(Math.hypot(dx, dy) / 2)));
    for (let t = 0; t < k; t++) out.push([y + dy * t / k, x + dx * t / k]);
  }
  return out;
}
const inside = (ring, la, lo) => { let r = false; for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) { const [y, x] = ring[i], [v, u] = ring[j]; if ((y > la) !== (v > la) && lo < (u - x) * (la - y) / (v - y) + x) r = !r; } return r; };

export function table(el, land) {
  const rings = land.rings.map(dense);
  el.innerHTML = '<canvas aria-hidden="true"></canvas><div class="rim" aria-hidden="true"></div>';
  const canvas = el.firstElementChild, rim = el.lastElementChild, ctx = canvas.getContext('2d');
  let now = null, raf = 0, fresh = true, last = null;

  function paint(centre, n, spokes, lit) {
    const W = el.clientWidth, H = el.clientHeight, dpr = Math.min(2, devicePixelRatio || 1);
    if (!W || !H) return;
    if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) { canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr); }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    const css = getComputedStyle(el), v = (k) => css.getPropertyValue(k).trim();
    const wide = W > 640, Rr = Math.min(H / 2 - 26, W / 2 - (wide ? 150 : 22)), cx = W / 2, cy = H / 2;
    const cMax = Math.min(Math.PI, Math.PI / (2 * n)), k = Rr / Math.sin(n * cMax), P = (c, az) => { const r = k * Math.sin(n * Math.min(c, cMax)); return [cx + r * Math.sin(az), cy - r * Math.cos(az)]; };
    ctx.beginPath(); ctx.arc(cx, cy, Rr, 0, 7); ctx.fillStyle = v('--sea'); ctx.fill();
    ctx.save(); ctx.clip(); ctx.fillStyle = v('--land'); ctx.strokeStyle = v('--coast'); ctx.lineWidth = 0.8;
    for (const g of rings) {
      ctx.beginPath(); let turn = 0, prev = null, seen = false;
      for (const p of g) { const b = bearing(centre, p), q = P(b.c, b.az); if (b.c < cMax) seen = true; if (prev != null) { let d = b.az - prev; if (d > Math.PI) d -= 2 * Math.PI; if (d < -Math.PI) d += 2 * Math.PI; turn += d; ctx.lineTo(q[0], q[1]); } else ctx.moveTo(q[0], q[1]); prev = b.az; }
      if (!seen) continue;
      ctx.closePath();
      // A land mass around the far side of the world wraps the rim; fill between its coast and the rim.
      if (Math.abs(turn) > 5 && !inside(g, centre[0], centre[1])) { ctx.moveTo(cx + Rr + 1, cy); ctx.arc(cx, cy, Rr + 1, 0, 7); }
      ctx.fill('evenodd'); ctx.stroke();
    }
    ctx.strokeStyle = v('--engrave'); ctx.lineWidth = 1; ctx.setLineDash([1, 4]);
    for (const km of [5000, 10000, 15000]) { const c = km / EARTH; if (c < cMax) { ctx.beginPath(); ctx.arc(cx, cy, k * Math.sin(n * c), 0, 7); ctx.stroke(); } }
    ctx.setLineDash([]); ctx.restore();
    ctx.strokeStyle = v('--ink'); ctx.lineWidth = 1.4; ctx.beginPath(); ctx.arc(cx, cy, Rr, 0, 7); ctx.stroke();
    ctx.lineWidth = 1; ctx.beginPath();
    for (let a = 0; a < 360; a += 5) { const l = a % 90 === 0 ? 11 : a % 15 === 0 ? 7 : 4, s = Math.sin(a * RAD), c = Math.cos(a * RAD); ctx.moveTo(cx + s * Rr, cy - c * Rr); ctx.lineTo(cx + s * (Rr + l), cy - c * (Rr + l)); }
    ctx.stroke();
    ctx.fillStyle = v('--ink-2'); ctx.font = '600 11.5px "Encode Sans"'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    for (const [t, a] of [['N', 0], ['E', 90], ['S', 180], ['W', 270]]) ctx.fillText(t, cx + Math.sin(a * RAD) * (Rr + 19), cy - Math.cos(a * RAD) * (Rr + 19));
    if (n < 0.1 && wide) { ctx.font = '500 10.5px "Encode Sans"'; for (const km of [5000, 10000, 15000]) ctx.fillText(num(km) + ' km', cx, cy + k * Math.sin(n * km / EARTH) - 7); }

    const ends = spokes.map((s) => { const b = bearing(centre, s.at), [x, y] = P(b.c, b.az); return { ...s, ...b, x, y }; });
    ctx.lineCap = 'round';
    for (const e of ends) {
      const x = cx + (e.x - cx) * lit, y = cy + (e.y - cy) * lit;
      ctx.strokeStyle = v('--up'); ctx.globalAlpha = 0.85; ctx.lineWidth = Math.max(1.2, Math.min(9, e.weight * 60)); ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(x, y); ctx.stroke(); ctx.globalAlpha = 1;
      if (lit > 0.98) { ctx.fillStyle = v('--ground'); ctx.strokeStyle = v('--ink'); ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(e.x, e.y, 4, 0, 7); ctx.fill(); ctx.stroke(); }
    }
    ctx.fillStyle = v('--beacon'); ctx.strokeStyle = v('--ink'); ctx.lineWidth = 1.6; ctx.beginPath(); ctx.arc(cx, cy, 7, 0, 7); ctx.fill(); ctx.stroke();

    // Names sit outside the disc in two columns, never on top of each other.
    if (lit < 1 || !wide) { rim.innerHTML = ''; return; }
    let html = '';
    ctx.strokeStyle = v('--ink-2'); ctx.lineWidth = 0.9;
    for (const side of [-1, 1]) {
      const col = ends.filter((e) => (e.x < cx ? -1 : 1) === side).sort((a, b) => a.y - b.y).slice(0, 11), gap = 38;
      let y = -1e9; for (const e of col) { e.ly = Math.max(e.y, y + gap); y = e.ly; }
      const over = col.length ? Math.max(0, col.at(-1).ly - (H - 24)) : 0; let cap = H - 24;
      if (over) for (let i = col.length - 1; i >= 0; i--) { col[i].ly = Math.min(col[i].ly, cap); cap = col[i].ly - gap; }
      const lx = cx + side * (Rr + 34);
      for (const e of col) {
        ctx.beginPath(); ctx.moveTo(e.x + side * 5, e.y); ctx.lineTo(cx + side * (Rr + 14), e.ly); ctx.lineTo(lx - side * 4, e.ly); ctx.stroke();
        html += `<p class="${side < 0 ? 'w' : 'e'}" style="${side < 0 ? `right:${W - lx}px` : `left:${lx}px`};top:${e.ly}px"><b>${esc(e.name)}</b><span>${share(e.weight)}, ${num(Math.round(e.km / 100) * 100)} km</span></p>`;
      }
    }
    rim.innerHTML = html;
  }

  function show(centre, spokes) {
    cancelAnimationFrame(raf); last = [centre, spokes];
    const from = now?.centre || [centre[0] * 0.3, centre[1] - 70], flat = 0.02;
    if (still() || !el.clientWidth) { now = { centre, n: flat }; paint(centre, flat, spokes, 1); fresh = false; return; }
    const t0 = performance.now(), D = fresh ? 1500 : 1000, wasFresh = fresh; fresh = false; rim.innerHTML = '';
    const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2), turn = ((centre[1] - from[1] + 540) % 360) - 180;
    const step = (t) => {
      const p = Math.min(1, (t - t0) / D), go = ease(Math.min(1, p / 0.62)), un = ease(Math.max(0, Math.min(1, (p - 0.28) / 0.5))), lit = Math.max(0, (p - 0.8) / 0.2);
      const c = [from[0] + (centre[0] - from[0]) * go, from[1] + turn * go], n = wasFresh ? 1 + (flat - 1) * un : flat + 0.5 * Math.sin(Math.PI * Math.min(1, p / 0.8));
      now = { centre: c, n }; paint(c, n, lit > 0 ? spokes : [], p === 1 ? 1 : Math.min(0.99, ease(lit)));
      if (p < 1) raf = requestAnimationFrame(step); else now = { centre, n: flat };
    };
    raf = requestAnimationFrame(step);
  }
  const redraw = () => { if (last) { cancelAnimationFrame(raf); now = { centre: last[0], n: 0.02 }; paint(last[0], 0.02, last[1], 1); } };
  const ro = new ResizeObserver(redraw); ro.observe(el);
  return { show, redraw, stop() { cancelAnimationFrame(raf); ro.disconnect(); } };
}
