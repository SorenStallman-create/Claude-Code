import { expect, test } from 'claude-code/testing'

import {
  bar,
  buildForecast,
  buildQuotes,
  buildS1,
  cellsText,
  divBar,
  divBarSegs,
  exitGauge,
  fanBar,
  flowBarSegs,
  gauge,
  gaugeSegs,
  plain,
  rangeBar,
  shadeBar,
  spark,
  zStripSegs,
  C,
} from '../hooks/format.js'
import { REAL_FORECAST, REAL_QUOTES, REAL_S1 } from './fixtures/real.js'

test('bar fills left to right in eighths and is always the width asked for', () => {
  expect(bar(0.55, 10)).toBe('█████▌░░░░')
  expect(bar(0.5, 10)).toBe('█████░░░░░')
  expect(bar(0.03, 10)).toBe('▎░░░░░░░░░')
  expect(bar(0, 6)).toBe('░░░░░░')
  expect(bar(1, 6)).toBe('██████')
  expect(bar(7, 4)).toBe('████')
  expect(bar(-1, 4)).toBe('░░░░')
  expect(bar(Number.NaN, 4)).toBe('░░░░')
  expect(bar(0.5, 0)).toBe('')
  for (let i = 0; i <= 100; i++) expect(Array.from(bar(i / 100, 13)).length).toBe(13)
  expect(shadeBar(0.55, 10)).toBe('▓▓▓▓▓▒░░░░')
  expect(Array.from(shadeBar(0.37, 9)).length).toBe(9)
})

test('the diverging bar is centered on zero: green right, red left, clipped values marked', () => {
  expect(divBar(-5, 10, 11)).toBe('░░▐██│░░░░░')
  expect(divBar(5, 10, 11)).toBe('░░░░░│██▌░░')
  expect(divBar(0, 10, 11)).toBe('░░░░░│░░░░░')
  expect(divBar(0.89, 3, 11)).toBe('░░░░░│█▌░░░')
  expect(divBar(25, 10, 11)).toBe('░░░░░│████»')
  expect(divBar(-25, 10, 11)).toBe('«████│░░░░░')
  expect(divBar(null, 3, 11)).toBe('░░░░░│░░░░░')
  expect(divBar(2, 0, 11)).toBe('░░░░░│░░░░░')
  const segs = divBarSegs(-5, 10, 11)
  expect(segs.filter(s => s.color === C.down).map(s => s.text).join('')).toBe('▐██')
  expect(divBarSegs(5, 10, 11).filter(s => s.color === C.up).map(s => s.text).join('')).toBe('██▌')
  for (const w of [3, 4, 9, 10, 21]) expect(Array.from(divBar(-3, 10, w)).length).toBe(w)
})

test('the 52-week range bar puts the price where it sits between the low and the high', () => {
  const spy = buildQuotes(REAL_QUOTES)[0]
  expect(spy?.wk52Low).toBe(629.28)
  expect(rangeBar(spy?.price, spy?.wk52Low, spy?.wk52High, [], 20)).toBe('──────────────●─────')
  expect(rangeBar(629.28, 629.28, 781.62, [], 10)).toBe('●─────────')
  expect(rangeBar(781.62, 629.28, 781.62, [], 10)).toBe('─────────●')
  expect(rangeBar(null, 1, 2, [], 6)).toBe('······')
  // A marker outside the scale is pinned to the edge and says so.
  expect(rangeBar(5, 0, 10, [{ at: 99, ch: 'M' }], 5)).toBe('──●─›')
})

test('the forecast fan: range, core, median and the current price on the p05..p95 scale', () => {
  const f = buildForecast(REAL_FORECAST, 'QQQ')
  expect(f.status).toBe('ok')
  if (f.status !== 'ok') return
  expect(fanBar(f.view.q, 40)).toBe('▒▒▒▒▒▒▒▒▒▒▒▒▒▒████████◆███████▒▒▒▒▒▒▒▒▒▒')
  expect(fanBar({ ...f.view.q, p50: -99 }, 40)).toBe('')
  expect(fanBar({ ...f.view.q, p25: null }, 40)).toBe('')
  expect(Array.from(fanBar(f.view.q, 17)).length).toBe(17)
})

test('gauges for percentiles and probabilities; extremes are drawn in the hot shade', () => {
  expect(gauge(94.9, 10)).toBe('█████████▌')
  expect(gauge(50.81, 10)).toBe('█████▏░░░░')
  expect(gauge(0, 4)).toBe('░░░░')
  expect(gauge(100, 4)).toBe('████')
  expect(gauge(null, 5)).toBe('░░░░░')
  expect(gaugeSegs(94.9, 10)[0]?.color).toBe(C.hot)
  expect(gaugeSegs(5, 10)[0]?.color).toBe(C.hot)
  expect(gaugeSegs(50, 10)[0]?.color).toBe(C.accent)
  expect(gaugeSegs(null, 10)[0]?.color).toBe(C.faint)
})

test('the S1 exit gauge puts price, exit line, re-entry line and 12m high on one scale', () => {
  const s1 = buildS1(REAL_S1)
  expect(s1).not.toBeNull()
  if (s1 === null) return
  const levels = { price: s1.qqq, exitLine: s1.exitLine, reentryLine: s1.reentryLine, hi12: s1.hi12 }
  expect(exitGauge(levels, 40)).toBe('X▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒●───R─────────────H')
  expect(exitGauge({ ...levels, price: null }, 40)).toBe('')
  expect(exitGauge(levels, 7).length).toBe(7)
})

test('sparklines, net flow bars and factor strips', () => {
  expect(spark([1, 2, 3, 5, 8])).toBe('▁▂▃▅█')
  expect(spark([4, 4])).toBe('▄▄')
  expect(spark([1, null, 3])).toBe('▁·█')
  expect(spark([])).toBe('')
  expect(plain(flowBarSegs(0, 1_158_142_033, 15))).toBe('███████│░░░░░░░')
  expect(plain(flowBarSegs(10, 10, 15))).toBe('░░░░░░░│░░░░░░░')
  expect(plain(flowBarSegs(null, 5, 15))).toBe('░░░░░░░│░░░░░░░')
  expect(plain(zStripSegs([1.2, -0.4, 0, null, 2.5, -3]))).toBe('▄▄▂▂····████')
  expect(cellsText([])).toBe('')
})
