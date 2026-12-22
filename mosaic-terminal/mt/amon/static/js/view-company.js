import { $, $$, esc, usd, share, signed, num, day, count, plural, list, delta, frozen } from './core.js';
import { S, need, got, failed, holdings, through, links, nameOf, kinds, identify, price, listen } from './state.js';
import * as M from './math.js';
import { draw } from './scene.js';
import { item, short, lines } from './events.js';
import { addForm, contactForm } from './forms.js';

export function mount(root, sym) {
  let sceneKey = '', all = false, older = false, animate = true, editing = false, tab = null;
  for (const k of ['prices', 'watch']) need(k, sym);
  need('prices', 'SPY'); need('register'); identify([sym]); if (!S.quotes[sym]) price([sym]);
  root.innerHTML = '<section class="sky company"><div class="say"></div><div class="view"></div></section><div class="page"><div class="cols"><div><section class="feed"></section><section class="print"></section></div><aside class="aside"><section class="mineown"></section><section class="insiders"></section><section class="chain"></section></aside></div></div>';
  const say = $('.say', root), view = $('.view', root), feed = $('.feed', root), print = $('.print', root), own = $('.mineown', root), ins = $('.insiders', root), chain = $('.chain', root);
  const kind = () => kinds[sym]?.kind;

  function render() {
    if (kind() === 'company') for (const k of ['insiders', 'fineprint', 'suppliers']) need(k, sym);
    if (kind() === 'fund') need('fund', sym);
    const q = S.quotes[sym], w = got('watch', sym), bad = failed('prices', sym), name = nameOf(sym), t = through(), h = t.held, mine = h.list.find((x) => x.sym === sym), seen = t.list.find((x) => x.k === kinds[sym]?.k);
    document.title = `${name} · Amon Sûl`;
    if (bad) { say.innerHTML = `<h1>${esc(sym)}</h1><p class="lede">${esc(bad.message)}</p>`; view.innerHTML = feed.innerHTML = print.innerHTML = own.innerHTML = ''; return; }
    const events = w ? M.stories([...w.events, ...(got('insiders', sym)?.events || [])].map((e) => ({ ...e, sym }))) : [], loud = events.filter((e) => e.level >= 2).sort((a, b) => (a.date < b.date ? 1 : -1)), last = events.filter((e) => e.level === 3).sort((a, b) => (a.date < b.date ? 1 : -1))[0];
    say.innerHTML = `<h1>${esc(name)}</h1><p class="worth"><b>${q?.price != null ? usd(q.price, 2) : '…'}</b>${q?.change_pct != null ? ' ' + delta(q.change_pct, `${Math.abs(q.change_pct).toFixed(2)}% last session`) : ''}<span class="tk">${esc(sym)}${q?.currency && q.currency !== 'USD' ? ', in ' + esc(q.currency) : ''}</span></p>
      <p class="lede">${w ? (last ? `Last beacon ${day(last.date)}: ${esc(M.stories([last])[0] && last.title)}${last.move ? `, and ${last.move.title} the same day` : ''}.` : 'No beacons in the last six months.') : 'Reading filings and prices…'}${seen && h.total ? ` It is ${share(seen.weight)} of your money${seen.direct && seen.hidden > 1 ? `, ${share(seen.hidden / t.total)} of it through funds` : !seen.direct ? ', all through funds' : ''}.` : ''}</p>`;
    const p = got('prices', sym), m = got('prices', 'SPY');
    if (p && (m || failed('prices', 'SPY'))) {
      const k = [view.clientWidth, events.length, !!w].join();
      if (k !== sceneKey && (w || !sceneKey)) {
        sceneKey = k;
        const small = view.clientWidth < 720, n = Math.min(252, p.dates.length), dates = p.dates.slice(-n), mk = m ? new Map(m.dates.map((d, i) => [d, m.adj[i]])) : null, a = p.adj.slice(-n);
        let carry = null; const mr = mk && mk.get(dates.find((d) => mk.has(d))) ? dates.map((d) => (carry = mk.get(d) ?? carry)) : null, m0 = mr?.find((x) => x != null);
        const box = say.getBoundingClientRect(), wide = Math.max(...$$('h1,p', say).map((x) => { const r = document.createRange(); r.selectNodeContents(x); return r.getBoundingClientRect().right; })) - root.getBoundingClientRect().left + 28;
        draw(view, { ridge: { dates, own: a.map((x) => x / a[0]), market: mr && sym !== 'SPY' ? mr.map((x) => (x ?? m0) / m0) : null, value: null },
          marks: loud.map((e) => ({ date: e.date, cold: e.date < (S.book.seen || M.addDays(S.today, -30)), level: e.level, name: short(e)[0].toUpperCase() + short(e).slice(1), text: day(e.date) })), ahead: w?.next_results ? [{ date: w.next_results.date, name: 'Results', text: `about ${day(w.next_results.date)}` }] : w ? [] : null,
          height: small ? 340 : 440, top: 0.56, gutter: parseFloat(getComputedStyle(root).getPropertyValue('--g')) || 40, clear: small ? null : { w: wide, h: Math.max(0, box.bottom - view.getBoundingClientRect().top + 12) }, animate: animate, nearName: name, farName: 'S&P 500',
          read: (i) => `${day(dates[i], true)} · ${usd(p.close.slice(-n)[i], 2)} · ${signed((a[i] / a[0] - 1) * 100)}%${mr ? ` · S&P 500 ${signed(((mr[i] ?? m0) / m0 - 1) * 100)}%` : ''}`, label: `One year of ${name} against the S&P 500, dividends included.` });
        if (w) animate = false;
      }
    }
    // --- events
    if (w) {
      const rest = events.filter((e) => e.level === 1).sort((a, b) => (a.date < b.date ? 1 : -1));
      feed.innerHTML = `<header class="bar"><h2>What changed, last six months</h2></header>${w.warnings.length ? `<p class="bad">${esc(w.warnings.join(' '))}</p>` : ''}${[...lines(h.rows.filter((x) => x.sym === sym)), ...(older ? loud : loud.slice(0, 6))].map((e) => item(e, { bare: true })).join('') || '<p class="none">Nothing passed the bar.</p>'}
        ${loud.length > 6 ? `<p><button class="btn quiet" data-older aria-expanded="${older}">${older ? 'Show fewer' : `Show ${count(loud.length - 6)} earlier`}</button></p>` : ''}
        ${rest.length ? `<p><button class="btn quiet" data-all aria-expanded="${all}">${all ? 'Hide' : 'Show'} ${count(rest.length)} routine ${plural(rest.length, 'filing')}</button></p>${all ? rest.map((e) => item(e, { bare: true })).join('') : ''}` : ''}`;
    } else feed.innerHTML = '<p class="none">Reading filings and prices…</p>';

    // --- the fine print
    const f = got('fineprint', sym), fx = failed('fineprint', sym);
    if (kind() === 'company') {
      print.innerHTML = `<header class="bar"><h2>What they changed in the fine print</h2></header>${f ? (() => {
        const tabs = [['firmer', 'From “may” to “has”'], ['added', 'New'], ['reworded', 'Reworded'], ['removed', 'Dropped']]; tab ??= f.counts.firmer ? 'firmer' : 'added'; const rows = f[tab];
        return `<p>Annual reports repeat last year’s warnings almost word for word. ${f.new_pct < 3 ? `This one barely moved: ${f.new_pct}% of the risk section is new.` : `Here <b>${num(f.new_pct)}%</b> of the risk section is new, and ${num(f.gone_pct)}% of last year’s is gone.`}</p>
          ${f.vocabulary.length ? `<p class="words">Words they now lean on: ${f.vocabulary.slice(0, 6).map((v) => `<span><b>${esc(v.word)}</b> ${v.was} → ${v.now}</span>`).join(' ')}</p>` : ''}
          <div class="seg kinds" role="group" aria-label="Kind of change">${tabs.map(([k, n]) => `<button data-tab="${k}" aria-pressed="${tab === k}">${n} <i>${f.counts[k]}</i></button>`).join('')}</div>
          ${tab === 'firmer' && rows.length ? '<p class="fine">Warnings that stopped being hypothetical: the same sentence, now stated as something that has happened or will.</p>' : ''}${rows.length ? rows.slice(0, 6).map((r) => `<div class="para ${tab}"><blockquote class="${r.text.length > 460 ? 'cut' : ''}">${esc(r.text)}</blockquote>${r.text.length > 460 ? '<button class="btn quiet" data-more>Read the rest</button>' : ''}</div>${r.was ? `<details class="was"><summary>What it said before</summary><blockquote>${esc(r.was)}</blockquote></details>` : ''}`).join('') : `<p class="none">None.</p>`}
          <p class="fine">Longest first${f.counts[tab] > 6 ? `, 6 of ${f.counts[tab]} shown` : ''}. Compared: <a href="${esc(f.now.url)}" target="_blank" rel="noopener noreferrer">10-K filed ${day(f.now.filed, true)}</a> with <a href="${esc(f.before.url)}" target="_blank" rel="noopener noreferrer">10-K filed ${day(f.before.filed, true)}</a>.</p>`; })()
        : fx ? `<p class="none">${esc(fx.message)}</p>` : '<p class="none">Comparing the last two annual reports…</p>'}`;
    } else if (kind() === 'fund') {
      const fd = got('fund', sym);
      print.innerHTML = fd ? `<header class="bar"><h2>What’s inside</h2></header>${fd.opaque ? `<p>${esc(fd.opaque)} So Amon Sûl keeps it whole instead of guessing.</p>` : ''}<ol class="truth">${fd.holdings.slice(0, 12).map((x) => `<li><div class="row"><span class="n">${x.sym ? `<a href="#/company/${encodeURIComponent(x.sym)}">${esc(nameOf(x.sym, x.name))}</a>` : esc(nameOf(null, x.name))}</span><span class="track"><i class="solid" style="width:${x.pct / fd.holdings[0].pct * 100}%"></i></span><b>${x.pct.toFixed(1)}%</b></div></li>`).join('')}</ol><p class="fine">${num(fd.n)} companies as of ${day(fd.as_of, true)}. <a href="${esc(fd.url)}" target="_blank" rel="noopener noreferrer">SEC N-PORT filed ${day(fd.filed, true)}</a>.</p>` : `<p class="none">${esc(failed('fund', sym)?.message || 'Reading what’s inside…')}</p>`;
    }

    // --- beside it
    const lots = S.book.positions.filter((x) => x.sym === sym);
    if (!own.contains(document.activeElement) || !editing) {
      own.innerHTML = lots.length ? `<h2>Yours</h2><p>${num(M.sum(lots, (x) => x.shares), M.sum(lots, (x) => x.shares) % 1 ? 2 : 0)} shares${mine?.value != null ? `, ${usd(mine.value)}` : ''}.</p>${lots[0].why ? `<p class="mine"><span>Why you own it:</span> ${esc(lots[0].why)}</p>` : '<p class="fine">You haven’t written down why you own it. One sentence now is worth a lot on a bad day.</p>'}${lots[0].below != null || lots[0].above != null ? `<p class="fine">Beacon ${[lots[0].below != null ? `below ${usd(lots[0].below, 2)}` : '', lots[0].above != null ? `above ${usd(lots[0].above, 2)}` : ''].filter(Boolean).join(' and ')}.</p>` : ''}<button class="btn" data-edit>Edit note and lines</button><div class="slot-edit"></div>`
        : `<h2>Yours</h2><p>${seen && !seen.direct ? `You hold ${usd(seen.dollars)} of it through ${esc(list(Object.keys(seen.via)))}.` : 'Not in your holdings.'}</p>`;
      if (editing && lots.length) addForm($('.slot-edit', own), lots[0], () => { editing = false; render(); });
    }
    const i = got('insiders', sym);
    ins.innerHTML = kind() !== 'company' ? '' : `<h2>Insiders, ${i?.days || 90} days</h2>${i ? `${i.bought || i.sold_free || i.sold_plan ? `<ul class="plain">${i.bought ? `<li><b>${usd(i.bought)}</b> bought</li>` : '<li>Nobody bought on the open market</li>'}${i.sold_free ? `<li><b>${usd(i.sold_free)}</b> sold by choice</li>` : ''}${i.sold_plan ? `<li><b>${usd(i.sold_plan)}</b> sold on pre-arranged plans</li>` : ''}</ul><details><summary>Who</summary><ul class="plain small">${i.people.slice(0, 8).map((x) => `<li>${esc(x.who)}, ${esc(x.role || 'insider')}: ${x.side} ${usd(x.value)}${x.plan ? ' on a plan' : ''}, last ${day(x.last)}</li>`).join('')}</ul></details>` : '<p>No open-market trades.</p>'}<p class="fine">${esc(i.note)}</p>` : `<p class="none">${esc(failed('insiders', sym)?.message || 'Reading Form 4 filings…')}</p>`}`;
    const l = links(t, 0).rows.concat(got('suppliers', sym)?.links || []), up = [...new Map(l.filter((x) => x.to === sym).map((x) => [x.by, x])).values()], down = [...new Map(l.filter((x) => x.by === sym).map((x) => [x.to, x])).values()];
    const link = (s) => `<a href="#/company/${encodeURIComponent(s)}">${esc(nameOf(s))}</a>`;
    chain.innerHTML = kind() !== 'company' ? '' : `<h2>Supply lines</h2>${up.length ? `<p>Leans on ${list(up.slice(0, 8).map((x) => link(x.by)))}.</p>` : ''}${down.length ? `<p>Named as a supplier to ${list(down.slice(0, 8).map((x) => link(x.to)))}.</p>` : ''}${!up.length && !down.length ? '<p>No annual report we have read names a link.</p>' : `<details><summary>In their words</summary>${[...up, ...down].slice(0, 5).map((x) => `<blockquote>${esc(x.quote)}</blockquote><p class="fine"><a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">Annual report</a>${x.filed ? `, filed ${day(x.filed, true)}` : ''}</p>`).join('')}</details>`}`;
    if (!S.contact && !$('form', chain)) contactForm(chain);
  }
  root.addEventListener('click', (e) => {
    const b = e.target.closest('[data-tab]'); if (b) { tab = b.dataset.tab; render(); $(`[data-tab="${tab}"]`, root)?.focus({ preventScroll: true }); }
    if (e.target.closest('[data-older]')) { older = !older; render(); }
    const m = e.target.closest('[data-more]'); if (m) { const q = m.previousElementSibling; q.classList.toggle('cut'); m.textContent = q.classList.contains('cut') ? 'Read the rest' : 'Show less'; }
    if (e.target.closest('[data-all]')) { all = !all; render(); }
    if (e.target.closest('[data-edit]')) { editing = true; own.innerHTML = '<h2>Yours</h2><div class="slot-edit"></div>'; addForm($('.slot-edit', own), S.book.positions.find((x) => x.sym === sym), () => { editing = false; render(); }); $('textarea', own)?.focus(); }
  });
  const off = listen(render), size = new ResizeObserver(() => { if (view.firstElementChild && +view.firstElementChild.getAttribute('width') !== view.clientWidth) { sceneKey = ''; render(); } });
  size.observe(view); render();
  return () => { off(); size.disconnect(); };
}
