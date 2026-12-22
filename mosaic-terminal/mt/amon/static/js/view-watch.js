import { $, $$, esc, usd, signed, day, count, plural, list, delta, frozen } from './core.js';
import { S, need, got, failed, holdings, through, nameOf, brief, kinds, saveBook, useSample, listen } from './state.js';
import * as M from './math.js';
import { draw, bare } from './scene.js';
import { item, short, lines, whoOf } from './events.js';
import { addForm, importButton, contactForm } from './forms.js';

const SPAN = 126;
let range = 'since';

export function everything() {
  const h = holdings(), out = []; let done = 0;
  for (const x of h.list) {
    need('watch', x.sym);
    const w = got('watch', x.sym);
    if (w || failed('watch', x.sym)) done++;
    if (kinds[x.sym]?.kind === 'company') need('insiders', x.sym);
    if (w) out.push(...M.stories([...w.events, ...(got('insiders', x.sym)?.events || [])].map((e) => ({ ...e, sym: x.sym }))));
  }
  return { events: [...lines(h.rows), ...M.together(out, h.list.filter((x) => kinds[x.sym]?.kind === 'fund').map((x) => x.sym), list)], done, of: h.list.length, held: h };
}
const macro = (t) => (/minutes/i.test(t) ? ['Federal Reserve', 'meeting minutes'] : /FOMC|fed/i.test(t) ? ['Federal Reserve', 'rate decision'] : /consumer price/i.test(t) ? ['Inflation', 'CPI report']
  : /employment situation/i.test(t) ? ['Jobs', 'monthly report'] : [t.replace(/\s*\(.*\)$/, ''), 'report']);
export function ahead(h) {
  const out = [];
  for (const x of h.list) { const n = got('watch', x.sym)?.next_results; if (n) out.push({ date: n.date, sym: x.sym, name: brief(x.sym), full: nameOf(x.sym), text: `results, about ${day(n.date)}`, basis: '' }); }
  for (const e of got('ahead')?.events || []) { const [name, text] = macro(e.title); out.push({ date: e.date, name, text: `${text}, ${day(e.date)}`, what: text, basis: `${e.source} calendar${e.time_et ? ', ' + e.time_et + ' New York' : ''}.`, macro: true }); }
  return out.sort((a, b) => (a.date < b.date ? -1 : 1));
}

