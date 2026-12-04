// Display state of the mt-terminal mod. Nothing here is a credential or a holding:
// it is the last output of read-only `mt` commands, kept so the band and pane can draw.

/** What every `mt ... --json` output says about itself, per command. */
export type SectionMeta = {
  /** The output's `source` text, as mt printed it. */
  source: string
  /** The output's own as-of date or time. */
  asOf: string
  /** `retrieved_utc` of the output. */
  retrieved: string
  /** The output (or one of its rows) flagged itself stale, or a quote is too old for its session. */
  stale: boolean
  warnings: string[]
  /** Non-empty when the command failed: the error text mt printed. The values are then absent. */
  error: string
}

export type QuoteRow = {
  /** Symbol without a leading ^ (VIX, not ^VIX). */
  sym: string
  price: number | null
  chgPct: number | null
  /** Yahoo market_state: open, pre, post, closed ... */
  state: string
  ageMin: number | null
  /** The quote's own as_of text. */
  asOf: string
  wk52Low: number | null
  wk52High: number | null
  pctFromHigh: number | null
  ret1w: number | null
  ret1m: number | null
  ret3m: number | null
  retYtd: number | null
}

export type S1View = {
  /** Status-line text, e.g. `S1 IN  QQQ 672.16  exit -12.0%  next 12-31`. */
  line: string
  state: string
  asOf: string
  qqq: number | null
  dropToExitPct: number | null
  riseToReentryPct: number | null
  nextCheck: string
  dueNow: boolean
  provisional: boolean
  asifDiffers: boolean
  asifState: string
  dataCheck: string
  dataCheckMessage: string
  hi12: number | null
  exitLine: number | null
  reentryLine: number | null
  ddPct: number | null
  fillDate: string
  targetWeights: Array<{ name: string; weight: number }>
}

export type YieldRow = { tenor: string; yield: number | null; chgBp: number | null }

export type MacroView = {
  y10: number | null
  y10Chg: number | null
  s2s10Bp: number | null
  s2s10Chg: number | null
  vix: number | null
  vixChgPct: number | null
  asOf: string
  yields: YieldRow[]
  spreads: Array<{ key: string; bp: number | null; chgBp: number | null }>
  other: Array<{ label: string; value: number | null; unit: string; chgBp: number | null; asOf: string; stale: boolean }>
  markets: Array<{ key: string; label: string; value: number | null; chgPct: number | null; asOf: string; stale: boolean }>
  fearGreed: { value: number | null; label: string; index: string; asOf: string } | null
}

export type RatesView = {
  asOf: string
  tenors: Array<{ tenor: string; latest: number | null; chg1wBp: number | null; chg1mBp: number | null; chg1yBp: number | null }>
  shape: string
  shape1y: string
}

export type EventRow = {
  date: string
  weekday: string
  time: string
  title: string
  importance: string
}

export type ArmRow = {
  arm: string
  name: string
  state: string
  pct: number | null
  excessPt: number | null
  stale: boolean
}

export type ArmsView = {
  rows: ArmRow[]
  qqqPct: number | null
  start: string
  latestCheck: string
  status: string
}

export type ForecastView = {
  sym: string
  volAnn: number | null
  q: { p05: number | null; p25: number | null; p50: number | null; p75: number | null; p95: number | null }
  pUp: number | null
  pDrop10: number | null
  pDrop20: number | null
  baseRateUp: number | null
  volSkill: number | null
  /** mt's own yes/no on volatility skill (CI above zero), null when mt did not say. */
  hasVolSkill: boolean | null
  coverage90: number | null
  coverage50: number | null
  /** mt's own yes/no on a direction edge over the base rate; null when mt did not say. */
  directionEdge: boolean | null
  brierSkill: number | null
  n: number | null
  verdict: string
  horizon: string
  asOf: string
  price: number | null
  warnings: string[]
}

export type TechView = {
  sym: string
  asOf: string
  price: number | null
  trend: string
  vsSma50: number | null
  vsSma200: number | null
  rsi14: number | null
  rsi2: number | null
  atrPct: number | null
  vol21: number | null
  vol63: number | null
  dd252: number | null
  maxDd2y: number | null
  ret1m: number | null
  ret3m: number | null
  ret6m: number | null
  ret12m: number | null
}

export type CftcGroup = { group: string; net: number | null; chg: number | null; pctile: number | null; netPctOi: number | null }
export type CftcContract = { label: string; date: string; openInterest: number | null; weeks: number | null; groups: CftcGroup[] }
export type CftcView = {
  reportDate: string
  nextRelease: string
  contracts: CftcContract[]
  definition: string
}

