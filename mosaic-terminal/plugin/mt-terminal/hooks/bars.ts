// Unicode bars, gauges and sparklines. Pure functions of numbers: no I/O, no clock, no
// randomness. A bar never animates; it is drawn from the data and nothing else.
import { C, type Seg } from './core.js'

/** One drawn cell: a character and its color. */
export type Cell = { ch: string; color?: string }

const EIGHTHS = ['', '▏', '▎', '▍', '▌', '▋', '▊', '▉'] as const
const SPARK = '▁▂▃▄▅▆▇█'
const clamp = (n: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, n))
const wid = (w: number): number => (Number.isFinite(w) ? Math.max(0, Math.floor(w)) : 0)
const ok = (n: number | null | undefined): n is number => typeof n === 'number' && Number.isFinite(n)

/** Merge neighbouring cells of one color into segments. */
export function cellsToSegs(cells: readonly Cell[]): Seg[] {
  const out: Seg[] = []
  for (const c of cells) {
    const last = out[out.length - 1]
    if (last !== undefined && last.color === c.color) last.text += c.ch
    else out.push(c.color === undefined ? { text: c.ch } : { text: c.ch, color: c.color })
  }
  return out
}

export const cellsText = (cells: readonly Cell[]): string => cells.map(c => c.ch).join('')

/** Left-to-right fill with eighth-block resolution: `bar(0.55, 10)` -> `█████▌░░░░`. Always `width` cells. */
export function bar(frac: number, width: number): string {
  const w = wid(width)
  if (w === 0) return ''
  if (!ok(frac)) return '░'.repeat(w)
  const eighths = Math.round(clamp(frac, 0, 1) * w * 8)
  const full = Math.floor(eighths / 8)
  const rem = eighths % 8
  return '█'.repeat(full) + EIGHTHS[rem] + '░'.repeat(w - full - (rem > 0 ? 1 : 0))
}

/** The same fill in shade blocks: ▓ filled, ▒ or ░ at the edge cell, ░ track. */
export function shadeBar(frac: number, width: number): string {
  const w = wid(width)
  if (w === 0) return ''
  if (!ok(frac)) return '░'.repeat(w)
  const eighths = Math.round(clamp(frac, 0, 1) * w * 8)
  const full = Math.floor(eighths / 8)
  const rem = eighths % 8
  const edge = rem >= 6 ? '▓' : rem >= 3 ? '▒' : rem > 0 ? '░' : ''
  return '▓'.repeat(full) + edge + '░'.repeat(w - full - (rem > 0 ? 1 : 0))
}

/**
 * Diverging bar centered on 0: green grows right, red grows left, `│` is zero.
 * Half-cell resolution (`▌` right, `▐` left). A value beyond `maxAbs` is clipped and
 * its outer cell becomes `»` or `«` so a clipped bar never reads as an exact one.
 */
export function divBarSegs(pct: number | null | undefined, maxAbs: number, width: number): Seg[] {
  const w = wid(width)
  if (w === 0) return []
  if (w < 3) return [{ text: '│'.padEnd(w, '░'), color: C.border }]
  const half = Math.floor((w - 1) / 2)
  const rightCells = w - 1 - half
  const valid = ok(pct) && ok(maxAbs) && maxAbs > 0
  const frac = valid ? clamp(Math.abs(pct as number) / maxAbs, 0, 1) : 0
  const isNeg = valid && (pct as number) < 0
  const isPos = valid && (pct as number) > 0
  const isClipped = valid && Math.abs(pct as number) > maxAbs
  const side = (cells: number, active: boolean, partial: string, clip: string) => {
    const units = active ? Math.round(frac * cells * 2) : 0
    const full = Math.floor(units / 2)
    const hasHalf = units % 2 === 1
    const track = cells - full - (hasHalf ? 1 : 0)
    return { full, hasHalf, track, partial, clip }
  }
  const segs: Seg[] = []
  const L = side(half, isNeg, '▐', '«')
  const R = side(rightCells, isPos, '▌', '»')
  const trackColor = C.border
  if (L.track > 0) segs.push({ text: '░'.repeat(L.track), color: trackColor })
  if (L.hasHalf) segs.push({ text: L.partial, color: C.down })
  if (L.full > 0) segs.push({ text: '█'.repeat(L.full), color: C.down })
  segs.push({ text: '│', color: C.muted })
  if (R.full > 0) segs.push({ text: '█'.repeat(R.full), color: C.up })
  if (R.hasHalf) segs.push({ text: R.partial, color: C.up })
  if (R.track > 0) segs.push({ text: '░'.repeat(R.track), color: trackColor })
  if (isClipped) {
    // Replace the outermost cell with the clip marker.
    if (isNeg) {
      const first = segs[0]
      if (first !== undefined) {
        const rest = Array.from(first.text).slice(1).join('')
        segs.splice(0, 1, { text: '«', color: C.warn }, ...(rest === '' ? [] : [{ ...first, text: rest }]))
      }
    } else {
      const lastIdx = segs.length - 1
      const last = segs[lastIdx]
      if (last !== undefined) {
        const cs = Array.from(last.text)
        const rest = cs.slice(0, -1).join('')
        segs.splice(lastIdx, 1, ...(rest === '' ? [] : [{ ...last, text: rest }]), { text: '»', color: C.warn })
      }
    }
  }
  return segs
}

