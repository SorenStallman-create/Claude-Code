import { expect, test } from 'claude-code/testing'

import { buildExtras, buildForecast, buildSnapshot, withExtras, withVerify } from '../hooks/format.js'
import type { Fetched } from '../hooks/format.js'
import { coneChart, densityStrip } from '../hooks/charts.js'
import { tabSections } from '../hooks/sections.js'
import { READ } from './fixtures/contract.js'
import {
  REAL_ARMS,
  REAL_CAL,
  REAL_CFTC,
  REAL_CRYPTO,
  REAL_FORECAST_V3,
  REAL_HIST,
  REAL_INSIDER,
  REAL_MACRO,
  REAL_NEWS,
  REAL_QUOTES,
  REAL_RATES,
  REAL_S1,
  REAL_SCORE,
  REAL_SHORT,
  REAL_TECH,
  REAL_VERIFY,
  REAL_WATCH,
} from './fixtures/real.js'

const NOW = 1_800_000_000_000
const ok = (raw: unknown): Fetched => ({ raw, absent: false, error: '' })
const text = (lines: ReadonlyArray<ReadonlyArray<{ text: string }>>): string[] => lines.map(l => l.map(s => s.text).join(''))
const CTX = { width: 88, nowMs: NOW, focus: 'QQQ' }

/** Real predict-v3 output (QQQ, 2026-12-03) with real hist and forward-score output, tail policy dim. */
function snapshot(forecast: unknown = REAL_FORECAST_V3, isExtras = true, isVerified = true) {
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
    forecast: buildForecast(forecast, 'QQQ'),
    tech: ok(REAL_TECH),
    read: ok(READ),
    focus: 'QQQ',
    errors: [],
  })
  if (!isExtras) return base
  const extras = buildExtras({ now: NOW, cftc: ok(REAL_CFTC), short: ok(REAL_SHORT), insider: ok(REAL_INSIDER), news: ok(REAL_NEWS), crypto: ok(REAL_CRYPTO), hist: ok(REAL_HIST), score: ok(REAL_SCORE) })
  const withE = withExtras(base, extras)

  return isVerified ? withVerify(withE, ok(REAL_VERIFY), NOW) : withE
}

const policy = (p: Record<string, string>) => ({ ...REAL_FORECAST_V3, shown_policy: { ...REAL_FORECAST_V3.shown_policy, ...p } })
const section = (tab: 'fcst' | 'acc', title: string, snap = snapshot(), ctx: { width: number; nowMs: number; focus: string; isLoading?: boolean } = CTX) =>
  tabSections(tab, snap, ctx).find(s => s.title === title)

