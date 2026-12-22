// How one event reads, in a list and on a flag. Words are fixed per kind of event; nothing is generated.
import { esc, day, signed, share, usd, list } from './core.js';
import { flame, ring } from './scene.js';
import { S, nameOf, brief, kinds } from './state.js';
import * as M from './math.js';

const SHORT = { '5.02': 'leadership or pay', '2.02': 'results', '1.01': 'new agreement', '1.02': 'agreement ended', '2.01': 'deal closed', '2.03': 'new debt', '2.05': 'restructuring', '4.02': 'accounts withdrawn', '4.01': 'new auditor',
  '1.05': 'cyber incident', '1.03': 'bankruptcy', '3.01': 'delisting notice', '2.06': 'impairment', '5.01': 'change of control', '3.02': 'share sale', '3.03': 'rights changed', '2.04': 'debt called' };
export function short(e) {
  if (e.kind === 'line') return e.title.replace(/^is /, '').replace(' you set', '').replace('the ', 'your ');
  if (e.syms) return e.title;
  const m = e.kind === 'move' ? e : e.move, moved = m ? `${m.pct > 0 ? 'rose' : 'fell'} ${Math.abs(m.pct).toFixed(1)}%` : '';
  if (e.kind === 'move') return moved;
  if (e.kind === 'low') return 'one-year low';
  if (e.kind === 'insider') return e.title;
  const what = /CEO or CFO/.test(e.title) ? 'CEO or CFO change' : SHORT[e.item] || { '10-Q': 'quarterly report', '10-K': 'annual report', 'NT 10-Q': 'report late', 'NT 10-K': 'report late', '424B5': 'offering' }[e.form] || e.form || 'filing';
  return moved ? `${what}, ${moved}` : what;
}
export function headline(e, bare) { return (bare ? e.title.replace(/^is /, '') : e.title) + (e.move ? `, and ${e.move.title} the same day` : ''); }

export function item(e, o = {}) {
  const note = o.why?.[e.sym], w = M.sum(e.syms || [e.sym], (x) => o.weights?.get(kinds[x]?.k) || 0);
  const facts = [];
  if (e.text) facts.push(e.text);
  if (e.move?.text) facts.push(e.move.text);
  if (e.beside && !e.move) facts.push(`${e.beside.same_day ? 'Same day' : 'The day before'}: ${e.beside.title}.`);
  const src = e.kind === 'line' ? 'A line you set' : e.url ? `<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.source)}</a>` : esc(e.source);
  return `<article class="item l${e.level}"><div class="mk">${e.level === 3 ? flame() : e.level === 2 ? ring() : ''}<span class="sr">${e.level === 3 ? 'Beacon' : e.level === 2 ? 'Notable' : 'Routine'}</span></div>
    <div class="body"><h3>${o.bare ? '' : (e.syms || [e.sym]).map((x) => `<a href="#/company/${encodeURIComponent(x)}">${esc(nameOf(x))}</a>`).join(' and ') + ' '}${esc(o.bare ? headline(e, true)[0].toUpperCase() + headline(e, true).slice(1) : headline(e))}</h3>
      ${e.quote ? `<blockquote>${esc(e.quote)}</blockquote>` : ''}${note && e.level === 3 ? `<p class="mine"><span>Why you own it:</span> ${esc(note)}</p>` : ''}
      ${facts.length ? `<p>${esc(facts.join(' '))}</p>` : ''}<div class="fine"><span>${src}</span><details><summary>Why it’s here</summary>${esc(e.why)}${e.move ? ' ' + esc(e.move.why) : ''}</details></div></div>
    <div class="side"><time datetime="${e.date}">${day(e.date, e.date.slice(0, 4) !== S.today.slice(0, 4))}</time>${w && !o.bare ? `<span>${share(w)} of your money</span>` : ''}</div></article>`;
}
/** Lines a person drew, as events, so they rank beside everything else. */
export const whoOf = (e) => (e.syms ? list(e.syms) : brief(e.sym));
export function lines(rows) {
  const seen = new Set();
  return rows.flatMap((p) => {
    const c = M.crossed(p); if (!c || seen.has(p.sym)) return []; seen.add(p.sym);
    return [{ id: `${p.sym}:line:${c.side}`, sym: p.sym, date: S.today, kind: 'line', level: 3, title: `is ${c.side} the ${usd(c.line, c.line % 1 ? 2 : 0)} line you set`, text: `It is at ${usd(p.price, 2)}, ${signed((p.price / c.line - 1) * 100)}% from that line.`, why: 'You drew this line, so crossing it always lights a beacon.', source: 'A line you set', url: null }];
  });
}
