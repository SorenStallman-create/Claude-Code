import { expect, test } from 'claude-code/testing'

import {
  buildCftc,
  buildCrypto,
  buildExtras,
  buildForecast,
  buildInsider,
  buildMacro,
  buildNews,
  buildQuotes,
  buildRates,
  buildRead,
  buildScreen,
  buildShort,
  buildSnapshot,
  buildTech,
  buildVerify,
  bandSegments,
  C,
  collectWarnings,
  fmtBp,
  fmtCompact,
  fmtNum,
  fmtPct,
  fmtPlainPct,
  fmtSigned,
  forecastLines,
  gradeBadge,
  metaOf,
  parseScreenArgs,
  plain,
  pUpSegs,
  readHeadline,
  sortBullets,
  statusText,
  tailSegs,
  withExtras,
  withScreen,
  withVerify,
} from '../hooks/format.js'
import type { Fetched } from '../hooks/format.js'
import { footLines, screenLines, skillHeader, tabSections, tagStrip } from '../hooks/sections.js'
import { SCREEN, READ } from './fixtures/contract.js'
import {
  REAL_ARMS,
  REAL_CAL,
  REAL_CFTC,
  REAL_CRYPTO,
  REAL_FORECAST,
  REAL_INSIDER,
  REAL_MACRO,
  REAL_NEWS,
  REAL_QUOTES,
  REAL_RATES,
  REAL_S1,
  REAL_SHORT,
  REAL_TECH,
  REAL_VERIFY,
  REAL_WATCH,
} from './fixtures/real.js'

const ok = (raw: unknown): Fetched => ({ raw, absent: false, error: '' })
const NOW = 1_800_000_000_000

function fullSnapshot() {
  const base = buildSnapshot({
    now: NOW,
    mtMissing: false,
    s1: REAL_S1,
    band: REAL_QUOTES.slice(0, 3),
    watch: REAL_WATCH,
    macro: REAL_MACRO,
    rates: REAL_RATES,
    cal: REAL_CAL,
    arms: REAL_ARMS,
    forecast: buildForecast(REAL_FORECAST, 'QQQ'),
    tech: ok(REAL_TECH),
    read: ok(READ),
    focus: 'QQQ',
    errors: [],
  })
  const extras = buildExtras({ now: NOW, cftc: ok(REAL_CFTC), short: ok(REAL_SHORT), insider: ok(REAL_INSIDER), news: ok(REAL_NEWS), crypto: ok(REAL_CRYPTO) })

  return withScreen(withVerify(withExtras(base, extras), ok(REAL_VERIFY), NOW), ok(SCREEN), NOW)
}

const text = (lines: ReadonlyArray<ReadonlyArray<{ text: string }>>): string[] => lines.map(l => l.map(s => s.text).join(''))

test('numbers from the real mt output format to exact strings', () => {
  const [spy, qqq, , vix] = buildQuotes(REAL_WATCH)
  expect([spy?.sym, fmtNum(spy?.price), fmtPct(spy?.chgPct)]).toEqual(['SPY', '739.18', '+0.04%'])
  expect([qqq?.sym, fmtNum(qqq?.price), fmtPct(qqq?.chgPct)]).toEqual(['QQQ', '672.16', '+0.89%'])
  expect([vix?.sym, fmtNum(vix?.price), fmtPct(vix?.chgPct), fmtPct(vix?.pctFromHigh, 1)]).toEqual(['VIX', '19.37', '+4.93%', '-51.6%'])
  expect(fmtPct(-11.95, 2)).toBe('-11.95%')
  expect(fmtPct(-11.95, 1)).toBe('-12.0%')
  expect(fmtNum(52313, 2)).toBe('52,313.00')
  expect(fmtBp(22)).toBe('+22bp')
  expect(fmtSigned(-232437)).toBe('-232,437')
  expect(fmtSigned(21501)).toBe('+21,501')
  expect(fmtPlainPct(33.71)).toBe('33.7%')
  expect([1_158_142_033.2799, 42_497_175, 2_177_354, 950, -232_437, 0, null].map(n => fmtCompact(n))).toEqual(['1.16B', '42.5M', '2.18M', '950', '-232K', '0', '-'])
  const macro = buildMacro(REAL_MACRO, [])
  expect([macro?.y10, macro?.y10Chg, macro?.s2s10Bp, macro?.s2s10Chg, macro?.vix]).toEqual([5.08, 1, 22, 1, 19.37])
  expect(macro?.spreads).toEqual([
    { key: '2s10s', bp: 22, chgBp: 1 },
    { key: '3m10y', bp: 74, chgBp: 0 },
  ])
  expect(macro?.fearGreed).toEqual({ value: 6, label: 'Extreme Fear', index: 'crypto', asOf: '2026-12-04' })
  const rates = buildRates(REAL_RATES)
  expect(rates?.tenors.length).toBe(11)
  expect(rates?.tenors[0]).toEqual({ tenor: '1m', latest: 4.29, chg1wBp: 2, chg1mBp: 26, chg1yBp: 46 })
  expect(rates?.shape).toBe('▁▁▂▃▄▄▄▅▅█▇')
})