const EXPECTED: Record<string, { lines: string[]; foot: string[] }> = {
  "FORECAST QQQ": {
    lines: [
      "QQQ vol 32.3% ann   h21d   px 672.16",
      "P(up) [NO EDGE]",
      "P(drop>10%) 13.9% █▏░░░░░░   P(drop>20%) 1.7% ▏░░░░░░░  indicative",
      "p05 -15.3%  p25 -6.2%  p50 +0.2%  p75 +5.2%  p95 +11.7%  ",
      "▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒▒███████████◆█████████▒▒▒▒▒▒▒▒▒▒▒  ◆ now ┃ p50  indicative",
      "track vol-skill +19%  cov90 83% (90)  cov50 43% (50)  brier -5.3%  n=272",
      "verdict Direction: no demonstrated edge over base rate; volatility forecast skill: yes (+19.3% vs naive)"
    ],
    foot: [
      "forecast Yahoo Finance chart API · as of 2026-12-03",
      "⚠ 6705 overlapping history windows are ~319 independent ones",
      "⚠ MISCALIBRATED: walk-forward p05-p95 band hit 83% vs nominal 90%: bands were too narrow (outcomes escaped more often than stated)",
      "⚠ MISCALIBRATED: walk-forward p25-p75 band hit 43% vs nominal 50%: bands were too narrow (outcomes escaped more often than stated)"
    ],
  },
  "CONE": {
    lines: [
      "     ⡀   ⡠⠢⣀                                                              ⢀⢀⢀⢀⢀ 767",
      "    ⡸⠈⠉⠒⠊   ⠙⣄ ⢀⡀ ⢀                             ⢀⢀⢀⢀⢀⢀⢄⢄⢄⢄⢔⢔⢔⢔⢔⢔⢔⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕ ",
      "⠑⠔⢄⡰⠁        ⠈⠞⠁⢱⡰⠁⢇                ⢀⢀⢄⢄⢄⢔⢔⢔⢔⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⣕⣕⣕⣕⣕⣕⣕⣕⣕⣕⣕⣕⣕⣕⣵⣵⣵⣵⣵ ",
      "                   ⠘⡤⡆⢀⡰⢢       ⢀⣔⣔⣵⣵⣵⣵⣵⣵⣷⣷⣷⣷⣷⣷⣷⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿ ",
      "                     ⢱⡜⠁⠈⢆⡄  ⢀⠖◆⠙⢟⢿⢿⢿⢿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿ ",
      "                     ⠈    ⢸⢸⢦⠃    ⠑⠑⠕⢕⢕⢕⢕⢕⢕⢕⢝⢝⢝⢝⢝⢝⢝⢝⢟⢟⢟⢟⢟⢟⢟⢟⢿⢿⢿⢿⢿⢿⢿⢿⢿⢿⢿⢿⢿⣿⣿⣿⣿⣿⣿ ",
      "                           ⡇            ⠁⠁⠑⠑⠑⠑⠕⠕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕ ",
      "                                                    ⠁⠁⠁⠁⠑⠑⠑⠑⠕⠕⠕⠕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕⢕ ",
      "                                                                     ⠁⠁⠁⠁⠑⠑⠑⠑⠑⠕ 562",
      "⠒ history  ⣿ p25-p75  ⠪ p05-p95  ┃ p50  ◆ now  d1..d21  INDICATIVE"
    ],
    foot: [
      "hist Yahoo Finance chart API · as of 2026-12-04"
    ],
  },
  "DENSITY": {
    lines: [
      "▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▂▂▂▂▃▃▃▃▃▃▄▄▄▄▅▅▅▅▅▅▅▅▅▇▇▇▇██▇▇▇██████▇▇▆▆▆▆▅▅▄▃▃▃▃▂▂▂▁▁▁▁▁▁▁▁▁▁▁▁",
      "                    ╵                ╵           ┃         ╵           ╵              ",
      "          -20                -10                 0                 +10                ",
      "mean -0.64%  p50 +0.17%  skew -0.53  mass 99.0%  ▇ <-10%  ▇ <-20%",
      "P(drop>10%) 13.9% █▏░░░░░░   P(drop>20%) 1.7% ▏░░░░░░░  indicative",
      "P(touch -10%) 24.2%  P(touch -20%) 3.7%  maxDD p50 -7.2% p95 -19.9%"
    ],
    foot: [],
  },
  "CALIBRATION": {
    lines: [
      "n=272 walk-forward origins",
      "PIT       ▃▃▂▂▃▃▃▃▄▄▃▃▃▃▆▆▅▅██  chi2 p <0.001  NOT UNIFORM",
      "cov90     ▆▆█▆▆▆▅▅▅▃▃▃▃▃▃▁▁▁▁▁▁▁▁▁▃▃▃▅▅▅▅▅▃▁▁▁▁▁▃▃ 85% (90)",
      "cov50     ▂▁▂▁▁▂▁▂▃▃▃▃▃▃▄▄▅▅▅▅▆▅▅▅▆▆▅▆▆▆▆▅▅▅▅▅▅▅▅▅ 45% (50)",
      "last 36   ▇▆▲▆▄▲▲▂▅▆▆▲▅▆▃▂▆▇▇▆▆▇█▅▅▆▄▂▲▲▅▃▇▆▄▄  30/36 inside p05-p95 (83%)",
      "rel P(up) [NO EDGE]",
      "rel P(drop>10%) pred   real  gap  indicative",
      "  0.3% ░░░░░░░░   0.0% ░░░░░░░░ -0.3pt   n=55",
      "  1.3% ▏░░░░░░░   1.8% ▏░░░░░░░ +0.5pt   n=55",
      "  2.8% ▎░░░░░░░   1.9% ▏░░░░░░░ -0.9pt   n=54",
      "  5.3% ▍░░░░░░░   1.9% ▏░░░░░░░ -3.5pt   n=54",
      " 13.4% █▏░░░░░░   9.3% ▊░░░░░░░ -4.1pt   n=54"
    ],
    foot: [],
  },
  "SHOWN": {
    lines: [
      "vol show  tails dim  direction hide  ",
      "vol: QLIKE skill +19.3% vs the stronger naive baseline, 95% CI +1.7..+35.3 excludes 0",
      "tails: walk-forward 90% band hit 83.1% (needs 87-93), 50% band hit 43.4% (needs 45-55): bands not reliable, treat as indicative",
      "direction: no demonstrated edge over the base rate"
    ],
    foot: [],
  },
  "VERIFY": {
    lines: [
      "10 pass  1 warn  0 fail  ██████████████▌░",
      "WARN QQQ quote vs latest 1-minute bar  mt quote 672.16 vs last 1m bar (incl. extended hours) 662.12 (1.516% apart, tol 0.5%)",
      "PASS S&P 500 close: Yahoo vs FRED SP500  Yahoo 2026-12-02 7,401.26 vs FRED SP500 7,401.26 (0.000% apart, tol 0.02%)",
      "PASS Nasdaq-100 close: Yahoo vs FRED NASDAQ100  Yahoo 2026-12-03 27,610.99 vs FRED NASDAQ100 27,610.99 (0.000% apart, tol 0.02%)",
      "PASS VIX close: Yahoo vs FRED VIXCLS  Yahoo 2026-12-02 18.38 vs FRED VIXCLS 18.38 (0.000% apart, tol 0.1%)",
      "PASS 10y yield: Treasury.gov vs FRED  10y 2026-12-02: Treasury.gov 5.07 vs FRED 5.07 (0.0bp); mt rates date 2026-12-03",
      "PASS BTC: Yahoo vs CoinGecko  Yahoo BTC-USD 52,214.36 vs CoinGecko 52,314.00 (0.190% apart, tol 1.0%)",
      "PASS QQQ close: query1 vs query2 host  mt QQQ close 666.26 vs Yahoo query2 666.26 (0.000% apart, tol 0.001%)",
      "PASS AAPL fundamentals: 4 quarters sum to TTM  sum of 4 quarters 478,834,000,000 vs TTM/FY revenue 478,834,000,000 (0.000% apart, tol 0.5%)",
      "PASS Berkshire 13F total vs SEC summary page  mt total 304,196,581,325 vs SEC summary page 304,196,581,325 (0.000% apart, tol 0.0001%)",
      "PASS CFTC ES asset-manager net vs raw rows  mt AssetMgr net 2026-11-24 916,550 vs CFTC raw long-short 916,550 (0.000% apart, tol 0.0001%)",
      "PASS S1 state vs saber_signal.py  S1 state, date, 12m high, 10m average match saber_signal.py"
    ],
    foot: [
      "verify · got 2026-12-04T13:49:59Z"
    ],
  },
  "TRACK QQQ": {
    lines: [
      "QQQ vol-skill +19% yes   direction [NO EDGE]",
      "cov90 83% (90) ████████▎░  cov50 43% (50) ████▍░░░░░",
      "brier -5.3%  n=272"
    ],
    foot: [
      "forecast Yahoo Finance chart API · as of 2026-12-03",
      "⚠ 6705 overlapping history windows are ~319 independent ones",
      "⚠ MISCALIBRATED: walk-forward p05-p95 band hit 83% vs nominal 90%: bands were too narrow (outcomes escaped more often than stated)",
      "⚠ MISCALIBRATED: walk-forward p25-p75 band hit 43% vs nominal 50%: bands were too narrow (outcomes escaped more often than stated)"
    ],
  },
  "FORWARD SCORE": {
    lines: [
      "matured 0/30  ░░░░░░░░░░░░░░  pending 0"
    ],
    foot: [
      "score forecast ledger + Yahoo Finance chart API · got 2026-12-04T22:17:28Z",
      "⚠ TOO FEW TO CONCLUDE: 0 matured entries (< 30); overlapping entries for the same symbol are not independent"
    ],
  },
}

