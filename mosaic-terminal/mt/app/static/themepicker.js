// Theme picker: a popover anchored to the rail button (key T), plus an inline grid for the About view.
// Every card carries data-theme="<id>", so its miniature layout is painted by that theme's own custom properties.
import { THEMES, theme, setTheme, onTheme, layoutOf } from './theme.js';
const RAIL = { left: 'Left rail', slim: 'Slim rail', top: 'Top bar' }, DENS = { compact: 'Compact', cozy: 'Cozy', airy: 'Airy' }, MOT = { snap: 'Snappy', spring: 'Springy', slow: 'Slow fade' };

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

/** The miniature layout: rail, title, tape, a chart panel, a value slab and a heatmap, all in the card's theme. */
const preview = (id) => { const [r, d, m] = layoutOf(id); return `<div class="thp" data-theme="${id}" data-rail="${r}" data-dens="${d}" data-motion="${m}" aria-hidden="true"><div class="pv-rail"><b></b><i></i><i></i><i></i><i></i></div><div class="pv-main"><div class="pv-head"><span class="pv-h">Overview</span><span class="pv-q"></span></div><div class="pv-tape"><span class="g">▲ 1.2</span><span class="l">▼ 0.8</span><span class="g">▲ 0.4</span><span class="l">▼ 2.1</span></div><div class="pv-grid"><div class="pv-p pv-chart"><em>Equity</em><svg viewBox="0 0 60 20" preserveAspectRatio="none"><path class="a" d="M0 16 L8 13 L14 14 L22 9 L30 11 L38 6 L48 8 L60 3 L60 20 L0 20Z"/><path class="ln" d="M0 16 L8 13 L14 14 L22 9 L30 11 L38 6 L48 8 L60 3"/></svg></div><div class="pv-p pv-big"><em>Value</em><strong>4,650</strong><span class="g">▲ 2.6%</span></div><div class="pv-p pv-heat"><u class="a"></u><u class="b"></u><u class="c"></u><u class="d"></u><u class="e"></u><u class="f"></u></div></div></div></div>`; };

const lay = (id) => { const [r, d, m] = layoutOf(id); return `${RAIL[r]} · ${DENS[d]} · ${MOT[m]}`; };
const card = ([id, name, style, mode]) => `<button class="thc" type="button" data-t="${id}" aria-pressed="${theme() === id}" aria-label="${esc(name)}, ${esc(style)}, ${mode}, ${lay(id)}">${preview(id)}<span class="thn"><span class="r1"><b>${esc(name)}</b><em class="thm">${mode === 'light' ? 'Light' : 'Dark'}</em></span><small>${esc(style)}</small><small class="lay">${lay(id)}</small></span></button>`;

/** Fill `host` with the card grid; returns { filter(q, mode), dispose }. */
export function mountThemeGrid(host, { onPick } = {}) {
  host.classList.add('thgrid'); host.setAttribute('role', 'group'); host.setAttribute('aria-label', 'Themes');
  host.innerHTML = THEMES.map(card).join('');
  host.onclick = (e) => { const b = e.target.closest('.thc'); if (!b) return; setTheme(b.dataset.t); onPick?.(b.dataset.t); };
  const sync = () => host.querySelectorAll('.thc').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.t === theme())));
  const off = onTheme(sync);
  const filter = (q = '', mode = 'all') => {
    q = q.trim().toLowerCase(); let n = 0;
    THEMES.forEach(([id, name, style, m, tags], i) => {
      const ok = (mode === 'all' || m === mode) && (!q || q.split(/\s+/).every((w) => (name + ' ' + style + ' ' + m + ' ' + tags).toLowerCase().includes(w)));
      host.children[i].hidden = !ok; if (ok) n++;
    });
    return n;
  };
  return { filter, dispose: off };
}

let pop = null, trigger = null, cleanup = [];
export const pickerOpen = () => !!pop;

export function closeThemePicker(restore = true) {
  if (!pop) return;
  const el = pop; pop = null; cleanup.forEach((f) => f()); cleanup = [];
  document.getElementById('thbtn')?.setAttribute('aria-expanded', 'false');
  if (reduced()) el.remove(); else { el.classList.add('out'); setTimeout(() => el.remove(), 130); }
  if (restore) (trigger && document.contains(trigger) ? trigger : document.getElementById('thbtn'))?.focus?.();
}

