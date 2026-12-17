// Small helpers: escaping templates, number formatting. No dependencies.
export const MINUS = '−';
const ENT = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ENT[c]);
class Raw { constructor(s) { this.s = s; } toString() { return this.s; } }
export const raw = (s) => new Raw(s == null ? '' : String(s));
const part = (v) => (v instanceof Raw ? v.s : Array.isArray(v) ? v.map(part).join('') : v == null || v === false ? '' : esc(v));
// Tagged template: interpolations are escaped unless wrapped with raw() or produced by html``.
export const html = (s, ...v) => raw(s.reduce((a, x, i) => a + x + (i < v.length ? part(v[i]) : ''), ''));

const isNum = (x) => typeof x === 'number' && isFinite(x);
// Price charts can format thousands of points. Share the fixed locale and
// precision setup without caching values, signs, or user data.
const formats = new Map();
function group(x, d) {
  if (!formats.has(d)) {
    formats.set(d, new Intl.NumberFormat('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }));
  }
  return formats.get(d).format(Math.abs(x));
}

/** Fixed-decimal number; "—" for null. opts: sign (force +), prefix ($), suffix (%). */
export function num(x, d = 2, o = {}) {
  if (!isNum(x)) return '—';
  const neg = x < 0 && Number(Math.abs(x).toFixed(d)) !== 0;
  const s = (neg ? MINUS : o.sign && x > 0 && Number(x.toFixed(d)) !== 0 ? '+' : '') + (o.prefix || '') + group(x, d) + (o.suffix || '');
  return s;
}
export const pct = (x, d = 2, o = {}) => num(x, d, { suffix: '%', ...o });
export const usd = (x, d = 2, o = {}) => num(x, d, { prefix: '$', ...o });
export const int = (x) => num(x, 0);
export const cls = (x) => (!isNum(x) || Math.abs(x) < 1e-9 ? 'flat' : x > 0 ? 'gain' : 'loss');

/** Directional value: arrow + sign + number, coloured. Returns html. */
export function delta(x, d = 2, o = {}) {
  if (!isNum(x)) return html`<span class="flat">—</span>`;
  const z = Number(Math.abs(x).toFixed(d)) === 0;
  const a = z ? '' : x > 0 ? '▲ ' : '▼ ';
  const c = z ? 'flat' : x > 0 ? 'gain' : 'loss';
  return html`<span class="${c}">${a}${num(x, d, { sign: true, ...o })}</span>`;
}
export const deltaPct = (x, d = 2, o = {}) => delta(x, d, { suffix: '%', ...o });
/** Plain signed coloured number (no arrow), for dense tables. */
export function signed(x, d = 2, o = {}) {
  if (!isNum(x)) return html`<span class="flat">—</span>`;
  return html`<span class="${cls(x)}">${num(x, d, { sign: true, ...o })}</span>`;
}

export const fmtDate = (s) => (s ? String(s).slice(0, 10) : '—');
export function qs(params) {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v != null && v !== '') u.set(k, v);
  return u.toString();
}
export const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
/** Panel source line from the envelope's own fields: "source · as of date" (plain text, set with textContent). */
export const srcLine = (env, extra) => '' + (env.source || '—') + ' · as of ' + (env.as_of || '—') + (extra ? ' · ' + extra : '');
/** Warning notes: one escaped line per string. */
export const notes = (arr, c = 'warn') => (arr || []).map((w) => html`<div class="note ${c}">${w}</div>`);