export const divBar = (pct: number | null | undefined, maxAbs: number, width: number): string =>
  divBarSegs(pct, maxAbs, width).map(s => s.text).join('')

// ---------- range bars ----------
export type RangeMarker = { at: number; ch: string; color?: string }
export type RangeBand = { from: number; to: number; ch: string; color?: string }

/**
 * A scale from `lo` to `hi` across `width` cells: a `─` track, bands drawn over it in order,
 * then markers over those. A marker outside the scale is pinned to the edge as `‹` or `›`.
 */
export function rangeCells(lo: number, hi: number, width: number, bands: readonly RangeBand[], markers: readonly RangeMarker[]): Cell[] {
  const w = wid(width)
  if (w === 0 || !ok(lo) || !ok(hi) || !(hi > lo)) return []
  const span = hi - lo
  const cells: Cell[] = []
  for (let i = 0; i < w; i++) {
    const v = lo + ((i + 0.5) / w) * span
    let cell: Cell = { ch: '─', color: C.border }
    for (const b of bands) {
      if (ok(b.from) && ok(b.to) && v >= b.from && v <= b.to) cell = b.color === undefined ? { ch: b.ch } : { ch: b.ch, color: b.color }
    }
    cells.push(cell)
  }
  for (const m of markers) {
    if (!ok(m.at)) continue
    const idx = m.at < lo ? 0 : m.at > hi ? w - 1 : clamp(Math.floor(((m.at - lo) / span) * w), 0, w - 1)
    const ch = m.at < lo ? '‹' : m.at > hi ? '›' : m.ch
    cells[idx] = m.color === undefined ? { ch } : { ch, color: m.color }
  }
  return cells
}

/** Position of `value` between `lo` and `hi` (a 52-week range), extra markers drawn first. */
export function rangeBarCells(value: number | null | undefined, lo: number | null | undefined, hi: number | null | undefined, markers: readonly RangeMarker[], width: number): Cell[] {
  if (!ok(value) || !ok(lo) || !ok(hi)) return Array.from({ length: wid(width) }, () => ({ ch: '·', color: C.faint }))
  return rangeCells(lo, hi, width, [], [...markers, { at: value, ch: '●', color: C.bright }])
}

export const rangeBar = (value: number | null | undefined, lo: number | null | undefined, hi: number | null | undefined, markers: readonly RangeMarker[], width: number): string =>
  cellsText(rangeBarCells(value, lo, hi, markers, width))

type Quantiles = { p05: number | null; p25: number | null; p50: number | null; p75: number | null; p95: number | null }

/**
 * The forecast fan on the p05..p95 scale: `▒` the 90% range, `█` the p25-p75 core,
 * `┃` the median, `◆` the current price (0% change). Empty when the quantiles are unusable.
 */
export function fanCells(q: Quantiles, width: number, origin = 0): Cell[] {
  const { p05, p25, p50, p75, p95 } = q
  if (!ok(p05) || !ok(p25) || !ok(p50) || !ok(p75) || !ok(p95)) return []
  if (!(p05 <= p25 && p25 <= p50 && p50 <= p75 && p75 <= p95 && p95 > p05)) return []
  return rangeCells(
    p05,
    p95,
    width,
    [
      { from: p05, to: p95, ch: '▒', color: C.deep },
      { from: p25, to: p75, ch: '█', color: C.bright },
    ],
    [
      { at: p50, ch: '┃', color: C.text },
      { at: origin, ch: '◆', color: C.warn },
    ],
  )
}

