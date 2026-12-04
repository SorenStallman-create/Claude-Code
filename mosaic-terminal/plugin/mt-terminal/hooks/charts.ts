// Probability charts for the forecast tab: a braille cone chart, a return-density strip and
// calibration mini-panels. Pure functions of the forecast numbers; nothing here animates.
import type { ForecastDensity, ForecastFan, ReliabilityBin, RealizedBand, RollingCoverage } from '../types'
import { C, type Seg } from './core.js'
import type { Cell } from './bars.js'
import { bar, cellsToSegs } from './bars.js'
import { coverageColor, fmtNum, fmtPlainPct, fmtSigned } from './format.js'

const clamp = (n: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, n))
const fin = (n: number | null | undefined): n is number => typeof n === 'number' && Number.isFinite(n)
const LEVELS = ' ▁▂▃▄▅▆▇█'

// ---------- the cone chart (braille) ----------
/**
 * Whether a fan is in prices or in percent change: prices when its first median sits within 5% of
 * the current price, percent otherwise (a percent fan starts near 0).
 */
export function fanUnit(fan: ForecastFan, price: number): 'price' | 'pct' {
  const first = fan.p50[0]
  return fin(first) && price > 0 && Math.abs(first - price) / price < 0.05 ? 'price' : 'pct'
}

/** The fan as prices, with day 0 (the current price, no spread) in front when the fan starts later. */
export function fanPrices(fan: ForecastFan, price: number): ForecastFan {
  const toPrice = fanUnit(fan, price) === 'price' ? (v: number) => v : (v: number) => price * (1 + v / 100)
  const conv = (xs: number[]): number[] => xs.map(toPrice)
  const out: ForecastFan = { days: fan.days, p05: conv(fan.p05), p10: conv(fan.p10), p25: conv(fan.p25), p50: conv(fan.p50), p75: conv(fan.p75), p90: conv(fan.p90), p95: conv(fan.p95) }
  const first = fan.days[0] ?? 0
  if (first <= 0) return out

  return {
    days: [0, ...out.days],
    p05: [price, ...out.p05],
    p10: [price, ...out.p10],
    p25: [price, ...out.p25],
    p50: [price, ...out.p50],
    p75: [price, ...out.p75],
    p90: [price, ...out.p90],
    p95: [price, ...out.p95],
  }
}

const DOT = [
  [0x01, 0x08],
  [0x02, 0x10],
  [0x04, 0x20],
  [0x40, 0x80],
] as const

type Role = 0 | 1 | 2 | 3 | 4
const ROLE_COLOR: Record<Role, string | undefined> = { 0: undefined, 1: C.deep, 2: C.accent, 3: C.bright, 4: C.text }
/** The cone's colors when mt says its bands are only indicative: dim, history unchanged. */
const ROLE_COLOR_DIM: Record<Role, string | undefined> = { 0: undefined, 1: '#3a3a50', 2: C.faint, 3: C.bright, 4: C.muted }

export type ConeInput = {
  /** Closing prices, oldest first; the last is the current price's day. May be empty. */
  history: readonly number[]
  fan: ForecastFan
  price: number
  /** Terminal cells across and down. */
  cols: number
  rows: number
  /** Draw the cone dim: its bands are indicative, not reliable. */
  isIndicative?: boolean
}

export type ConeChart = { rows: Cell[][]; top: number; bottom: number }

/**
 * Recent price history, then the forecast cone widening to the right: `⣿` core (p25-p75), a lighter
 * stipple for p05-p95, the median as a line, `◆` at today's price. Axis labels are `top` and `bottom`
 * (prices at the first and last row). Null when the inputs cannot be drawn.
 */
