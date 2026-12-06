// Theme registry. Colours live in CSS custom properties (app.css, :root[data-theme=...]); JS only reads them.
// To change the default theme, edit DEFAULT_THEME (and the :root fallback block in app.css).
export const DEFAULT_THEME = 'obsidian';
export const THEMES = [['aubergine', 'Aubergine Ember'], ['obsidian', 'Obsidian Violet'], ['ultraviolet', 'Midnight Ultraviolet'], ['classic', 'Classic'], ['daylight', 'Daylight Swiss'], ['instrument', 'Instrument Mono'], ['ocean', 'Deep Ocean Glass'], ['sunset', 'Sunset Editorial'], ['crt', 'Retro CRT']];
const KEY = 'mosaic.theme';
const listeners = new Set();
let cache = {};
let cur = DEFAULT_THEME;
try { const v = JSON.parse(localStorage.getItem(KEY)); if (THEMES.some((t) => t[0] === v)) cur = v; } catch { /* ignore */ }
document.documentElement.dataset.theme = cur;

export const theme = () => cur;
export const onTheme = (f) => { listeners.add(f); return () => listeners.delete(f); };
export function setTheme(t) {
  if (!THEMES.some((x) => x[0] === t)) return;
  cur = t; cache = {};
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem(KEY, JSON.stringify(t)); } catch { /* private mode */ }
  listeners.forEach((f) => f(t));
}
export const cycleTheme = () => setTheme(THEMES[(THEMES.findIndex((x) => x[0] === cur) + 1) % THEMES.length][0]);
/** Resolved value of --name (cached until the theme changes). */
export const css = (n) => (cache[n] ??= getComputedStyle(document.documentElement).getPropertyValue('--' + n).trim());
/** rgba() from a colour's --name-rgb triplet. */
export const rgba = (n, a) => `rgba(${css(n + '-rgb')},${a})`;
