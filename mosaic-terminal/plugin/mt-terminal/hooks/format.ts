// Pure functions: no `$`, no I/O. Everything the band, pane, status line and
// slash commands show is decided here so it can be tested without an engine.
import type {
  ArmRow,
  ArmsView,
  EventRow,
  ForecastSlot,
  ForecastView,
  MacroView,
  QuoteRow,
  S1View,
  Snapshot,
} from '../types'

// ---------- palette (Soren: purple and blackish dark gray) ----------
export const C = {
  bg: '#131318',
  surface: '#1c1c24',
  raised: '#25252f',
  border: '#34344a',
  text: '#e8e8f0',
  muted: '#8e8ea3',
  accent: '#8b5cf6',
  bright: '#a78bfa',
  deep: '#6d28d9',
  up: '#4ade80',
  down: '#f87171',
  warn: '#fbbf24',
} as const

/** A run of text with an optional color; a line is a list of these. */
export type Seg = { text: string; color?: string; bold?: boolean }

// ---------- numbers ----------
export const asNum = (x: unknown): number | null =>
  typeof x === 'number' && Number.isFinite(x) ? x : null

export const asStr = (x: unknown): string => (typeof x === 'string' ? x : '')

const rec = (x: unknown): Record<string, unknown> =>
  typeof x === 'object' && x !== null && !Array.isArray(x) ? (x as Record<string, unknown>) : {}

const arr = (x: unknown): unknown[] => (Array.isArray(x) ? x : [])

/** toFixed that rounds half away from zero on the decimal value (11.95 -> 12.0, not 11.9). */
export function fix(n: number, d: number): string {
  const k = 10 ** d
  const r = (Math.sign(n) * Math.round(Math.abs(n) * k + 1e-9)) / k
  return (Object.is(r, -0) ? 0 : r).toFixed(d)
}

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
    }
  })
}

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
  // Prefer the quote's VIX (fresher) so the pane and the band never disagree.
  return {
    y10: asNum(y10?.yield),
    y10Chg: asNum(y10?.chg_bp),
    s2s10Bp: asNum(s.bp),
    s2s10Chg: asNum(s.chg_bp),
    vix: vixQuote?.price ?? asNum(vixMacro?.value),
    vixChgPct: vixQuote?.chgPct ?? asNum(vixMacro?.chg_pct),
    asOf: asStr(m.asof) || asStr(y10?.as_of),
  }
}

export function buildEvents(raw: unknown, limit = 6): EventRow[] {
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
    volSkill: asNum(t.vol_skill_pct),
    coverage90: asNum(t.coverage_90_pct),
    directionEdge: asNum(t.direction_edge),
    n: asNum(t.n),
    verdict: asStr(f.verdict),
    horizon: String(f.horizon_days ?? f.horizon ?? ''),
    asOf: asStr(f.as_of),
    warnings: arr(f.warnings).filter((w): w is string => typeof w === 'string'),
  }
  return { status: 'ok', view }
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
  }
  for (const q of quotes) {
    if (q.state === 'open' && q.ageMin !== null && q.ageMin > 20) {
      out.push(`quote: ${q.sym} is ${Math.round(q.ageMin)}m old during the session`)
    }
  }
  // A warning that appears twice (the same quote in two commands) is shown once.
  return [...new Set(out)]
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
  if (age > 12 * 60 * 1000) segs.push({ text: `stale ${ageText(age)}  `, color: C.warn })
  const n = snap.warnings.length + snap.errors.length
  if (n > 0) segs.push({ text: `⚠ ${n} warning${n === 1 ? '' : 's'}`, color: C.warn })
  return segs
}

/** The line pinned under the prompt: S1 state plus a warning count. */
export function statusText(snap: Snapshot): string {
  if (snap.mtMissing) return MT_MISSING_HINT
  const n = snap.warnings.length + snap.errors.length
  return `${s1StatusLine(snap.s1)}${n > 0 ? `  ⚠${n}` : ''}`
}

