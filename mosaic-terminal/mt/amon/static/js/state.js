// Everything the page knows. Each source loads once, fails alone, and is retried only when asked.
import { api, put, file, storage, frozen, Trouble } from './core.js';
import * as M from './math.js';
import { SAMPLE } from './sample.js';

export const S = { book: null, sample: false, today: null, contact: true, where: '', quotes: {}, quotesAt: null, places: new Map(), data: {}, bad: {}, trouble: null };
const wait = {}, ears = new Set();
let queued = false;
export function changed() { if (queued) return; queued = true; (globalThis.requestAnimationFrame || setTimeout)(() => { queued = false; for (const f of [...ears]) f(); }); }
export function listen(f) { ears.add(f); return () => ears.delete(f); }

const PATH = { prices: 'prices?sym=', watch: 'watch?sym=', insiders: 'insiders?sym=', fund: 'fund?sym=', fineprint: 'fineprint?sym=', suppliers: 'suppliers?sym=', storm: 'storm?sym=', register: 'register', storms: 'storms', ahead: 'ahead' };
const key = (kind, sym) => (sym ? kind + ':' + sym : kind);
export const got = (kind, sym) => S.data[key(kind, sym)] ?? null;
export const failed = (kind, sym) => S.bad[key(kind, sym)] ?? null;
export const loading = (kind, sym) => !!wait[key(kind, sym)];
export function need(kind, sym) {
  const k = key(kind, sym);
  if (S.data[k]) return Promise.resolve(S.data[k]);
  if (S.bad[k]) return Promise.resolve(null);
  return wait[k] ??= api(PATH[kind] + (sym ? encodeURIComponent(sym) : '')).then((d) => (S.data[k] = d)).catch((e) => {
    if (e.code === 'contact') S.contact = false;
    S.bad[k] = e; return null;
  }).finally(() => { delete wait[k]; changed(); });
}
export function retry() { S.bad = {}; changed(); }

export const symbols = () => [...new Set((S.book?.positions || []).map((p) => p.sym))];
export async function price(extra = []) {
  const syms = [...new Set([...symbols(), ...extra])];
  if (!syms.length) return;
  try { const d = await api('quotes?syms=' + syms.map(encodeURIComponent).join(',')); for (const q of d.quotes) S.quotes[q.sym] = q; S.quotesAt = d.as_of; S.trouble = null; }
  catch (e) { S.trouble = e; }
  changed();
}
const who = {};
export async function identify(syms) {
  const miss = syms.filter((s) => !who[s]);
  if (miss.length) try { Object.assign(who, (await api('who?syms=' + miss.map(encodeURIComponent).join(','))).who); } catch (e) { if (e.code === 'contact') S.contact = false; }
  changed();
  return who;
}
export const kinds = who;

export async function start() {
  const [status, places] = await Promise.all([frozen ? { contact: true, today: frozen, file: '' } : api('status'), file('places.json')]);
  Object.assign(S, { today: status.today, contact: status.contact, where: status.file });
  for (const [sym, name, sector, city, lat, lon] of places.companies) S.places.set(sym, { sym, name, sector, city, at: [lat, lon] });
  if (frozen) { S.book = structuredClone(SAMPLE); S.sample = true; }
  else try { S.book = await api('book'); } catch (e) { S.book = { v: 1, positions: [], seen: null, rates: {} }; S.trouble = e; S.locked = true; }
}
export function useSample() { S.book = structuredClone(SAMPLE); S.sample = true; changed(); return refresh(); }
export async function leaveSample() { S.sample = false; S.book = frozen ? { v: 1, positions: [], seen: null, rates: {} } : await api('book'); changed(); return refresh(); }
export async function saveBook(next) {
  if (S.locked) throw new Trouble('Your holdings file couldn’t be read, so nothing was written over it. Fix or move the file, then reopen Amon Sûl.', 'locked');
  S.book = S.sample ? next : await put('book', next);
  changed(); return refresh();
}
export async function refresh() { const s = symbols(); await Promise.all([price(), s.length ? identify(s) : null]); }

// ---- derived -------------------------------------------------------------------------------------------------
const TAIL = /[,.]?\s+(incorporated|inc|corporation|corp|company|co|limited|ltd|plc|llc|n\.?v|s\.?a|class [a-c]|common stock|holdings?|group|the)\.?$/i;
export function nameOf(sym, fallback) {
  if (sym && who[sym]?.kind === 'fund') return sym;      // people know funds by their ticker
  const p = S.places.get(sym); if (p) return p.name;
  let s = String(fallback || S.quotes[sym]?.name || sym || '').replace(/\/(the|[a-z]{2,3})\/?$/i, '').trim();
  for (let i = 0; i < 3 && TAIL.test(s); i++) s = s.replace(TAIL, '');
  if (s === s.toUpperCase() && /[A-Z]{5}/.test(s)) s = s.toLowerCase().replace(/(^|[\s&-])([a-z])/g, (_, a, b) => a + b.toUpperCase());
  return s || sym;
}
/** For tight spots, where a long name would wrap: its ticker. */
export const brief = (sym) => { const n = nameOf(sym); return n.length > 17 ? sym : n; };
export function holdings() { const v = M.valued(S.book?.positions || [], S.quotes); return { ...v, list: M.bySymbol(v.rows) }; }
export function through() {
  const h = holdings(), funds = {};
  let pending = 0;
  for (const x of h.list) if (who[x.sym]?.kind === 'fund') { const f = got('fund', x.sym); if (f) funds[x.sym] = f; else if (!failed('fund', x.sym)) { pending++; need('fund', x.sym); } }
  const t = M.lookThrough(h.rows, who, funds);
  for (const x of t.list) x.label = nameOf(x.sym, x.name);
  return { ...t, funds, pending, held: h };
}
/** Companies worth reading an annual report for: the largest once funds are opened up. */
export const largest = (t, n = 25) => t.list.filter((x) => x.sym && x.k.startsWith('cik:')).slice(0, n);
export function links(t, n) {
  const rows = [...(got('register')?.links || [])]; let read = 0, missing = 0;
  const big = largest(t, n);
  for (const x of big) { const s = got('suppliers', x.sym); if (s) { read++; rows.push(...s.links); } else if (failed('suppliers', x.sym)) missing++; }
  return { rows, read, missing, of: big.length };
}
export const theme = { get: () => storage.get('theme') || 'auto', set(v) { storage.set('theme', v); apply(); } };
export function apply() { const t = theme.get(); if (t === 'auto') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t; window.dispatchEvent(new Event('amon:theme')); }
