import { expect, test } from 'claude-code/testing'

import * as glyph from '../hooks/glyph.js'
import { LOOP_SPEED, lerpHex, passFrames, PASS_SPEED, ruleSegs, shimmerColor, shimmerSegs, SPINNER, spinnerGlyph, TITLE } from '../hooks/glyph.js'

const text = (segs: ReadonlyArray<{ text: string }>): string => segs.map(s => s.text).join('')

test('the only animated marks are the spinner and the shimmer: no scrambled-glyph, rain, glitch or ornament functions remain', () => {
  expect(Object.keys(glyph).sort()).toEqual(['LOOP_SPEED', 'PASS_SPEED', 'SPINNER', 'TITLE', 'lerpHex', 'passFrames', 'ruleSegs', 'shimmerColor', 'shimmerSegs', 'spinnerGlyph'])
  expect(TITLE).toBe('MOSAIC TERMINAL')
})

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
  const at = (frame: number, speed = 1) => shimmerSegs('MOSAIC', frame, true, '#a78bfa', '#ffffff', true, speed)
  for (const frame of [0, 3, 10, 17, 40, 1000]) expect(text(at(frame))).toBe('MOSAIC')
  expect(shimmerSegs('MOSAIC', 10, false)).toEqual([{ text: 'MOSAIC', color: '#a78bfa', bold: true }])
  // The brightest cell moves right as the frame advances.
  const brightest = (frame: number) => {
    const colors = at(frame).map(s => s.color ?? '')
    return colors.indexOf([...colors].sort().reverse()[0] ?? '')
  }
  expect(brightest(8)).toBeLessThan(brightest(12))
  // Cells near the band are mixed toward white by smooth steps, cells away from it are the base color.
  expect(at(9).map(s => s.color)).toEqual(['#cab9fc', '#eee8fe', '#ffffff', '#eee8fe', '#cab9fc', '#ac91fa'])
  expect(at(0).every(s => s.color === '#a78bfa')).toBe(true)
  expect(shimmerColor(0, 0, 6)).toBe('#a78bfa')
  // Same input, same colors; the loop is slower than the pass.
  expect(JSON.stringify(at(9))).toBe(JSON.stringify(at(9)))
  expect(LOOP_SPEED).toBeLessThan(PASS_SPEED)
  // One pass takes passFrames(n) frames: after that the band is off the text again.
  const done = passFrames(TITLE.length)
  expect(shimmerSegs(TITLE, done, true, '#a78bfa', '#ffffff', true, PASS_SPEED).every(s => s.color === '#a78bfa')).toBe(true)
  expect(shimmerSegs(TITLE, 0, true, '#a78bfa', '#ffffff', true, PASS_SPEED).every(s => s.color === '#a78bfa')).toBe(true)
  expect(shimmerSegs(TITLE, Math.floor(done / 2), true, '#a78bfa', '#ffffff', true, PASS_SPEED).some(s => s.color !== '#a78bfa')).toBe(true)
})

test('section titles: a spinner while pending, a shimmer sweep, calm rule, same width and same words', () => {
  const rule = (frame: number, isAnimated: boolean, mark = {}) => ruleSegs('CONE', 40, frame, isAnimated, mark)
  for (const isAnimated of [true, false]) {
    for (const mark of [{}, { isPending: true }, { sweep: { frame: 5, speed: 2 } }, { isPending: true, sweep: { frame: 5, speed: 0.5 } }]) {
      expect(Array.from(text(rule(3, isAnimated, mark))).length).toBe(40)
      expect(text(rule(3, isAnimated, mark))).toContain('CONE')
    }
  }
  // A plain rule: the title and a line. No ornament glyphs at all.
  expect(text(rule(3, true))).toBe(`CONE ${'─'.repeat(35)}`)
  expect(text(rule(99, false))).toBe(text(rule(3, true)))
  // Static (animation off): a still `…` for pending; nothing moves with the frame.
  expect(text(rule(3, false, { isPending: true }))).toBe(`… CONE ${'─'.repeat(33)}`)
  expect(text(rule(99, false, { isPending: true }))).toBe(text(rule(3, false, { isPending: true })))
  // Animated and pending: the spinner mark in front of the title follows the frame.
  const spin = (frame: number) => text(rule(frame, true, { isPending: true })).slice(0, 1)
  expect([0, 1, 2, 3, 4, 5].map(spin).join('')).toBe('·✢✳✶✻✽')
  // The shimmer touches only the title's colors, and never runs with animation off.
  const sweep = { sweep: { frame: 6, speed: 1 } }
  expect(JSON.stringify(rule(10, false, sweep))).toBe(JSON.stringify(rule(10, false)))
  const title = (frame: number) => ruleSegs('CONE', 40, 0, true, { sweep: { frame, speed: 1 } }).filter(s => s.text.length === 1 && 'CONE'.includes(s.text)).map(s => s.color)
  expect(title(5)).not.toEqual(title(9))
})
