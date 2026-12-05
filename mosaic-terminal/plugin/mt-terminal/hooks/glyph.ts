// The only moving marks, the two Claude Code's own UI uses: the spinner `·✢✳✶✻✽` and the
// shimmer, a bright band sweeping across text with smooth truecolor steps. Every function is
// pure in (text, frame). Nothing here ever touches a number, a ticker, a date or a bar; the
// characters of a shimmered text are always exactly the text, only its colors move.
import { C, type Seg } from './core.js'

export const TITLE = 'MOSAIC TERMINAL'

const chars = (s: string): string[] => Array.from(s)

export const SPINNER = ['·', '✢', '✳', '✶', '✻', '✽'] as const
const BOUNCE = [0, 1, 2, 3, 4, 5, 4, 3, 2, 1] as const

/** `·✢✳✶✻✽✻✶✳✢` by frame: a loading mark. A pure function of the frame. */
export const spinnerGlyph = (frame: number): string => SPINNER[BOUNCE[((Math.floor(frame) % 10) + 10) % 10] ?? 0] ?? '·'

const channel = (hex: string, at: number): number => Number.parseInt(hex.replace('#', '').slice(at, at + 2), 16)

/** Linear mix of two `#rrggbb` colors; `f` 0 is `a`, 1 is `b`. Smooth truecolor steps. */
export function lerpHex(a: string, b: string, f: number): string {
  const k = Math.min(1, Math.max(0, f))
  const mixc = (at: number) => Math.round(channel(a, at) + (channel(b, at) - channel(a, at)) * k)
  return `#${[0, 2, 4].map(at => mixc(at).toString(16).padStart(2, '0')).join('')}`
}

const HALF_WIDTH = 3.5
/** Cells the band travels per frame: a pass on arrival, and a slower loop while loading. */
export const PASS_SPEED = 2
export const LOOP_SPEED = 0.5
const MARGIN = 7

/** Frames one pass of the band takes to cross `n` characters, off the end. */
export const passFrames = (n: number, speed = PASS_SPEED): number => Math.ceil((n + 2 * MARGIN) / speed)

/** The shimmer color of character `i` of `n` at `frame`: `base`, with a bright band sweeping left to right. */
export function shimmerColor(i: number, frame: number, n: number, base: string = C.bright, hi = '#ffffff', speed = PASS_SPEED): string {
  const span = n + 2 * MARGIN
  const pos = ((Math.floor(frame) * speed) % span) - MARGIN
  const w = Math.max(0, 1 - Math.abs(i - pos) / HALF_WIDTH)
  return lerpHex(base, hi, w * w * (3 - 2 * w))
}

/**
 * `text` with a bright band sweeping across it. `isActive` false draws it at rest in `base`.
 * Frame 0 is the band just off the left edge; a caller that wants a single pass stops being
 * active after `passFrames(n)` frames, a caller that wants a loop keeps counting.
 */
export function shimmerSegs(text: string, frame: number, isActive: boolean, base: string = C.bright, hi = '#ffffff', bold = true, speed = PASS_SPEED): Seg[] {
  const cs = chars(text)
  if (!isActive) return [{ text, color: base, bold }]
  return cs.map((c, i) => ({ text: c, color: shimmerColor(i, frame, cs.length, base, hi, speed), bold }))
}

/** What a section title shows: a spinner while its data is on the way, a shimmer over its text. */
export type RuleMark = {
  isPending?: boolean
  /** The shimmer phase in frames (0 is the band at the left edge); absent is no shimmer. */
  sweep?: { frame: number; speed: number }
}

/** `✻ LABEL ──────────` as segments of exactly `width` cells (or the label alone when too narrow). */
export function ruleSegs(label: string, width: number, frame: number, isAnimated: boolean, mark: RuleMark = {}): Seg[] {
  const w = Math.max(0, Math.floor(width))
  const spin: Seg[] = mark.isPending === true ? [{ text: isAnimated ? spinnerGlyph(frame) : '…', color: C.orchid, bold: true }, { text: ' ' }] : []
  const n = chars(label).length
  const fill = w - spin.length - n - 1
  if (fill < 2) return [{ text: chars(label).slice(0, w).join(''), color: C.bright, bold: true }]
  const sweep = isAnimated ? mark.sweep : undefined
  const title: Seg[] = shimmerSegs(label, sweep?.frame ?? 0, sweep !== undefined, C.bright, '#ffffff', true, sweep?.speed ?? PASS_SPEED)

  return [...spin, ...title, { text: ' ' }, { text: '─'.repeat(fill), color: C.border }]
}
