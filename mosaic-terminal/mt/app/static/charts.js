// Canvas chart renderer: crisp at any DPR, 1.5px lines, faint grid, crosshair + glass tooltip, last-price tag.
import { MINUS } from './util.js';
import { css, rgba, onTheme } from './theme.js';
import { tween, easeOut, reduced } from './motion.js';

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
    while (m >= 12) { m -= 12; y++; } // The first rounded month can already be next January.
    const t = Date.UTC(y, m, 1);
    if (t > x1) break;
    if (t >= x0) out.push({ x: t, label: stepM >= 12 || m === 0 ? String(y) : MON[m] + " '" + String(y).slice(2) });
    m += stepM;
  }
  return out;
}

export class Chart {
  /**
   * opts: {logY, yDomain, yFmt, xKind:'time'|'num', xFmt(x), height, padR, showX, group, tooltip(i, chart), regions, markers, ref}
   * data: {x:[], series:[{key,label,y,color,width,dash,fill:{color,to},step,tag}], bands:[{lo,hi,color,label}]}
   */
  constructor(host, opts = {}) {
    this.host = host; this.o = { yFmt: (v) => String(v), xKind: 'time', padR: 60, showX: true, ...opts };
    host.classList.add('chart');
    if (this.o.height) host.style.height = this.o.height + 'px';
    this.cv = document.createElement('canvas'); host.appendChild(this.cv);
    this.tip = document.createElement('div'); this.tip.className = 'tip'; this.tip.hidden = true; host.appendChild(this.tip);
    this.ctx = this.cv.getContext('2d');
    this.data = null; this.hover = null; this.ext = null;
    this.ro = new ResizeObserver(() => { if (this._rz) return; this._rz = requestAnimationFrame(() => { this._rz = 0; if (this.host?.isConnected !== false) this.resize(); }); }); this.ro.observe(host); // resize bursts coalesce to one redraw per frame
    this.rd = document.createElement('div'); this.rd.className = 'readout'; this.rd.hidden = true; this.rd.setAttribute('aria-live', 'off'); host.appendChild(this.rd);
    this.zb = document.createElement('button'); this.zb.type = 'button'; this.zb.className = 'btn sm zreset'; this.zb.hidden = true; this.zb.onclick = () => this.resetZoom(true); host.appendChild(this.zb);
    this.cv.tabIndex = 0; this.cv.setAttribute('role', 'img'); this.cv.setAttribute('aria-label', this.o.label || 'Chart. Left and right arrows move the crosshair; drag to zoom; Escape or double-click resets.');
    this.view = null; this.brush = null; this.key = null; this.reveal = 1;
    this.cv.addEventListener('pointermove', (e) => { if (this.drag) this.onDrag(e); else this.onMove(e); });
    this.cv.addEventListener('pointerleave', () => { if (!this.drag) this.setHover(null, true); });
    this.cv.addEventListener('pointerdown', (e) => this.onDown(e));
    this.cv.addEventListener('pointerup', (e) => this.onUp(e));
    this.cv.addEventListener('pointercancel', () => { this.drag = null; this.brush = null; this.draw(); });
    this.cv.addEventListener('dblclick', () => this.resetZoom(true));
    this.cv.addEventListener('wheel', (e) => this.onWheel(e), { passive: false });
    this.cv.addEventListener('keydown', (e) => this.onKey(e));
    this.cv.addEventListener('blur', () => { if (this.kb) { this.kb = false; this.setHover(null, true); } });
    registry.add(this);
    if (this.o.group) { if (!groups.has(this.o.group)) groups.set(this.o.group, new Set()); groups.get(this.o.group).add(this); }
  }
  destroy() {
    this.stopA?.(); this.stopZ?.();
    this.ro.disconnect(); registry.delete(this);
    if (this.o.group) groups.get(this.o.group)?.delete(this);
    this.host.replaceChildren();
  }
  /** opts.key names the dataset (symbol+range, model+symbol): first key draws in, a changed key crossfades from the old frame, an unchanged key just redraws (refresh, SMA toggle). */
  set(data, opts) {
    const had = this.key;
    if (opts?.key !== undefined && opts.key !== this.key && this.view) { this.view = null; this.zb.hidden = true; }
    this.data = data; if (opts) Object.assign(this.o, opts); this.hover = null; this.tip.hidden = this.rd.hidden = true; this.layout();
    const nk = opts?.key;
    if (nk !== undefined && nk !== had && data.x.length > 2 && !reduced()) {
      if (had == null) { if (this.w) this.drawIn(); else this.wantIn = true; } else { this.ghost(); this.draw(); }
    } else this.draw();
    if (nk !== undefined) this.key = nk;
  }
  drawIn() {
    this.stopA?.(); this.reveal = 0; this.draw();
    this.stopA = tween(520, (t) => { this.reveal = easeOut(t); this.draw(); }, () => { this.reveal = 1; this.draw(); });
  }
  /** Crossfade: paint the previous frame onto a throwaway canvas above, fade it out on the compositor. */
  ghost() {
    if (!this.cv.width) return;
    const g = document.createElement('canvas'); g.width = this.cv.width; g.height = this.cv.height; g.className = 'ghost';
    g.style.width = this.cv.style.width; g.style.height = this.cv.style.height;
    g.getContext('2d').drawImage(this.cv, 0, 0);
    this.host.insertBefore(g, this.tip);
    requestAnimationFrame(() => { g.style.opacity = 0; setTimeout(() => g.remove(), 260); });
  }
  resize() {
    const r = this.host.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    this.w = Math.max(10, Math.round(r.width)); this.h = Math.max(10, Math.round(r.height));
    this.cv.width = Math.round(this.w * dpr); this.cv.height = Math.round(this.h * dpr);
    this.cv.style.width = this.w + 'px'; this.cv.style.height = this.h + 'px';
    this.dpr = dpr; this.layout();
    if (this.wantIn) { this.wantIn = false; this.drawIn(); } else this.draw();
  }
  layout() {
    const d = this.data, o = this.o;
    if (!d || !this.w) return;
    this.pl = 6; this.pr = o.padR; this.pt = 8; this.pb = o.showX ? 22 : 4;
    this.pw = this.w - this.pl - this.pr; this.ph = this.h - this.pt - this.pb;
    const xs = d.x; this.x0 = o.xDomain ? o.xDomain[0] : xs[0]; this.x1 = o.xDomain ? o.xDomain[1] : xs[xs.length - 1];
    if (this.view) { this.x0 = this.view[0]; this.x1 = this.view[1]; }
    let lo = Infinity, hi = -Infinity;
    const zx = this.view, eat = (arr) => { for (let i = 0; i < arr.length; i++) { const v = arr[i]; if (zx && (xs[i] < zx[0] || xs[i] > zx[1])) continue; if (v != null && isFinite(v) && (!o.logY || v > 0)) { if (v < lo) lo = v; if (v > hi) hi = v; } } };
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
    const edges = [];
    for (const band of d.bands || []) if (band.label) {
      edges.push({ y: this.Y(band.hi.at(-1)), text: band.label + ' high' }, { y: this.Y(band.lo.at(-1)), text: band.label + ' low' });
    }
    const right = this.pl + this.pw;
    for (const v of yt) { const y = Math.round(this.Y(v)) + 0.5; c.beginPath(); c.moveTo(this.pl, y); c.lineTo(this.pl + this.pw, y); c.stroke(); c.fillText(o.yFmt(v), edges.length ? this.w - 44 : right + 8, y); }
    // x ticks
    const xt = o.xKind === 'time' ? timeTicks(this.x0, this.x1, Math.max(3, Math.floor(this.pw / 90))) : niceTicks(this.x0, this.x1, Math.max(3, Math.floor(this.pw / 80))).map((x) => ({ x, label: o.xFmt ? o.xFmt(x) : String(x) }));
    c.strokeStyle = rgba('text', 0.04); c.textAlign = 'center'; c.fillStyle = COL.text;
    for (const t of xt) { const x = Math.round(this.X(t.x)) + 0.5; c.beginPath(); c.moveTo(x, this.pt); c.lineTo(x, this.pt + this.ph); c.stroke(); if (o.showX) c.fillText(t.label, Math.min(this.pl + this.pw - 14, Math.max(this.pl + 14, x)), this.h - 9); }
    // reference line
    if (o.ref != null) { c.save(); c.setLineDash([2, 3]); c.strokeStyle = COL.strong; const y = Math.round(this.Y(o.ref)) + 0.5; c.beginPath(); c.moveTo(this.pl, y); c.lineTo(this.pl + this.pw, y); c.stroke(); c.restore(); }
    c.save(); c.beginPath(); c.rect(this.pl, this.pt - 2, this.pw * (this.reveal ?? 1) + (this.reveal < 1 ? 0 : 0), this.ph + 4); c.clip();
    // bands
    for (const b of d.bands || []) {
      const start = b.hi.findIndex(Number.isFinite);
      if (start < 0) continue;
      c.beginPath(); c.moveTo(this.X(d.x[start]), this.Y(b.hi[start]));
      for (let i = start + 1; i < d.x.length; i++) c.lineTo(this.X(d.x[i]), this.Y(b.hi[i]));
      for (let i = d.x.length - 1; i >= start; i--) c.lineTo(this.X(d.x[i]), this.Y(b.lo[i]));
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
    // Keep narrow bands readable with non-overlapping labels and leaders to their actual edges.
    if (edges.length) {
      c.textAlign = 'left'; c.strokeStyle = c.fillStyle = COL.ink;
      let next = this.pt;
      edges.sort((a, b) => a.y - b.y).forEach((edge, i) => {
        const bottom = this.pt + this.ph - 15 * (edges.length - 1 - i);
        const y = Math.min(bottom, Math.max(next, edge.y));
        c.beginPath(); c.moveTo(right, edge.y); c.lineTo(right + 12, y); c.stroke();
        c.fillText(edge.text, right + 16, y);
        next = y + 15;
      });
    }
    // last tags
    if (this.reveal >= 1) for (const s of d.series) if (s.tag) {
      let i = s.y.length - 1; while (i > 0 && (s.y[i] == null || !isFinite(s.y[i]))) i--;
      const y = this.Y(s.y[i]); if (!isFinite(y) || d.x[i] > this.x1) continue;
      const txt = o.yFmt(s.y[i]), w = c.measureText(txt).width + 12;
      c.fillStyle = col(s.tagBg) || (s.tick ? css('tick') : col(s.color)); c.fillRect(this.pl + this.pw + 2, y - 9, Math.max(w, this.pr - 4), 18);
      c.fillStyle = css('ink'); c.textAlign = 'left'; c.fillText(txt, this.pl + this.pw + 8, y + 0.5);
    }
    // crosshair
    if (this.hover != null) this.drawCross();
    if (this.brush) { const [a, b] = this.brush; c.fillStyle = rgba('text', 0.1); c.fillRect(Math.min(a, b), this.pt, Math.abs(b - a), this.ph); c.strokeStyle = css('cross'); c.lineWidth = 1; c.beginPath(); c.moveTo(Math.round(a) + 0.5, this.pt); c.lineTo(Math.round(a) + 0.5, this.pt + this.ph); c.moveTo(Math.round(b) + 0.5, this.pt); c.lineTo(Math.round(b) + 0.5, this.pt + this.ph); c.stroke(); }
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
    c.lineWidth = (s.width ?? 1) * (parseFloat(css('chart-w')) || 1); c.strokeStyle = col(s.color); c.lineJoin = 'round'; c.lineCap = 'butt';
    if (s.dash) c.setLineDash(s.dash);
    c.stroke(); c.restore();
  }
  /* ---- zoom: drag a brush, ctrl/pinch wheel, Esc / double-click / button resets; Lab charts in one group zoom together ---- */
  px(e) { return e.clientX - this.cv.getBoundingClientRect().left; }
  vx(px) { return this.x0 + ((px - this.pl) / this.pw) * (this.x1 - this.x0); }
  onDown(e) {
    if (e.button !== 0 || !this.data || !this.o.zoom) return;
    const px = this.px(e); if (px < this.pl || px > this.pl + this.pw) return;
    this.drag = { x: px, id: e.pointerId, moved: false };
    this.cv.setPointerCapture?.(e.pointerId);
  }
  onDrag(e) {
    const px = Math.max(this.pl, Math.min(this.pl + this.pw, this.px(e)));
    if (!this.drag.moved && Math.abs(px - this.drag.x) < 5) return;
    this.drag.moved = true; this.brush = [this.drag.x, px]; this.hover = null; this.tip.hidden = true; this.rd.hidden = true; this.draw();
  }
  onUp(e) {
    const d = this.drag; this.drag = null; if (!d) return;
    this.cv.releasePointerCapture?.(d.id);
    if (!d.moved) return;
    const [a, b] = this.brush.map((p) => this.vx(p)).sort((m, n) => m - n); this.brush = null;
    const xs = this.data.x;
    if (this.nearest(b) - this.nearest(a) < 3) { this.draw(); return; } // fewer than 3 bars: ignore
    this.zoomTo([xs[this.nearest(a)], xs[this.nearest(b)]]);
  }
  onWheel(e) {
    if (!this.o.zoom || !(e.ctrlKey || e.metaKey) || !this.data) return;
    e.preventDefault();
    const px = this.px(e), c = this.vx(px), k = Math.exp(e.deltaY * 0.0025), xs = this.data.x;
    const full = [xs[0], xs[xs.length - 1]];
    let a = c - (c - this.x0) * k, b = c + (this.x1 - c) * k;
    if (b - a >= full[1] - full[0]) return this.resetZoom(false);
    const min = (full[1] - full[0]) * 0.02; if (b - a < min) return;
    if (a < full[0]) { b += full[0] - a; a = full[0]; } if (b > full[1]) { a -= b - full[1]; b = full[1]; }
    this.zoomTo([a, b], true);
  }
  zoomTo(v, instant, fromGroup) {
    const from = this.view || [this.data.x[0], this.data.x[this.data.x.length - 1]];
    this.stopZ?.();
    const apply = (t) => { this.view = [from[0] + (v[0] - from[0]) * t, from[1] + (v[1] - from[1]) * t]; this.layout(); this.draw(); };
    if (instant || reduced()) apply(1); else this.stopZ = tween(220, (t) => apply(easeOut(t)), () => apply(1));
    const f = (n) => new Date(n).toISOString().slice(0, 10);
    this.zb.hidden = false; this.zb.textContent = this.o.xKind === 'time' ? `Zoom ${f(v[0])} to ${f(v[1])} \u00d7 reset` : 'Reset zoom';
    if (!fromGroup && this.o.group) for (const ch of groups.get(this.o.group)) if (ch !== this) ch.zoomTo(v, instant, true);
  }
  resetZoom(anim, fromGroup) {
    if (!this.view || !this.data) return;
    const xs = this.data.x, full = [xs[0], xs[xs.length - 1]], from = this.view;
    this.stopZ?.(); this.zb.hidden = true;
    const apply = (t) => { this.view = t >= 1 ? null : [from[0] + (full[0] - from[0]) * t, from[1] + (full[1] - from[1]) * t]; this.layout(); this.draw(); };
    if (!anim || reduced()) apply(1); else this.stopZ = tween(220, (t) => apply(easeOut(t)), () => apply(1));
    if (!fromGroup && this.o.group) for (const ch of groups.get(this.o.group)) if (ch !== this) ch.resetZoom(anim, true);
  }
  /* ---- keyboard: arrows walk the crosshair bar by bar, shift = 10, Home/End, Esc clears then un-zooms ---- */
  onKey(e) {
    if (!this.data) return;
    const n = this.data.x.length, k = e.key, st = e.shiftKey ? 10 : 1;
    if (k === 'Escape') { if (this.view) { e.stopPropagation(); this.resetZoom(true); } else if (this.hover != null) { e.stopPropagation(); this.kb = false; this.setHover(null, true); } return; }
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(k)) return;
    e.preventDefault(); e.stopPropagation(); this.kb = true;
    const xs = this.data.x;
    let lo = 0, hi = n - 1; if (this.view) { lo = this.nearest(this.x0); hi = this.nearest(this.x1); }
    let i = this.hover ?? (k === 'ArrowLeft' || k === 'End' ? hi + 1 : lo - 1);
    i = k === 'Home' ? lo : k === 'End' ? hi : Math.max(lo, Math.min(hi, i + (k === 'ArrowRight' ? st : -st)));
    this.setHover(i, true, null);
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
  placeReadout() {
    const r = this.rd;
    if (this.hover == null || !this.o.readout) { r.hidden = true; return; }
    r.innerHTML = this.o.readout(this.hover, this); r.hidden = false;
    const x = this.X(this.data.x[this.hover]);
    r.classList.toggle('right', x < this.pl + this.pw * 0.5); // sit on the side away from the crosshair
  }
  placeTip() {
    this.placeReadout();
    const t = this.tip;
    if (this.hover == null || !this.ev || !this.o.tooltip || this.o.readout) { t.hidden = true; return; }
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

export const toMs = (dates) => dates.map((s) => Date.parse(s.length > 10 ? s.replace(' ', 'T') + ':00Z' : s + 'T00:00:00Z'));
export const priceFmt = (v) => (v >= 1000 ? v.toLocaleString('en-US', { maximumFractionDigits: 0 }) : v >= 100 ? v.toFixed(0) : v.toFixed(2));
export const multFmt = (v) => (v >= 10 ? v.toFixed(0) : v >= 1 ? v.toFixed(1) : v.toFixed(2)) + '×';
export const ddFmt = (v) => (v === 0 ? '0%' : MINUS + Math.abs(v).toFixed(0) + '%');
