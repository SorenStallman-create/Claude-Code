// Pure arithmetic. No page, no network, no clock: every function takes what it needs, so every figure on screen can be tested.

export const sum = (rows, f = (x) => x) => rows.reduce((t, x) => t + f(x), 0);
const DAY = 86400000;
export const daysBetween = (a, b) => Math.round((Date.parse(b + 'T00:00:00Z') - Date.parse(a + 'T00:00:00Z')) / DAY);
export const addDays = (d, n) => new Date(Date.parse(d + 'T00:00:00Z') + n * DAY).toISOString().slice(0, 10);

// ---- positions ----------------------------------------------------------------------------------------------
/** Positions with a live price attached. One with no price keeps value null and is never counted as zero. */
export function valued(positions, quotes) {
  const rows = positions.map((p) => {
    const q = quotes[p.sym], price = q && Number.isFinite(q.price) && (!q.currency || q.currency === 'USD') ? q.price : null;
    const value = price == null ? null : price * p.shares;
    return { ...p, price, value, day: price == null || !Number.isFinite(q.prev_close) ? null : (price - q.prev_close) * p.shares,
      gain: value == null || p.cost == null ? null : (price - p.cost) * p.shares, foreign: !!(q && q.currency && q.currency !== 'USD') };
  });
  const total = sum(rows, (r) => r.value ?? 0);
  for (const r of rows) r.weight = total && r.value != null ? r.value / total : null;
  return { rows, total, unpriced: rows.filter((r) => r.value == null).map((r) => r.sym) };
}

/** One entry per ticker, so two purchases of the same stock are watched once. */
export function bySymbol(rows) {
  const m = new Map();
  for (const r of rows) {
    const x = m.get(r.sym);
    if (!x) m.set(r.sym, { sym: r.sym, value: r.value, weight: r.weight, shares: r.shares, lots: [r] });
    else { x.value = x.value == null || r.value == null ? null : x.value + r.value; x.weight = (x.weight ?? 0) + (r.weight ?? 0); x.shares += r.shares; x.lots.push(r); }
  }
  return [...m.values()].sort((a, b) => (b.value ?? -1) - (a.value ?? -1));
}

// ---- looking through funds ----------------------------------------------------------------------------------
/** Split every dollar down to the company it ends up in. Funds that can't be looked through honestly stay whole. */
export function lookThrough(rows, who, funds) {
  const total = sum(rows, (r) => r.value ?? 0), out = new Map();
  let rest = 0;
  const add = (k, sym, name, dollars, via) => {
    const x = out.get(k) || out.set(k, { k, sym, name, direct: 0, via: {}, dollars: 0 }).get(k);
    x.dollars += dollars; x.sym ??= sym; x.name ??= name;
    if (via) x.via[via] = (x.via[via] || 0) + dollars; else x.direct += dollars;
  };
  const whole = [];
  for (const r of rows) {
    if (r.value == null) continue;
    const f = funds[r.sym];
    if (f && !f.opaque) {
      for (const h of f.holdings) add(h.k, h.sym, h.name, r.value * h.pct / 100, r.sym);
      rest += r.value * Math.max(0, 100 - f.stock_pct) / 100;
    } else {
      const id = who[r.sym];
      if (id?.kind === 'fund' && !whole.includes(r.sym)) whole.push(r.sym);
      add(id?.k || 'sym:' + r.sym, id?.sym || r.sym, null, r.value, null);
    }
  }
  const list = [...out.values()].map((x) => ({ ...x, weight: total ? x.dollars / total : 0, hidden: x.dollars - x.direct })).sort((a, b) => b.dollars - a.dollars);
  return { list, total, rest, whole };
}

/** How many equal-sized companies this mix is as concentrated as (one over the sum of squared weights). */
export const effective = (list) => { const s = sum(list, (x) => x.weight * x.weight); return s > 0 ? 1 / s : 0; };