test('the forecast block shows every real field and labels the direction with no edge', () => {
  const f = buildForecast(REAL_FORECAST, 'QQQ')
  expect(f.status).toBe('ok')
  if (f.status !== 'ok') return
  const v = f.view
  expect([v.pUp, v.pDrop10, v.pDrop20, v.baseRateUp, v.directionEdge, v.hasVolSkill, v.n]).toEqual([50.81, 13.93, 1.69, 62.15, false, true, 272])
  expect(plain(pUpSegs(v))).toBe('P(up) 50.8% █████▏░░░░ base 62.2%  no demonstrated edge over base rate')
  expect(pUpSegs(v)[1]?.color).toBe(C.faint)
  expect(plain(pUpSegs({ ...v, directionEdge: true, baseRateUp: null }))).toBe('P(up) 50.8% █████▏░░░░')
  expect(plain(tailSegs(v))).toBe('P(drop>10%) 13.9% █▏░░░░░░   P(drop>20%) 1.7% ▏░░░░░░░')
  expect(text(forecastLines(v, 88))).toEqual([
    'QQQ vol 32.3% ann   h21d   px 672.16',
    'P(up) 50.8% █████▏░░░░ base 62.2%  no demonstrated edge over base rate',
    'P(drop>10%) 13.9% █▏░░░░░░   P(drop>20%) 1.7% ▏░░░░░░░',
    'p05 -15.3%  p25 -6.2%  p50 +0.2%  p75 +5.2%  p95 +11.7%  ',
    '▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒███████████◆█████████▒▒▒▒▒▒▒▒▒▒▒  ◆ now ┃ p50',
    'track vol-skill +19%  cov90 83% (90)  cov50 43% (50)  brier -5.3%  n=272',
    'verdict Direction: no demonstrated edge over base rate; volatility forecast skill: yes (+19.3% vs naive)',
  ])
  // Bad quantiles are said to be bad, not drawn.
  expect(text(forecastLines({ ...v, q: { ...v.q, p50: -99 } }, 88))).toContain('QUANTILES INVALID')
  expect(text(forecastLines({ ...v, n: 12 }, 88))).toContain('THIN n<30')
})

test('every section carries its source, as-of and warnings from the JSON', () => {
  const m = metaOf(REAL_FORECAST)
  expect(m.source).toBe('Yahoo Finance chart API (unofficial; can be delayed ~15 min for some venues) (adjclose = dividend-adjusted)')
  expect(m.asOf).toBe('2026-12-03')
  expect(m.retrieved).toBe('2026-12-04T13:49:34Z')
  expect(m.warnings.length).toBe(3)
  expect(m.warnings[1]?.startsWith('MISCALIBRATED')).toBe(true)
  expect(metaOf(REAL_MACRO).asOf).toBe('2026-12-02..2026-12-04')
  expect(metaOf(REAL_MACRO).source).toBe('Treasury.gov')
  expect(metaOf(REAL_CAL).source).toBe('BLS + Fed')
  expect(metaOf(REAL_S1).asOf).toBe('2026-12-03')
  expect(text(footLines('forecast', m))).toEqual([
    'forecast Yahoo Finance chart API · as of 2026-12-03',
    '⚠ 6705 overlapping history windows are ~319 independent ones',
    '⚠ MISCALIBRATED: walk-forward p05-p95 band hit 83% vs nominal 90%: bands were too narrow (outcomes escaped more often than stated)',
    '⚠ MISCALIBRATED: walk-forward p25-p75 band hit 43% vs nominal 50%: bands were too narrow (outcomes escaped more often than stated)',
  ])
  expect(text(footLines('cal', metaOf(REAL_CAL)))).toEqual(['cal BLS + Fed · got 2026-12-04T13:49:31Z'])
})

