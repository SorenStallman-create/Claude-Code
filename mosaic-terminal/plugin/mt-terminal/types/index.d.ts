// Display state of the mt-terminal mod. Nothing here is a credential or a holding:
// it is the last output of read-only `mt` commands, kept so the band and pane can draw.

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
}

export type MacroView = {
  y10: number | null
  y10Chg: number | null
  s2s10Bp: number | null
  s2s10Chg: number | null
  vix: number | null
  vixChgPct: number | null
  asOf: string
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
  volSkill: number | null
  coverage90: number | null
  directionEdge: number | null
  n: number | null
  verdict: string
  horizon: string
  asOf: string
  warnings: string[]
}

/** The forecast block: a result, no `mt forecast` installed, or a failure. */
export type ForecastSlot =
  | { status: 'ok'; view: ForecastView }
  | { status: 'absent' }
  | { status: 'error'; message: string }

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
  events: EventRow[]
  arms: ArmsView | null
  forecast: ForecastSlot
  /** Every warning from every mt output, each prefixed by its command. */
  warnings: string[]
  /** Commands that failed outright, `name: reason`. */
  errors: string[]
}

declare module 'claude-code' {
  interface PluginState {
    'mt-terminal': { snapshot: Shaped<Snapshot | null> }
  }
}
