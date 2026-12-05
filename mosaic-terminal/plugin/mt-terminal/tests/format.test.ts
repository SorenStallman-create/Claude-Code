import { expect, test } from 'claude-code/testing'

import {
  C,
  armsLines,
  bandSegments,
  buildForecast,
  buildQuotes,
  buildS1,
  buildSnapshot,
  classifyRunError,
  collectWarnings,
  coverageColor,
  deltaColor,
  fitSegs,
  fmtBp,
  fmtNum,
  fmtPct,
  errorText,
  isCommandAbsent,
  loadFailures,
  parseJson,
  parseSymbols,
  plain,
  quantileBar,
  quantilesOk,
  s1StatusLine,
  statusText,
  truncate,
  verdictColor,
  verifyVerdict,
} from '../hooks/format.js'
import { ARMS, BAND, CAL, FORECAST, MACRO, S1, WATCH } from './fixtures.js'

test('numbers format with grouping, sign and a dash for unknown', () => {
  expect(fmtNum(1234.5)).toBe('1,234.50')
  expect(fmtNum(-0.001)).toBe('0.00')
  expect(fmtNum(null)).toBe('-')
  expect(fmtNum(1234567.891, 0)).toBe('1,234,568')
  expect(fmtPct(0.8855)).toBe('+0.89%')
  expect(fmtPct(-11.95, 1)).toBe('-12.0%')
  expect(fmtPct(0.001)).toBe('0.00%')
  expect(fmtPct(-0.001)).toBe('0.00%')
  expect(fmtPct(undefined)).toBe('-')
  expect(fmtBp(22)).toBe('+22bp')
  expect(fmtBp(-3)).toBe('-3bp')
  expect(fmtBp(0)).toBe('0bp')
})

test('up is green, down is red, flat and unknown are muted', () => {
  expect(deltaColor(0.89)).toBe(C.up)
  expect(deltaColor(-0.89)).toBe(C.down)
  expect(deltaColor(0.001)).toBe(C.muted)
  expect(deltaColor(-0.004)).toBe(C.muted)
  expect(deltaColor(null)).toBe(C.muted)
  expect(deltaColor(0.4, 0)).toBe(C.muted)
})

test('truncate and fitSegs never exceed the width', () => {
  expect(truncate('abcdef', 6)).toBe('abcdef')
  expect(truncate('abcdef', 4)).toBe('abc…')
  expect(truncate('abcdef', 1)).toBe('…')
  expect(truncate('abcdef', 0)).toBe('')
  const segs = [
    { text: 'MT ', color: C.bright },
    { text: 'SPY +0.04%', color: C.up },
  ]
  expect(plain(fitSegs(segs, 40))).toBe('MT SPY +0.04%')
  const cut = fitSegs(segs, 8)
  expect(plain(cut)).toBe('MT SPY …')
  expect(Array.from(plain(cut)).length).toBe(8)
  expect(fitSegs(segs, 0)).toEqual([])
})

test('the S1 status line carries state, price, distance to exit and next check', () => {
  const s1 = buildS1(S1)
  expect(s1?.line).toBe('S1 IN  QQQ 672.16  exit -12.0%  next 12-31')
  expect(statusText(buildSnapshot({ now: 1, mtMissing: false, s1: S1, band: BAND, watch: WATCH, macro: MACRO, cal: CAL, arms: ARMS, forecast: { status: 'absent' }, errors: [] }))).toBe(
    'S1 IN  QQQ 672.16  exit -12.0%  next 12-31',
  )
  expect(s1StatusLine(null)).toBe('S1 n/a')
  const out = buildS1({ ...S1, state: 'OUT', next_check: { date: '2027-01-29', due_now: true }, data_check: { status: 'WARN' }, asif_differs: true, state_asif: 'IN' })
  expect(out?.line).toBe('S1 OUT  QQQ 672.16  re-entry +2.4%  CHECK DUE  as-if IN  DATA WARN')
})

