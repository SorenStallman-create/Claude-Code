// Theme registry. Colours live in CSS custom properties (app.css for the original nine, themes.css for the rest, both as
// [data-theme=...] blocks); JS only reads them. To change the default theme, edit DEFAULT_THEME (and the :root fallback in app.css).
// Each entry: [id, name, style label, mode ('dark' | 'light'), search tags]. Existing callers destructure [id, name] only.
export const DEFAULT_THEME = 'obsidian';
export const THEMES = [
  ['aubergine', 'Aubergine Ember', 'Editorial brutalist, plum', 'dark', 'purple red ember editorial'],
  ['obsidian', 'Obsidian Violet', 'Editorial brutalist, warm black', 'dark', 'purple violet editorial default'],
  ['ultraviolet', 'Midnight Ultraviolet', 'Editorial brutalist, indigo', 'dark', 'blue indigo editorial'],
  ['classic', 'Classic', 'Editorial brutalist, charcoal', 'dark', 'charcoal editorial'],
  ['crt', 'Retro CRT', 'Amber phosphor, scanlines', 'dark', 'terminal old amber retro scanlines'],
  ['phosphor', 'Green Phosphor', 'Green screen, glow and cursor', 'dark', 'terminal green old retro scanlines'],
  ['bloomberg', 'Trading Desk', 'Dense amber terminal', 'dark', 'bloomberg terminal amber dense mono'],
  ['instrument', 'Instrument Mono', 'Hard mono, high contrast', 'dark', 'mono contrast dense'],
  ['solar', 'Solarized Dark', 'Coder classic, soft teal', 'dark', 'solarized coder teal mono'],
  ['nord', 'Nord Frost', 'Calm, soft frosted blue-grey', 'dark', 'calm blue grey frost soft'],
  ['ocean', 'Deep Ocean Glass', 'Coated glass, teal depth', 'dark', 'glass teal blur'],
  ['aurora', 'Aurora Glass', 'Frosted mesh, pill controls', 'dark', 'glass gradient mesh frosted pill'],
  ['vapor', 'Vaporwave', 'Neon glow, synthwave grid', 'dark', 'synthwave neon magenta cyan glow'],
  ['blueprint', 'Blueprint', 'Line drawing on grid paper', 'dark', 'blue cyan grid technical drawing'],
  ['sunset', 'Sunset Editorial', 'Serif italic, warm plum', 'dark', 'serif warm editorial'],
  ['amber-dense', 'Amber Dense', 'Amber on black, inverse-video labels, 20 px rows', 'dark', 'amber bloomberg terminal black dense mono 1px inverse trading floor'],
  ['matrix-cyan', 'Matrix Cyan', 'Aqua glass on near-black, soft bloom', 'dark', 'matrix cyan aqua electric blue glass dark terminal bloom'],
  ['paper-tape', 'Paper Tape', 'Charcoal, dashed rules, perforated cream strip', 'dark', 'paper tape charcoal yellow off-white ticker dashed receipt'],
  ['hud-node', 'HUD Node', 'Black, pale mono, mint tags, bracket panels', 'dark', 'hud node palantir black mint green white bracket hud terminal'],
  ['liquid', 'Liquid Glass', 'Clear glass, pastel mesh', 'light', 'glass liquid apple translucent pastel airy light blur'],
  ['daylight', 'Linen', 'Soft light: warm off-white, softened ink', 'light', 'daylight light soft linen warm swiss minimal airy easy eyes'],
  ['paper', 'Paper', 'Editorial serif, hairline rules', 'light', 'serif newspaper warm minimal editorial'],
  ['brutal', 'Neo-Brutal', 'Thick borders, hard shadows', 'light', 'brutalist bold flat bright'],
];
const KEY = 'mosaic.theme';
const ALIAS = { swiss: 'daylight', monolight: 'daylight' }; // retired light themes keep working from saved settings
const listeners = new Set();
let cache = {};
let cur = DEFAULT_THEME;
try { let v = JSON.parse(localStorage.getItem(KEY)); v = ALIAS[v] || v; if (THEMES.some((t) => t[0] === v)) cur = v; } catch { /* ignore */ }
document.documentElement.dataset.theme = cur;

export const theme = () => cur;
export const onTheme = (f) => { listeners.add(f); return () => listeners.delete(f); };
export function setTheme(t) {
  t = ALIAS[t] || t;
  if (!THEMES.some((x) => x[0] === t) || t === cur) return;
  cur = t; cache = {};
  const root = document.documentElement;
  root.dataset.theme = t;
  root.style.colorScheme = (THEMES.find((x) => x[0] === t) || [])[3] === 'light' ? 'light' : 'dark';
  try { localStorage.setItem(KEY, JSON.stringify(t)); } catch { /* private mode */ }
  listeners.forEach((f) => f(t)); // canvases and SVG re-read colours through css() (getComputedStyle resolves synchronously)
}
export const cycleTheme = (d = 1) => setTheme(THEMES[(THEMES.findIndex((x) => x[0] === cur) + d + THEMES.length) % THEMES.length][0]);
/** Resolved value of --name (cached until the theme changes). */
export const css = (n) => (cache[n] ??= getComputedStyle(document.documentElement).getPropertyValue('--' + n).trim());
/** rgba() from a colour's --name-rgb triplet. */
export const rgba = (n, a) => `rgba(${css(n + '-rgb')},${a})`;
document.documentElement.style.colorScheme = (THEMES.find((x) => x[0] === cur) || [])[3] === 'light' ? 'light' : 'dark';