/** The fewest companies that together make up at least `share` of the money. */
export function fewest(list, share) {
  let t = 0;
  for (let i = 0; i < list.length; i++) { t += list[i].weight; if (t >= share - 1e-9) return { n: i + 1, share: t }; }
  return null;
}

/** How much of two funds is the same thing: the sum, company by company, of the smaller weight. */
export function overlap(a, b) {
  const m = new Map(a.holdings.map((h) => [h.k, h.pct]));
  let pct = 0, n = 0;
  for (const h of b.holdings) if (m.has(h.k)) { n++; pct += Math.min(h.pct, m.get(h.k)); }
  return { pct, n };
}

// ---- suppliers ----------------------------------------------------------------------------------------------
/** For each supplier: how much of the money sits in companies whose OWN reports name it. A supplier boasting about a big
 *  customer says nothing about whether that customer depends on it, so those links are left out here. */
export function leaning(list, links) {
  const bySym = new Map(list.filter((x) => x.sym).map((x) => [x.sym, x])), out = new Map();
  for (const l of links) {
    const held = bySym.get(l.to);
    if (!held || l.by === l.to || l.from !== l.to) continue;
    const s = out.get(l.by) || out.set(l.by, { sym: l.by, weight: 0, dollars: 0, to: [] }).get(l.by);
    if (s.to.some((t) => t.sym === l.to)) continue;
    s.to.push({ sym: l.to, weight: held.weight, dollars: held.dollars, link: l }); s.weight += held.weight; s.dollars += held.dollars;
  }
  for (const s of out.values()) s.to.sort((a, b) => b.weight - a.weight);
  return [...out.values()].sort((a, b) => b.weight - a.weight || b.to.length - a.to.length);
}

// ---- tax ----------------------------------------------------------------------------------------------------
/** First day a sale counts as long-term in the US: the day after the one-year anniversary of the purchase. */
export function longTermFrom(bought) {
  const [y, m, d] = bought.split('-').map(Number), a = new Date(Date.UTC(y + 1, m - 1, d));
  if (a.getUTCMonth() !== m - 1) a.setUTCDate(1);          // bought Feb 29: the anniversary is Mar 1
  return addDays(a.toISOString().slice(0, 10), 1);
}
export function taxClock(row, today, rates) {
  if (!row.bought || row.gain == null) return null;
  const from = longTermFrom(row.bought), left = Math.max(0, daysBetween(today, from)), long = left === 0;
  const known = rates?.short != null && rates?.long != null;
  return { from, left, long, gain: row.gain, extra: !long && row.gain > 0 && known ? row.gain * (rates.short - rates.long) / 100 : null };
}

// ---- storms -------------------------------------------------------------------------------------------------
/** Today's holdings carried through one past fall, bought and held. Holdings without a path are left out and named. */
export function throughStorm(holdings, replays, id) {
  const used = [], missing = [];
  for (const h of holdings) {
    const s = replays[h.sym]?.storms?.[id];
    if (h.value == null || !s) missing.push(h.sym); else used.push({ ...h, s });
  }
  const start = sum(used, (h) => h.value);
  if (!start) return null;
  const n = used[0].s.path.length, path = Array.from({ length: n }, (_, k) => sum(used, (h) => h.value * h.s.path[k]) / start);
  const end = sum(used, (h) => h.value * h.s.end) / start;
  const parts = used.map((h) => ({ sym: h.sym, value: h.value, end: h.s.end, real: h.s.real, lost: h.value * (h.s.end - 1) })).sort((a, b) => a.lost - b.lost);
  return { path, end, start, lost: start * (end - 1), parts, missing, standin: sum(parts.filter((p) => !p.real), (p) => p.value) / start };
}
/** One company falls by `drop` (0 to 1) and nothing else moves. */
export function oneFalls(item, drop, total) {
  return { lost: item.dollars * drop, direct: item.direct * drop, funds: item.hidden * drop, share: total ? item.dollars * drop / total : 0 };
}