export function mount(root) {
  need('ahead'); need('prices', 'SPY');
  let animate = true, sceneKey = '';
  root.innerHTML = '<section class="sky watch"><div class="say"></div><div class="view"></div></section><div class="page"><div class="cols"><section class="feed" aria-label="What changed"></section><aside class="aside"></aside></div></div>';
  const say = $('.say', root), view = $('.view', root), feed = $('.feed', root), aside = $('.aside', root);

  function empty() {
    say.innerHTML = '<h1>Nothing on watch yet</h1><p class="lede">Tell the tower what you own. It reads the filings, prices and calendars, and lights a beacon only when something you own needs a look.</p>';
    if (+view.firstElementChild?.getAttribute('width') !== view.clientWidth || !view.querySelector('.tower:only-of-type')) view.innerHTML = bare(view.clientWidth, view.clientWidth < 720 ? 190 : 330);
    $('.legend', root)?.remove();
    if (feed.dataset.mode === 'empty') return;
    feed.dataset.mode = 'empty';
    feed.innerHTML = '<h2>Add what you own</h2><div class="slot-add"></div><p class="or">Or bring it all at once: <span class="slot-csv"></span></p><p class="fine">Your holdings stay in one file on this computer. Nothing is uploaded, and there is no account.</p>';
    aside.innerHTML = '<h2>Just looking?</h2><p>Open it with made-up holdings and real market data.</p><button class="btn" data-sample>Use sample holdings</button><div class="slot-mail"></div>';
    addForm($('.slot-add', feed)); importButton($('.slot-csv', feed)); if (!S.contact) contactForm($('.slot-mail', aside));
    $('[data-sample]', aside).onclick = () => useSample();
  }

  function render() {
    if (!S.book.positions.length) return empty();
    if (feed.dataset.mode === 'empty') { feed.dataset.mode = ''; animate = true; sceneKey = ''; }
    const { events, done, of, held } = everything(), t = through(), weights = new Map(t.list.map((x) => [x.k, x.weight]));
    for (const x of t.held.list) if (kinds[x.sym]?.kind === 'fund') weights.set(kinds[x.sym].k, x.weight);
    const prices = {}; for (const s of ['SPY', ...held.list.map((x) => x.sym)]) { need('prices', s); const p = got('prices', s); if (p) prices[s] = p; }
    const ready = done === of, since = range === 'since' ? S.book.seen || M.addDays(S.today, -30) : M.addDays(S.today, range === '30' ? -30 : -183);
    const fresh = events.filter((e) => e.level >= 2 && e.date >= since && (e.date > (S.book.seen && range === 'since' ? S.book.seen : '') || e.kind === 'line')).sort(M.rank);
    const lit = fresh.filter((e) => e.level === 3), rest = fresh.length - lit.length;
    const quiet = held.list.filter((x) => !fresh.some((e) => (e.syms || [e.sym]).includes(x.sym)) && got('watch', x.sym));

    // --- the sentence
    const when = range === 'since' ? (S.book.seen ? `since you last looked on ${day(S.book.seen)}` : 'in the last 30 days') : range === '30' ? 'in the last 30 days' : 'in the last six months';
    const names = [...new Set(lit.flatMap((e) => (e.syms || [e.sym]).map((x) => nameOf(x))))];
    const h1 = !ready ? 'Looking out' : lit.length ? `${count(lit.length, true)} ${plural(lit.length, 'beacon')} lit` : 'All quiet';
    const sub = !ready ? `${done} of ${of} names checked.` : lit.length ? `${list(names.length > 4 ? [...names.slice(0, 3), `${count(names.length - 3)} more`] : names)} ${names.length === 1 ? 'needs' : 'need'} a look. ${rest ? `${count(rest, true)} smaller ${plural(rest, 'thing')} below, all ` : 'All '}${when.replace('in the last', 'from the last')}.`
      : `Nothing serious ${when}.${rest ? ` ${count(rest, true)} smaller ${plural(rest, 'thing')} below.` : ''}`;
    const today = held.rows.every((r) => r.day != null) ? M.sum(held.rows, (r) => r.day) : null;
    say.innerHTML = `<h1>${h1}</h1><p class="lede">${esc(sub)}</p><p class="worth"><b>${held.total ? usd(held.total) : '…'}</b>${today != null && held.total ? ' ' + delta(today, `${usd(Math.abs(today))} (${signed(today / (held.total - today) * 100, 2)}%) last session`) : ''}${held.unpriced.length && Object.keys(S.quotes).length ? `<span>No US dollar price for ${esc(list(held.unpriced))}, so not counted.</span>` : ''}</p>`;

    // --- the view
    const R = M.ridge(held.list, prices, 'SPY', SPAN), k = [view.clientWidth, R?.dates.length, R?.missing.length, events.length, done, lit.length, range, Math.round(held.total), got('ahead') ? 1 : 0].join();
    if (R && k !== sceneKey && (ready || !sceneKey)) {
      sceneKey = k;
      const small = view.clientWidth < 720, box = say.getBoundingClientRect(), sky = $('.sky', root).getBoundingClientRect(), H = small ? 380 : Math.max(430, Math.min(560, innerHeight * 0.6));
      const inWindow = new Set(fresh.map((e) => e.id)), marks = events.filter((e) => e.level >= 2 && e.date >= R.dates[0]).sort(M.rank).slice(0, 18).map((e) => ({ date: e.date > R.dates.at(-1) ? R.dates.at(-1) : e.date, level: e.level, cold: !inWindow.has(e.id), name: whoOf(e), text: short(e), key: '#/company/' + encodeURIComponent(e.sym) }));
      const clearH = small ? 0 : Math.max(0, box.bottom - view.getBoundingClientRect().top + 14), measured = Math.max(...$$('h1,p', say).map((x) => { const r = document.createRange(); r.selectNodeContents(x); return r.getBoundingClientRect().right; })) - sky.left + 28;
      draw(view, { ridge: R, marks: ready ? marks : [], ahead: ready ? ahead(held).slice(0, 5) : [], height: H, gutter: parseFloat(getComputedStyle(root).getPropertyValue('--g')) || 40, clear: small ? null : { w: measured, h: clearH }, head: small ? 0 : 6,
        top: small ? 0.6 : 0.6, animate, nearName: 'today’s holdings', farName: 'S&P 500', label: `Six months of today’s holdings against the S&P 500.` });
      if (ready) animate = false;
    }
    if (!$('.legend', view.parentNode)) view.insertAdjacentHTML('afterend', '<p class="legend"><span><i class="k near"></i>Today’s holdings, as if held all along</span><span><i class="k far"></i>Same money in the S&amp;P 500</span><span class="fogk">Fog: the future isn’t drawn</span></p>');

    // --- the list
    const told = new Set(), why = Object.fromEntries(S.book.positions.filter((p) => p.why).map((p) => [p.sym, p.why]));
    const open = new Set($$('details[open]', feed).map((d) => d.closest('article')?.dataset.id));
    feed.innerHTML = `<header class="bar"><h2>What changed</h2><div class="seg" role="group" aria-label="Period">${[['since', S.book.seen ? 'Since last look' : '30 days'], ...(S.book.seen ? [['30', '30 days']] : []), ['183', 'Six months']].map(([v, n]) => `<button data-range="${v}" aria-pressed="${range === v}">${n}</button>`).join('')}</div></header>
      ${fresh.length ? fresh.slice(0, 40).map((e) => { const w = why[e.sym] && e.level === 3 && !told.has(e.sym) ? why : null; if (w) told.add(e.sym); return item(e, { why: w, weights }); }).map((h, i) => h.replace('<article ', `<article data-id="${esc(fresh[i].id)}" `)).join('') : ready ? `<p class="none">Nothing notable ${when}. Routine paperwork is on each company’s page.</p>` : '<p class="none">Reading filings and prices…</p>'}
      ${fresh.length && ready && !frozen ? '<p class="seen"><button class="btn" data-seen>I’ve seen these</button><span class="fine">Next time, only newer things show.</span></p>' : ''}`;
    for (const d of $$('details', feed)) if (open.has(d.closest('article')?.dataset.id)) d.open = true;
    if (ready) for (const x of held.list) if (kinds[x.sym]?.kind === 'company') need('fineprint', x.sym);
    const hard = held.list.map((x) => [x, got('fineprint', x.sym)]).filter(([, f]) => f?.counts.firmer).sort((a, b) => b[1].counts.firmer - a[1].counts.firmer).slice(0, 5);
    const soon = ahead(held).slice(0, 7), trouble = held.list.filter((x) => failed('watch', x.sym) || got('watch', x.sym)?.warnings?.length);
    aside.innerHTML = `${S.contact ? '' : '<div class="slot-mail"></div>'}<h2>Ahead</h2>${soon.length ? `<ul class="soon">${soon.map((e) => `<li><time datetime="${e.date}">${e.macro ? '' : 'about '}${day(e.date)}</time><div><b>${esc(e.full || e.name)}</b> ${e.macro ? esc(e.what) : 'results'}${e.basis ? `<small>${esc(e.basis)}</small>` : ''}</div></li>`).join('')}</ul>${soon.some((e) => !e.macro) ? '<p class="fine">Results dates are estimates from when past ones arrived, not announcements.</p>' : ''}` : `<p class="none">${ready ? 'No dated events found in the next six weeks.' : 'Checking calendars…'}</p>`}
      ${hard.length ? `<h2>From “may” to “has”</h2><ul class="plain">${hard.map(([x, f]) => `<li><a href="#/company/${encodeURIComponent(x.sym)}"><b>${esc(nameOf(x.sym))}</b></a> turned ${count(f.counts.firmer)} ${plural(f.counts.firmer, 'warning')} from possible to happening in its ${day(f.now.filed)} annual report.</li>`).join('')}</ul>` : ''}
      ${quiet.length && ready ? `<h2>Quiet</h2><p>${quiet.map((x) => `<a href="#/company/${encodeURIComponent(x.sym)}">${esc(nameOf(x.sym))}</a>`).join(', ')}.</p><p class="fine">Checked, and nothing passed the bar.</p>` : ''}
      ${trouble.length ? `<h2>Couldn’t check fully</h2><ul class="plain">${trouble.map((x) => `<li><b>${esc(nameOf(x.sym))}</b> ${esc(failed('watch', x.sym)?.message || got('watch', x.sym).warnings.join(' '))}</li>`).join('')}</ul>` : ''}`;
    if (!S.contact) contactForm($('.slot-mail', aside));
  }
  root.addEventListener('click', (e) => {
    const r = e.target.closest('[data-range]'); if (r) { range = r.dataset.range; render(); }
    if (e.target.closest('[data-seen]')) { range = 'since'; saveBook({ ...S.book, seen: S.today }); }
  });
  const off = listen(render), size = new ResizeObserver(() => { if (view.firstElementChild && +view.firstElementChild.getAttribute('width') !== view.clientWidth) { sceneKey = ''; render(); } });
  size.observe(view); render();
  return () => { off(); size.disconnect(); };
}