test('the Fcst and Acc tabs print exactly the real predict-v3 output: cone, density, calibration, policy, track, score', () => {
  const snap = snapshot()
  for (const tab of ['fcst', 'acc'] as const) {
    for (const s of tabSections(tab, snap, CTX)) {
      const want = EXPECTED[s.title]
      expect(want).toBeDefined()
      expect({ title: s.title, lines: text(s.lines) }).toEqual({ title: s.title, lines: want?.lines })
      expect({ title: s.title, foot: text(s.foot) }).toEqual({ title: s.title, foot: want?.foot })
    }
  }
  expect(tabSections('fcst', snap, CTX).map(s => s.title)).toEqual(['FORECAST QQQ', 'CONE', 'DENSITY', 'CALIBRATION', 'SHOWN'])
  expect(tabSections('acc', snap, CTX).map(s => s.title)).toEqual(['VERIFY', 'TRACK QQQ', 'FORWARD SCORE'])
})

test('shown_policy: direction is [NO EDGE] and never a percent, dim bands say indicative, hide removes the block', () => {
  const dflt = text(section('fcst', 'FORECAST QQQ')?.lines ?? [])
  expect(dflt[1]).toBe('P(up) [NO EDGE]')
  expect(dflt.join('\n')).not.toContain('50.8%')
  expect(dflt[2]).toContain('indicative')
  expect(text(section('fcst', 'CONE')?.lines ?? []).pop()).toContain('INDICATIVE')

  // Everything shown: the P(up) bar and base rate appear, nothing is labelled indicative.
  const all = policy({ vol: 'show', tails: 'show', direction: 'show' })
  const shown = text(section('fcst', 'FORECAST QQQ', snapshot(all))?.lines ?? [])
  expect(shown[1]).toBe('P(up) 50.8% █████▏░░░░ base 62.2%')
  expect(shown.join('\n')).not.toContain('indicative')
  expect(text(section('fcst', 'CONE', snapshot(all))?.lines ?? []).pop()).not.toContain('INDICATIVE')
  expect(text(section('fcst', 'DENSITY', snapshot(all))?.lines ?? [])[4]).toBe('P(drop>10%) 13.9% █▏░░░░░░   P(drop>20%) 1.7% ▏░░░░░░░')

  // Vol hidden: no volatility number and no cone.
  const noVol = policy({ vol: 'hide' })
  expect(text(section('fcst', 'FORECAST QQQ', snapshot(noVol))?.lines ?? [])[0]).toBe('QQQ vol [HIDDEN]   h21d   px 672.16')
  expect(text(section('fcst', 'CONE', snapshot(noVol))?.lines ?? [])).toEqual(['cone [HIDDEN]'])

  // Tails hidden: no drop probabilities, no density.
  const noTails = policy({ tails: 'hide' })
  const f = text(section('fcst', 'FORECAST QQQ', snapshot(noTails))?.lines ?? [])
  expect(f[2]).toBe('tails [HIDDEN]')
  expect(f.join('\n')).not.toContain('13.9%')
  expect(text(section('fcst', 'DENSITY', snapshot(noTails))?.lines ?? [])).toEqual(['tails [HIDDEN]'])
})