test('a stale value always carries a STALE marker and a failed command shows its error, not a number', () => {
  const stale = { ...REAL_MACRO, stale: ['dxy'] }
  expect(metaOf(stale).stale).toBe(true)
  expect(text(footLines('macro', metaOf(stale)))[0]).toContain('STALE')
  expect(collectWarnings([{ name: 'macro', raw: stale }], [])).toEqual(['macro: stale dxy'])
  expect(collectWarnings([{ name: 'cftc', raw: { stale: true } }], [])).toEqual(['cftc: stale'])
  const quotes = buildQuotes([{ ...REAL_QUOTES[1], market_state: 'open', age_min: 31.2 }])
  const old = buildSnapshot({ now: NOW, mtMissing: false, s1: REAL_S1, band: [{ ...REAL_QUOTES[1], market_state: 'open', age_min: 31.2 }], watch: [], macro: null, cal: null, arms: null, forecast: { status: 'absent' }, errors: [] })
  expect(quotes[0]?.sym).toBe('QQQ')
  expect(old.meta.quotes?.stale).toBe(true)
  expect(plain(bandSegments(old, NOW))).toContain('STALE quote')
  expect(plain(bandSegments(old, NOW + 13 * 60 * 1000))).toContain('STALE 13m')

  // A failed forecast: the error text from mt replaces every value, and the old value is not kept.
  const failed = buildSnapshot({
    now: NOW,
    mtMissing: false,
    s1: null,
    band: null,
    watch: REAL_WATCH,
    macro: REAL_MACRO,
    cal: REAL_CAL,
    arms: REAL_ARMS,
    forecast: { status: 'error', message: 'mt: error: HTTP 503' },
    errors: ['s1: mt: error: Yahoo timeout', 'forecast: mt: error: HTTP 503'],
  })
  expect(failed.meta.s1?.error).toBe('mt: error: Yahoo timeout')
  expect(failed.s1).toBeNull()
  const now = text(tabSections('now', failed, { width: 88, nowMs: NOW, focus: 'QQQ' }).flatMap(s => s.lines))
  expect(now).toContain('✖ s1: mt: error: Yahoo timeout')
  expect(now).toContain('✖ forecast: mt: error: HTTP 503')
  expect(now.some(l => l.includes('672.16'))).toBe(false)
  expect(statusText(failed)).toBe('S1 n/a  ⚠2')
})

test('flows, news, crypto, insider and verify build from the real output', () => {
  const cftc = buildCftc(REAL_CFTC)
  expect(cftc?.reportDate).toBe('2026-11-24')
  expect(cftc?.contracts[0]).toEqual({
    label: 'S&P 500 E-mini',
    date: '2026-11-24',
    openInterest: 2177354,
    weeks: 156,
    groups: [
      { group: 'AssetMgr', net: 916550, chg: 21501, pctile: 40.4, netPctOi: 42.1 },
      { group: 'LevFunds', net: -232437, chg: 2541, pctile: 94.9, netPctOi: -10.7 },
    ],
  })
  expect(buildShort(REAL_SHORT)?.tickers[0]).toEqual({
    ticker: 'NVDA',
    date: '2026-12-03',
    ratioPct: 33.71,
    shortVolume: 42497175,
    totalVolume: 126061402,
    history: [31.61, 39.06, 39.62, 41.7, 33.71],
  })
  const ins = buildInsider(REAL_INSIDER)
  expect([ins?.sym, ins?.windowDays, ins?.buyValue, ins?.sellCount, ins?.sell10b51Count]).toEqual(['NVDA', 180, 0, 39, 21])
  expect(fmtCompact(ins?.netValue ? Math.abs(ins.netValue) : null)).toBe('1.16B')
  expect(buildNews(REAL_NEWS)?.items[0]?.when).toBe('12-04 07:57 EST')
  expect(buildCrypto(REAL_CRYPTO)?.coins[0]).toMatchObject({ symbol: 'BTC', price: 52313, chg24: -0.31162, checkOk: true })
  expect(buildTech(REAL_TECH, 'QQQ')).toMatchObject({ sym: 'QQQ', trend: 'mixed', rsi14: 50.35650772906074 })
  const verify = buildVerify(REAL_VERIFY)
  expect([verify?.passed, verify?.warned, verify?.failed, verify?.checks.length]).toEqual([10, 1, 0, 11])
  expect(buildCftc({})).toBeNull()
  expect(buildVerify({})).toBeNull()
})

