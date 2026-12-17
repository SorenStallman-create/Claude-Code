import { play } from './sounds.js';
// Motion helpers (see docs/MOTION.md). Vanilla, transform/opacity only, every effect honours prefers-reduced-motion.
// Never animates a number's value: values change instantly; a changed cell may flash its background for 600 ms.
const mq = window.matchMedia ? matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };
export const reduced = () => mq.matches;
export const easeOut = (t) => 1 - (1 - t) ** 4; // matches --ease-out (cubic-bezier(.23,1,.32,1)) closely enough for canvas

/** Run f(t01) on every frame for ms; returns cancel(). Calls f(1) once at the end. Reduced motion: jumps to the end. */
export function tween(ms, f, done) {
  if (reduced()) { f(1); done?.(); return () => {}; }
  let raf = 0, t0 = 0, dead = false;
  const step = (now) => {
    if (dead) return;
    t0 ||= now;
    const t = Math.min(1, (now - t0) / ms);
    f(t);
    if (t < 1) raf = requestAnimationFrame(step); else done?.();
  };
  raf = requestAnimationFrame(step);
  return () => { dead = true; cancelAnimationFrame(raf); };
}

/* ---------- toasts ---------- */
let host = null;
/** kind: 'ok' (check), 'warn' (!). Glyph + text, never colour alone. */
export function toast(msg, kind = 'ok') {
  play(kind === 'ok' ? 'ok' : 'err');
  host ||= Object.assign(document.body.appendChild(document.createElement('div')), { id: 'toasts' });
  host.setAttribute('role', 'status'); host.setAttribute('aria-live', 'polite');
  const t = document.createElement('div'); t.className = 'toast ' + kind;
  const g = document.createElement('span'); g.className = 'tg'; g.textContent = kind === 'ok' ? '✓' : '!';
  const m = document.createElement('span'); m.textContent = msg;
  t.append(g, m); host.appendChild(t);
  while (host.children.length > 3) host.firstElementChild.remove();
  const out = () => { if (!t.isConnected) return; t.classList.add('out'); setTimeout(() => t.remove(), reduced() ? 0 : 180); };
  setTimeout(out, 3200); t.onclick = out;
}

/* ---------- sliding indicator (rail nav + segmented controls) ---------- */
function slider(box, itemSel, activeSel, cls) {
  const ind = document.createElement('i'); ind.className = cls; ind.setAttribute('aria-hidden', 'true'); box.prepend(ind);
  let ready = false;
  const place = () => {
    const a = box.querySelector(activeSel);
    if (!a) { ind.style.opacity = 0; return; }
    const b = box.getBoundingClientRect(), r = (a.closest(itemSel) || a).getBoundingClientRect();
    if (!r.width && !r.height) return;
    const vert = cls === 'nav-ind';
    ind.style.opacity = 1;
    ind.style.transform = vert ? `translateY(${r.top - b.top}px) scaleY(${r.height})` : `translateX(${r.left - b.left}px) scaleX(${r.width})`;
    if (!ready) { ready = true; requestAnimationFrame(() => ind.classList.add('go')); }
  };
  new MutationObserver(place).observe(box, { attributes: true, attributeFilter: ['aria-pressed', 'aria-current'], subtree: true });
  new ResizeObserver(place).observe(box);
  place();
  return place;
}
export function initSliders() {
  const nav = document.getElementById('nav'); if (nav) { const p = slider(nav, 'li', 'a[aria-current="page"]', 'nav-ind'); document.fonts?.ready.then(p); }
  const wire = (s) => { if (!s.dataset.sl) { s.dataset.sl = '1'; slider(s, 'button', 'button[aria-pressed="true"]', 'seg-ind'); } };
  document.querySelectorAll('.seg').forEach(wire);
  new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach((n) => { if (n.nodeType === 1) { if (n.matches?.('.seg')) wire(n); n.querySelectorAll?.('.seg').forEach(wire); } }))).observe(document.body, { childList: true, subtree: true });
}

/* ---------- changed-value flash (refresh only; first paint never flashes) ---------- */
const VAL = '.num, .hero-num, .v, .px, .big, .vnum';
export const snap = (root) => Array.from(root.querySelectorAll(VAL), (e) => e.textContent);
export function flashChanged(root, before) {
  if (!before || reduced()) return;
  const els = root.querySelectorAll(VAL);
  if (els.length !== before.length) return;
  els.forEach((e, i) => { if (e.textContent !== before[i]) { e.classList.remove('flash'); void e.offsetWidth; e.classList.add('flash'); setTimeout(() => e.classList.remove('flash'), 650); } });
}

/* ---------- view transition (slide/fade, direction by nav order) ---------- */
export const hasVT = typeof document.startViewTransition === 'function';
/** swap(): synchronous DOM change. dir: 1 forward, -1 back, 0 fade only. */
export function transitionView(swap, dir) {
  if (reduced() || !hasVT) { swap(); return; }
  const root = document.documentElement;
  root.dataset.vdir = dir > 0 ? 'fwd' : dir < 0 ? 'back' : 'fade';
  const vt = document.startViewTransition(swap);
  vt.finished.finally(() => { delete root.dataset.vdir; });
}

/* Tab hidden: pause every CSS animation (tape marquee, shimmer) so a background window costs nothing. CSS: html.bg-tab in ops.css. */
if (typeof document.addEventListener === 'function') { const f = () => document.documentElement.classList?.toggle('bg-tab', document.hidden); document.addEventListener('visibilitychange', f); f(); }