test('the band shows SPY QQQ VIX colored, state, and a warning marker', () => {
  const snap = buildSnapshot({ now: 1000, mtMissing: false, s1: S1, band: BAND, watch: WATCH, macro: MACRO, cal: CAL, arms: ARMS, forecast: { status: 'absent' }, errors: [] })
  const segs = bandSegments(snap, 2000)
  expect(plain(segs)).toBe('MT SPY +0.04%  QQQ +0.89%  VIX +8.61%  pre  ')
  expect(segs[0]?.color).toBe(C.bright)
  const qqq = segs.find(s => s.text === '+0.89%')
  expect(qqq?.color).toBe(C.up)
  expect(snap.warnings).toEqual([])

  const warned = buildSnapshot({ now: 1000, mtMissing: false, s1: { ...S1, warnings: ['partial parse'] }, band: BAND, watch: WATCH, macro: MACRO, cal: CAL, arms: ARMS, forecast: { status: 'absent' }, errors: ['cal: timed out'] })
  expect(warned.warnings).toEqual(['s1: partial parse'])
  const marked = bandSegments(warned, 2000)
  expect(plain(marked).endsWith('⚠ 2 warnings')).toBe(true)
  expect(marked[marked.length - 1]?.color).toBe(C.warn)

  expect(plain(bandSegments(snap, 1000 + 13 * 60 * 1000))).toContain('STALE 13m')
  expect(plain(bandSegments(null, 0))).toContain('loading')
})

test('mt missing is a muted install hint, not an error', () => {
  const snap = buildSnapshot({ now: 1, mtMissing: true, s1: null, band: null, watch: null, macro: null, cal: null, arms: null, forecast: { status: 'absent' }, errors: [] })
  expect(plain(bandSegments(snap, 2))).toContain('pip install -e mosaic-terminal')
  expect(statusText(snap)).toContain('pip install -e mosaic-terminal')
  expect(classifyRunError('spawn mt ENOENT')).toBe('missing')
  expect(classifyRunError('the command timed out after 60000 ms')).toBe('timeout')
})

test('a quote older than 20 minutes in a live session is flagged', () => {
  const stale = [{ symbol: 'QQQ', price: 1, change_pct: 0, market_state: 'open', age_min: 25.4, warnings: [] }]
  expect(collectWarnings([{ name: 'quote', raw: stale }], [])).toEqual([])
  const rows = buildQuotes(stale)
  expect(collectWarnings([], rows)).toEqual(['quote: QQQ is 25m old during the session'])
  expect(collectWarnings([{ name: 's1', raw: { data_check: { status: 'FAIL' } } }], [])).toEqual(['s1: DATA CHECK FAIL'])
  expect(collectWarnings([{ name: 'arms', raw: { ledger_status: 'stale 3d' } }], [])).toEqual(['arms: ledger stale 3d'])
})

test('forecast quantiles: a bar for good data, none for bad', () => {
  const view = buildForecast(FORECAST, 'QQQ')
  expect(view.status).toBe('ok')
  if (view.status !== 'ok') return
  expect(quantilesOk(view.view.q)).toBe(true)
  const bar = quantileBar(view.view.q, 40)
  expect(Array.from(bar).length).toBe(40)
  expect(bar).toContain('|')
  expect(bar).toContain(':')
  expect(bar.indexOf(':')).toBeLessThan(bar.indexOf('|'))
  expect(quantileBar({ ...view.view.q, p50: -20 }, 40)).toBe('')
  expect(quantileBar({ ...view.view.q, p25: null }, 40)).toBe('')
  expect(quantileBar(view.view.q, 3)).toBe('')
  expect(buildForecast({}, 'QQQ')).toEqual({ status: 'error', message: 'no forecast data' })
  expect(buildForecast({ error: 'no data' }, 'QQQ')).toEqual({ status: 'error', message: 'no data' })
})

test('track-record colors and verdict words', () => {
  expect(coverageColor(88)).toBe(C.up)
  expect(coverageColor(82)).toBe(C.warn)
  expect(coverageColor(70)).toBe(C.down)
  expect(coverageColor(null)).toBe(C.muted)
  expect(verdictColor('no skill')).toBe(C.down)
  expect(verdictColor('vol skill, calibrated')).toBe(C.up)
  expect(verdictColor('thin sample')).toBe(C.warn)
  expect(verdictColor('something else')).toBe(C.text)
})

