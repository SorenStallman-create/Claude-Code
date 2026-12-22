import { $, $$, esc, usd, share, signed, num, day, count, plural, list, delta, frozen } from './core.js';
import { S, need, got, failed, through, nameOf, kinds, saveBook, listen } from './state.js';
import * as M from './math.js';
import { addForm, importButton } from './forms.js';

export function mount(root) {
  let more = false, editing = null, openRow = null;
  root.innerHTML = '<section class="sky short"><div class="say"></div></section><div class="page"><section class="owned"></section><section class="lots"></section><section class="grow"><h2>Add a purchase</h2><div class="slot-add"></div><p class="or">Or <span class="slot-csv"></span></p></section></div>';
  const say = $('.say', root), owned = $('.owned', root), lots = $('.lots', root);
  addForm($('.slot-add', root)); importButton($('.slot-csv', root));

  function render() {
    const t = through(), h = t.held;
    if (!S.book.positions.length) { say.innerHTML = '<h1>What you really own</h1><p class="lede">Add a few holdings and this page opens up every fund to show the companies inside.</p>'; owned.innerHTML = lots.innerHTML = ''; return; }
    const half = M.fewest(t.list, 0.5), n = M.effective(t.list), funds = Object.values(t.funds), inside = M.sum(t.list, (x) => x.hidden);
    const waiting = t.pending || !h.total;
    say.innerHTML = `<h1>${waiting ? 'Opening your funds' : half ? `Half your money is in ${count(half.n)} ${plural(half.n, 'company', 'companies')}` : 'What you really own'}</h1>
      <p class="lede">${waiting ? 'Reading each fund’s own list of what it holds.' : `${esc(list(t.list.slice(0, Math.min(half?.n || 3, 6)).map((x) => x.label)))}${half && half.n > 6 ? ' and others' : ''}. ${inside > 0 ? `${usd(inside)} of what you hold sits inside funds, where a broker statement doesn’t show it.` : 'You hold no funds that can be opened up.'}`}</p>`;

    const top = t.list.slice(0, more ? 60 : 12), peak = top[0]?.weight || 1, pairs = [];
    for (let i = 0; i < funds.length; i++) for (let j = i + 1; j < funds.length; j++) pairs.push([funds[i], funds[j], M.overlap(funds[i], funds[j])]);
    pairs.sort((a, b) => b[2].pct - a[2].pct);
    owned.innerHTML = `<div class="cols"><div><header class="bar"><h2>What you really own</h2><p class="keys"><span><i class="sw solid"></i>bought directly</span><span><i class="sw inside"></i>inside funds</span></p></header>
      <ol class="truth">${top.map((x) => { const id = x.k, via = Object.entries(x.via).sort((a, b) => b[1] - a[1]); return `<li><button aria-expanded="${openRow === id}" data-open="${esc(id)}"><span class="n">${esc(x.label)}</span><span class="track"><i class="solid" style="width:${x.direct / t.total / peak * 100}%"></i><i class="inside" style="width:${x.hidden / t.total / peak * 100}%"></i></span><b>${share(x.weight)}</b><span class="v">${usd(x.dollars)}</span></button>
        ${openRow === id ? `<p class="how">${[x.direct ? `${usd(x.direct)} bought directly` : '', ...via.map(([f, v]) => `${usd(v)} inside ${f}`)].filter(Boolean).join(', ')}.${x.sym && x.k.startsWith('cik:') ? ` <a href="#/company/${encodeURIComponent(x.sym)}">Open ${esc(x.label)}</a>` : ''}</p>` : ''}</li>`; }).join('')}</ol>
      ${t.list.length > 12 ? `<button class="btn quiet" data-more>${more ? 'Show fewer' : `Show the next ${Math.min(48, t.list.length - 12)} of ${num(t.list.length)}`}</button>` : ''}</div>
      <aside class="aside"><h2>How spread out it is</h2>${n ? `<p class="big">${num(n, n < 10 ? 1 : 0)}</p><p>That many equal positions would be as concentrated as yours. You hold ${count(h.list.length)} ${plural(h.list.length, 'ticker')} covering ${num(t.list.length)} ${plural(t.list.length, 'company', 'companies')}.</p>` : ''}
      ${pairs.length ? `<h2>Funds that repeat each other</h2><ul class="plain">${pairs.slice(0, 4).map(([a, b, o]) => `<li><b>${a.sym} and ${b.sym}</b> are ${num(o.pct)}% the same. ${num(o.n)} companies are in both.</li>`).join('')}</ul>` : ''}
      ${funds.length ? `<h2>Sources</h2><p class="fine">${funds.map((f) => `<a href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">${f.sym} holdings</a> as of ${day(f.as_of, true)}, filed ${day(f.filed)}`).join('. ')}. Funds report to the SEC with up to two months’ delay, so weights will have drifted.${t.rest > 1 ? ` ${usd(t.rest)} of fund money is in cash and contracts.` : ''}</p>` : ''}
      ${t.whole.length ? `<p class="fine">Kept whole: ${t.whole.map((s) => `${s}${t.held && (got('fund', s)?.opaque || failed('fund', s)?.message) ? ` (${esc((got('fund', s)?.opaque || failed('fund', s).message).replace(/\.$/, ''))})` : ''}`).join(', ')}.</p>` : ''}</aside></div>`;

    // --- purchases and the tax clock
    const r = S.book.rates || {}, clocks = h.rows.map((p) => ({ p, c: M.taxClock(p, S.today, r) }));
    const soon = clocks.filter((x) => x.c && !x.c.long && x.c.gain > 0).sort((a, b) => a.c.left - b.c.left)[0], losses = clocks.filter((x) => x.c && x.c.gain < 0);
    lots.innerHTML = `<header class="bar"><h2>Purchases</h2><form class="rates"><span>Your tax rates on gains</span><label>held a year or less<input name="short" inputmode="decimal" value="${r.short ?? ''}" placeholder="24">%</label><label>held longer<input name="long" inputmode="decimal" value="${r.long ?? ''}" placeholder="15">%</label></form></header>
      ${soon ? `<p class="note">${esc(nameOf(soon.p.sym))} becomes a long-term holding on <b>${day(soon.c.from, true)}</b>, in ${num(soon.c.left)} ${plural(soon.c.left, 'day')}.${soon.c.extra ? ` Selling it all before then would cost about <b>${usd(soon.c.extra)}</b> more in tax at your rates.` : ' Enter your rates to see what selling early would cost.'}</p>` : ''}
      <div class="scroll"><table><thead><tr><th>Holding</th><th class="r">Shares</th><th class="r">Price</th><th class="r">Value</th><th class="r">Weight</th><th class="r">Gain</th><th>Tax clock</th><th><span class="sr">Edit</span></th></tr></thead><tbody>
      ${clocks.sort((a, b) => (b.p.value ?? 0) - (a.p.value ?? 0)).map(({ p, c }) => `<tr><td><a href="#/company/${encodeURIComponent(p.sym)}"><b>${esc(nameOf(p.sym))}</b></a> ${nameOf(p.sym) === p.sym ? '' : `<span class="tk">${esc(p.sym)}</span>`}</td><td class="r">${num(p.shares, p.shares % 1 ? 2 : 0)}</td><td class="r">${p.price == null ? '–' : usd(p.price, 2)}</td><td class="r">${p.value == null ? '–' : usd(p.value)}</td><td class="r">${p.weight == null ? '–' : share(p.weight)}</td>
        <td class="r">${p.gain == null ? '–' : delta(p.gain, `${usd(Math.abs(p.gain))}`)}${p.gain != null && p.cost ? `<small>${signed((p.price / p.cost - 1) * 100, 0)}%</small>` : ''}</td><td>${!c ? '<span class="tk">add a cost and date</span>' : c.long ? 'Long-term' : `${num(c.left)} ${plural(c.left, 'day')} to long-term${c.extra ? `<small>${usd(c.extra)} at stake</small>` : ''}`}</td><td class="r"><button class="btn quiet" data-edit="${p.id}" aria-label="Edit ${esc(p.sym)}">Edit</button></td></tr>${editing === p.id ? '<tr class="ed"><td colspan="8"><div class="slot-edit"></div></td></tr>' : ''}`).join('')}
      </tbody></table></div>${losses.length ? `<p class="fine">${esc(list([...new Set(losses.map((x) => nameOf(x.p.sym)))]))} ${losses.length === 1 ? 'is' : 'are'} below cost. A loss can offset gains, but buying the same thing 30 days before or after the sale disallows it (the wash-sale rule).</p>` : ''}
      <p class="fine">US rules, arithmetic on the numbers you entered. Not tax advice.${S.where ? ` Saved in ${esc(S.where)}.` : ''}</p>`;
    const slot = $('.slot-edit', lots);
    if (slot) { addForm(slot, S.book.positions.find((p) => p.id === editing), () => { editing = null; render(); }); }
    $('.rates', lots).onchange = async (e) => { const f = e.currentTarget, v = (k) => { const x = f.elements[k].value.replace(/[%\s]/g, ''); return x === '' || !(+x >= 0 && +x <= 70) ? null : +x; }; try { await saveBook({ ...S.book, rates: { short: v('short'), long: v('long') } }); } catch { /* the field keeps what was typed */ } };
    $('.rates', lots).onsubmit = (e) => e.preventDefault();
  }
  root.addEventListener('click', (e) => {
    const o = e.target.closest('[data-open]'), d = e.target.closest('[data-edit]');
    if (o) { openRow = openRow === o.dataset.open ? null : o.dataset.open; render(); $(`[data-open="${CSS.escape(o.dataset.open)}"]`, root)?.focus({ preventScroll: true }); }
    if (e.target.closest('[data-more]')) { more = !more; render(); }
    if (d) { editing = editing === d.dataset.edit ? null : d.dataset.edit; render(); $('.slot-edit input', root)?.focus(); }
  });
  // Never redraw under someone's fingers: a late price must not wipe a half-typed form.
  const off = listen(() => { if (!lots.contains(document.activeElement) || document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') render(); });
  render();
  return off;
}
