import { $, $$, esc, share, usd, num, day, count, plural, list, file } from './core.js';
import { S, need, got, through, largest, links, nameOf, brief, listen } from './state.js';
import * as M from './math.js';
import { table } from './table.js';

const READ = 25;
export function mount(root) {
  need('register');
  let disc = null, pick = null, shown = '', gone = false;
  root.innerHTML = '<section class="sky short"><div class="say"></div></section><div class="page"><div class="lookout"><figure class="disc" role="img" aria-label=""></figure><div class="who"><h2>Who your companies lean on</h2><ol class="lean"></ol><p class="fine cover"></p></div></div><section class="said"></section></div>';
  const say = $('.say', root), lean = $('.lean', root), said = $('.said', root), fig = $('.disc', root);
  file('land.json').then((l) => { if (!gone) { disc = table(fig, l); render(); } });

  function render() {
    if (!S.book.positions.length) { say.innerHTML = '<h1>Who your companies lean on</h1><p class="lede">Add a few holdings to see which suppliers sit behind them.</p>'; $('.lookout', root).hidden = true; return; }
    $('.lookout', root).hidden = false;
    const t = through();
    if (!t.pending && t.total) for (const x of largest(t, READ)) need('suppliers', x.sym);
    const l = links(t, READ), all = M.leaning(t.list, l.rows), ready = !t.pending && t.total && l.read + l.missing >= l.of && got('register');
    if (!pick || !all.some((s) => s.sym === pick)) pick = null;
    const cur = all.find((s) => s.sym === pick) || all[0];
    say.innerHTML = !all.length ? `<h1>${ready ? 'No named suppliers found' : 'Reading annual reports'}</h1><p class="lede">${ready ? 'None of your largest companies names a major supplier in its latest annual report.' : `${l.read} of ${l.of || READ} read.`}</p>`
      : `<h1>${share(all[0].weight)} of your money leans on ${esc(nameOf(all[0].sym))}</h1><p class="lede">${esc(list([...all[0].to.slice(0, 4).map((x) => nameOf(x.sym, t.list.find((i) => i.sym === x.sym)?.name)), ...(all[0].to.length > 4 ? [`${count(all[0].to.length - 4)} more`] : [])]))} ${all[0].to.length === 1 ? 'names' : 'name'} it as a supplier in ${all[0].to.length === 1 ? 'its' : 'their'} own annual ${plural(all[0].to.length, 'report')}.</p>`;
    lean.innerHTML = all.slice(0, 10).map((s) => { const p = S.places.get(s.sym); return `<li><button data-pick="${esc(s.sym)}" aria-pressed="${s === cur}"><span class="n">${esc(nameOf(s.sym))}<small>${esc(p ? p.city : '')}</small></span><b>${share(s.weight)}</b><span class="v">${esc(list(s.to.slice(0, 3).map((x) => x.sym)).replace(' and ', ', '))}${s.to.length > 3 ? ` +${s.to.length - 3}` : ''}</span></button></li>`; }).join('');
    $('.cover', root).textContent = `${l.read} of your ${l.of} largest companies’ annual reports read${l.missing ? `; ${l.missing} ${l.missing === 1 ? 'files' : 'file'} no 10-K` : ''}. Companies don’t have to name suppliers, so treat every figure as a floor. Quotes are found by word match, so read them. The figure is money in the companies, not how much each one buys.`;
    if (cur) {
      const home = S.places.get(cur.sym), key = cur.sym + cur.to.map((x) => x.sym + x.weight.toFixed(4)).join();
      if (disc && home && key !== shown && (ready || shown === '' || pick)) {
        shown = key; const spokes = cur.to.map((x) => ({ name: brief(x.sym), weight: x.weight, at: S.places.get(x.sym)?.at })).filter((x) => x.at);
        disc.show(home.at, spokes);
        fig.setAttribute('aria-label', `World map centred on ${nameOf(cur.sym)} in ${home.city}, with straight lines to ${list(cur.to.map((x) => nameOf(x.sym)))}. The same facts are in the list.`);
      }
      said.innerHTML = `<h2>What they said about ${esc(nameOf(cur.sym))}</h2>${cur.to.slice(0, 8).map((x) => { const from = x.link.from && x.link.from !== x.sym ? x.link.from : x.sym; return `<div class="quote"><p class="by"><b>${esc(nameOf(x.sym))}</b> ${share(x.weight)}, ${usd(x.dollars)}</p><div><blockquote>${esc(x.link.quote)}</blockquote><p class="fine"><a href="${esc(x.link.url)}" target="_blank" rel="noopener noreferrer">${esc(nameOf(from))} annual report</a>${x.link.filed ? `, filed ${day(x.link.filed, true)}` : ''}.</p></div></div>`; }).join('')}`;
    } else said.innerHTML = '';
  }
  root.addEventListener('click', (e) => { const b = e.target.closest('[data-pick]'); if (b) { pick = b.dataset.pick; render(); $(`[data-pick="${CSS.escape(pick)}"]`, root)?.focus({ preventScroll: true }); } });
  const off = listen(render), repaint = () => disc?.redraw();
  addEventListener('amon:theme', repaint); const mq = matchMedia('(prefers-color-scheme: dark)'); mq.addEventListener('change', repaint);
  render();
  return () => { gone = true; off(); disc?.stop(); removeEventListener('amon:theme', repaint); mq.removeEventListener('change', repaint); };
}