// ---- the ridge ----------------------------------------------------------------------------------------------
/** What today's holdings would have been worth on each past day, against the same money in the market. Both start at 1. */
export function ridge(holdings, prices, market, sessions) {
  const m = prices[market];
  if (!m) return null;
  const used = holdings.filter((h) => h.value != null && prices[h.sym]), missing = holdings.filter((h) => !prices[h.sym]).map((h) => h.sym);
  let dates = m.dates.slice(-sessions);
  const maps = used.map((h) => new Map(prices[h.sym].dates.map((d, i) => [d, prices[h.sym].adj[i]])));
  // Start where every holding has a price; a day one of them is missing borrows its last close.
  const first = Math.max(0, ...maps.map((mm) => { const i = dates.findIndex((d) => mm.has(d)); return i < 0 ? dates.length : i; }));
  dates = dates.slice(first);
  if (dates.length < 2 || !used.length) return null;
  const mk = new Map(m.dates.map((d, i) => [d, m.adj[i]]));
  const units = used.map((h, i) => h.value / lastOf(maps[i], dates));
  const carry = used.map(() => null);
  const own = dates.map((d) => used.reduce((t, h, i) => { const p = maps[i].get(d); if (p != null) carry[i] = p; return t + units[i] * carry[i]; }, 0));
  return { dates, own: own.map((v) => v / own[0]), market: dates.map((d) => mk.get(d) / mk.get(dates[0])), value: own, missing, late: first > 0 };
}
function lastOf(map, dates) { for (let i = dates.length - 1; i >= 0; i--) if (map.has(dates[i])) return map.get(dates[i]); return 1; }

// ---- events -------------------------------------------------------------------------------------------------
/** A filing and a big move on the same day are one story. Keep both facts, side by side, and claim no cause. */
export function stories(events) {
  const gone = new Set(), out = [];
  for (const e of events) {
    if (e.kind !== 'move') continue;
    const f = events.find((x) => x.kind === 'filing' && x.level >= 2 && x.date === e.date && x.sym === e.sym && !gone.has(x.id));
    if (f) { gone.add(e.id); gone.add(f.id); out.push({ ...f, level: Math.max(e.level, f.level), move: e }); }
  }
  for (const e of events) if (!gone.has(e.id)) out.push(e);
  return out;
}
/** Several funds jumping on one day is one piece of news about the market, not one per fund. `funds` is in order of size. */
export function together(events, funds, join) {
  const days = new Map(), out = [];
  for (const e of events) if (e.kind === 'move' && funds.includes(e.sym)) (days.get(e.date) || days.set(e.date, []).get(e.date)).push(e); else out.push(e);
  for (const g of days.values()) {
    g.sort((a, b) => funds.indexOf(a.sym) - funds.indexOf(b.sym));
    if (g.length === 1 || g.some((e) => e.pct > 0) && g.some((e) => e.pct < 0)) { out.push(...g); continue; }
    out.push({ ...g[0], level: Math.max(...g.map((e) => e.level)), syms: g.map((e) => e.sym), pct: g[0].pct, title: `${g[0].pct > 0 ? 'rose' : 'fell'} ${join(g.map((e) => Math.abs(e.pct).toFixed(1) + '%'))}`,
      text: g.map((e) => `${e.sym}: ${e.text.replace(/^Its usual/, 'usual')}`).join(' ') });
  }
  return out;
}
export const rank = (a, b) => b.level - a.level || (a.date < b.date ? 1 : a.date > b.date ? -1 : 0) || (b.weight ?? 0) - (a.weight ?? 0);
/** Lines a person drew for themselves. */
export function crossed(p) {
  if (p.price == null) return null;
  if (p.below != null && p.price < p.below) return { side: 'below', line: p.below };
  if (p.above != null && p.price > p.above) return { side: 'above', line: p.above };
  return null;
}

