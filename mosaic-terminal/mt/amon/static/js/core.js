// Page helpers: escaping, numbers, dates, requests.
const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ESC[c]);
export const $ = (s, el = document) => el.querySelector(s);
export const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const minus = (s) => s.replace('-', '−');
export const num = (n, d = 0) => minus(n.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }));
/** Whole dollars once cents stop mattering. */
export const usd = (n, d = Math.abs(n) >= 100 ? 0 : 2) => (n < 0 ? '−$' : '$') + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
export const signed = (n, d = 1) => (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toFixed(d);
/** A share of the whole. Small ones keep a decimal so nothing real reads as zero. */
export const share = (w) => { const p = w * 100; return p >= 10 ? p.toFixed(0) + '%' : p >= 0.1 ? p.toFixed(1) + '%' : p > 0 ? 'under 0.1%' : '0%'; };
const MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
export const day = (d, year) => { const [y, m, x] = d.split('-').map(Number); return `${MONTHS[m - 1]} ${x}${year ? ', ' + y : ''}`; };
export const month = (d) => { const [y, m] = d.split('-').map(Number); return MONTHS[m - 1] + (m === 1 ? ' ' + y : ''); };
const WORDS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten'];
export const count = (n, start) => { const w = WORDS[n]; return w ? (start ? w : w.toLowerCase()) : num(n); };
export const plural = (n, one, many = one + 's') => (n === 1 ? one : many);
export const list = (a) => (a.length < 2 ? a.join('') : a.slice(0, -1).join(', ') + ' and ' + a.at(-1));
/** Direction is a word or an arrow first; colour only repeats it. */
export const delta = (n, text) => `<span class="d ${n > 0 ? 'up' : n < 0 ? 'down' : ''}">${n > 0 ? '<i aria-hidden="true">▲</i>' : n < 0 ? '<i aria-hidden="true">▼</i>' : ''}${text}</span>`;
export const still = () => document.documentElement.dataset.still === 'yes' || matchMedia('(prefers-reduced-motion: reduce)').matches;

export class Trouble extends Error { constructor(m, code) { super(m); this.code = code; } }
const shot = globalThis.AMON_SNAPSHOT || null;
export const frozen = shot ? shot.as_of : null;
async function ask(path, init) {
  if (shot) {
    const [route, ask] = path.split('?syms='), of = { '/api/quotes': shot.quotes, '/api/who': shot.who }[route];
    if (of) { const syms = ask.split(',').map(decodeURIComponent); return { ok: true, data: route.endsWith('who') ? { who: Object.fromEntries(syms.map((s) => [s, of[s] || { k: 'sym:' + s, sym: s, kind: 'other' }])) } : { quotes: syms.map((s) => of[s] || { sym: s, price: null, error: 'not in this preview' }), as_of: shot.as_of } }; }
    const hit = shot.routes[path];
    if (hit) return structuredClone(hit);
    throw new Trouble('This preview carries saved data for the sample holdings only. The app itself reads any ticker live.', 'preview');
  }
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), 90000);
  try {
    const r = await fetch(path, { credentials: 'omit', redirect: 'error', signal: stop.signal, ...init });
    return await r.json();
  } catch { throw new Trouble(stop.signal.aborted ? 'That took too long. Try again.' : 'Amon Sûl’s local host isn’t answering. Close the app and open it again.', 'host'); }
  finally { clearTimeout(t); }
}
export async function api(path) {
  const e = await ask('/api/' + path);
  if (!e.ok) throw new Trouble(e.error, e.code);
  return e.data;
}
export async function put(path, body) {
  if (shot) return body;
  const e = await ask('/api/' + path, { method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-Amon': '1' }, body: JSON.stringify(body) });
  if (!e.ok) throw new Trouble(e.error, e.code);
  return e.data;
}
export const file = (name) => (shot ? Promise.resolve(shot.files[name]) : fetch('/data/' + name).then((r) => r.json()));
export const storage = { get(k) { try { return localStorage.getItem('amon.' + k); } catch { return null; } }, set(k, v) { try { localStorage.setItem('amon.' + k, v); } catch { /* this visit only */ } } };
