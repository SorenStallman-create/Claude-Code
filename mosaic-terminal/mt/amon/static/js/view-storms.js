import { $, $$, esc, usd, share, signed, day, count, plural, list, num } from './core.js';
import { S, need, got, failed, holdings, through, nameOf, listen } from './state.js';
import * as M from './math.js';
import { draw } from './scene.js';

const years = (a, b) => { const m = Math.round(M.daysBetween(a, b) / 30.44); return m < 24 ? `${num(m)} ${plural(m, 'month')}` : `${(m / 12).toFixed(1)} years`; };
export function mount(root) {
  need('storms');
  let pick = null, who = null, drop = 40, drawn = '';
  root.innerHTML = '<section class="sky storm"><div class="say"></div><div class="view"></div></section><div class="page"><nav class="storms" aria-label="Past falls"></nav><section class="toll"></section><section class="one"></section></div>';
  const say = $('.say', root), view = $('.view', root), nav = $('.storms', root), toll = $('.toll', root), one = $('.one', root);

  function render(resize) {
    if (!S.book.positions.length) { say.innerHTML = '<h1>What a bad year would do</h1><p class="lede">Add a few holdings to carry them through the falls of the last 26 years.</p>'; return; }
    const h = holdings(), all = got('storms')?.storms || [], replays = {};
    for (const x of h.list) { need('storm', x.sym); const r = got('storm', x.sym); if (r) replays[x.sym] = r; }
    const ready = all.length && h.total && h.list.every((x) => replays[x.sym] || failed('storm', x.sym));
    if (!ready) { say.innerHTML = `<h1>Carrying your holdings back in time</h1><p class="lede">${Object.keys(replays).length} of ${h.list.length} histories loaded.</p>`; return; }
    const runs = all.map((s) => ({ s, r: M.throughStorm(h.list, replays, s.id) })).filter((x) => x.r), worst = [...runs].sort((a, b) => a.r.end - b.r.end)[0];
    pick ??= worst.s.id;
    const { s, r } = runs.find((x) => x.s.id === pick) || worst, mkt = s.path.at(-1) - 1, mine = r.end - 1, gap = (mine - mkt) * 100;
    say.innerHTML = `<h1>${esc(s.name)}: ${mine < 0 ? `down ${usd(Math.abs(r.lost))}` : `up ${usd(r.lost)}`}</h1><p class="lede">Today’s holdings would have gone from ${usd(r.start)} to ${usd(r.start * r.end)}, ${mine < 0 ? 'a fall' : 'a gain'} of ${Math.abs(mine * 100).toFixed(0)}%. The S&amp;P 500 fell ${Math.abs(mkt * 100).toFixed(0)}% and ${s.recovered ? `took ${years(s.start, s.recovered)} to get back to where it started` : 'hasn’t got back yet'}.</p>`;
    const k = pick + view.clientWidth + r.start.toFixed(0);
    if (k !== drawn) {
      const small = view.clientWidth < 720; drawn = k;
      draw(view, { ridge: { dates: s.dates, own: r.path, market: s.path, value: r.path.map((v) => v * r.start) }, marks: [], ahead: null, height: small ? 300 : 360, top: 0.1, gutter: parseFloat(getComputedStyle(root).getPropertyValue('--g')) || 40, animate: !resize, tower: false, end: `${day(s.end)}, the low`, nearName: 'your holdings', farName: 'S&P 500', label: `${s.name}, from the market’s peak to its low.` });
    }
    const low = Math.min(...runs.flatMap((x) => [...x.r.path, ...x.s.path])), high = Math.max(...runs.flatMap((x) => [...x.r.path, ...x.s.path]));
    nav.innerHTML = runs.map((x) => { const w = 150, H = 60, P = (a) => a.map((v, i) => `${(i / (a.length - 1) * w).toFixed(1)},${(3 + (high - v) / (high - low) * 50).toFixed(1)}`).join(' ');
      return `<button data-storm="${x.s.id}" aria-pressed="${x.s.id === pick}"><b>${esc(x.s.name)}</b><small>${x.s.start.slice(0, 4)}${x.s.end.slice(0, 4) !== x.s.start.slice(0, 4) ? ' to ' + x.s.end.slice(0, 4) : ''}</small><svg viewBox="0 0 ${w} ${H}" preserveAspectRatio="none" aria-hidden="true"><polygon class="m" points="0,${H} ${P(x.s.path)} ${w},${H}"/><polygon class="o" points="0,${H} ${P(x.r.path)} ${w},${H}"/><polyline points="${P(x.r.path)}"/></svg><span>${signed((x.r.end - 1) * 100, 0)}%</span></button>`; }).join('');
    const peak = Math.max(...r.parts.map((p) => Math.abs(p.lost)));
    toll.innerHTML = `<header class="bar"><h2>Where the loss comes from</h2><p class="fine">${day(s.start, true)} to ${day(s.end, true)}, dividends included</p></header><ol class="truth loss">${r.parts.map((p) => `<li><div class="row"><span class="n">${esc(nameOf(p.sym))}${p.real ? '' : '<small>stand-in</small>'}</span><span class="track"><i class="${p.lost < 0 ? 'bad' : 'good'}${p.real ? '' : ' guess'}" style="width:${Math.abs(p.lost) / peak * 100}%"></i></span><b>${signed((p.end - 1) * 100, 0)}%</b><span class="v">${p.lost < 0 ? '−' : '+'}${usd(Math.abs(p.lost))}</span></div></li>`).join('')}</ol>
      ${r.standin ? `<p class="note">${share(r.standin)} of your money is in ${esc(list(r.parts.filter((p) => !p.real).map((p) => nameOf(p.sym))))}, which ${r.parts.filter((p) => !p.real).length === 1 ? 'wasn’t' : 'weren’t'} trading yet. ${r.parts.filter((p) => !p.real).length === 1 ? 'It is' : 'They are'} stood in for by the market’s own path, scaled by how hard each one swings with the market now. That is a guess, not a record.</p>` : ''}
      ${r.missing.length ? `<p class="fine">Left out for lack of history: ${esc(list(r.missing))}.</p>` : ''}<p class="fine">The next fall will not copy this one. This shows size, not odds.</p>`;

    const t = through(), big = t.list.slice(0, 15);
    if (!big.length) return;
    const cur = big.find((x) => x.k === who) || big[0], o = M.oneFalls(cur, drop / 100, t.total);
    if (!$('select', one)) one.innerHTML = '<h2>If one company falls</h2><div class="dial"><label>Company<select></select></label><label class="slide"><span>Falls by <b></b></span><input type="range" min="5" max="90" step="5"></label></div><p class="answer" aria-live="polite"></p><p class="fine">Only this company moves. In a real shock its neighbours would usually fall too.</p>';
    const sel = $('select', one), opt = big.map((x) => `<option value="${esc(x.k)}">${esc(x.label)}</option>`).join('');
    if (sel.dataset.o !== opt) { sel.innerHTML = opt; sel.dataset.o = opt; }
    sel.value = cur.k; $('input', one).value = drop; $('.slide b', one).textContent = drop + '%';
    $('.answer', one).innerHTML = `You would lose <b>${usd(o.lost)}</b>, or ${share(o.share)} of everything.${o.funds > 0.5 ? ` ${usd(o.funds)} of that would come through your funds${cur.direct ? '' : ', though you never bought it directly'}.` : ''}`;
  }
  root.addEventListener('click', (e) => { const b = e.target.closest('[data-storm]'); if (b) { pick = b.dataset.storm; render(); $(`[data-storm="${pick}"]`, root)?.focus({ preventScroll: true }); } });
  root.addEventListener('input', (e) => { if (e.target.type === 'range') { drop = +e.target.value; render(); } if (e.target.tagName === 'SELECT') { who = e.target.value; render(); } });
  const off = listen(render), size = new ResizeObserver(() => { if (view.firstElementChild && +view.firstElementChild.getAttribute('width') !== view.clientWidth) { drawn = ''; render(true); } });
  size.observe(view); render();
  return () => { off(); size.disconnect(); };
}
