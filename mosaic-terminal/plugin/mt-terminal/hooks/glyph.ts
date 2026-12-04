// The decorative glyph style: `!@#$%^&*()_+=<>?/\|{}[]~` in shifting purple, violet and pink.
// Every function here is pure in (text, frame, seed). The decode header resolves to its
// target text and holds; the glitch, the divider ornaments and the rain are decoration only.
// Nothing here ever touches a number, a ticker, a date or a bar.
import { C, type Seg } from './core.js'

export const GLYPHS = '!@#$%^&*()_+=<>?/\\|{}[]~'
export const TITLE = 'MOSAIC TERMINAL'

/** Shades the glyphs cycle through: purple, violet, orchid, pink. */
export const SHADES = ['#c084fc', '#a78bfa', '#8b5cf6', '#6d28d9', '#d946ef', '#e879f9', '#f0abfc', '#f472b6', '#818cf8', '#7c3aed'] as const

/** Shades the resolved title letters shimmer through. */
const TITLE_SHADES = [C.bright, C.orchid, C.pink, C.orchid, C.bright, '#ffffff', C.bright, C.accent] as const

const chars = (s: string): string[] => Array.from(s)
const isSpace = (c: string): boolean => c === ' '

/** Deterministic 32-bit mix of three integers (no Math.random, no clock). */
export function mix(a: number, b: number, c: number): number {
  let h = (Math.imul(a | 0, 0x9e3779b1) ^ Math.imul(b | 0, 0x85ebca6b) ^ Math.imul(c | 0, 0xc2b2ae35)) >>> 0
  h = Math.imul(h ^ (h >>> 16), 0x7feb352d) >>> 0
  h = Math.imul(h ^ (h >>> 15), 0x846ca68b) >>> 0
  return (h ^ (h >>> 16)) >>> 0
}

export const glyphAt = (seed: number, frame: number, i: number): string =>
  GLYPHS.charAt(mix(seed, frame, i) % GLYPHS.length)

export const shadeAt = (seed: number, frame: number, i: number): string =>
  SHADES[mix(seed + 101, frame, i) % SHADES.length] ?? C.accent

/** The frame at which character `i` of the target stops being a glyph. */
export const resolveFrame = (i: number): number => 3 + Math.floor(i * 0.7)

/** Frames until every character is resolved; the text equals the target from this frame on. */
export function decodeFrames(target: string): number {
  let last = 0
  chars(target).forEach((c, i) => {
    if (!isSpace(c)) last = Math.max(last, resolveFrame(i))
  })
  return last + 1
}

/** Glyphs resolving left to right into `target`. Spaces and length never change. */
export function decode(target: string, frame: number, seed = 1): string {
  const f = Math.max(0, Math.floor(frame))
  return chars(target)
    .map((c, i) => (isSpace(c) || f >= resolveFrame(i) ? c : glyphAt(seed, f, i)))
    .join('')
}

const HOLD = 12
const PERIOD = 24

/** True on the (rare) held frames where the title flickers. Never before `HOLD` frames of rest. */
export function isGlitchFrame(target: string, frame: number, seed = 1): boolean {
  const t = Math.floor(frame) - decodeFrames(target)
  if (t < HOLD) return false
  const block = Math.floor(t / PERIOD)
  if (mix(seed, block, 7) % 3 !== 0) return false
  const offset = mix(seed, block, 11) % (PERIOD - 1)
  const at = t % PERIOD
  return at === offset || at === offset + 1
}

/** Held text with an occasional one- or two-character glitch; equal to `target` on every other frame. */
export function glitch(target: string, frame: number, seed = 1): string {
  if (!isGlitchFrame(target, frame, seed)) return target
  const cs = chars(target)
  const idx = cs.map((c, i) => (isSpace(c) ? -1 : i)).filter(i => i >= 0)
  if (idx.length === 0) return target
  const count = 1 + (mix(seed, Math.floor(frame), 13) % 2)
  for (let k = 0; k < count; k++) {
    const at = idx[mix(seed, Math.floor(frame), 17 + k) % idx.length] ?? 0
    cs[at] = glyphAt(seed, Math.floor(frame), at + 31)
  }
  return cs.join('')
}

/** The animated header text: decode, then hold with rare glitches. Same length as `target` always. */
export function headerText(target: string, frame: number, seed = 1): string {
  const final = decodeFrames(target)
  return frame < final ? decode(target, frame, seed) : glitch(target, frame, seed)
}

/** The header as colored segments: unresolved glyphs and glitches in shifting shades, letters shimmering. */
export function headerSegs(target: string, frame: number, seed = 1): Seg[] {
  const text = chars(headerText(target, frame, seed))
  const want = chars(target)
  const f = Math.max(0, Math.floor(frame))
  return text.map((c, i) => {
    const isGlyph = c !== want[i]
    const color = isGlyph
      ? shadeAt(seed, f, i)
      : (TITLE_SHADES[(((Math.floor(i / 2) - Math.floor(f / 2)) % TITLE_SHADES.length) + TITLE_SHADES.length) % TITLE_SHADES.length] ?? C.bright)
    return { text: c, color, bold: true }
  })
}

/** The header at rest: the decoded title with its first shimmer colors. What animation off draws. */
export const restingHeaderSegs = (target: string, seed = 1): Seg[] => headerSegs(target, decodeFrames(target), seed)

/** A run of `n` glyphs, each in its own shifting shade. */
export function ornament(n: number, frame: number, seed = 1): Seg[] {
  const f = Math.max(0, Math.floor(frame))
  return Array.from({ length: Math.max(0, Math.floor(n)) }, (_, i) => ({
    text: glyphAt(seed, f, i + 64),
    color: shadeAt(seed, f, i + 64),
  }))
}

/**
 * A section divider `<ornament> LABEL ───────── <ornament>`, `width` cells wide. The label is
 * plain text from the caller. `isAnimated` false draws a fixed `▓▒░` ornament.
 */
export function ruleSegs(label: string, width: number, frame: number, seed: number, isAnimated: boolean): Seg[] {
  const w = Math.max(0, Math.floor(width))
  const orn = (n: number, off: number): Seg[] => (isAnimated ? ornament(n, frame + off, seed) : [{ text: '▓▒░'.slice(0, n).padEnd(n, '░'), color: C.accent }])
  const head = 3
  const tail = 3
  const text = ` ${label} `
  const fill = w - head - tail - chars(text).length
  if (fill < 2) return [{ text: chars(label).slice(0, w).join(''), color: C.bright, bold: true }]

  return [...orn(head, 0), { text, color: C.bright, bold: true }, { text: '─'.repeat(fill), color: C.border }, ...orn(tail, 5)]
}

/**
 * One row of glyph rain: sparse columns, each a short falling-fade streak (head pink, then
 * violet, then deep), spaces between. Same width as asked, always.
 */
export function rainSegs(width: number, frame: number, seed = 1): Seg[] {
  const w = Math.max(0, Math.floor(width))
  const f = Math.max(0, Math.floor(frame))
  const fade = [C.pink, C.hot, C.accent, C.deep] as const
  const out: Seg[] = []
  for (let i = 0; i < w; i++) {
    const isActive = mix(seed, i, 5) % 3 === 0
    const phase = mix(seed, i, 3) % 10
    const t = (f + phase) % 10
    const last = out[out.length - 1]
    const cell: Seg = isActive && t < fade.length ? { text: glyphAt(seed, f - t, i), color: fade[t] ?? C.deep } : { text: ' ' }
    if (last !== undefined && last.color === cell.color && cell.color === undefined) last.text += cell.text
    else out.push(cell)
  }
  return out
}
