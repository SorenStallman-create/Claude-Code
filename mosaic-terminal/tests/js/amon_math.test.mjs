import test from 'node:test';
import assert from 'node:assert/strict';
import * as M from '../../mt/amon/static/js/math.js';
const near = (a, b, e = 1e-9) => assert.ok(Math.abs(a - b) < e, `${a} is not ${b}`);
const q = (price, prev = price, currency = 'USD') => ({ price, prev_close: prev, currency });

test('a position with no price is never counted as zero', () => {
  const v = M.valued([{ sym: 'A', shares: 10, cost: 5 }, { sym: 'B', shares: 1, cost: null }, { sym: 'C', shares: 2, cost: 1 }], { A: q(10, 8), B: { error: 'x' }, C: q(9, 9, 'EUR') });
  assert.equal(v.total, 100); assert.deepEqual(v.unpriced, ['B', 'C']); assert.equal(v.rows[0].gain, 50); assert.equal(v.rows[0].day, 20); assert.equal(v.rows[1].weight, null);
});
test('look-through adds direct and fund money for one company, including both share classes', () => {
  const rows = [{ sym: 'GOOG', value: 100 }, { sym: 'F', value: 200 }, { sym: 'G', value: 100 }];
  const who = { GOOG: { k: 'cik:1', sym: 'GOOGL', kind: 'company' }, F: { k: 'fund:F', kind: 'fund' }, G: { k: 'fund:G', sym: 'G', kind: 'fund' } };
  const funds = { F: { holdings: [{ k: 'cik:1', sym: 'GOOGL', pct: 10 }, { k: 'cik:2', sym: 'Z', pct: 85 }], stock_pct: 95, opaque: null }, G: { holdings: [{ k: 'cik:1', pct: 60 }], stock_pct: 60, opaque: 'contracts' } };
  const x = M.lookThrough(rows, who, funds), g = x.list.find((i) => i.k === 'cik:1');
  near(g.dollars, 120); near(g.direct, 100); near(g.hidden, 20); near(g.via.F, 20); near(x.rest, 10); assert.deepEqual(x.whole, ['G']);
  near(M.sum(x.list, (i) => i.dollars) + x.rest, 400);
});
test('concentration', () => {
  near(M.effective([{ weight: .25 }, { weight: .25 }, { weight: .25 }, { weight: .25 }]), 4);
  assert.deepEqual(M.fewest([{ weight: .3 }, { weight: .3 }, { weight: .4 }], .5), { n: 2, share: .6 });
  assert.deepEqual(M.overlap({ holdings: [{ k: 'a', pct: 60 }, { k: 'b', pct: 40 }] }, { holdings: [{ k: 'a', pct: 30 }, { k: 'c', pct: 70 }] }), { pct: 30, n: 1 });
});
test('suppliers count each company once, and only when that company said so itself', () => {
  const l = M.leaning([{ sym: 'N', weight: .3, dollars: 30 }, { sym: 'A', weight: .1, dollars: 10 }], [{ by: 'T', to: 'N', from: 'N' }, { by: 'T', to: 'N', from: 'N' }, { by: 'T', to: 'A', from: 'A' }, { by: 'U', to: 'A', from: 'U' }, { by: 'T', to: 'X', from: 'X' }, { by: 'N', to: 'N', from: 'N' }]);
  assert.equal(l.length, 1); near(l[0].weight, .4); assert.equal(l[0].to.length, 2);
});
test('long-term starts the day after the anniversary, leap years included', () => {
  assert.equal(M.longTermFrom('2025-12-22'), '2026-12-23'); assert.equal(M.longTermFrom('2024-02-29'), '2025-03-02'); assert.equal(M.longTermFrom('2025-12-31'), '2027-01-01');
  const c = M.taxClock({ bought: '2026-01-10', gain: 1000 }, '2026-12-22', { short: 30, long: 20 });
  assert.equal(c.left, 20); assert.equal(c.long, false); near(c.extra, 100);
  assert.equal(M.taxClock({ bought: '2026-01-10', gain: -5 }, '2026-12-22', { short: 30, long: 20 }).extra, null);
  assert.equal(M.taxClock({ bought: '2025-12-22', gain: 5 }, '2026-12-22', {}).long, false); assert.equal(M.taxClock({ bought: '2025-12-22', gain: 5 }, '2026-12-23', {}).long, true);
});
test('a storm is value weighted and names what it had to leave out', () => {
  const s = M.throughStorm([{ sym: 'A', value: 300 }, { sym: 'B', value: 100 }, { sym: 'C', value: 50 }], { A: { storms: { x: { path: [1, .5], end: .5, real: true } } }, B: { storms: { x: { path: [1, .9], end: .9, real: false } } } }, 'x');
  near(s.end, .6); near(s.lost, -160); assert.deepEqual(s.missing, ['C']); near(s.standin, .25); assert.equal(s.parts[0].sym, 'A'); near(s.path[1], .6);
  near(M.oneFalls({ dollars: 50, direct: 20, hidden: 30 }, .5, 100).share, .25);
});
test('the ridge holds today’s shares throughout and ends at today’s value', () => {
  const d = ['2026-01-01', '2026-01-02', '2026-01-05'];
  const r = M.ridge([{ sym: 'A', value: 200 }, { sym: 'B', value: 100 }], { SPY: { dates: d, adj: [10, 11, 12] }, A: { dates: d, adj: [1, 1.5, 2] }, B: { dates: [d[0], d[2]], adj: [5, 10] } }, 'SPY', 99);
  near(r.value[0], 150); near(r.value[1], 200); near(r.value[2], 300); near(r.own[2], 2); near(r.market[2], 1.2);
});
test('same-day filing and move become one story without losing either', () => {
  const s = M.stories([{ id: 'm', sym: 'N', kind: 'move', date: 'd', level: 3 }, { id: 'f', sym: 'N', kind: 'filing', date: 'd', level: 2 }, { id: 'o', sym: 'O', kind: 'move', date: 'd', level: 2 }]);
  assert.equal(s.length, 2); assert.equal(s[0].id, 'f'); assert.equal(s[0].level, 3); assert.equal(s[0].move.id, 'm');
});
test('broker files: Fidelity, Schwab and a plain list', () => {
  const f = M.readBroker('\uFEFFAccount Number,Account Name,Symbol,Description,Quantity,Last Price,Cost Basis Total,Average Cost Basis,Type\nX123,Roth,SPAXX**,CASH,,,,,Cash\nX123,Roth,NVDA,NVIDIA,"1,150.5",$141.44,"$100,000.00",$86.92,Cash\nX123,Roth, -NVDA270115C200,CALL,1,2,3,4,Margin\n\n"Date downloaded"\n');
  assert.equal(f.positions.length, 1); assert.equal(f.positions[0].shares, 1150.5); assert.equal(f.positions[0].cost, 86.92); assert.equal(f.skipped.length, 2); assert.ok(!JSON.stringify(f).includes('X123'));
  const s = M.readBroker('"Positions for account XXXX-1234"\n\n"Symbol","Description","Qty (Quantity)","Price","Cost Basis"\n"BRK/B","BERKSHIRE","10","$500","$4,000.00"\n"Cash & Cash Investments","--","--","--","--"\n');
  assert.deepEqual([s.positions[0].sym, s.positions[0].cost], ['BRK-B', 400]);
  const p = M.readBroker('Ticker,Shares,Purchase date\nKO,5,3/4/2025'); assert.equal(p.positions[0].bought, '2025-03-04');
  assert.ok(M.readBroker('Date,Action\n1,2').error);
});