export function coneChart(input: ConeInput): ConeChart | null {
  const { history, price, cols, rows } = input
  const cc = Math.floor(cols)
  const rr = Math.floor(rows)
  if (cc < 8 || rr < 2 || !(price > 0)) return null
  const fan = fanPrices(input.fan, price)
  const n = fan.days.length
  const lens = [fan.p05, fan.p25, fan.p50, fan.p75, fan.p95].map(a => a.length)
  if (n < 2 || lens.some(l => l !== n)) return null
  const hist = history.filter(fin)

  const W = cc * 2
  const H = rr * 4
  const lo0 = Math.min(...hist, ...fan.p05)
  const hi0 = Math.max(...hist, ...fan.p95)
  const pad = Math.max((hi0 - lo0) * 0.04, price * 0.001)
  const lo = lo0 - pad
  const hi = hi0 + pad
  const Y = (v: number): number => clamp(H - 1 - Math.round(((v - lo) / (hi - lo)) * (H - 1)), 0, H - 1)
  const split = hist.length >= 2 ? Math.round(W * 0.4) : 0

  const mask = new Uint8Array(cc * rr)
  const role = new Uint8Array(cc * rr)
  const put = (x: number, y: number, r: Role): void => {
    if (x < 0 || y < 0 || x >= W || y >= H) return
    const cell = Math.floor(y / 4) * cc + Math.floor(x / 2)
    mask[cell] = (mask[cell] ?? 0) | (DOT[y % 4]?.[x % 2] ?? 0)
    if (r > (role[cell] ?? 0)) role[cell] = r
  }

  // The cone, column by column from today to the last day.
  const d0 = fan.days[0] ?? 0
  const d1 = fan.days[n - 1] ?? 1
  const at = (series: number[], day: number): number => {
    let i = 1
    while (i < n - 1 && (fan.days[i] ?? 0) < day) i += 1
    const x0 = fan.days[i - 1] ?? 0
    const x1 = fan.days[i] ?? 1
    const y0 = series[i - 1] ?? 0
    const y1 = series[i] ?? 0
    return x1 === x0 ? y1 : y0 + ((y1 - y0) * (clamp(day, x0, x1) - x0)) / (x1 - x0)
  }
  for (let x = split; x < W; x++) {
    const day = d0 + ((x - split) / Math.max(1, W - 1 - split)) * (d1 - d0)
    const [p05, p25, p50, p75, p95] = [fan.p05, fan.p25, fan.p50, fan.p75, fan.p95].map(s => at(s, day)) as [number, number, number, number, number]
    for (let y = Y(p95); y <= Y(p05); y++) if ((x + y) % 2 === 0) put(x, y, 1)
    for (let y = Y(p75); y <= Y(p25); y++) put(x, y, 2)
    put(x, Y(p50), 4)
  }

  // The history line.
  if (hist.length >= 2) {
    const px = (i: number): number => Math.round((i * split) / (hist.length - 1))
    for (let i = 1; i < hist.length; i++) {
      let [x0, y0] = [px(i - 1), Y(hist[i - 1] as number)]
      const [x1, y1] = [px(i), Y(hist[i] as number)]
      const dx = Math.abs(x1 - x0)
      const dy = -Math.abs(y1 - y0)
      const sx = x0 < x1 ? 1 : -1
      const sy = y0 < y1 ? 1 : -1
      let err = dx + dy
      for (;;) {
        put(x0, y0, 3)
        if (x0 === x1 && y0 === y1) break
        const e2 = 2 * err
        if (e2 >= dy) {
          err += dy
          x0 += sx
        }
        if (e2 <= dx) {
          err += dx
          y0 += sy
        }
      }
    }
  }

  const cells: Cell[][] = []
  for (let r = 0; r < rr; r++) {
    const row: Cell[] = []
    for (let c = 0; c < cc; c++) {
      const i = r * cc + c
      const m = mask[i] ?? 0
      const color = (input.isIndicative === true ? ROLE_COLOR_DIM : ROLE_COLOR)[(role[i] ?? 0) as Role]
      row.push(m === 0 ? { ch: ' ' } : color === undefined ? { ch: String.fromCharCode(0x2800 + m) } : { ch: String.fromCharCode(0x2800 + m), color })
    }
    cells.push(row)
  }
  // Today's price: a marker in the cell where the history meets the cone.
  const mr = Math.floor(Y(price) / 4)
  const mc = clamp(Math.floor(split / 2), 0, cc - 1)
  const target = cells[mr]
  if (target !== undefined) target[mc] = { ch: '◆', color: C.warn }

  return { rows: cells, top: hi, bottom: lo }
}