// ---- broker files -------------------------------------------------------------------------------------------
export function csvRows(text) {
  const rows = []; let row = [], cell = '', quoted = false;
  const t = text.replace(/^\uFEFF/, '');
  for (let i = 0; i < t.length; i++) {
    const c = t[i];
    if (quoted) { if (c === '"') { if (t[i + 1] === '"') { cell += '"'; i++; } else quoted = false; } else cell += c; }
    else if (c === '"') quoted = true;
    else if (c === ',' || c === '\t' || c === ';' && !text.includes(',')) { row.push(cell); cell = ''; }
    else if (c === '\n' || c === '\r') { if (c === '\r' && t[i + 1] === '\n') i++; row.push(cell); rows.push(row); row = []; cell = ''; }
    else cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  return rows.map((r) => r.map((c) => c.trim()));
}
const amount = (s) => { const t = String(s ?? '').replace(/[$,\s+]/g, '').replace(/^\((.*)\)$/, '-$1'); return /^-?\d*\.?\d+$/.test(t) ? Number(t) : null; };
const dateOf = (s) => {
  let m = /^(\d{4})-(\d\d)-(\d\d)/.exec(s || ''); if (m) return `${m[1]}-${m[2]}-${m[3]}`;
  m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})/.exec(s || ''); return m ? `${m[3]}-${m[1].padStart(2, '0')}-${m[2].padStart(2, '0')}` : null;
};
/** Read a positions export from any broker that has a symbol and a quantity column. Account numbers are never kept. */
export function readBroker(text) {
  const rows = csvRows(text), norm = (s) => s.toLowerCase().replace(/[^a-z]+/g, ' ').trim();
  const at = rows.findIndex((r) => { const h = r.map(norm); return h.some((c) => /^(symbol|ticker|symbol cusip)$/.test(c)) && h.some((c) => /^(quantity|qty|shares|qty quantity|share quantity|units)( |$)/.test(c)); });
  if (at < 0) return { positions: [], skipped: [], error: 'No column called Symbol next to one called Quantity or Shares. Export “positions” or “holdings” from your broker, not activity.' };
  const head = rows[at].map(norm), col = (...rx) => { for (const r of rx) { const i = head.findIndex((h) => r.test(h)); if (i >= 0) return i; } return -1; };
  const S = col(/^(symbol|ticker|symbol cusip)$/), Q = col(/^(quantity|qty|shares|qty quantity|share quantity|units)( |$)/);
  const EACH = col(/^average cost( basis| share)?$/, /^(avg|average) (price|cost)/, /^cost (per )?share$/, /^unit cost$/, /^purchase price$/, /^price paid/), ALL = col(/^cost basis total$/, /^total cost( basis)?$/, /^cost basis$/, /^cost$/);
  const D = col(/^(date acquired|acquired|purchase date|open date|acquisition date|trade date)/);
  const positions = [], skipped = [];
  for (const r of rows.slice(at + 1)) {
    const raw = (r[S] || '').toUpperCase().replace(/\*+$/, '').trim(), shares = amount(r[Q]);
    if (!raw && shares == null) continue;
    const sym = raw.replace(/^([A-Z]+)[./]([A-Z])$/, '$1-$2');
    if (!/^[A-Z][A-Z0-9-]{0,9}$/.test(sym) || /^(SPAXX|FDRXX|FZFXX|FCASH|CORE|SWVXX|SNVXX|VMFXX|VMRXX|CASH|USD|TOTAL|ACCOUNT|PENDING)/.test(sym) || !shares || shares < 0) {
      if (raw || shares != null) skipped.push(raw || 'a row with no symbol');
      continue;
    }
    const each = EACH >= 0 ? amount(r[EACH]) : null, all = ALL >= 0 ? amount(r[ALL]) : null;
    positions.push({ sym, shares, cost: each ?? (all == null ? null : Math.round(all / shares * 1e4) / 1e4), bought: D >= 0 ? dateOf(r[D]) : null, why: '', below: null, above: null });
  }
  return { positions, skipped, error: positions.length ? null : 'No stock or fund positions in that file.' };
}