test('verify verdict comes from the summary line and the exit code', () => {
  expect(verifyVerdict('...\n10 pass, 1 warn, 0 fail  (2026-12-04T13:29:19Z)', 0)).toEqual({ verdict: 'WARN', pass: 10, warn: 1, fail: 0 })
  expect(verifyVerdict('11 pass, 0 warn, 0 fail', 0).verdict).toBe('PASS')
  expect(verifyVerdict('9 pass, 0 warn, 2 fail', 1).verdict).toBe('FAIL')
  expect(verifyVerdict('', 0).verdict).toBe('FAIL')
})

test('symbols are checked before they reach argv', () => {
  expect(parseSymbols('qqq, nvda')).toEqual({ symbols: ['QQQ', 'NVDA'], rejected: [] })
  expect(parseSymbols('--help SPY; $(x)')).toEqual({ symbols: [], rejected: ['--help', 'SPY;', '$(x)'] })
  expect(parseSymbols('-QQQ').symbols).toEqual([])
  expect(parseSymbols('^VIX BRK.B').symbols).toEqual(['^VIX', 'BRK.B'])
  expect(parseSymbols('a b c d e f g h i j', 3).symbols.length).toBe(3)
})

test('parsing helpers survive junk', () => {
  expect(parseJson('not json')).toBeNull()
  expect(parseJson('')).toBeNull()
  expect(parseJson('{"a":1}')).toEqual({ a: 1 })
  expect(isCommandAbsent("mt: error: argument command: invalid choice: 'forecast'", 2)).toBe(true)
  expect(isCommandAbsent('boom', 1)).toBe(false)
  expect(buildS1(null)).toBeNull()
  expect(buildSnapshot({ now: 1, mtMissing: false, s1: 'x', band: 7, watch: {}, macro: [], cal: null, arms: false, forecast: { status: 'absent' }, errors: [] }).events).toEqual([])
})

test('the arms lines lead with the QQQ yardstick and chunk the arms', () => {
  const view = buildSnapshot({ now: 1, mtMissing: false, s1: S1, band: BAND, watch: WATCH, macro: MACRO, cal: CAL, arms: ARMS, forecast: { status: 'absent' }, errors: [] }).arms
  const lines = armsLines(view, 1)
  expect(lines.length).toBe(3)
  expect(plain(lines[0] ?? [])).toContain('QQQ -5.4%')
  expect(plain(lines[2] ?? [])).toContain('B -7.2%')
  expect(armsLines(null)[0]?.[0]?.color).toBe(C.muted)
})

test('a failed import is read from stderr as mt wrote it; errorText gives the real reason, not the hint', () => {
  const stderr = [
    "mt: module 'predict' failed to load: ModuleNotFoundError: No module named 'numpy'",
    "mt: module 'ui' failed to load: ImportError: cannot import name 'x'",
    'mt: a module failed to import; install every dependency. Run `mt doctor` for details.',
    'usage: mt [-h] command ...',
    "mt: error: argument command: invalid choice: 'forecast'",
    'mt: that command may belong to a module that failed to load (see above)',
  ].join('\n')
  expect(loadFailures(stderr)).toEqual(["module 'predict' failed to load: ModuleNotFoundError: No module named 'numpy'", "module 'ui' failed to load: ImportError: cannot import name 'x'"])
  expect(loadFailures('mt: error: HTTP 503')).toEqual([])
  expect(errorText(stderr)).toBe("mt: error: argument command: invalid choice: 'forecast'")
  expect(errorText("mt: module 'predict' failed to load: ModuleNotFoundError: No module named 'numpy'\nmt: run `mt doctor`. Run `mt doctor` for details.")).toBe("module 'predict' failed to load: ModuleNotFoundError: No module named 'numpy'")
  expect(errorText('Traceback (most recent call last):\n  File "x.py", line 3\nKeyError: close')).toBe('KeyError: close')
  expect(errorText('')).toBe('')
  expect(isCommandAbsent(stderr, 2)).toBe(true)
  expect(classifyRunError('Error: spawn mt ENOENT')).toBe('missing')
})
