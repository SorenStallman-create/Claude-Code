// Canvas chart renderer: crisp at any DPR, 1.5px lines, faint grid, crosshair + glass tooltip, last-price tag.
import { MINUS } from './util.js';
import { css, rgba, onTheme } from './theme.js';

const COL = { get grid() { return rgba('text', 0.08); }, get text() { return css('muted'); }, get strong() { return rgba('text', 0.3); }, get bg() { return css('bg'); }, get ink() { return css('text'); }, get raised() { return css('raised'); } };
/** Colour token: '@name' or '@name/alpha' resolves from the active theme at draw time; anything else passes through. */
export const col = (c) => { if (typeof c !== 'string' || c[0] !== '@') return c; const [n, a] = c.slice(1).split('/'); return a == null ? css(n) : rgba(n, a); };
const MONO = '11px "Geist Mono", ui-monospace, monospace';
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const registry = new Set();
const groups = new Map(); // group name -> Set<Chart>

export function niceTicks(lo, hi, n = 5) {
  const span = hi - lo;
  if (!(span > 0)) return [lo];
  const raw = span / n, p = 10 ** Math.floor(Math.log10(raw)), f = raw / p;
  const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p, out = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) out.push(+v.toPrecision(12));
  return out;
}
function logTicks(lo, hi) {
  for (const set of [[1, 2, 5], [1, 1.5, 2, 3, 5, 7]]) {
    const out = [];
    for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e++)
      for (const m of set) { const v = m * 10 ** e; if (v >= lo && v <= hi) out.push(v); }
    if (out.length >= 3) return out;
  }
  return [lo, hi];
}
function timeTicks(x0, x1, maxN) {
  const days = (x1 - x0) / 864e5, out = [];
  if (days <= 120) {
    const step = days <= 40 ? 7 : 14, d = new Date(x0);
    d.setUTCHours(0, 0, 0, 0);
    d.setUTCDate(d.getUTCDate() + ((8 - d.getUTCDay()) % 7));
    for (; +d <= x1; d.setUTCDate(d.getUTCDate() + step)) out.push({ x: +d, label: MON[d.getUTCMonth()] + ' ' + d.getUTCDate() });
    return out;
  }
  const yrs = days / 365.25;
  const stepM = yrs > maxN ? 12 * Math.ceil(yrs / maxN) : [1, 2, 3, 6, 12].find((s) => days / 30.44 / s <= maxN) || 12;
  const s = new Date(x0);
  let y = s.getUTCFullYear(), m = s.getUTCMonth();
  if (stepM >= 12) { y = Math.ceil(y / (stepM / 12)) * (stepM / 12); m = 0; } else m = Math.ceil(m / stepM) * stepM;
  for (let k = 0; k < 400; k++) {
    const t = Date.UTC(y, m, 1);
    if (t > x1) break;
    if (t >= x0) out.push({ x: t, label: stepM >= 12 || m === 0 ? String(y) : MON[m] + " '" + String(y).slice(2) });
    m += stepM; while (m >= 12) { m -= 12; y++; }
  }
  return out;
}

