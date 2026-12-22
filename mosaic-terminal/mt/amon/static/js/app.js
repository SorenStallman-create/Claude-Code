import { $, $$, esc, day, api, frozen, storage } from './core.js';
import { S, start, refresh, leaveSample, listen, changed, theme, apply, retry, symbols, nameOf, price } from './state.js';
import { contactForm } from './forms.js';
import * as watch from './view-watch.js';
import * as holdings from './view-holdings.js';
import * as supply from './view-supply.js';
import * as storms from './view-storms.js';
import * as company from './view-company.js';

const PLACES = [['watch', 'Watch', watch], ['holdings', 'Holdings', holdings], ['supply', 'Supply', supply], ['storms', 'Storms', storms]];
const main = $('#main'), nav = $('#places');
let leave = null, here = '';
apply();

function route() {
  const [, a = 'watch', b] = (location.hash || '#/watch').split('/');
  let sym = null; try { sym = b ? decodeURIComponent(b).toUpperCase() : null; } catch { /* a broken link opens Watch */ }
  const known = a === 'company' && /^[A-Z0-9^.=-]{1,12}$/.test(sym || '') ? ['company', nameOf(sym), company] : PLACES.find((p) => p[0] === a) || PLACES[0];
  const at = known[0] + (sym || ''); if (at === here) return;
  leave?.(); const first = !here; here = at;
  const root = document.createElement('div'); root.className = 'place'; main.replaceChildren(root); scrollTo(0, 0);
  document.title = `${known[1]} · Amon Sûl`;
  for (const l of $$('a', nav)) if (l.hash === '#/' + known[0]) l.setAttribute('aria-current', 'page'); else l.removeAttribute('aria-current');
  leave = known[2].mount(root, sym);
  if (!first) main.focus({ preventScroll: true });
}

// ---- finding a company
const box = $('#find'), hits = $('#hits'); let rows = [], sel = 0, turn = 0, timer;
function show() {
  hits.hidden = !rows.length; box.setAttribute('aria-expanded', String(!!rows.length));
  hits.innerHTML = rows.map((r, i) => `<li role="option" id="hit${i}" aria-selected="${i === sel}" data-sym="${esc(r.sym)}"><b>${esc(r.name)}</b><span>${esc(r.sym)}</span></li>`).join('');
  if (rows.length) box.setAttribute('aria-activedescendant', 'hit' + sel); else box.removeAttribute('aria-activedescendant');
}
box.addEventListener('input', () => {
  const t = box.value.trim(), low = t.toLowerCase(), mine = ++turn; clearTimeout(timer); sel = 0;
  if (!t) { rows = []; return show(); }
  const score = (p) => (p.sym.toLowerCase() === low ? 0 : p.name.toLowerCase().startsWith(low) ? 1 : p.sym.toLowerCase().startsWith(low) ? 2 : p.name.toLowerCase().includes(low) ? 3 : 9);
  const pool = frozen ? symbols().map((s) => ({ sym: s, name: nameOf(s) })) : [...S.places.values()];
  rows = pool.map((p) => [score(p), p]).filter((x) => x[0] < 9).sort((a, b) => a[0] - b[0]).slice(0, 7).map((x) => ({ sym: x[1].sym, name: x[1].name })); show();
  if (!frozen) timer = setTimeout(async () => { try { const d = await api('search?q=' + encodeURIComponent(t)); if (mine !== turn) return; const have = new Set(rows.map((r) => r.sym)); rows = [...rows, ...d.results.filter((r) => !have.has(r.sym)).map((r) => ({ sym: r.sym, name: r.name || r.sym }))].slice(0, 8); show(); } catch { /* the built-in list still works */ } }, 220);
});
const open = (sym) => { if (!sym) return; ++turn; clearTimeout(timer); rows = []; box.value = ''; show(); box.blur(); location.hash = '#/company/' + encodeURIComponent(sym); };
box.addEventListener('keydown', (e) => {
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { if (rows.length) { e.preventDefault(); sel = (sel + (e.key === 'ArrowDown' ? 1 : rows.length - 1)) % rows.length; show(); } }
  else if (e.key === 'Enter') { e.preventDefault(); open(rows[sel]?.sym || (/^[A-Za-z0-9^.=-]{1,12}$/.test(box.value.trim()) && !frozen ? box.value.trim().toUpperCase() : null)); }
  else if (e.key === 'Escape') { rows = []; box.value = ''; show(); box.blur(); }
});
box.addEventListener('blur', () => setTimeout(() => { rows = []; show(); }, 150));
hits.addEventListener('pointerdown', (e) => { const l = e.target.closest('li'); if (l) { e.preventDefault(); open(l.dataset.sym); } });

