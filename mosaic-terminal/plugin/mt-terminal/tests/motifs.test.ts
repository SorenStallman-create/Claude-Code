import { expect, test } from 'claude-code/testing'

import { decodeFrames, lerpHex, ruleSegs, scrambleRow, shimmerColor, shimmerSegs, SPINNER, spinnerGlyph, TITLE } from '../hooks/glyph.js'

const text = (segs: ReadonlyArray<{ text: string }>): string => segs.map(s => s.text).join('')
const SPECIALS = /^[!@#$%^&*()_+=<>?/\\|{}[\]~]+$/

test('the spinner cycles through the six marks and back, a pure function of the frame', () => {
  expect(SPINNER.join('')).toBe('·✢✳✶✻✽')
  expect([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(spinnerGlyph).join('')).toBe('·✢✳✶✻✽✻✶✳✢·')
  expect(spinnerGlyph(3.7)).toBe(spinnerGlyph(3))
  expect(spinnerGlyph(-1)).toBe('✢')
  expect(spinnerGlyph(1_000_000)).toBe(spinnerGlyph(0))
})

test('lerpHex mixes in truecolor and clamps', () => {
  expect(lerpHex('#000000', '#ffffff', 0.5)).toBe('#808080')
  expect(lerpHex('#8b5cf6', '#ffffff', 0)).toBe('#8b5cf6')
  expect(lerpHex('#8b5cf6', '#ffffff', 1)).toBe('#ffffff')
  expect(lerpHex('#000000', '#ffffff', 2)).toBe('#ffffff')
  expect(lerpHex('#000000', '#ffffff', -1)).toBe('#000000')
})

test('the shimmer is a bright band sweeping left to right; the text never changes', () => {
  const at = (frame: number) => shimmerSegs('MOSAIC', frame, true)
  for (const frame of [0, 3, 10, 17, 40, 1000]) expect(text(at(frame))).toBe('MOSAIC')
  // At rest (inactive) it is one segment in the base color.
  expect(shimmerSegs('MOSAIC', 10, false)).toEqual([{ text: 'MOSAIC', color: '#a78bfa', bold: true }])
  // The brightest cell moves right as the frame advances.
  const brightest = (frame: number) => {
    const colors = at(frame).map(s => s.color ?? '')
    return colors.indexOf([...colors].sort().reverse()[0] ?? '')
  }
  expect(brightest(8)).toBeLessThan(brightest(12))
  // Cells near the band are mixed toward white, cells away from it are the base color.
  const colors = at(10).map(s => s.color)
  expect(colors).toEqual(['#cab9fc', '#eee8fe', '#ffffff', '#eee8fe', '#cab9fc', '#ac91fa'])
  expect(at(0).every(s => s.color === '#a78bfa')).toBe(true)
  expect(shimmerColor(0, 0, 6)).toBe('#a78bfa')
  // Same input, same colors.
  expect(JSON.stringify(at(10))).toBe(JSON.stringify(at(10)))
})

test('scrambleRow is changing special characters in changing shades; same frame and seed, same row', () => {
  const a = scrambleRow(12, 3, 7)
  expect(text(a)).toBe('$%{*}+$%+<{^')
  expect(a.length).toBe(12)
  expect(SPECIALS.test(text(a))).toBe(true)
  expect(new Set(a.map(s => s.color)).size).toBeGreaterThan(3)
  expect(text(scrambleRow(12, 3, 7))).toBe(text(a))
  expect(text(scrambleRow(12, 4, 7))).not.toBe(text(a))
  expect(scrambleRow(0, 3, 7)).toEqual([])
})

test('section titles: a spinner while pending, a shimmer sweep, same width and same words', () => {
  const rule = (frame: number, isAnimated: boolean, mark = {}) => ruleSegs('CONE', 40, frame, 7, isAnimated, mark)
  for (const isAnimated of [true, false]) {
    for (const mark of [{}, { isPending: true }, { isShimmer: true }, { isPending: true, isShimmer: true }]) {
      expect(Array.from(text(rule(3, isAnimated, mark))).length).toBe(40)
      expect(text(rule(3, isAnimated, mark))).toContain('CONE')
    }
  }
  // Static (animation off): a still ornament and a plain mark; nothing moves with the frame.
  expect(text(rule(3, false, { isPending: true }))).toBe('▓▒░ … CONE ──────────────────────────▓▒░')
  expect(text(rule(99, false, { isPending: true }))).toBe(text(rule(3, false, { isPending: true })))
  expect(text(rule(3, false))).toBe('▓▒░ CONE ────────────────────────────▓▒░')
  // Animated and pending: the spinner mark in front of the title follows the frame.
  const spin = (frame: number) => text(rule(frame, true, { isPending: true })).slice(4, 5)
  expect([0, 1, 2, 3, 4, 5].map(spin).join('')).toBe('·✢✳✶✻✽')
  // The shimmer touches only the title's colors; with animation off it never runs.
  expect(JSON.stringify(rule(10, false, { isShimmer: true }))).toBe(JSON.stringify(rule(10, false)))
  const title = (frame: number) => rule(frame, true, { isShimmer: true }).filter(s => 'CONE'.includes(s.text) && s.text.length === 1).map(s => s.color)
  expect(title(10)).not.toEqual(title(14))
  expect(decodeFrames(TITLE)).toBe(13)
})