test('the pane tabs hold every block, with bars, from the real output', () => {
  const snap = fullSnapshot()
  const ctx = { width: 88, nowMs: NOW, focus: 'QQQ' }
  const sec = (tab: Parameters<typeof tabSections>[0], title: string) => tabSections(tab, snap, ctx).find(s => s.title === title)
  expect(tabSections('now', snap, ctx).map(s => s.title)).toEqual(['READ', 'S1', 'VOL QQQ', 'EVENTS 7d', 'RATES', 'POSITIONING'])
  expect(text(sec('now', 'S1')?.lines ?? [])).toEqual([
    'S1 IN  QQQ 672.16  exit -12.0%  next 12-31  provisional',
    '─X▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒●─────R─────────────────H─',
    'X exit 591.82  ● 672.16  R re-entry 688.50  H 12m high 739.77',
    'to exit -11.95%  to re-entry +2.43%  dd -9.14%',
  ])
  expect(text(sec('now', 'RATES')?.lines ?? [])).toEqual([
    '10y 5.08% +1bp   FF 3.89%   HY OAS 3.48%',
    '2s10s  +22bp +1bp   ░░░░░░░░░░░░░░░│██░░░░░░░░░░░░░ ±150bp',
    '3m10y  +74bp 0bp    ░░░░░░░░░░░░░░░│███████▌░░░░░░░ ±150bp',
  ])
  expect(text(sec('now', 'POSITIONING')?.lines ?? [])[0]).toBe('S&P 500 E-mini LevFunds p95  █████████▌ ◆   -232,437 -10.7% OI +2,541')
  expect(text(sec('mkts', 'QUOTES')?.lines ?? [])[2]).toBe('QQQ     672.16    +0.89%  ░░░░░│█▌░░░  ────────────●───────── -11.9% pre')
  expect(text(sec('mkts', 'RETURNS')?.lines ?? [])[2]).toBe('QQQ    +6.0%  -1.9%  -6.3%  +9.4%')
  expect(text(sec('macro', 'YIELDS')?.lines ?? [])[9]).toBe('10y  5.08%  ███████████▉░░  ░░░░░│████░ +23bp 1m +13bp 1y +102bp')
  expect(text(sec('flows', 'SHORT VOL')?.lines ?? [])[0]).toBe('NVDA   33.7%  ███▍░░░░░░  ▁▆▇█▂  42.5M/126M  2026-12-03')
  expect(text(sec('flows', 'INSIDER')?.lines ?? [])[1]).toBe('      ███████│░░░░░░░  0 buys  39 sells  21 on 10b5-1')
  expect(text(sec('s1', 'ARMS A-I')?.lines ?? [])[3]).toBe('B IN     -7.19% -1.75pt  ░░░░░░▐███│░░░░░░░░░░')
  expect(text(sec('s1', 'TARGET')?.lines ?? [])[0]).toBe('QQQ     80%  ████████████▊░░░')
  expect(text(sec('cal', 'CALENDAR 7d')?.lines ?? [])[0]).toBe('● Fri 12-04 08:30  Employment Situation')
  expect(text(sec('verify', 'VERIFY')?.lines ?? [])[0]).toBe('10 pass  1 warn  0 fail  ██████████████▌░')
  expect(text(sec('verify', 'VERIFY')?.lines ?? [])[7]).toContain('WARN QQQ quote vs latest 1-minute bar')
  // Nothing in any tab is blank, and every section names where its numbers came from.
  for (const tab of ['now', 'mkts', 'macro', 'flows', 'fcst', 's1', 'cal', 'news', 'screen', 'verify'] as const) {
    for (const s of tabSections(tab, snap, ctx)) expect(s.lines.length).toBeGreaterThan(0)
  }
  expect(tabSections('flows', snap, ctx).every(s => s.foot.length > 0)).toBe(true)
})