export function openThemePicker() {
  if (pop) return;
  trigger = document.activeElement;
  const el = pop = document.createElement('div');
  el.className = 'thpop'; el.setAttribute('role', 'dialog'); el.setAttribute('aria-label', 'Choose a theme');
  el.innerHTML = `<header><h2>Theme</h2><span class="cnt" aria-live="polite"></span><input class="in" type="search" placeholder="Filter themes" aria-label="Filter themes" autocomplete="off" spellcheck="false"><span class="modes" role="group" aria-label="Mode"><button class="chip" type="button" data-m="all" aria-pressed="true">All</button><button class="chip" type="button" data-m="dark" aria-pressed="false">Dark</button><button class="chip" type="button" data-m="light" aria-pressed="false">Light</button></span></header><div class="thbody"></div><footer><span><kbd>Arrows</kbd> move</span><span><kbd>Enter</kbd> apply</span><span><kbd>/</kbd> filter</span><span><kbd>Esc</kbd> close</span><span class="sp">saved in this browser</span></footer>`;
  document.body.append(el);
  document.getElementById('thbtn')?.setAttribute('aria-expanded', 'true');
  const body = el.querySelector('.thbody'), inp = el.querySelector('input'), cnt = el.querySelector('.cnt');
  const grid = mountThemeGrid(body); cleanup.push(grid.dispose);
  let mode = 'all';
  const apply = () => { const n = grid.filter(inp.value, mode); cnt.textContent = n === THEMES.length ? THEMES.length + ' themes' : n + ' of ' + THEMES.length; body.dataset.empty = n ? '' : 'No theme matches'; };
  inp.oninput = apply;
  el.querySelector('.modes').onclick = (e) => { const b = e.target.closest('[data-m]'); if (!b) return; mode = b.dataset.m; el.querySelectorAll('.modes .chip').forEach((c) => c.setAttribute('aria-pressed', String(c === b))); apply(); };
  apply();
  const cards = () => [...body.querySelectorAll('.thc:not([hidden])')];
  const focusCard = (c) => { c.focus({ preventScroll: true }); c.scrollIntoView({ block: 'nearest' }); };
  el.addEventListener('keydown', (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    e.stopPropagation(); // global shortcuts (1-8, T, /, ?) must not fire while the picker has focus
    const k = e.key;
    if (k === 'Escape') { e.preventDefault(); if (inp.value && document.activeElement === inp) { inp.value = ''; apply(); } else closeThemePicker(); return; }
    if (k === '/' && document.activeElement !== inp) { e.preventDefault(); inp.focus(); inp.select(); return; }
    const t = e.target;
    if (t === inp) { if (k === 'ArrowDown' || k === 'Enter') { const c = cards(); if (c.length) { e.preventDefault(); focusCard(c.find((x) => x.getAttribute('aria-pressed') === 'true') || c[0]); } } return; }
    if (!t.classList.contains('thc')) return;
    const list = cards(), i = list.indexOf(t), r = t.getBoundingClientRect();
    let next = null;
    if (k === 'ArrowRight') next = list[i + 1]; else if (k === 'ArrowLeft') next = list[i - 1];
    else if (k === 'Home') next = list[0]; else if (k === 'End') next = list[list.length - 1];
    else if (k === 'ArrowDown' || k === 'ArrowUp') {
      const dir = k === 'ArrowDown' ? 1 : -1; let best = null, bd = 1e9, row = null;
      for (const c of dir > 0 ? list.slice(i + 1) : list.slice(0, i).reverse()) {
        const b = c.getBoundingClientRect(); if (Math.abs(b.top - r.top) < 4) continue;
        if (row === null) row = b.top; if (Math.abs(b.top - row) > 4) break;
        const d = Math.abs(b.left - r.left); if (d < bd) { bd = d; best = c; }
      }
      next = best || (dir < 0 ? inp : null);
    } else if (k.length === 1 && /\S/.test(k)) { inp.focus(); return; }
    else return;
    e.preventDefault(); if (next) (next === inp ? inp.focus() : focusCard(next));
  });
  const out = (e) => { if (!el.contains(e.target) && !e.target.closest?.('#thbtn')) closeThemePicker(false); };
  setTimeout(() => document.addEventListener('pointerdown', out, true), 0); cleanup.push(() => document.removeEventListener('pointerdown', out, true));
  (body.querySelector('.thc[aria-pressed="true"]') || inp).focus({ preventScroll: true });
  body.querySelector('.thc[aria-pressed="true"]')?.scrollIntoView({ block: 'center' });
}

export const toggleThemePicker = () => (pop ? closeThemePicker() : openThemePicker());

// the rail button is plain markup in index.html
document.getElementById('thbtn')?.addEventListener('click', toggleThemePicker);
