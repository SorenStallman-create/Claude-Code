import { $, $$, esc, plural, count, list, frozen } from './core.js';
import { S, saveBook, retry, refresh } from './state.js';
import { put } from './core.js';
import { readBroker } from './math.js';

const uid = () => Array.from(crypto.getRandomValues(new Uint8Array(6)), (b) => b.toString(16).padStart(2, '0')).join('');
const number = (v) => { const t = String(v).replace(/[$,\s]/g, ''); return t === '' ? null : Number(t); };
const said = (el, m, bad) => { el.textContent = m; el.classList.toggle('bad', !!bad); };

/** Add or edit one purchase. */
export function addForm(el, p = null, done = () => {}) {
  const id = p?.id || uid(), v = (x) => esc(x ?? '');
  el.innerHTML = `<form class="add" novalidate><label>Ticker<input name="sym" value="${v(p?.sym)}" maxlength="12" autocomplete="off" autocapitalize="characters" spellcheck="false" required placeholder="NVDA"></label>
    <label>Shares<input name="shares" value="${v(p?.shares)}" inputmode="decimal" autocomplete="off" required placeholder="10"></label>
    <label><span>Cost per share <i>optional</i></span><input name="cost" value="${v(p?.cost)}" inputmode="decimal" autocomplete="off" placeholder="120.50"></label>
    <label><span>Bought on <i>optional</i></span><input name="bought" type="date" value="${v(p?.bought)}" max="${S.today}"></label>
    ${p ? `<label>Light a beacon below<input name="below" value="${v(p.below)}" inputmode="decimal" placeholder="price"></label><label>Light a beacon above<input name="above" value="${v(p.above)}" inputmode="decimal" placeholder="price"></label>
    <label class="wide">Why do you own it?<textarea name="why" rows="2" maxlength="600" placeholder="One sentence. It comes back when something serious happens.">${v(p.why)}</textarea></label>` : ''}
    <div class="go"><button class="btn main">${p ? 'Save' : 'Add'}</button>${p ? '<button type="button" class="btn" data-cancel>Cancel</button><button type="button" class="btn quiet" data-remove>Remove</button>' : ''}<p class="msg" role="status"></p></div></form>`;
  const f = $('form', el), msg = $('.msg', el);
  f.onsubmit = async (e) => {
    e.preventDefault();
    const g = (n) => f.elements[n]?.value ?? '', row = { id, sym: g('sym').trim().toUpperCase().replace(/^([A-Z]+)\.([A-Z])$/, '$1-$2'), shares: number(g('shares')), cost: number(g('cost')), bought: g('bought') || null, why: p ? g('why').trim() : '', below: p ? number(g('below')) : null, above: p ? number(g('above')) : null };
    if (!/^(?=.*[A-Z0-9])[A-Z0-9^.=-]{1,12}$/.test(row.sym)) { f.elements.sym.focus(); return said(msg, 'Enter a ticker, for example NVDA.', true); }
    if (!(row.shares > 0)) { f.elements.shares.focus(); return said(msg, 'Enter how many shares you own.', true); }
    for (const k of ['cost', 'below', 'above']) if (row[k] != null && !(row[k] >= 0)) { f.elements[k].focus(); return said(msg, 'Enter a price as a number, or leave it empty.', true); }
    const rows = S.book.positions, at = rows.findIndex((x) => x.id === id);
    try { said(msg, 'Saving…'); await saveBook({ ...S.book, positions: at < 0 ? [...rows, row] : rows.map((x) => (x.id === id ? row : x)) }); if (!p && el.isConnected) { f.reset(); f.elements.sym.focus(); said(msg, `${row.sym} added.`); } done(); }
    catch (err) { said(msg, err.message, true); }
  };
  if (p) { $('[data-cancel]', el).onclick = done; $('[data-remove]', el).onclick = async () => { try { await saveBook({ ...S.book, positions: S.book.positions.filter((x) => x.id !== id) }); done(); } catch (err) { said(msg, err.message, true); } }; }
}

/** Read a broker's positions file on this computer and show it before anything is saved. */
export function importButton(el) {
  el.innerHTML = '<label class="btn">Import a broker file<input type="file" accept=".csv,.tsv,.txt,text/csv" class="sr"></label><details class="paste"><summary>or paste the rows</summary><textarea rows="4" aria-label="Rows from your broker or a spreadsheet, with a header row" placeholder="Symbol, Shares, Cost per share"></textarea></details><div class="check" role="status"></div>';
  const input = $('input', el), out = $('.check', el);
  const paste = $('textarea', el);
  paste.oninput = () => { if (paste.value.includes('\n')) check(paste.value); };
  input.onchange = async () => {
    const f = input.files[0]; input.value = '';
    if (!f) return;
    if (f.size > 2e6) return (out.innerHTML = '<p class="bad">That file is too large to be a positions list.</p>');
    check(await f.text());
  };
  const check = (text) => {
    const r = readBroker(text);
    if (r.error) return (out.innerHTML = `<p class="bad">${esc(r.error)}</p>`);
    const had = S.book.positions.length && !S.sample;
    out.innerHTML = `<p>Found ${count(r.positions.length)} ${plural(r.positions.length, 'position')}: ${esc(list(r.positions.slice(0, 8).map((p) => `${p.sym} (${p.shares.toLocaleString('en-US')})`)))}${r.positions.length > 8 ? ` and ${count(r.positions.length - 8)} more` : ''}.${r.skipped.length ? ` Skipped cash, options and anything else that isn’t a share: ${esc(list([...new Set(r.skipped)].slice(0, 5)))}.` : ''} Account numbers were not kept.</p>
      <button class="btn main" data-do="add">${had ? 'Add to what’s here' : 'Use these'}</button>${had ? '<button class="btn" data-do="swap">Replace what’s here</button>' : ''}<p class="msg" role="status"></p>`;
    for (const b of $$('[data-do]', out)) b.onclick = async () => {
      const rows = r.positions.map((p) => ({ ...p, id: uid() }));
      try { const keep = b.dataset.do === 'add' && had ? S.book.positions : []; if (S.sample) S.sample = !!frozen; await saveBook({ ...(had ? S.book : { v: 1, seen: null, rates: {} }), positions: [...keep, ...rows] }); }
      catch (e) { said($('.msg', out), e.message, true); }
    };
  };
}

export function contactForm(el) {
  if (!el || $('form', el)) return;
  el.innerHTML = '<form class="mail" novalidate><h2>One thing first</h2><p>The SEC asks every program for a contact email before it answers. It is sent to sec.gov with each request and nowhere else.</p><label>Your email<input name="email" type="email" autocomplete="email" placeholder="you@example.com"></label><button class="btn main">Save</button><p class="msg" role="status"></p></form>';
  $('form', el).onsubmit = async (e) => { e.preventDefault(); const m = $('.msg', el); try { await put('contact', { email: e.target.elements.email.value.trim() }); S.contact = true; el.innerHTML = ''; retry(); refresh(); } catch (err) { said(m, err.message, true); } };
}