test('a forecast with no fan, density, calibration or policy says so instead of drawing', () => {
  const { fan, density, calibration, shown_policy, ...bare } = REAL_FORECAST_V3
  expect([fan, density, calibration, shown_policy].every(x => x !== undefined)).toBe(true)
  const snap = snapshot(bare)
  expect(text(section('fcst', 'CONE', snap)?.lines ?? [])).toEqual(['fan n/a (this mt has no fan)'])
  expect(text(section('fcst', 'DENSITY', snap)?.lines ?? [])).toEqual(['density n/a (this mt has no density)'])
  expect(text(section('fcst', 'CALIBRATION', snap)?.lines ?? [])).toEqual(['calibration n/a (no cached eval)'])
  // The policy is then derived from mt's own `useful` block, with its reasons.
  expect(text(section('fcst', 'SHOWN', snap)?.lines ?? [])).toEqual(['vol show  tails dim  direction hide  ', 'tails: bands not calibrated', 'direction: no demonstrated edge over base rate'])
  // The old output still has its direction labelled from `useful`: no percent without an edge.
  expect(text(section('fcst', 'FORECAST QQQ', snap)?.lines ?? [])[1]).toBe('P(up) [NO EDGE]')
})

test('no history and no score run: the cone draws without a line, the score row says not run, loading shows the spinner state', () => {
  const noExtras = snapshot(REAL_FORECAST_V3, false)
  const cone = section('fcst', 'CONE', noExtras)
  expect(cone?.pending).toBe(false)
  expect(text(cone?.lines ?? []).pop()).toContain('no history')
  expect(text(section('acc', 'FORWARD SCORE', noExtras)?.lines ?? [])).toEqual(['score: not run'])
  // While a refresh runs, idle sections are pending (spinner in the title) and say "loading", not "not run".
  const loading = { ...CTX, isLoading: true }
  expect(section('fcst', 'CONE', noExtras, loading)?.pending).toBe(true)
  expect(text(section('fcst', 'CONE', noExtras, loading)?.lines ?? [])).toEqual(['loading'])
  // A section whose data has arrived is never pending, even during a refresh.
  expect(section('fcst', 'CONE', snapshot(), loading)?.pending).toBe(false)
  expect(section('fcst', 'FORECAST QQQ', noExtras, loading)?.pending).toBe(false)
})