export type ShortTicker = { ticker: string; date: string; ratioPct: number | null; shortVolume: number | null; totalVolume: number | null; history: number[] }
export type ShortView = { date: string; tickers: ShortTicker[] }

export type InsiderTx = { filed: string; insider: string; role: string; code: string; shares: number | null; value: number | null; plan: boolean }
export type InsiderView = {
  sym: string
  windowDays: number | null
  buyValue: number | null
  sellValue: number | null
  netValue: number | null
  buyCount: number | null
  sellCount: number | null
  sell10b51Count: number | null
  latest: InsiderTx[]
  asOf: string
}

export type NewsItem = { when: string; source: string; title: string; ageHours: number | null }
export type NewsView = { feed: string; items: NewsItem[] }

export type CoinRow = { symbol: string; price: number | null; chg24: number | null; chg7d: number | null; athChg: number | null; checkOk: boolean | null }
export type CryptoView = { coins: CoinRow[]; asOf: string; staleCache: boolean }

export type VerifyCheck = { check: string; status: string; detail: string }
export type VerifyView = { passed: number; warned: number; failed: number; checks: VerifyCheck[]; retrieved: string }

export type ReadGrade = 'tested' | 'context' | 'no-edge' | 'unknown'
export type ReadBullet = { text: string; grade: ReadGrade; area: string; sourceCmd: string }
/** `mt read` output: the plugin shows these strings and writes none. */
export type ReadView = { headline: string; bullets: ReadBullet[]; asOf: string }

export type ScreenSkill = {
  /** mt's own tag: no-edge, weak or tested. */
  tag: string
  ic: number | null
  icir: number | null
  spreadPctYr: number | null
  p: number | null
  nMonths: number | null
  survivorshipBias: boolean
}
export type ScreenRow = {
  symbol: string
  name: string
  rank: number | null
  score: number | null
  /** Factor z-scores by factor name, in mt's order. */
  factors: Array<{ name: string; z: number | null }>
  price: number | null
  volAnn: number | null
  ret1m: number | null
  dd: number | null
  warnings: string[]
}
export type ScreenView = { asOf: string; universeN: number | null; skill: ScreenSkill; rows: ScreenRow[] }

/** One command's result: a view, no such command in this mt, a failure, or not run yet. */
export type Slot<T> =
  | { status: 'ok'; view: T }
  | { status: 'absent' }
  | { status: 'error'; message: string }
  | { status: 'idle' }

/** The forecast block: a result, no `mt forecast` installed, or a failure. */
export type ForecastSlot = Exclude<Slot<ForecastView>, { status: 'idle' }>

/** Slower data, refreshed on its own cycle; `fetchedAt` is when it was last asked for. */
export type Extras = {
  fetchedAt: number
  cftc: Slot<CftcView>
  short: Slot<ShortView>
  insider: Slot<InsiderView>
  news: Slot<NewsView>
  crypto: Slot<CryptoView>
}

export type Snapshot = {
  /** Epoch ms of the refresh. */
  fetchedAt: number
  /** `mt` could not be started at all. */
  mtMissing: boolean
  s1: S1View | null
  /** SPY, QQQ, VIX for the band. */
  band: QuoteRow[]
  watch: QuoteRow[]
  macro: MacroView | null
  rates: RatesView | null
  events: EventRow[]
  arms: ArmsView | null
  forecast: ForecastSlot
  tech: Slot<TechView>
  /** `mt read --market`: the tag strip and graded rows, as mt wrote them. */
  read: Slot<ReadView>
  extras: Extras
  /** `mt screen`, run on request only. */
  screen: Slot<ScreenView>
  /** Epoch ms of the screen run, 0 when never run. */
  screenedAt: number
  /** `mt verify`, run on request only. */
  verify: Slot<VerifyView>
  /** Epoch ms of the verify run, 0 when never run. */
  verifiedAt: number
  /** Source, as-of, warnings and error per command, keyed by command name. */
  meta: Record<string, SectionMeta>
  /** Every warning from every mt output, each prefixed by its command. */
  warnings: string[]
  /** Commands that failed outright, `name: reason`. */
  errors: string[]
}

declare module 'claude-code' {
  interface PluginState {
    'mt-terminal': {
      snapshot: Shaped<Snapshot | null>
      /** The pane's open tab id. */
      tab: string
      /** Animation frame, advanced by a low-rate clock while animation is on. Decoration only. */
      frame: number
      /** True where the surface shows no color (NO_COLOR, MT_COLOR=0): nothing animates. */
      isColorless: boolean
    }
  }
}