export const fanBar = (q: Quantiles, width: number, origin = 0): string => cellsText(fanCells(q, width, origin))

// ---------- gauges ----------
/** A 0..100 gauge (a percentile, a probability): the fill is the value. */
export function gauge(pct0to100: number | null | undefined, width: number): string {
  return bar(ok(pct0to100) ? pct0to100 / 100 : Number.NaN, width)
}

/** Colored gauge: a percentile in the top or bottom decile is drawn in the hot shade. */
export function gaugeSegs(pct0to100: number | null | undefined, width: number): Seg[] {
  const text = gauge(pct0to100, width)
  if (text === '') return []
  const isExtreme = ok(pct0to100) && (pct0to100 >= 90 || pct0to100 <= 10)

  return [{ text, color: !ok(pct0to100) ? C.faint : isExtreme ? C.hot : C.accent }]
}

export type ExitLevels = { price: number | null; exitLine: number | null; reentryLine: number | null; hi12: number | null }

/**
 * S1 on one scale: `X` exit line, `R` re-entry line, `H` 12-month high, `●` the price,
 * `▒` the stretch between the exit line and the price. Scale = the four values +-2%.
 */
export function exitGaugeCells(l: ExitLevels, width: number): Cell[] {
  const { price, exitLine, reentryLine, hi12 } = l
  if (!ok(price) || !ok(exitLine) || !ok(reentryLine) || !ok(hi12)) return []
  const vals = [price, exitLine, reentryLine, hi12]
  const lo0 = Math.min(...vals)
  const hi0 = Math.max(...vals)
  const pad = (hi0 - lo0) * 0.02
  if (!(hi0 > lo0)) return []
  const lo = lo0 - pad
  const hi = hi0 + pad
  const from = Math.min(price, exitLine)
  const to = Math.max(price, exitLine)

  return rangeCells(
    lo,
    hi,
    width,
    [{ from, to, ch: '▒', color: C.deep }],
    [
      { at: hi12, ch: 'H', color: C.bright },
      { at: reentryLine, ch: 'R', color: C.warn },
      { at: exitLine, ch: 'X', color: C.down },
      { at: price, ch: '●', color: C.text },
    ],
  )
}

export const exitGauge = (l: ExitLevels, width: number): string => cellsText(exitGaugeCells(l, width))

/** A net buy/sell bar: share of (buy - sell) over (buy + sell), drawn as a diverging bar. */
export function flowBarSegs(buy: number | null | undefined, sell: number | null | undefined, width: number): Seg[] {
  if (!ok(buy) || !ok(sell) || buy + sell <= 0) return divBarSegs(null, 100, width)
  return divBarSegs(((buy - sell) / (buy + sell)) * 100, 100, width)
}

/** `▁▂▃▅█` from the values; a flat series is `▄▄▄`; an unknown value is `·`. */
export function spark(values: ReadonlyArray<number | null | undefined>): string {
  const nums = values.filter(ok)
  if (nums.length === 0) return values.map(() => '·').join('')
  const lo = Math.min(...nums)
  const hi = Math.max(...nums)
  return values
    .map(v => {
      if (!ok(v)) return '·'
      if (hi === lo) return '▄'
      return SPARK[clamp(Math.round(((v - lo) / (hi - lo)) * 7), 0, 7)] ?? '▄'
    })
    .join('')
}

/**
 * Factor z-scores as one block per factor, height = |z| (full block at `maxAbs`), green for
 * positive, red for negative, `·` for an unknown or zero z. Each block is `cell` wide.
 */
export function zStripSegs(zs: ReadonlyArray<number | null | undefined>, maxAbs = 2.5, cell = 2): Seg[] {
  const out: Seg[] = []
  for (const z of zs) {
    if (!ok(z) || z === 0 || !(maxAbs > 0)) {
      out.push({ text: '·'.repeat(cell), color: C.faint })
      continue
    }
    const level = clamp(Math.round((Math.abs(z) / maxAbs) * 7), 0, 7)
    out.push({ text: (SPARK[level] ?? '▁').repeat(cell), color: z > 0 ? C.up : C.down })
  }
  return out
}

/** The same segments drawn dim: every color becomes the faint shade. Text is unchanged. */
export const dimSegs = (segs: readonly Seg[]): Seg[] => segs.map(s => ({ ...s, color: C.faint }))

export const dimCells = (cells: readonly Cell[]): Cell[] => cells.map(c => ({ ...c, color: C.faint }))