// ---------- the return-density strip ----------
export type DensityMarks = { p05: number | null; p25: number | null; p50: number | null; p75: number | null; p95: number | null }

export type DensityStrip = { bars: Cell[]; ticks: Cell[]; axis: Cell[] }

const TAIL_10 = C.down
const TAIL_20 = '#dc2626'

/**
 * The distribution of the horizon return as a row of blocks (height = probability), the mass beyond
 * -10% shaded red and beyond -20% deeper red, ticks under it at p05 p25 p50 p75 p95 and an axis row.
 */
export function densityStrip(d: ForecastDensity, marks: DensityMarks, width: number): DensityStrip | null {
  const w = Math.floor(width)
  const nb = d.counts.length
  if (w < 10 || nb < 3 || d.edgesPct.length !== nb + 1) return null
  const lo = d.edgesPct[0] as number
  const hi = d.edgesPct[nb] as number
  if (!(hi > lo)) return null
  const dw = (hi - lo) / w
  const mass: number[] = []
  for (let j = 0; j < w; j++) {
    const a = lo + j * dw
    const b = a + dw
    let m = 0
    for (let i = 0; i < nb; i++) {
      const e0 = d.edgesPct[i] as number
      const e1 = d.edgesPct[i + 1] as number
      const overlap = Math.min(b, e1) - Math.max(a, e0)
      if (overlap > 0 && e1 > e0) m += (d.counts[i] as number) * (overlap / (e1 - e0))
    }
    mass.push(m)
  }
  const top = Math.max(...mass)
  const bars: Cell[] = mass.map((m, j) => {
    const level = top <= 0 || m <= 0 ? 0 : Math.max(1, Math.round((m / top) * 8))
    const center = lo + (j + 0.5) * dw
    const color = center <= -20 ? TAIL_20 : center <= -10 ? TAIL_10 : C.accent
    return level === 0 ? { ch: ' ' } : { ch: LEVELS[level] ?? '█', color }
  })

  const idx = (v: number): number => clamp(Math.floor((v - lo) / dw), 0, w - 1)
  const ticks: Cell[] = Array.from({ length: w }, () => ({ ch: ' ' }))
  const put = (v: number | null, ch: string, color: string): void => {
    if (fin(v) && v >= lo && v <= hi) ticks[idx(v)] = { ch, color }
  }
  put(marks.p05, '╵', C.muted)
  put(marks.p95, '╵', C.muted)
  put(marks.p25, '╵', C.bright)
  put(marks.p75, '╵', C.bright)
  put(marks.p50, '┃', C.text)

  const axis: Cell[] = Array.from({ length: w }, () => ({ ch: ' ' }))
  let next = 0
  for (let v = Math.ceil(lo / 10) * 10; v <= hi; v += 10) {
    const label = v > 0 ? `+${v}` : `${v}`
    const start = clamp(idx(v) - Math.floor(label.length / 2), 0, w - label.length)
    if (start < next) continue
    Array.from(label).forEach((ch, k) => {
      axis[start + k] = { ch, color: v === 0 ? C.text : C.faint }
    })
    next = start + label.length + 1
  }

  return { bars, ticks, axis }
}

// ---------- calibration panels ----------
const asFraction = (bins: readonly ReliabilityBin[]): boolean => bins.every(b => (b.predicted ?? 0) <= 1 && (b.realized ?? 0) <= 1)

/**
 * Reliability: per equal-count bin, predicted vs realized frequency as two bars and the gap in points.
 * Values may be fractions or percent; both are drawn as percent.
 */