test('a failed command shows its error text in the section, not the earlier numbers', () => {
  const base = snapshot()
  const failed = withExtras(base, buildExtras({ now: NOW, cftc: ok(REAL_CFTC), short: ok(REAL_SHORT), insider: ok(REAL_INSIDER), news: ok(REAL_NEWS), crypto: ok(REAL_CRYPTO), hist: { raw: null, absent: false, error: 'mt: error: no data for QQQ' }, score: { raw: null, absent: false, error: 'mt: error: ledger locked' } }))
  // The cone still draws from the forecast's own fan; the history failure is shown as its error text.
  const cone = text(section('fcst', 'CONE', failed)?.lines ?? [])
  expect(cone.length).toBe(11)
  expect(cone[9]).toContain('no history')
  expect(cone[10]).toBe('✖ hist: mt: error: no data for QQQ')
  expect(text(section('acc', 'FORWARD SCORE', failed)?.lines ?? [])).toEqual(['✖ score: mt: error: ledger locked'])
  expect(failed.errors).toContain('hist: mt: error: no data for QQQ')
})

test('cone and density are pure: same input, same cells; text is the same dimmed or not; every row is the width asked for', () => {
  const slot = buildForecast(REAL_FORECAST_V3, 'QQQ')
  if (slot.status !== 'ok') throw new Error('forecast did not build')
  const view = slot.view
  if (view.fan === null || view.density === null || view.price === null) throw new Error('v3 fields missing')
  const hist = REAL_HIST.bars.map(b => b.close)
  const input = { history: hist, fan: view.fan, price: view.price, cols: 60, rows: 8, isIndicative: false }
  const a = coneChart(input)
  const b = coneChart(input)
  const dim = coneChart({ ...input, isIndicative: true })
  expect(a).not.toBeNull()
  expect(JSON.stringify(a)).toBe(JSON.stringify(b))
  expect(a?.rows.length).toBe(8)
  for (const row of a?.rows ?? []) expect(row.length).toBe(60)
  const chars = (c: typeof a) => c?.rows.map(r => r.map(x => x.ch).join('')) ?? []
  expect(chars(dim)).toEqual(chars(a))
  expect(JSON.stringify(dim)).not.toBe(JSON.stringify(a))
  // Bad input draws nothing.
  expect(coneChart({ ...input, price: Number.NaN })).toBeNull()
  expect(coneChart({ ...input, cols: 3 })).toBeNull()
  const strip = densityStrip(view.density, view.q, 60)
  expect(strip?.bars.length).toBe(60)
  expect(strip?.ticks.length).toBe(60)
  expect(densityStrip({ ...view.density, counts: [] }, view.q, 60)).toBeNull()
})
