// Palette and the one rounding rule. No imports: everything else builds on this.

// ---------- palette (Soren: purple and blackish dark gray) ----------
export const C = {
  bg: '#131318',
  surface: '#1c1c24',
  raised: '#25252f',
  border: '#34344a',
  text: '#e8e8f0',
  muted: '#8e8ea3',
  faint: '#62627a',
  accent: '#8b5cf6',
  bright: '#a78bfa',
  deep: '#6d28d9',
  orchid: '#c084fc',
  pink: '#f0abfc',
  hot: '#e879f9',
  up: '#4ade80',
  down: '#f87171',
  warn: '#fbbf24',
} as const

/** A run of text with an optional color; a line is a list of these. */
export type Seg = { text: string; color?: string; bold?: boolean }

/** toFixed that rounds half away from zero on the decimal value (11.95 -> 12.0, not 11.9). */
export function fix(n: number, d: number): string {
  const k = 10 ** d
  const r = (Math.sign(n) * Math.round(Math.abs(n) * k + 1e-9)) / k
  return (Object.is(r, -0) ? 0 : r).toFixed(d)
}