// ---- light and settings
const dialog = $('#settings');
const night = () => (theme.get() === 'auto' ? matchMedia('(prefers-color-scheme: dark)').matches : theme.get() === 'night');
$('#light').onclick = () => { theme.set(night() ? 'day' : 'night'); };
$('#gear').onclick = () => {
  $('.sheet', dialog).innerHTML = `<header class="bar"><h2>Settings</h2><button class="btn quiet" data-close>Close</button></header>
    <h3>Light</h3><div class="seg" role="group" aria-label="Light">${[['auto', 'Follow this computer'], ['day', 'Day'], ['night', 'Night']].map(([k, n]) => `<button data-theme-to="${k}" aria-pressed="${theme.get() === k}">${n}</button>`).join('')}</div>
    <h3>Movement</h3><label class="tick"><input type="checkbox" data-still ${document.documentElement.dataset.still === 'yes' ? 'checked' : ''}> Keep everything still</label>
    ${frozen ? '' : `<div class="slot-mail">${S.contact ? '<h3>SEC contact</h3><p class="fine">Set. <button class="btn quiet" data-mail>Change it</button></p>' : ''}</div><h3>Your file</h3><p class="fine">${esc(S.where)}</p>`}
    <h3>Keys</h3><dl class="keys2"><dt>1 to 4</dt><dd>Watch, Holdings, Supply, Storms</dd><dt>/</dt><dd>Find a company</dd><dt>L</dt><dd>Day or night</dd><dt>← →</dt><dd>Read a drawing day by day</dd></dl>
    <h3>What this is</h3><p class="fine">Research, not advice. It reads public sources and shows arithmetic. It can’t place orders and has no account to sign in to. Prices from Yahoo Finance may be delayed about 15 minutes.</p>`;
  dialog.showModal(); if (!frozen && !S.contact) contactForm($('.slot-mail', dialog));
};
dialog.addEventListener('click', (e) => {
  if (e.target === dialog || e.target.closest('[data-close]')) dialog.close();
  const t = e.target.closest('[data-theme-to]'); if (t) { theme.set(t.dataset.themeTo); $$('[data-theme-to]', dialog).forEach((b) => b.setAttribute('aria-pressed', String(b === t))); }
  if (e.target.closest('[data-mail]')) { const el = $('.slot-mail', dialog); el.innerHTML = ''; contactForm(el); }
});
const quiet = (on) => { if (on) document.documentElement.dataset.still = 'yes'; else delete document.documentElement.dataset.still; storage.set('still', on ? 'yes' : 'no'); };
dialog.addEventListener('change', (e) => { if (e.target.matches('[data-still]')) quiet(e.target.checked); });
if (storage.get('still') === 'yes') quiet(true);

document.addEventListener('keydown', (e) => {
  if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || e.target.closest('input,textarea,select,dialog') || dialog.open) return;
  if (e.key === '/') { e.preventDefault(); box.focus(); } else if (e.key === 'l' || e.key === 'L') $('#light').click(); else if (PLACES[+e.key - 1]) location.hash = '#/' + PLACES[+e.key - 1][0];
});

// ---- the strip at the top: only ever says something that matters
const strip = $('#strip');
function banner() {
  const bits = [];
  if (S.sample) bits.push(frozen ? `<span><b>Preview.</b> Made-up holdings, real market data saved ${day(frozen, true)}.</span>` : '<span><b>Sample holdings.</b> The market data is real, the holdings are not.</span><button class="btn" data-own>Use my own</button>');
  if (S.trouble) bits.push(`<span>${esc(S.trouble.message)}</span><button class="btn" data-retry>Try again</button>`);
  strip.hidden = !bits.length; strip.innerHTML = bits.join('');
}
strip.addEventListener('click', (e) => { if (e.target.closest('[data-own]')) leaveSample(); if (e.target.closest('[data-retry]')) { S.trouble = null; retry(); refresh(); } });

(async () => {
  try { await Promise.all([start(), document.fonts?.load('600 14px "Encode Sans"').catch(() => {})]); }
  catch (e) { main.innerHTML = `<section class="sky short"><div class="say"><h1>Amon Sûl couldn’t start</h1><p class="lede">${esc(e.message)}</p></div></section>`; return; }
  listen(banner); banner(); route(); addEventListener('hashchange', route); await refresh();
  if (!frozen) setInterval(() => { if (!document.hidden) price(); }, 60000);
})();
export { changed };
