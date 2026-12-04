// Pure functions: no `$`, no I/O. Everything the band, pane, status line and
// slash commands show is decided here so it can be tested without an engine.
import type {
  ArmRow,
  ArmsView,
  CftcView,
  CryptoView,
  EventRow,
  Extras,
  ForecastSlot,
  ForecastView,
  InsiderView,
  MacroView,
  NewsView,
  QuoteRow,
  RatesView,
  ReadGrade,
  ReadView,
  S1View,
  ScreenView,
  SectionMeta,
  ShortView,
  Slot,
  Snapshot,
  TechView,
  VerifyView,
} from '../types'
import { cellsToSegs, fanCells, gauge } from './bars.js'
import { C, fix } from './core.js'
import type { Seg } from './core.js'

export { C, fix } from './core.js'
export type { Seg } from './core.js'
export * from './bars.js'

// ---------- numbers ----------
export const asNum = (x: unknown): number | null =>
  typeof x === 'number' && Number.isFinite(x) ? x : null

export const asStr = (x: unknown): string => (typeof x === 'string' ? x : '')

const rec = (x: unknown): Record<string, unknown> =>
  typeof x === 'object' && x !== null && !Array.isArray(x) ? (x as Record<string, unknown>) : {}

const arr = (x: unknown): unknown[] => (Array.isArray(x) ? x : [])

/** 1234.5 -> `1,234.50`; null/NaN -> `-`. */
export function fmtNum(n: number | null | undefined, d = 2): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '-'
  const fixed = fix(Math.abs(n), d)
  const [whole = '0', frac] = fixed.split('.')
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const body = frac === undefined ? grouped : `${grouped}.${frac}`
  return n < 0 && Number(fixed) !== 0 ? `-${body}` : body
}

/** 0.886 -> `+0.89%`; zero (after rounding) has no sign; null -> `-`. */
export function fmtPct(n: number | null | undefined, d = 2, sign = true): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '-'
  const fixed = fix(n, d)
  if (Number(fixed) === 0) return `${fix(0, d)}%`
  return `${sign && n > 0 ? '+' : ''}${fixed}%`
}

/** Basis points with a sign: 22 -> `+22bp`. */
export function fmtBp(n: number | null | undefined, d = 0): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '-'
  const fixed = fix(n, d)
  if (Number(fixed) === 0) return `0bp`
  return `${n > 0 ? '+' : ''}${fixed}bp`
}

/** Green for up, red for down, muted for flat (after rounding to `d`) or unknown. */
export function deltaColor(n: number | null | undefined, d = 2): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return C.muted
  const r = Number(fix(n, d))
  if (r === 0) return C.muted
  return r > 0 ? C.up : C.down
}

export const pctSeg = (n: number | null | undefined, d = 2): Seg => ({
  text: fmtPct(n, d),
  color: deltaColor(n, d),
})

// ---------- width ----------
const chars = (s: string): string[] => Array.from(s)

/** Cut to `width` cells, ending in an ellipsis when cut. */
export function truncate(text: string, width: number): string {
  const w = Math.floor(width)
  if (!(w > 0)) return ''
  const cs = chars(text)
  if (cs.length <= w) return text
  if (w === 1) return '…'
  return `${cs.slice(0, w - 1).join('')}…`
}

export const segsWidth = (segs: readonly Seg[]): number =>
  segs.reduce((n, s) => n + chars(s.text).length, 0)

/** Fit a colored line into `width` cells, cutting across segments with a final ellipsis. */
export function fitSegs(segs: readonly Seg[], width: number): Seg[] {
  const w = Math.floor(width)
  if (!(w > 0)) return []
  if (segsWidth(segs) <= w) return [...segs]
  const out: Seg[] = []
  let left = w - 1
  for (const s of segs) {
    if (left <= 0) break
    const cs = chars(s.text)
    if (cs.length <= left) {
      out.push(s)
      left -= cs.length
    } else {
      out.push({ ...s, text: cs.slice(0, left).join('') })
      left = 0
    }
  }
  out.push({ text: '…', color: C.muted })
  return out
}

export const plain = (segs: readonly Seg[]): string => segs.map(s => s.text).join('')

/** "5m ago" style age for a duration in ms. */
export function ageText(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000))
  if (s < 90) return `${s}s`
  const m = Math.round(s / 60)
  if (m < 90) return `${m}m`
  return `${Math.round(m / 60)}h`
}

// ---------- parsing mt output ----------
/** Parse an mt `--json` stdout; null when it is not JSON. */
export function parseJson(text: string): unknown {
  const t = text.trim()
  if (t === '') return null
  try {
    return JSON.parse(t)
  } catch {
    return null
  }
}

/** `mt` could not start (missing) or ran out of time (timeout), from a rejected `$.process.run`. */
export function classifyRunError(message: string): 'timeout' | 'missing' {
  return /time(d)?\s?-?out|still running|exceed/i.test(message) ? 'timeout' : 'missing'
}

/** The last non-empty stderr line, which is where mt prints `mt: error: ...`. */
export function lastLine(text: string): string {
  const lines = text.split('\n').map(l => l.trim()).filter(l => l !== '')
  return lines[lines.length - 1] ?? ''
}

/** `mt forecast` is not in this install of mt (argparse says invalid choice). */
export function isCommandAbsent(stderr: string, code: number): boolean {
  return code !== 0 && /invalid choice|unknown command|unrecognized|No module named/i.test(stderr)
}

export const MT_MISSING_HINT = 'mt not found on PATH: pip install -e mosaic-terminal'

// Symbols are passed as argv (no shell), but still keep them to ticker shapes and
// never let one look like an option.
const SYMBOL = /^\^?[A-Z0-9][A-Z0-9.=_-]{0,11}$/

export function parseSymbols(args: string, max = 8): { symbols: string[]; rejected: string[] } {
  const symbols: string[] = []
  const rejected: string[] = []
  for (const raw of args.split(/[\s,]+/).filter(t => t !== '')) {
    const sym = raw.toUpperCase()
    if (SYMBOL.test(sym) && symbols.length < max) symbols.push(sym)
    else rejected.push(raw)
  }
  return { symbols, rejected }
}