export function reliabilityRows(bins: readonly ReliabilityBin[], barWidth = 8): Seg[][] {
  const k = asFraction(bins) ? 100 : 1
  return bins.map((b): Seg[] => {
    const pred = fin(b.predicted) ? b.predicted * k : null
    const real = fin(b.realized) ? b.realized * k : null
    const gap = pred !== null && real !== null ? real - pred : null
    const color = gap === null ? C.faint : Math.abs(gap) <= 5 ? C.up : Math.abs(gap) <= 10 ? C.warn : C.down
    return [
      { text: `${fmtPlainPct(pred, 1).padStart(6)} `, color: C.muted },
      { text: bar(pred === null ? Number.NaN : pred / 100, barWidth), color: C.accent },
      { text: ` ${fmtPlainPct(real, 1).padStart(6)} `, color: C.text },
      { text: bar(real === null ? Number.NaN : real / 100, barWidth), color: C.bright },
      { text: ` ${fmtSigned(gap, 1)}pt`.padEnd(10), color },
      { text: `n=${b.n ?? '-'}`, color: C.faint },
    ]
  })
}

/**
 * The PIT histogram as blocks, resampled to `width` bins; the height is the count against the uniform
 * expectation (a uniform histogram is level `▄`), bins off by half or more are drawn in the warn shade.
 */
export function pitSegs(counts: readonly number[], width: number): Seg[] {
  const w = Math.floor(width)
  const total = counts.reduce((a, b) => a + b, 0)
  if (w < 1 || counts.length === 0 || !(total > 0)) return []
  const out: Cell[] = []
  for (let j = 0; j < w; j++) {
    const a = (j * counts.length) / w
    const b = ((j + 1) * counts.length) / w
    let m = 0
    for (let i = Math.floor(a); i < Math.ceil(b); i++) m += (counts[i] ?? 0) * (Math.min(b, i + 1) - Math.max(a, i))
    const expected = total / w
    const ratio = m / expected
    const level = clamp(Math.round((ratio / 2) * 8), m > 0 ? 1 : 0, 8)
    out.push({ ch: LEVELS[level] ?? '█', color: Math.abs(ratio - 1) >= 0.5 ? C.warn : C.accent })
  }
  return cellsToSegs(out)
}

/** Rolling coverage as blocks over the last `width` points, each colored by its gap to `nominal`. */
export function coverageSegs(rows: readonly RollingCoverage[], key: 'cov90' | 'cov50', nominal: number, width: number): Seg[] {
  const vals = rows.map(r => r[key]).filter(fin).slice(-Math.max(1, Math.floor(width)))
  if (vals.length === 0) return []
  const lo = Math.min(...vals, nominal)
  const hi = Math.max(...vals, nominal)
  const span = hi - lo || 1
  return cellsToSegs(vals.map(v => ({ ch: LEVELS[clamp(Math.round(((v - lo) / span) * 7) + 1, 1, 8)] ?? '█', color: coverageColor(v, nominal) })))
}

/**
 * The last `n` realized returns against their forecast band: a block for where each landed inside
 * p05..p95 (bottom to top), `▼` below the band and `▲` above it. Percent change, as `mt` prints it.
 */
export function bandStrip(rows: readonly RealizedBand[], n = 36): { segs: Seg[]; inside: number; total: number } {
  const last = rows.slice(-Math.max(1, Math.floor(n))).filter(r => fin(r.p05) && fin(r.p95) && fin(r.realized))
  let inside = 0
  const cells: Cell[] = last.map(r => {
    const [p05, p95, x] = [r.p05 as number, r.p95 as number, r.realized as number]
    if (x < p05) return { ch: '▼', color: C.warn }
    if (x > p95) return { ch: '▲', color: C.warn }
    inside += 1
    const f = p95 > p05 ? (x - p05) / (p95 - p05) : 0.5
    return { ch: LEVELS[clamp(Math.round(f * 7) + 1, 1, 8)] ?? '█', color: C.accent }
  })

  return { segs: cellsToSegs(cells), inside, total: last.length }
}

/** `34/36 inside p05-p95 (94%)` for the band strip. */
export const bandSummary = (b: { inside: number; total: number }): string =>
  b.total === 0 ? 'no realized rows' : `${b.inside}/${b.total} inside p05-p95 (${fmtNum((b.inside / b.total) * 100, 0)}%)`