test('mt read: a tag strip and graded rows, text from mt only, tested first, dim when no edge', () => {
  const read = buildRead(READ)
  expect(read?.headline).toBe('RISK-ON | VOL p42 | CURVE +22bp | S1 IN -12.0%')
  expect(read?.bullets.map(b => b.grade)).toEqual(['context', 'tested', 'no-edge', 'context', 'context', 'tested', 'unknown'])
  expect(sortBullets(read as NonNullable<typeof read>).map(b => b.grade)).toEqual(['tested', 'tested', 'context', 'context', 'context', 'no-edge', 'unknown'])
  expect(gradeBadge('tested')).toEqual({ text: '[TESTED]', color: C.bright })
  expect(gradeBadge('context')).toEqual({ text: '[CONTEXT]', color: C.muted })
  expect(gradeBadge('no-edge')).toEqual({ text: '[NO EDGE]', color: C.faint })
  expect(plain(tagStrip(READ.headline))).toBe('RISK-ON │ VOL p42 │ CURVE +22bp │ S1 IN -12.0%')
  expect(buildRead({})).toBeNull()
  expect(buildRead({ headline: '', bullets: [{ text: '', grade: 'tested' }] })).toBeNull()

  const snap = fullSnapshot()
  expect(readHeadline(snap)).toBe(READ.headline)
  const lines = text(tabSections('now', snap, { width: 88, nowMs: NOW, focus: 'QQQ' })[0]?.lines ?? [])
  expect(lines).toEqual([
    'RISK-ON │ VOL p42 │ CURVE +22bp │ S1 IN -12.0%',
    '[TESTED] vol skill +19% vs naive vol',
    '[TESTED] S1 exit -11.95% s1',
    '[CONTEXT] ctx: 2s10s +22bp rates',
    '[CONTEXT] LevFunds S&P net p95 positioning',
    '[CONTEXT] NFP 12-04 08:30 events',
    '+2 more  /mt-read',
  ])
  // The band and the status line carry the headline when it fits, and never otherwise.
  expect(plain(bandSegments(snap, NOW)).endsWith(READ.headline)).toBe(true)
  expect(statusText(snap, 100)).toBe(`S1 IN  QQQ 672.16  exit -12.0%  next 12-31  ⚠4  ${READ.headline}`.replace('  ⚠4', '  ⚠4'))
  expect(statusText(snap, 40)).toBe('S1 IN  QQQ 672.16  exit -12.0%  next 12-31  ⚠4')
  expect(statusText(snap)).toBe('S1 IN  QQQ 672.16  exit -12.0%  next 12-31  ⚠4')
  // No mt read: a muted line, no invented text.
  const none = buildSnapshot({ now: NOW, mtMissing: false, s1: REAL_S1, band: null, watch: null, macro: null, cal: null, arms: null, forecast: { status: 'absent' }, errors: [], read: { raw: null, absent: true, error: '' } })
  expect(text(tabSections('now', none, { width: 88, nowMs: NOW, focus: 'QQQ' })[0]?.lines ?? [])).toEqual(['read n/a (no mt read)'])
})

test('mt screen: ranked table with the honest skill tag in the header; no-edge is dimmed', () => {
  const view = buildScreen(SCREEN)
  expect(view?.skill).toEqual({ tag: 'no-edge', ic: 0.012, icir: 0.08, spreadPctYr: -0.4, p: 0.41, nMonths: 240, survivorshipBias: true })
  expect(view?.rows[0]?.factors.map(f => f.name)).toEqual(['mom12_1', 'trend', 'lowvol', 'quality', 'growth', 'value'])
  expect(view?.rows[2]?.factors[3]?.z).toBeNull()
  expect(skillHeader(view as NonNullable<typeof view>)).toBe('SKILL: NO-EDGE OOS  SURVIVORSHIP-BIASED')
  const lines = screenLines(view as NonNullable<typeof view>, 88)
  expect(text(lines)).toEqual([
    'SKILL: NO-EDGE OOS  SURVIVORSHIP-BIASED  n=100  2026-12-03',
    'ic 0.012  icir 0.08  spread -0.4%/yr  p 0.410  240m',
    '#   sym    score      mo tr lo qu gr va   vol     1m     dd',
    ' 1  NVDA   ░░░░│████  ▇▇ ▄▄ ▃▃ ▅▅ ██ ▄▄   48%  +3.4%  -8.1%',
    ' 2  AAPL   ░░░░│██░░  ▃▃ ▂▂ ▄▄ ▄▄ ▁▁ ▂▂   24%  -1.2%  -4.0% ⚠',
    ' 3  XYZ    ░▐██│░░░░  ▆▆ ▂▂ ·· ·· ▂▂ ▆▆   61%  -9.9% -41.7%',
  ])
  // No edge: symbols and returns are dim. A tested screen is drawn at full strength.
  expect(lines[3]?.find(s => s.text.startsWith('NVDA'))?.color).toBe(C.faint)
  const tested = buildScreen({ ...SCREEN, skill: { ...SCREEN.skill, tag: 'tested', survivorship_bias: false } })
  const strong = screenLines(tested as NonNullable<typeof tested>, 88)
  expect(strong[0]?.[0]?.text).toBe('SKILL: TESTED OOS')
  expect(strong[3]?.find(s => s.text.startsWith('NVDA'))?.color).toBe(C.bright)
  expect(parseScreenArgs('20 --factors mom12_1,Trend')).toEqual({ n: 20, factors: ['mom12_1', 'trend'], rejected: [] })
  expect(parseScreenArgs('')).toEqual({ n: null, factors: [], rejected: [] })
  expect(parseScreenArgs('500')).toEqual({ n: 100, factors: [], rejected: [] })
  expect(parseScreenArgs('--factors $(x) ; ls')).toEqual({ n: null, factors: ['ls'], rejected: ['$(x)', ';'] })
  expect(buildScreen({ error: 'x' })).toBeNull()
})