// ---------- more number formats ----------
/** 1_158_142_033 -> `1.16B`, 42_497_175 -> `42.5M`, 2_177_354 -> `2.18M`, 950 -> `950`. */
export function fmtCompact(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '-'
  const a = Math.abs(n)
  const [div, unit] = a >= 1e12 ? [1e12, 'T'] : a >= 1e9 ? [1e9, 'B'] : a >= 1e6 ? [1e6, 'M'] : a >= 1e3 ? [1e3, 'K'] : [1, '']
  const v = a / div
  const d = unit === '' ? 0 : v < 10 ? 2 : v < 100 ? 1 : 0
  const body = `${fix(v, d)}${unit}`
  return n < 0 && Number(fix(v, d)) !== 0 ? `-${body}` : body
}

/** Unsigned percent: 33.71 -> `33.7%`. */
export const fmtPlainPct = (n: number | null | undefined, d = 1): string =>
  n === null || n === undefined || !Number.isFinite(n) ? '-' : `${fix(n, d)}%`

/** Signed net count with grouping: 21501 -> `+21,501`, -232437 -> `-232,437`. */
export function fmtSigned(n: number | null | undefined, d = 0): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '-'
  const body = fmtNum(n, d)
  return n > 0 && Number(fix(n, d)) !== 0 ? `+${body}` : body
}

const stringsOf = (x: unknown): string[] => arr(x).filter((w): w is string => typeof w === 'string')
const boolOf = (x: unknown): boolean | null => (typeof x === 'boolean' ? x : null)