// ---------- the pane ----------
export function quoteSegs(q: QuoteRow): Seg[] {
  return [
    { text: q.sym.padEnd(5), color: C.bright },
    { text: fmtNum(q.price).padStart(9) },
    { text: '  ' },
    { ...pctSeg(q.chgPct), text: fmtPct(q.chgPct).padStart(8) },
  ]
}

export function macroSegs(m: MacroView | null): Seg[] {
  if (m === null) return [{ text: 'macro unavailable', color: C.muted }]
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
  if (a === null) return [[{ text: 'arms ledger not found', color: C.muted }]]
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

/** The forecast block, line by line, for a given inner width. */
export function forecastLines(view: ForecastView, width: number): Seg[][] {
  const lines: Seg[][] = []
  const head: Seg[] = [
    { text: `${view.sym} `, color: C.bright, bold: true },
    { text: 'vol ', color: C.muted },
    { text: view.volAnn === null ? '-' : `${fix(view.volAnn, 1)}% ann` },
    { text: '   P(up) ', color: C.muted },
    { text: view.pUp === null ? '-' : `${fix(view.pUp, 0)}%` },
  ]
  if (view.horizon !== '') head.push({ text: `   horizon ${view.horizon}`, color: C.muted })
  lines.push(head)

  const qs: Seg[] = []
  for (const k of QUANTILE_KEYS) {
    const v = view.q[k]
    qs.push({ text: `${k} `, color: C.muted })
    qs.push({ text: `${fmtPct(v, 1)}  `, color: deltaColor(v, 1) })
  }
  lines.push(qs)

  if (quantilesOk(view.q)) {
    const bar = quantileBar(view.q, Math.max(8, Math.min(48, width - 4)))
    if (bar !== '') lines.push([{ text: `[${bar}]`, color: C.accent }])
  } else {
    lines.push([{ text: 'quantiles missing or out of order: do not use this range', color: C.warn }])
  }

  const track: Seg[] = [
    { text: 'track ', color: C.muted },
    { text: 'vol skill ', color: C.muted },
    { text: fmtPct(view.volSkill, 0), color: deltaColor(view.volSkill, 0) },
    { text: '  cov90 ', color: C.muted },
    { text: view.coverage90 === null ? '-' : `${fix(view.coverage90, 0)}%`, color: coverageColor(view.coverage90) },
    { text: ' (target 90)', color: C.muted },
    { text: '  dir edge ', color: C.muted },
    { text: view.directionEdge === null ? '-' : fmtNum(view.directionEdge, 2), color: deltaColor(view.directionEdge) },
    { text: `  n=${view.n === null ? '-' : view.n}`, color: C.muted },
  ]
  lines.push(track)
  if (view.n === null || view.n < 30) {
    lines.push([{ text: 'thin track record: treat the forecast as unproven', color: C.warn }])
  }
  if (view.verdict !== '') {
    lines.push([
      { text: 'verdict ', color: C.muted },
      { text: view.verdict, color: verdictColor(view.verdict) },
    ])
  }
  for (const w of view.warnings) lines.push([{ text: `⚠ ${w}`, color: C.warn }])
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
}

/** Everything one refresh learned, ready to draw. Pure: same input, same snapshot. */
export function buildSnapshot(i: RawInputs): Snapshot {
  const band = buildQuotes(i.band)
  const watch = buildQuotes(i.watch)
  const forecastWarnings = i.forecast.status === 'ok' ? i.forecast.view.warnings.map(w => `forecast: ${w}`) : []
  return {
    fetchedAt: i.now,
    mtMissing: i.mtMissing,
    s1: buildS1(i.s1),
    band,
    watch,
    macro: buildMacro(i.macro, [...band, ...watch]),
    events: buildEvents(i.cal),
    arms: buildArms(i.arms),
    forecast: i.forecast,
    warnings: [
      ...collectWarnings(
        [
          { name: 's1', raw: i.s1 },
          { name: 'quote', raw: i.band },
          { name: 'watch', raw: i.watch },
          { name: 'macro', raw: i.macro },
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