export class Chart {
  /**
   * opts: {logY, yDomain, yFmt, xKind:'time'|'num', xFmt(x), height, padR, showX, group, tooltip(i, chart), regions, markers, ref}
   * data: {x:[], series:[{key,label,y,color,width,dash,fill:{color,to},step,tag}], bands:[{lo,hi,color}]}
   */
  constructor(host, opts = {}) {
    this.host = host; this.o = { yFmt: (v) => String(v), xKind: 'time', padR: 60, showX: true, ...opts };
    host.classList.add('chart');
    if (this.o.height) host.style.height = this.o.height + 'px';
    this.cv = document.createElement('canvas'); host.appendChild(this.cv);
    this.tip = document.createElement('div'); this.tip.className = 'tip'; this.tip.hidden = true; host.appendChild(this.tip);
    this.ctx = this.cv.getContext('2d');
    this.data = null; this.hover = null; this.ext = null;
    this.ro = new ResizeObserver(() => this.resize()); this.ro.observe(host);
    this.cv.addEventListener('pointermove', (e) => this.onMove(e));
    this.cv.addEventListener('pointerleave', () => this.setHover(null, true));
    registry.add(this);
    if (this.o.group) { if (!groups.has(this.o.group)) groups.set(this.o.group, new Set()); groups.get(this.o.group).add(this); }
  }
  destroy() {
    this.ro.disconnect(); registry.delete(this);
    if (this.o.group) groups.get(this.o.group)?.delete(this);
    this.host.replaceChildren();
  }
  set(data, opts) { this.data = data; if (opts) Object.assign(this.o, opts); this.hover = null; this.layout(); this.draw(); }
  resize() {
    const r = this.host.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    this.w = Math.max(10, Math.round(r.width)); this.h = Math.max(10, Math.round(r.height));
    this.cv.width = Math.round(this.w * dpr); this.cv.height = Math.round(this.h * dpr);
    this.cv.style.width = this.w + 'px'; this.cv.style.height = this.h + 'px';
    this.dpr = dpr; this.layout(); this.draw();
  }
  layout() {
    const d = this.data, o = this.o;
    if (!d || !this.w) return;
    this.pl = 6; this.pr = o.padR; this.pt = 8; this.pb = o.showX ? 22 : 4;
    this.pw = this.w - this.pl - this.pr; this.ph = this.h - this.pt - this.pb;
    const xs = d.x; this.x0 = o.xDomain ? o.xDomain[0] : xs[0]; this.x1 = o.xDomain ? o.xDomain[1] : xs[xs.length - 1];
    let lo = Infinity, hi = -Infinity;
    const eat = (arr) => { for (const v of arr) if (v != null && isFinite(v) && (!o.logY || v > 0)) { if (v < lo) lo = v; if (v > hi) hi = v; } };
    d.series.forEach((s) => eat(s.y)); (d.bands || []).forEach((b) => { eat(b.lo); eat(b.hi); });
    if (o.ref != null) { lo = Math.min(lo, o.ref); hi = Math.max(hi, o.ref); }
    if (o.yDomain) { if (o.yDomain[0] != null) lo = o.yDomain[0]; if (o.yDomain[1] != null) hi = o.yDomain[1]; }
    if (!isFinite(lo)) { lo = 0; hi = 1; }
    if (hi === lo) { hi += 1; lo -= 1; }
    this.T = o.logY ? Math.log : (v) => v;
    const a = this.T(lo), b = this.T(hi), padv = (b - a) * (o.yDomain ? 0 : 0.05);
    this.ya = a - (o.yDomain && o.yDomain[0] != null ? 0 : padv); this.yb = b + (o.yDomain && o.yDomain[1] != null ? 0 : padv);
    this.lo = lo; this.hi = hi;
  }
  X(x) { return this.pl + ((x - this.x0) / (this.x1 - this.x0 || 1)) * this.pw; }
  Y(v) { return this.pt + (1 - (this.T(v) - this.ya) / (this.yb - this.ya || 1)) * this.ph; }
  draw() {
    const d = this.data, c = this.ctx;
    if (!d || !this.w) return;
    const o = this.o;
    c.setTransform(this.dpr, 0, 0, this.dpr, 0, 0); c.clearRect(0, 0, this.w, this.h);
    c.font = MONO; c.textBaseline = 'middle';
    const yLo = this.o.logY ? Math.exp(this.ya) : this.ya, yHi = this.o.logY ? Math.exp(this.yb) : this.yb;
    const yt = o.logY ? logTicks(yLo, yHi) : niceTicks(yLo, yHi, Math.max(2, Math.floor(this.ph / 44)));
    // regions
    for (const r of o.regions || []) { const xa = this.X(Math.max(r.x0, this.x0)), xb = this.X(Math.min(r.x1, this.x1)); c.fillStyle = col(r.color); c.fillRect(xa, this.pt, xb - xa, this.ph); }
    // grid + y labels
    c.lineWidth = 1; c.strokeStyle = COL.grid; c.fillStyle = COL.text; c.textAlign = 'left';
    for (const v of yt) { const y = Math.round(this.Y(v)) + 0.5; c.beginPath(); c.moveTo(this.pl, y); c.lineTo(this.pl + this.pw, y); c.stroke(); c.fillText(o.yFmt(v), this.pl + this.pw + 8, y); }
    // x ticks
    const xt = o.xKind === 'time' ? timeTicks(this.x0, this.x1, Math.max(3, Math.floor(this.pw / 90))) : niceTicks(this.x0, this.x1, Math.max(3, Math.floor(this.pw / 80))).map((x) => ({ x, label: o.xFmt ? o.xFmt(x) : String(x) }));
    c.strokeStyle = rgba('text', 0.04); c.textAlign = 'center'; c.fillStyle = COL.text;
    for (const t of xt) { const x = Math.round(this.X(t.x)) + 0.5; c.beginPath(); c.moveTo(x, this.pt); c.lineTo(x, this.pt + this.ph); c.stroke(); if (o.showX) c.fillText(t.label, Math.min(this.pl + this.pw - 14, Math.max(this.pl + 14, x)), this.h - 9); }
    // reference line
    if (o.ref != null) { c.save(); c.setLineDash([2, 3]); c.strokeStyle = COL.strong; const y = Math.round(this.Y(o.ref)) + 0.5; c.beginPath(); c.moveTo(this.pl, y); c.lineTo(this.pl + this.pw, y); c.stroke(); c.restore(); }
    c.save(); c.beginPath(); c.rect(this.pl, this.pt - 2, this.pw, this.ph + 4); c.clip();
    // bands
    for (const b of d.bands || []) {
      c.beginPath(); let started = false;
      d.x.forEach((x, i) => { const px = this.X(x), py = this.Y(b.hi[i]); started ? c.lineTo(px, py) : c.moveTo(px, py); started = true; });
      for (let i = d.x.length - 1; i >= 0; i--) c.lineTo(this.X(d.x[i]), this.Y(b.lo[i]));
      c.closePath(); c.fillStyle = col(b.color); c.fill();
    }
    // series
    for (const s of d.series) this.path(s);
    // markers
    for (const m of o.markers || []) {
      const x = Math.round(this.X(m.x)) + 0.5;
      c.save(); c.setLineDash([3, 3]); c.strokeStyle = rgba('text', 0.4); c.beginPath(); c.moveTo(x, this.pt); c.lineTo(x, this.pt + this.ph); c.stroke(); c.restore();
      if (m.label) { c.fillStyle = COL.text; c.textAlign = m.align === 'left' ? 'right' : 'left'; c.fillText(m.label, x + (m.align === 'left' ? -6 : 6), this.pt + 8); }
    }
    // axis marks: calendar events (triangle = macro, diamond = earnings), hover for the label
    for (const m of o.axisMarks || []) {
      if (m.x < this.x0 || m.x > this.x1) continue;
      const x = Math.round(this.X(m.x)) + 0.5, y = this.pt + this.ph - 1;
      c.beginPath();
      if (m.kind === 'earnings') { c.moveTo(x, y - 8); c.lineTo(x + 4, y - 4); c.lineTo(x, y); c.lineTo(x - 4, y - 4); c.closePath(); c.strokeStyle = COL.text; c.lineWidth = 1.25; c.stroke(); }
      else { c.moveTo(x - 4, y); c.lineTo(x + 4, y); c.lineTo(x, y - 7); c.closePath(); c.fillStyle = rgba('text', 0.75); c.fill(); }
    }
    c.restore();
    // last tags
    for (const s of d.series) if (s.tag) {
      let i = s.y.length - 1; while (i > 0 && (s.y[i] == null || !isFinite(s.y[i]))) i--;
      const y = this.Y(s.y[i]); if (!isFinite(y)) continue;
      const txt = o.yFmt(s.y[i]), w = c.measureText(txt).width + 12;
      c.fillStyle = col(s.tagBg) || (s.tick ? css('tick') : col(s.color)); c.fillRect(this.pl + this.pw + 2, y - 9, Math.max(w, this.pr - 4), 18);
      c.fillStyle = css('ink'); c.textAlign = 'left'; c.fillText(txt, this.pl + this.pw + 8, y + 0.5);
    }
    // crosshair
    if (this.hover != null) this.drawCross();
  }
  path(s) {
    const c = this.ctx, d = this.data, y = s.y;
    const pts = [];
    for (let i = 0; i < y.length; i++) { const v = y[i]; pts.push(v == null || !isFinite(v) || (this.o.logY && v <= 0) ? null : [this.X(d.x[i]), this.Y(v)]); }
    const trace = () => {
      let pen = false, last = null;
      for (const p of pts) {
        if (!p) { pen = false; continue; }
        if (!pen) { c.moveTo(p[0], p[1]); pen = true; } else if (s.step) { c.lineTo(p[0], last[1]); c.lineTo(p[0], p[1]); } else c.lineTo(p[0], p[1]);
        last = p;
      }
    };
    if (s.fill) {
      const base = this.Y(s.fill.to ?? this.lo);
      c.beginPath(); let first = null, last = null, prev = null;
      for (const p of pts) {
        if (!p) continue;
        if (!first) { first = p; c.moveTo(p[0], base); c.lineTo(p[0], p[1]); } else { if (s.step) c.lineTo(p[0], prev[1]); c.lineTo(p[0], p[1]); }
        prev = last = p;
      }
      if (last) { c.lineTo(last[0], base); c.closePath(); c.fillStyle = col(s.fill.color); c.fill(); }
    }
    if (s.noLine) return;
    c.save(); c.beginPath(); trace();
    c.lineWidth = s.width ?? 1; c.strokeStyle = col(s.color); c.lineJoin = 'round'; c.lineCap = 'butt';
    if (s.dash) c.setLineDash(s.dash);
    c.stroke(); c.restore();
  }
  nearest(xv) {
    const xs = this.data.x; let lo = 0, hi = xs.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; xs[m] < xv ? (lo = m) : (hi = m); }
    return Math.abs(xs[lo] - xv) <= Math.abs(xs[hi] - xv) ? lo : hi;
  }
  onMove(e) {
    if (!this.data) return;
    const r = this.cv.getBoundingClientRect(), px = e.clientX - r.left;
    if (px < this.pl || px > this.pl + this.pw) return this.setHover(null, true);
    const py = e.clientY - r.top;
    this.mk = py >= this.pt + this.ph - 16 ? (this.o.axisMarks || []).find((m) => Math.abs(this.X(m.x) - px) <= 5) || null : null;
    const xv = this.x0 + ((px - this.pl) / this.pw) * (this.x1 - this.x0);
    this.setHover(this.nearest(xv), true, e);
  }
  setHover(i, broadcast, e) {
    this.hover = i; this.ev = e || null; if (i == null) this.mk = null;
    this.draw(); this.placeTip();
    if (broadcast && this.o.group) for (const ch of groups.get(this.o.group)) if (ch !== this) { ch.hover = i == null ? null : ch.nearest(this.data.x[i]); ch.ev = null; ch.draw(); ch.placeTip(); }
  }
  drawCross() {
    const c = this.ctx, i = this.hover, d = this.data, x = Math.round(this.X(d.x[i])) + 0.5;
    c.save(); c.strokeStyle = css('cross'); c.lineWidth = 1;
    c.beginPath(); c.moveTo(x, this.pt); c.lineTo(x, this.pt + this.ph); c.stroke();
    const main = d.series.find((s) => s.y[i] != null && isFinite(s.y[i]));
    if (this.ev && main && !this.o.noHLine) {
      const y = Math.round(this.Y(main.y[i])) + 0.5;
      c.setLineDash([2, 3]); c.beginPath(); c.moveTo(this.pl, y); c.lineTo(this.pl + this.pw, y); c.stroke(); c.setLineDash([]);
      const txt = this.o.yFmt(main.y[i]), w = c.measureText(txt).width + 12;
      c.fillStyle = COL.raised; c.fillRect(this.pl + this.pw + 2, y - 9, Math.max(w, this.pr - 4), 18);
      c.fillStyle = COL.ink; c.textAlign = 'left'; c.fillText(txt, this.pl + this.pw + 8, y + 0.5);
    }
    for (const s of d.series) if (!s.noDot && s.y[i] != null && isFinite(s.y[i])) {
      c.beginPath(); c.arc(x, this.Y(s.y[i]), 3, 0, 6.2832); c.fillStyle = COL.bg; c.fill(); c.lineWidth = 1.5; c.strokeStyle = col(s.color); c.stroke();
    }
    if (this.o.showX) {
      const label = this.o.xKind === 'time' ? new Date(d.x[i]).toISOString().slice(0, 10) : this.o.xFmt ? this.o.xFmt(d.x[i]) : String(d.x[i]);
      const w = c.measureText(label).width + 12, bx = Math.min(this.pl + this.pw - w, Math.max(this.pl, x - w / 2));
      c.setLineDash([]); c.fillStyle = COL.raised; c.fillRect(bx, this.pt + this.ph + 3, w, 17);
      c.fillStyle = COL.ink; c.textAlign = 'center'; c.fillText(label, bx + w / 2, this.pt + this.ph + 12);
    }
    c.restore();
  }
  placeTip() {
    const t = this.tip;
    if (this.hover == null || !this.ev || !this.o.tooltip) { t.hidden = true; return; }
    t.innerHTML = this.mk ? this.mk.tip : this.o.tooltip(this.hover, this); t.hidden = false;
    const r = this.host.getBoundingClientRect(), x = this.ev.clientX - r.left, y = this.ev.clientY - r.top;
    const tw = t.offsetWidth, th = t.offsetHeight;
    let left = x + 16; if (left + tw > this.w - 4) left = x - tw - 16;
    let top = Math.min(Math.max(4, y - th / 2), this.h - th - 4);
    t.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
  }
}

onTheme(() => redrawAll());
export function redrawAll() { registry.forEach((c) => c.resize()); }
if (document.fonts) document.fonts.ready.then(redrawAll);

export const toMs = (dates) => dates.map((s) => Date.parse(s + 'T00:00:00Z'));
export const priceFmt = (v) => (v >= 1000 ? v.toLocaleString('en-US', { maximumFractionDigits: 0 }) : v >= 100 ? v.toFixed(0) : v.toFixed(2));
export const multFmt = (v) => (v >= 10 ? v.toFixed(0) : v >= 1 ? v.toFixed(1) : v.toFixed(2)) + '×';
export const ddFmt = (v) => (v === 0 ? '0%' : MINUS + Math.abs(v).toFixed(0) + '%');