// ---------- section meta: source, as-of, stale, warnings, error ----------
/** The part of a source string before its first parenthesis or semicolon. */
export function shortSource(source: string): string {
  const cut = source.split(/\s\(|;/)[0] ?? ''
  return cut.trim()
}

export const EMPTY_META: SectionMeta = { source: '', asOf: '', retrieved: '', stale: false, warnings: [], error: '' }

/** The command's source: its `source` text, or what its `sources` block names. */
export function sourceOf(r: Record<string, unknown>): string {
  const direct = asStr(r.source) || asStr(r.yield_source)
  if (direct !== '') return direct
  if (Array.isArray(r.sources)) return stringsOf(r.sources).join(' + ')
  const block = rec(r.sources)
  const values = Object.values(block).map(rec)
  const named = values.map(v => asStr(v.source)).filter(t => t !== '')
  if (named.length > 0) return named[0] ?? ''
  return Object.keys(block).join(' + ')
}

/**
 * Source, as-of, retrieval time, stale flag and warnings of one command's JSON (an object, or
 * a list of rows as `mt q` prints). `error` is the failure text; a failed command has no values.
 * Where the command says its values carry different dates, the as-of is the span.
 */
export function metaOf(raw: unknown, error = ''): SectionMeta {
  if (error !== '') return { ...EMPTY_META, error }
  const rows = Array.isArray(raw) ? arr(raw).map(rec) : [rec(raw)]
  const first = rows[0] ?? {}
  const asOfs = rows.map(r => asStr(r.as_of) || asStr(r.asof) || asStr(r.report_date)).filter(t => t !== '')
  const warnings: string[] = []
  for (const r of rows) for (const w of stringsOf(r.warnings)) warnings.push(w)
  const isStale = rows.some(r => r.stale === true || (Array.isArray(r.stale) && r.stale.length > 0))
  const oldest = asStr(first.oldest_value_date)
  const latest = asStr(first.latest_data_date)
  const span = first.mixed_dates === true && oldest !== '' && latest !== '' && oldest !== latest ? `${oldest}..${latest}` : ''

  return {
    source: sourceOf(first),
    asOf: span || (asOfs.sort().slice(-1)[0] ?? ''),
    retrieved: asStr(first.retrieved_utc),
    stale: isStale,
    warnings: [...new Set(warnings)],
    error: '',
  }
}

// ---------- views built from the JSON ----------
export function buildQuotes(raw: unknown): QuoteRow[] {
  return arr(raw).map(item => {
    const q = rec(item)
    return {
      sym: asStr(q.symbol).replace(/^\^/, ''),
      price: asNum(q.price),
      chgPct: asNum(q.change_pct),
      state: asStr(q.market_state),
      ageMin: asNum(q.age_min),
      asOf: asStr(q.as_of),
      wk52Low: asNum(q.wk52_low),
      wk52High: asNum(q.wk52_high),
      pctFromHigh: asNum(q.pct_from_52w_high),
      ret1w: asNum(q.ret_1w_pct),
      ret1m: asNum(q.ret_1m_pct),
      ret3m: asNum(q.ret_3m_pct),
      retYtd: asNum(q.ret_ytd_pct),
    }
  })
}

/** A quote older than 20 minutes while its session is open. */
export const isQuoteStale = (q: QuoteRow): boolean => q.state === 'open' && q.ageMin !== null && q.ageMin > 20

export function buildS1(raw: unknown): S1View | null {
  const s = rec(raw)
  if (asStr(s.state) === '') return null
  const levels = rec(s.levels)
  const next = rec(s.next_check)
  const check = rec(s.data_check)
  const view: S1View = {
    line: '',
    state: asStr(s.state),
    asOf: asStr(s.as_of),
    qqq: asNum(s.qqq_live) ?? asNum(levels.close),
    dropToExitPct: asNum(levels.drop_to_exit_pct),
    riseToReentryPct: asNum(levels.rise_to_reentry_pct),
    nextCheck: asStr(next.date),
    dueNow: next.due_now === true,
    provisional: s.provisional === true,
    asifDiffers: s.asif_differs === true,
    asifState: asStr(s.state_asif),
    dataCheck: asStr(check.status),
    dataCheckMessage: asStr(check.message),
    hi12: asNum(levels.hi12),
    exitLine: asNum(levels.exit_line),
    reentryLine: asNum(levels.reentry_line),
    ddPct: asNum(levels.dd_pct),
    fillDate: asStr(next.fill_date),
    targetWeights: Object.entries(rec(s.target_weights))
      .map(([name, v]) => ({ name, weight: asNum(v) }))
      .filter((w): w is { name: string; weight: number } => w.weight !== null),
  }
  view.line = s1StatusLine(view)
  return view
}

/** `S1 IN  QQQ 672.16  exit -12.0%  next 12-31` */
export function s1StatusLine(v: S1View | null): string {
  if (v === null) return 'S1 n/a'
  const parts = [`S1 ${v.state}`]
  if (v.qqq !== null) parts.push(`QQQ ${fmtNum(v.qqq)}`)
  if (v.state === 'IN' && v.dropToExitPct !== null) parts.push(`exit ${fmtPct(v.dropToExitPct, 1)}`)
  if (v.state !== 'IN' && v.riseToReentryPct !== null) parts.push(`re-entry ${fmtPct(v.riseToReentryPct, 1)}`)
  if (v.dueNow) parts.push('CHECK DUE')
  else if (v.nextCheck !== '') parts.push(`next ${v.nextCheck.slice(5)}`)
  if (v.asifDiffers && v.asifState !== '') parts.push(`as-if ${v.asifState}`)
  if (v.dataCheck !== '' && v.dataCheck !== 'OK') parts.push(`DATA ${v.dataCheck}`)
  return parts.join('  ')
}

export function buildMacro(raw: unknown, quotes: readonly QuoteRow[]): MacroView | null {
  const m = rec(raw)
  if (!Array.isArray(m.yields)) return null
  const y10 = arr(m.yields).map(rec).find(y => y.tenor === '10y')
  const s = rec(rec(m.spreads)['2s10s'])
  const vixMacro = arr(m.markets).map(rec).find(x => x.key === 'vix')
  const vixQuote = quotes.find(q => q.sym === 'VIX')
  const fg = rec(m.fear_greed)
  // Prefer the quote's VIX (fresher) so the pane and the band never disagree.
  return {
    y10: asNum(y10?.yield),
    y10Chg: asNum(y10?.chg_bp),
    s2s10Bp: asNum(s.bp),
    s2s10Chg: asNum(s.chg_bp),
    vix: vixQuote?.price ?? asNum(vixMacro?.value),
    vixChgPct: vixQuote?.chgPct ?? asNum(vixMacro?.chg_pct),
    asOf: asStr(m.asof) || asStr(y10?.as_of),
    yields: arr(m.yields).map(rec).map(y => ({ tenor: asStr(y.tenor), yield: asNum(y.yield), chgBp: asNum(y.chg_bp) })),
    spreads: Object.entries(rec(m.spreads)).map(([key, v]) => ({ key, bp: asNum(rec(v).bp), chgBp: asNum(rec(v).chg_bp) })),
    other: arr(m.rates_other).map(rec).map(r => ({
      label: asStr(r.label),
      value: asNum(r.value),
      unit: asStr(r.unit),
      chgBp: asNum(r.chg_bp),
      asOf: asStr(r.as_of),
      stale: r.stale === true,
    })),
    markets: arr(m.markets).map(rec).map(r => ({
      key: asStr(r.key),
      label: asStr(r.label),
      value: asNum(r.value),
      chgPct: asNum(r.chg_pct),
      asOf: asStr(r.as_of),
      stale: r.stale === true,
    })),
    fearGreed:
      asNum(fg.value) === null
        ? null
        : { value: asNum(fg.value), label: asStr(fg.label), index: asStr(fg.index), asOf: asStr(fg.as_of) },
  }
}

export function buildRates(raw: unknown): RatesView | null {
  const r = rec(raw)
  if (!Array.isArray(r.curve)) return null
  const shape = rec(r.shape)
  return {
    asOf: asStr(r.as_of) || asStr(r.date),
    tenors: arr(r.curve).map(rec).map(t => ({
      tenor: asStr(t.tenor),
      latest: asNum(t.latest),
      chg1wBp: asNum(t.chg_1w_bp),
      chg1mBp: asNum(t.chg_1m_bp),
      chg1yBp: asNum(t.chg_1y_bp),
    })),
    shape: asStr(shape.latest),
    shape1y: asStr(shape['1y_ago']),
  }
}

export function buildEvents(raw: unknown, limit = 30): EventRow[] {
  return arr(rec(raw).events)
    .map(rec)
    .slice(0, limit)
    .map(e => ({
      date: asStr(e.date),
      weekday: asStr(e.weekday),
      time: asStr(e.time_et),
      title: asStr(e.title),
      importance: asStr(e.importance),
    }))
}

export function buildArms(raw: unknown): ArmsView | null {
  const a = rec(raw)
  if (a.available === false) return null
  const list = arr(a.arms).map(rec)
  if (list.length === 0) return null
  const rows: ArmRow[] = list.map(r => ({
    arm: asStr(r.arm),
    name: asStr(r.name),
    state: asStr(r.state),
    pct: asNum(r.since_inception_pct),
    excessPt: asNum(r.excess_vs_qqq_pt),
    stale: r.stale === true,
  }))
  return {
    rows,
    qqqPct: asNum(list[0]?.qqq_since_inception_pct),
    start: asStr(a.start_date),
    latestCheck: asStr(a.latest_check),
    status: asStr(a.ledger_status),
  }
}

/** Build the forecast block from `mt forecast SYM --json`; tolerant of missing keys. */
export function buildForecast(raw: unknown, sym: string): ForecastSlot {
  const f = rec(raw)
  if (Object.keys(f).length === 0) return { status: 'error', message: 'no forecast data' }
  if (typeof f.error === 'string') return { status: 'error', message: f.error }
  const q = rec(f.quantiles_pct)
  const t = rec(f.track_record)
  const view: ForecastView = {
    sym: asStr(f.symbol) || sym,
    volAnn: asNum(f.vol_ann_pct),
    q: {
      p05: asNum(q.p05),
      p25: asNum(q.p25),
      p50: asNum(q.p50),
      p75: asNum(q.p75),
      p95: asNum(q.p95),
    },
    pUp: asNum(f.p_up_pct),
    pDrop10: asNum(f.p_drop10_pct),
    pDrop20: asNum(f.p_drop20_pct),
    baseRateUp: asNum(f.base_rate_up_pct),
    volSkill: asNum(t.vol_skill_pct),
    hasVolSkill: boolOf(t.vol_skill),
    coverage90: asNum(t.coverage_90_pct),
    coverage50: asNum(t.coverage_50_pct),
    directionEdge: boolOf(t.direction_edge),
    brierSkill: asNum(t.brier_skill_pct),
    n: asNum(t.n),
    verdict: asStr(f.verdict),
    horizon: String(f.horizon_days ?? f.horizon ?? ''),
    asOf: asStr(f.as_of),
    price: asNum(f.price),
    warnings: stringsOf(f.warnings),
  }
  return { status: 'ok', view }
}

export function buildTech(raw: unknown, sym: string): TechView | null {
  const t = rec(Array.isArray(raw) ? raw[0] : raw)
  if (asNum(t.price) === null) return null
  return {
    sym: asStr(t.symbol) || sym,
    asOf: asStr(t.as_of),
    price: asNum(t.price),
    trend: asStr(t.trend),
    vsSma50: asNum(t.vs_sma50_pct),
    vsSma200: asNum(t.vs_sma200_pct),
    rsi14: asNum(t.rsi14),
    rsi2: asNum(t.rsi2),
    atrPct: asNum(t.atr_pct),
    vol21: asNum(t.vol_21d_ann_pct),
    vol63: asNum(t.vol_63d_ann_pct),
    dd252: asNum(t.dd_from_252d_high_pct),
    maxDd2y: asNum(t.max_dd_2y_pct),
    ret1m: asNum(t.ret_1m_pct),
    ret3m: asNum(t.ret_3m_pct),
    ret6m: asNum(t.ret_6m_pct),
    ret12m: asNum(t.ret_12m_pct),
  }
}

export function buildCftc(raw: unknown): CftcView | null {
  const c = rec(raw)
  if (!Array.isArray(c.contracts)) return null
  return {
    reportDate: asStr(c.report_date) || asStr(c.as_of),
    nextRelease: asStr(c.next_release_est),
    definition: asStr(c.pctile_definition),
    contracts: arr(c.contracts).map(rec).map(k => ({
      label: asStr(k.label),
      date: asStr(k.date),
      openInterest: asNum(k.open_interest),
      weeks: asNum(k.pctile_n),
      groups: arr(k.groups).map(rec).map(g => ({
        group: asStr(g.group),
        net: asNum(g.net),
        chg: asNum(g.chg),
        pctile: asNum(g.pctile_3y),
        netPctOi: asNum(g.net_pct_oi),
      })),
    })),
  }
}

export function buildShort(raw: unknown): ShortView | null {
  const s = rec(raw)
  if (!Array.isArray(s.tickers)) return null
  return {
    date: asStr(s.date) || asStr(s.as_of),
    tickers: arr(s.tickers).map(rec).map(t => {
      const latest = rec(t.latest)
      return {
        ticker: asStr(t.ticker),
        date: asStr(latest.date),
        ratioPct: asNum(latest.short_ratio_pct),
        shortVolume: asNum(latest.short_volume),
        totalVolume: asNum(latest.total_volume),
        // mt lists newest first; a spark reads oldest to newest.
        history: arr(t.history).map(h => asNum(rec(h).short_ratio_pct)).filter((v): v is number => v !== null).reverse(),
      }
    }),
  }
}

export function buildInsider(raw: unknown): InsiderView | null {
  const i = rec(raw)
  const s = rec(i.summary)
  if (Object.keys(s).length === 0) return null
  return {
    sym: asStr(i.ticker),
    windowDays: asNum(s.window_days),
    buyValue: asNum(s.open_mkt_buy_value),
    sellValue: asNum(s.open_mkt_sell_value),
    netValue: asNum(s.net_value),
    buyCount: asNum(s.buy_count),
    sellCount: asNum(s.sell_count),
    sell10b51Count: asNum(s.sell_count_10b5_1),
    asOf: asStr(i.as_of),
    latest: arr(i.transactions).map(rec).slice(0, 3).map(t => ({
      filed: asStr(t.filed),
      insider: asStr(t.insider),
      role: asStr(t.role),
      code: asStr(t.code),
      shares: asNum(t.shares),
      value: asNum(t.value),
      plan: t.plan_10b5_1 === true,
    })),
  }
}

export function buildNews(raw: unknown): NewsView | null {
  const n = rec(raw)
  if (!Array.isArray(n.items)) return null
  return {
    feed: asStr(n.feed),
    items: arr(n.items).map(rec).map(it => ({
      when: asStr(it.when_et),
      source: asStr(it.source),
      title: asStr(it.title),
      ageHours: asNum(it.age_hours),
    })),
  }
}

export function buildCrypto(raw: unknown): CryptoView | null {
  const c = rec(raw)
  if (!Array.isArray(c.coins)) return null
  return {
    asOf: asStr(c.as_of),
    staleCache: c.stale_cache === true,
    coins: arr(c.coins).map(rec).map(k => ({
      symbol: asStr(k.symbol),
      price: asNum(k.price),
      chg24: asNum(k.chg_24h_pct),
      chg7d: asNum(k.chg_7d_pct),
      athChg: asNum(k.ath_chg_pct),
      checkOk: boolOf(rec(k.price_check).ok),
    })),
  }
}

export function buildVerify(raw: unknown): VerifyView | null {
  const v = rec(raw)
  if (!Array.isArray(v.checks)) return null
  return {
    passed: asNum(v.passed) ?? 0,
    warned: asNum(v.warned) ?? 0,
    failed: asNum(v.failed) ?? 0,
    retrieved: asStr(v.retrieved_utc),
    checks: arr(v.checks).map(rec).map(c => ({ check: asStr(c.check), status: asStr(c.status), detail: asStr(c.detail) })),
  }
}

const GRADES: Record<string, ReadGrade> = { tested: 'tested', context: 'context', 'no-edge': 'no-edge' }

/** `mt read --json`: headline strings and graded rows exactly as mt wrote them. */
export function buildRead(raw: unknown): ReadView | null {
  const r = rec(raw)
  const headline = asStr(r.headline)
  const bullets = arr(r.bullets).map(rec).filter(b => asStr(b.text) !== '').map(b => ({
    text: asStr(b.text),
    grade: GRADES[asStr(b.grade)] ?? ('unknown' as const),
    area: asStr(b.area),
    sourceCmd: asStr(b.source_cmd),
  }))
  if (headline === '' && bullets.length === 0) return null
  return { headline, bullets, asOf: asStr(r.as_of) }
}

export function buildScreen(raw: unknown): ScreenView | null {
  const s = rec(raw)
  if (!Array.isArray(s.rows)) return null
  const k = rec(s.skill)
  return {
    asOf: asStr(s.as_of),
    universeN: asNum(s.universe_n),
    skill: {
      tag: asStr(k.tag),
      ic: asNum(k.ic),
      icir: asNum(k.icir),
      spreadPctYr: asNum(k.spread_pct_yr),
      p: asNum(k.p),
      nMonths: asNum(k.n_months),
      survivorshipBias: k.survivorship_bias === true,
    },
    rows: arr(s.rows).map(rec).map(r => ({
      symbol: asStr(r.symbol),
      name: asStr(r.name),
      rank: asNum(r.rank),
      score: asNum(r.score),
      factors: Object.entries(rec(r.factors)).map(([name, z]) => ({ name, z: asNum(z) })),
      price: asNum(r.price),
      volAnn: asNum(r.vol_ann_pct),
      ret1m: asNum(r.ret_1m_pct),
      dd: asNum(r.dd_pct),
      warnings: stringsOf(r.warnings),
    })),
  }
}

/** What one `mt` call came to: its parsed JSON, or why there is none. */
export type Fetched = { raw: unknown; absent: boolean; error: string }

/** A command result as a slot: absent, an error with mt's own text, or the built view. */
export function toSlot<T>(f: Fetched | undefined, build: (raw: unknown) => T | null): Slot<T> {
  if (f === undefined) return { status: 'idle' }
  if (f.absent) return { status: 'absent' }
  if (f.error !== '') return { status: 'error', message: f.error }
  const view = build(f.raw)
  return view === null ? { status: 'error', message: 'no data in output' } : { status: 'ok', view }
}

export const IDLE_EXTRAS: Extras = {
  fetchedAt: 0,
  cftc: { status: 'idle' },
  short: { status: 'idle' },
  insider: { status: 'idle' },
  news: { status: 'idle' },
  crypto: { status: 'idle' },
}

export type RawExtras = { now: number; cftc: Fetched; short: Fetched; insider: Fetched; news: Fetched; crypto: Fetched }

/** The slower blocks with their meta; `error` text comes from the failed command, never an old value. */
export function buildExtras(i: RawExtras): { extras: Extras; meta: Record<string, SectionMeta> } {
  const one = <T>(name: string, f: Fetched, build: (raw: unknown) => T | null): [Slot<T>, [string, SectionMeta]] => {
    const slot = toSlot(f, build)
    const error = slot.status === 'error' ? slot.message : ''
    return [slot, [name, metaOf(f.raw, error)]]
  }
  const [cftc, mCftc] = one('cftc', i.cftc, buildCftc)
  const [short, mShort] = one('short', i.short, buildShort)
  const [insider, mInsider] = one('insider', i.insider, buildInsider)
  const [news, mNews] = one('news', i.news, buildNews)
  const [crypto, mCrypto] = one('crypto', i.crypto, buildCrypto)

  return {
    extras: { fetchedAt: i.now, cftc, short, insider, news, crypto },
    meta: Object.fromEntries([mCftc, mShort, mInsider, mNews, mCrypto]),
  }
}

/** Every warning in the raw outputs, each tagged with the command it came from. */
export function collectWarnings(
  parts: ReadonlyArray<{ name: string; raw: unknown }>,
  quotes: readonly QuoteRow[],
): string[] {
  const out: string[] = []
  for (const { name, raw } of parts) {
    const r = rec(raw)
    const lists = Array.isArray(raw) ? arr(raw).map(rec) : [r]
    for (const item of lists) {
      for (const w of arr(item.warnings)) {
        if (typeof w === 'string') out.push(`${name}: ${w}`)
      }
    }
    if (name === 's1') {
      const check = asStr(rec(r.data_check).status)
      if (check !== '' && check !== 'OK') out.push(`s1: DATA CHECK ${check}`)
    }
    if (name === 'arms') {
      const status = asStr(r.ledger_status)
      if (status !== '' && status !== 'on schedule') out.push(`arms: ledger ${status}`)
    }
    if (name === 'macro' && arr(r.stale).length > 0) out.push(`macro: stale ${arr(r.stale).join(', ')}`)
    if (name === 'rates' && arr(r.stale).length > 0) out.push(`rates: stale ${arr(r.stale).join(', ')}`)
    if (name === 'cftc' && r.stale === true) out.push('cftc: stale')
  }
  for (const q of quotes) {
    if (isQuoteStale(q)) out.push(`quote: ${q.sym} is ${Math.round(q.ageMin ?? 0)}m old during the session`)
  }
  // A warning that appears twice (the same quote in two commands) is shown once.
  return [...new Set(out)]
}

// ---------- the interpretation strip (mt read) ----------
/** The headline tag strip from `mt read`, or '' when there is none. Text is mt's, never ours. */
export const readHeadline = (snap: Snapshot | null): string =>
  snap !== null && snap.read.status === 'ok' ? snap.read.view.headline : ''

export type Badge = { text: string; color: string }

/** `[TESTED]` bright purple, `[CONTEXT]` muted, `[NO EDGE]` dim. */
export function gradeBadge(grade: ReadGrade): Badge {
  switch (grade) {
    case 'tested':
      return { text: '[TESTED]', color: C.bright }
    case 'context':
      return { text: '[CONTEXT]', color: C.muted }
    case 'no-edge':
      return { text: '[NO EDGE]', color: C.faint }
    default:
      return { text: '[UNGRADED]', color: C.faint }
  }
}

const GRADE_ORDER: Record<ReadGrade, number> = { tested: 0, context: 1, 'no-edge': 2, unknown: 3 }

/** Rows tested first, then context, then no-edge; mt's order kept inside each grade. */
export function sortBullets(view: ReadView): ReadView['bullets'] {
  return view.bullets
    .map((b, i) => ({ b, i }))
    .sort((x, y) => GRADE_ORDER[x.b.grade] - GRADE_ORDER[y.b.grade] || x.i - y.i)
    .map(x => x.b)
}

// ---------- the band above the prompt ----------
const BAND_ORDER = ['SPY', 'QQQ', 'VIX']

export function bandSegments(snap: Snapshot | null, nowMs: number): Seg[] {
  const label: Seg = { text: 'MT ', color: C.bright, bold: true }
  if (snap === null) return [label, { text: 'loading mt data...', color: C.muted }]
  if (snap.mtMissing) return [label, { text: MT_MISSING_HINT, color: C.muted }]

  const segs: Seg[] = [label]
  const ordered = BAND_ORDER.map(sym => snap.band.find(q => q.sym === sym)).filter(
    (q): q is QuoteRow => q !== undefined,
  )
  if (ordered.length === 0) segs.push({ text: 'no quotes', color: C.muted })
  for (const q of ordered) {
    segs.push({ text: `${q.sym} `, color: C.muted })
    segs.push(pctSeg(q.chgPct))
    segs.push({ text: '  ' })
  }
  const state = ordered.find(q => q.sym === 'QQQ')?.state ?? ordered[0]?.state ?? ''
  if (state !== '') segs.push({ text: `${state}  `, color: C.muted })

  const age = nowMs - snap.fetchedAt
  if (age > 12 * 60 * 1000) segs.push({ text: `STALE ${ageText(age)}  `, color: C.warn, bold: true })
  else if (ordered.some(isQuoteStale)) segs.push({ text: 'STALE quote  ', color: C.warn, bold: true })
  const n = snap.warnings.length + snap.errors.length
  if (n > 0) segs.push({ text: `⚠ ${n} warning${n === 1 ? '' : 's'}`, color: C.warn })
  const tag = readHeadline(snap)
  if (tag !== '') segs.push({ text: `${n > 0 ? '  ' : ''}${tag}`, color: C.orchid })
  return segs
}

/** The line pinned under the prompt: S1 state, a warning count and, when it fits, the read tag strip. */
export function statusText(snap: Snapshot, maxWidth = 0): string {
  if (snap.mtMissing) return MT_MISSING_HINT
  const n = snap.warnings.length + snap.errors.length
  const base = `${s1StatusLine(snap.s1)}${n > 0 ? `  ⚠${n}` : ''}`
  const tag = readHeadline(snap)
  if (tag !== '' && maxWidth > 0 && Array.from(base).length + 3 + Array.from(tag).length <= maxWidth) return `${base}  ${tag}`
  return base
}

// ---------- pane line pieces ----------
export function quoteSegs(q: QuoteRow): Seg[] {
  return [
    { text: q.sym.padEnd(5), color: C.bright },
    { text: fmtNum(q.price).padStart(9) },
    { text: '  ' },
    { ...pctSeg(q.chgPct), text: fmtPct(q.chgPct).padStart(8) },
  ]
}

export function macroSegs(m: MacroView | null): Seg[] {
  if (m === null) return [{ text: 'macro n/a', color: C.muted }]
  return [
    { text: '10y ', color: C.muted },
    { text: m.y10 === null ? '-' : `${fix(m.y10, 2)}%` },
    { text: ` ${fmtBp(m.y10Chg)}`, color: deltaColor(m.y10Chg, 0) },
    { text: '   2s10s ', color: C.muted },
    { text: fmtBp(m.s2s10Bp) },
    { text: ` ${fmtBp(m.s2s10Chg)}`, color: deltaColor(m.s2s10Chg, 0) },
    { text: '   VIX ', color: C.muted },
    { text: fmtNum(m.vix) },
    { text: ` ${fmtPct(m.vixChgPct)}`, color: deltaColor(m.vixChgPct) },
  ]
}

export function importanceColor(importance: string): string {
  if (importance === 'high') return C.warn
  if (importance === 'medium') return C.bright
  return C.muted
}

export function eventSegs(e: EventRow): Seg[] {
  return [
    { text: e.importance === 'high' ? '● ' : '○ ', color: importanceColor(e.importance) },
    { text: `${e.weekday} ${e.date.slice(5)} ${e.time}  `, color: C.muted },
    { text: e.title },
  ]
}

/** Arms line chunks of `per` arms: `A -5.4%  B -7.2% ...`, plus the QQQ yardstick first. */
export function armsLines(a: ArmsView | null, per = 5): Seg[][] {
  if (a === null) return [[{ text: 'arms ledger n/a', color: C.muted }]]
  const lines: Seg[][] = []
  const head: Seg[] = [
    { text: `since ${a.start}  `, color: C.muted },
    { text: 'QQQ ', color: C.muted },
    pctSeg(a.qqqPct, 1),
    { text: `  ledger ${a.status || 'unknown'}, checked ${a.latestCheck}`, color: a.status === 'on schedule' ? C.muted : C.warn },
  ]
  lines.push(head)
  for (let i = 0; i < a.rows.length; i += per) {
    const segs: Seg[] = []
    for (const r of a.rows.slice(i, i + per)) {
      segs.push({ text: `${r.arm} `, color: C.bright })
      segs.push({ ...pctSeg(r.pct, 1), text: fmtPct(r.pct, 1).padEnd(7) })
      segs.push({ text: r.stale ? '~ ' : '  ', color: C.warn })
    }
    lines.push(segs)
  }
  return lines
}

// ---------- forecast ----------
export const QUANTILE_KEYS = ['p05', 'p25', 'p50', 'p75', 'p95'] as const

/** True when all five quantiles exist and do not decrease. Anything else is bad data. */
export function quantilesOk(q: ForecastView['q']): boolean {
  const vals = QUANTILE_KEYS.map(k => q[k])
  if (vals.some(v => v === null)) return false
  for (let i = 1; i < vals.length; i++) {
    if ((vals[i] as number) < (vals[i - 1] as number)) return false
  }
  return true
}

/**
 * A one-line range picture of the forecast: p05 to p95 across `width` cells,
 * the p25-p75 body drawn heavy, `|` at the median and `:` at zero if inside.
 * Empty string when the quantiles are not usable.
 */
export function quantileBar(q: ForecastView['q'], width: number): string {
  const w = Math.floor(width)
  if (w < 5 || !quantilesOk(q)) return ''
  const [lo = 0, p25 = 0, p50 = 0, p75 = 0, hi = 0] = QUANTILE_KEYS.map(k => q[k] as number)
  const span = hi - lo
  if (!(span > 0)) return ''
  const cell = (v: number) => Math.min(w - 1, Math.max(0, Math.floor(((v - lo) / span) * w)))
  const cells: string[] = []
  for (let i = 0; i < w; i++) {
    const v = lo + ((i + 0.5) / w) * span
    cells.push(v >= p25 && v <= p75 ? '█' : '─')
  }
  if (lo < 0 && hi > 0) cells[cell(0)] = ':'
  cells[cell(p50)] = '|'
  return cells.join('')
}

/** Color the verdict by its words; negatives are tested first ("no skill" is not "skill"). */
export function verdictColor(verdict: string): string {
  const v = verdict.toLowerCase()
  if (/\b(fail|no\s+(edge|skill)|poor|weak|miscalibrat|unproven|not\s+(calibrated|skillful|reliable)|overconfident|underconfident)\b|miscalibrat/.test(v)) return C.down
  if (/\b(warn|caution|thin|partial|mixed|marginal)\b/.test(v)) return C.warn
  if (/\b(pass|ok|good|calibrated|skill|skillful|reliable|edge)\b/.test(v)) return C.up
  return C.text
}

export function coverageColor(cov: number | null, target = 90): string {
  if (cov === null) return C.muted
  const gap = Math.abs(cov - target)
  return gap <= 5 ? C.up : gap <= 10 ? C.warn : C.down
}

export const NO_DIRECTION_EDGE = 'no demonstrated edge over base rate'

/**
 * P(up) with its gauge. When mt's track record says the direction has no edge, the
 * value is dim and carries the label `no demonstrated edge over base rate` (and the base rate).
 */
export function pUpSegs(view: ForecastView, gaugeWidth = 10): Seg[] {
  const noEdge = view.directionEdge === false
  const dim = noEdge ? C.faint : undefined
  const segs: Seg[] = [
    { text: 'P(up) ', color: C.muted },
    { text: view.pUp === null ? '-' : fmtPlainPct(view.pUp, 1), color: dim },
  ]
  if (gaugeWidth > 0) segs.push({ text: ` ${gauge(view.pUp, gaugeWidth)}`, color: dim ?? C.accent })
  if (view.baseRateUp !== null) segs.push({ text: ` base ${fmtPlainPct(view.baseRateUp, 1)}`, color: C.faint })
  if (noEdge) segs.push({ text: `  ${NO_DIRECTION_EDGE}`, color: C.faint })
  return segs
}

/** `P(drop>10%) 13.9% ▓▒░` and `P(drop>20%)`: the tail probabilities with a small gauge each. */
export function tailSegs(view: ForecastView, gaugeWidth = 8): Seg[] {
  const one = (label: string, v: number | null): Seg[] => [
    { text: `${label} `, color: C.muted },
    { text: v === null ? '-' : fmtPlainPct(v, 1) },
    ...(gaugeWidth > 0 ? [{ text: ` ${gauge(v, gaugeWidth)}`, color: C.accent }] : []),
  ]
  return [...one('P(drop>10%)', view.pDrop10), { text: '   ' }, ...one('P(drop>20%)', view.pDrop20)]
}

/** The forecast block, line by line, for a given inner width. Warnings go in the footer. */
export function forecastLines(view: ForecastView, width: number): Seg[][] {
  const lines: Seg[][] = []
  const head: Seg[] = [
    { text: `${view.sym} `, color: C.bright, bold: true },
    { text: 'vol ', color: C.muted },
    { text: view.volAnn === null ? '-' : `${fix(view.volAnn, 1)}% ann` },
  ]
  if (view.horizon !== '') head.push({ text: `   h${view.horizon}d`, color: C.muted })
  if (view.price !== null) head.push({ text: `   px ${fmtNum(view.price)}`, color: C.muted })
  lines.push(head)
  lines.push(pUpSegs(view, Math.max(0, Math.min(10, width - 60))))
  lines.push(tailSegs(view, Math.max(0, Math.min(8, Math.floor((width - 40) / 2)))))

  const qs: Seg[] = []
  for (const k of QUANTILE_KEYS) {
    const v = view.q[k]
    qs.push({ text: `${k} `, color: C.muted })
    qs.push({ text: `${fmtPct(v, 1)}  `, color: deltaColor(v, 1) })
  }
  lines.push(qs)

  const fan = fanCells(view.q, Math.max(8, Math.min(48, width - 18)))
  if (fan.length > 0) lines.push([...cellsToSegs(fan), { text: '  ◆ now ┃ p50', color: C.faint }])
  else lines.push([{ text: 'QUANTILES INVALID', color: C.warn }])

  const track: Seg[] = [
    { text: 'track ', color: C.muted },
    { text: 'vol-skill ', color: C.muted },
    { text: fmtPct(view.volSkill, 0), color: view.hasVolSkill === false ? C.down : deltaColor(view.volSkill, 0) },
    { text: '  cov90 ', color: C.muted },
    { text: view.coverage90 === null ? '-' : `${fix(view.coverage90, 0)}%`, color: coverageColor(view.coverage90) },
    { text: ' (90)', color: C.faint },
    { text: '  cov50 ', color: C.muted },
    { text: view.coverage50 === null ? '-' : `${fix(view.coverage50, 0)}%`, color: coverageColor(view.coverage50, 50) },
    { text: ' (50)', color: C.faint },
    { text: '  brier ', color: C.muted },
    { text: fmtPct(view.brierSkill, 1), color: deltaColor(view.brierSkill, 1) },
    { text: `  n=${view.n === null ? '-' : view.n}`, color: C.muted },
  ]
  lines.push(track)
  if (view.n === null || view.n < 30) lines.push([{ text: 'THIN n<30', color: C.warn }])
  if (view.verdict !== '') {
    lines.push([
      { text: 'verdict ', color: C.muted },
      { text: view.verdict, color: verdictColor(view.verdict) },
    ])
  }
  return lines
}

// ---------- /mt-verify ----------
export function verifyVerdict(
  stdout: string,
  exitCode: number,
): { verdict: 'PASS' | 'WARN' | 'FAIL'; pass: number; warn: number; fail: number } {
  const m = /(\d+)\s+pass,\s+(\d+)\s+warn,\s+(\d+)\s+fail/i.exec(stdout)
  const pass = m ? Number(m[1]) : 0
  const warn = m ? Number(m[2]) : 0
  const fail = m ? Number(m[3]) : 0
  const verdict = exitCode !== 0 || fail > 0 || m === null ? 'FAIL' : warn > 0 ? 'WARN' : 'PASS'
  return { verdict, pass, warn, fail }
}

// ---------- one refresh ----------
export type RawInputs = {
  now: number
  mtMissing: boolean
  s1: unknown
  band: unknown
  watch: unknown
  macro: unknown
  cal: unknown
  arms: unknown
  forecast: ForecastSlot
  errors: string[]
  rates?: unknown
  tech?: Fetched
  read?: Fetched
  focus?: string
  /** Carried from the last refresh: slower blocks and the on-request runs. */
  extras?: Extras
  extrasMeta?: Record<string, SectionMeta>
  verify?: Slot<VerifyView>
  verifiedAt?: number
  screen?: Slot<ScreenView>
  screenedAt?: number
}

const errorOf = (errors: readonly string[], name: string): string => {
  const hit = errors.find(e => e.startsWith(`${name}: `))
  return hit === undefined ? '' : hit.slice(name.length + 2)
}

/** Everything one refresh learned, ready to draw. Pure: same input, same snapshot. */
export function buildSnapshot(i: RawInputs): Snapshot {
  const band = buildQuotes(i.band)
  const watch = buildQuotes(i.watch)
  const focus = i.focus ?? 'QQQ'
  const forecastWarnings = i.forecast.status === 'ok' ? i.forecast.view.warnings.map(w => `forecast: ${w}`) : []
  const tech = i.tech === undefined ? ({ status: 'idle' } as const) : toSlot(i.tech, raw => buildTech(raw, focus))
  const read = i.read === undefined ? ({ status: 'idle' } as const) : toSlot(i.read, buildRead)
  const rates = buildRates(i.rates)
  const meta: Record<string, SectionMeta> = {
    s1: metaOf(i.s1, errorOf(i.errors, 's1')),
    quotes: { ...metaOf(i.band, errorOf(i.errors, 'quotes')), stale: band.some(isQuoteStale) },
    watch: { ...metaOf(i.watch, errorOf(i.errors, 'watch')), stale: watch.some(isQuoteStale) },
    macro: metaOf(i.macro, errorOf(i.errors, 'macro')),
    rates: metaOf(i.rates, errorOf(i.errors, 'rates')),
    cal: metaOf(i.cal, errorOf(i.errors, 'cal')),
    arms: {
      ...metaOf(i.arms, errorOf(i.errors, 'arms')),
      stale: buildArms(i.arms)?.rows.some(r => r.stale) === true,
    },
    forecast: metaOf(i.forecast.status === 'ok' ? { warnings: i.forecast.view.warnings, as_of: i.forecast.view.asOf } : null, i.forecast.status === 'error' ? i.forecast.message : ''),
    tech: metaOf(i.tech?.raw, tech.status === 'error' ? tech.message : ''),
    read: metaOf(i.read?.raw, read.status === 'error' ? read.message : ''),
    ...(i.extrasMeta ?? {}),
  }
  return {
    fetchedAt: i.now,
    mtMissing: i.mtMissing,
    s1: buildS1(i.s1),
    band,
    watch,
    macro: buildMacro(i.macro, [...band, ...watch]),
    rates,
    events: buildEvents(i.cal),
    arms: buildArms(i.arms),
    forecast: i.forecast,
    tech,
    read,
    extras: i.extras ?? IDLE_EXTRAS,
    verify: i.verify ?? { status: 'idle' },
    verifiedAt: i.verifiedAt ?? 0,
    screen: i.screen ?? { status: 'idle' },
    screenedAt: i.screenedAt ?? 0,
    meta,
    warnings: [
      ...collectWarnings(
        [
          { name: 's1', raw: i.s1 },
          { name: 'quote', raw: i.band },
          { name: 'watch', raw: i.watch },
          { name: 'macro', raw: i.macro },
          { name: 'rates', raw: i.rates },
          { name: 'cal', raw: i.cal },
          { name: 'arms', raw: i.arms },
        ],
        [...band, ...watch],
      ),
      ...forecastWarnings,
    ],
    errors: i.errors,
  }
}

// ---------- merging slower and on-request results into the snapshot ----------
const EXTRA_NAMES = ['cftc', 'short', 'insider', 'news', 'crypto'] as const

/** The snapshot with the slower blocks replaced; their warnings and errors replace the earlier ones. */
export function withExtras(snap: Snapshot, built: { extras: Extras; meta: Record<string, SectionMeta> }): Snapshot {
  const isExtra = (line: string): boolean => EXTRA_NAMES.some(n => line.startsWith(`${n}: `))
  const warnings: string[] = []
  const errors: string[] = []
  for (const name of EXTRA_NAMES) {
    const m = built.meta[name]
    if (m === undefined) continue
    if (m.error !== '') errors.push(`${name}: ${m.error}`)
    for (const w of m.warnings) warnings.push(`${name}: ${w}`)
    if (m.stale) warnings.push(`${name}: stale`)
  }

  return {
    ...snap,
    extras: built.extras,
    meta: { ...snap.meta, ...built.meta },
    warnings: [...snap.warnings.filter(w => !isExtra(w)), ...warnings],
    errors: [...snap.errors.filter(e => !isExtra(e)), ...errors],
  }
}

/** The snapshot with a `mt verify` run: pass, fail, or the error text. The run time is kept. */
export function withVerify(snap: Snapshot, f: Fetched, now: number): Snapshot {
  const slot = toSlot(f, buildVerify)
  const error = slot.status === 'error' ? slot.message : ''

  return { ...snap, verify: slot, verifiedAt: now, meta: { ...snap.meta, verify: metaOf(f.raw, error) } }
}

/** The snapshot with a `mt screen` run. */
export function withScreen(snap: Snapshot, f: Fetched, now: number): Snapshot {
  const slot = toSlot(f, buildScreen)
  const error = slot.status === 'error' ? slot.message : ''

  return { ...snap, screen: slot, screenedAt: now, meta: { ...snap.meta, screen: metaOf(f.raw, error) } }
}

// ---------- /mt-screen arguments ----------
/** `/mt-screen 20 --factors mom12_1,trend` -> `{ n: 20, factors: ['mom12_1', 'trend'] }`; anything else is rejected. */
export function parseScreenArgs(args: string): { n: number | null; factors: string[]; rejected: string[] } {
  const tokens = args.split(/[\s,]+/).filter(t => t !== '')
  let n: number | null = null
  const factors: string[] = []
  const rejected: string[] = []
  let inFactors = false
  for (const t of tokens) {
    if (t === '--factors') inFactors = true
    else if (/^\d{1,3}$/.test(t) && !inFactors && n === null) n = Math.min(100, Math.max(1, Number(t)))
    else if (inFactors && /^[a-z][a-z0-9_]{0,15}$/i.test(t) && factors.length < 8) factors.push(t.toLowerCase())
    else rejected.push(t)
  }
  return { n, factors, rejected }
}
