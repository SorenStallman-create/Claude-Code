import { expect, test } from 'claude-code/testing'

import {
  GLYPHS,
  SHADES,
  TITLE,
  decode,
  decodeFrames,
  glitch,
  headerSegs,
  headerText,
  isGlitchFrame,
  ornament,
  rainSegs,
  restingHeaderSegs,
  ruleSegs,
} from '../hooks/glyph.js'

const text = (segs: ReadonlyArray<{ text: string }>): string => segs.map(s => s.text).join('')

test('decode is a pure function of text, frame and seed', () => {
  for (const frame of [0, 1, 5, 12]) {
    expect(decode(TITLE, frame, 7)).toBe(decode(TITLE, frame, 7))
    expect(headerText(TITLE, frame, 7)).toBe(headerText(TITLE, frame, 7))
  }
  expect(decode(TITLE, 0, 7)).not.toBe(decode(TITLE, 0, 8))
  expect(decode(TITLE, 0, 7)).toBe('~?&)!} *{?|[]|#')
  expect(decode(TITLE, 4, 7)).toBe('MOS>~@ {!@{<%&$')
  expect(decode(TITLE, 8, 7)).toBe('MOSAIC TE$#/#)+')
})

test('glyphs resolve left to right and the final frame is exactly the target', () => {
  const final = decodeFrames(TITLE)
  expect(final).toBe(13)
  expect(decode(TITLE, final, 7)).toBe(TITLE)
  expect(decode(TITLE, final + 500, 7)).toBe(TITLE)
  expect(headerText(TITLE, final, 7)).toBe(TITLE)
  // Resolution never goes backwards: a resolved character stays resolved.
  const want = Array.from(TITLE)
  let resolved = 0
  for (let f = 0; f <= final; f++) {
    const got = Array.from(decode(TITLE, f, 7))
    const n = got.filter((c, i) => c === want[i]).length
    expect(n).toBeGreaterThanOrEqual(resolved)
    resolved = n
    // Length and spaces never change, whatever the frame.
    expect(got.length).toBe(want.length)
    expect(got[6]).toBe(' ')
  }
  // Every scrambled cell is one of the special glyphs.
  for (const c of Array.from(decode(TITLE, 0, 7))) expect(c === ' ' || GLYPHS.includes(c)).toBe(true)
  // Negative frames are frame zero.
  expect(decode(TITLE, -5, 7)).toBe(decode(TITLE, 0, 7))
})

test('the held title glitches rarely, only after a rest, and every other frame is the target', () => {
  const final = decodeFrames(TITLE)
  for (let f = final; f < final + 12; f++) expect(headerText(TITLE, f, 7)).toBe(TITLE)
  const glitched: number[] = []
  for (let f = final; f < final + 400; f++) {
    const t = headerText(TITLE, f, 7)
    expect(Array.from(t).length).toBe(Array.from(TITLE).length)
    expect(isGlitchFrame(TITLE, f, 7)).toBe(t !== TITLE)
    if (t !== TITLE) glitched.push(f)
  }
  expect(glitched.length).toBeGreaterThan(0)
  expect(glitched.length).toBeLessThan(40)
  expect(glitched.slice(0, 2)).toEqual([139, 140])
  expect(glitch(TITLE, 139, 7)).toBe('MOSAIC TE&MINAL')
  expect(glitch(TITLE, 140, 7)).toBe('MO!AIC <ERMINAL')
  expect(glitch(TITLE, 141, 7)).toBe(TITLE)
  // A glitch changes one or two letters, never the spaces.
  const diff = Array.from(glitch(TITLE, 139, 7)).filter((c, i) => c !== Array.from(TITLE)[i]).length
  expect(diff === 1 || diff === 2).toBe(true)
})

test('header segments carry the same text and shifting purple, violet and pink shades', () => {
  for (const f of [0, 3, 9, 13, 20, 139]) expect(text(headerSegs(TITLE, f, 7))).toBe(headerText(TITLE, f, 7))
  expect(text(restingHeaderSegs(TITLE, 7))).toBe(TITLE)
  const colors = new Set(headerSegs(TITLE, 2, 7).map(s => s.color))
  expect(colors.size).toBeGreaterThan(3)
  for (const c of headerSegs(TITLE, 0, 7)) expect(typeof c.color === 'string' && c.color.startsWith('#')).toBe(true)
  expect(SHADES.length).toBeGreaterThanOrEqual(8)
  // Colors move from frame to frame.
  expect(headerSegs(TITLE, 0, 7).map(s => s.color).join()).not.toBe(headerSegs(TITLE, 1, 7).map(s => s.color).join())
})

test('divider ornaments and rain are glyphs of the right size; static dividers hold still', () => {
  expect(Array.from(text(ornament(4, 3, 7))).length).toBe(4)
  for (const c of Array.from(text(ornament(30, 9, 7)))) expect(GLYPHS.includes(c)).toBe(true)
  const rule = ruleSegs('S1', 40, 3, 7, true)
  expect(Array.from(text(rule)).length).toBe(40)
  expect(text(rule).slice(3, 7)).toBe(' S1 ')
  expect(text(ruleSegs('S1', 40, 3, 7, false))).toBe('▓▒░ S1 ──────────────────────────────▓▒░')
  expect(text(ruleSegs('S1', 40, 99, 7, false))).toBe(text(ruleSegs('S1', 40, 3, 7, false)))
  expect(text(ruleSegs('S1', 5, 0, 7, true))).toBe('S1')
  const rain = rainSegs(30, 5, 7)
  expect(Array.from(text(rain)).length).toBe(30)
  for (const c of Array.from(text(rain))) expect(c === ' ' || GLYPHS.includes(c)).toBe(true)
  expect(text(rainSegs(30, 5, 7))).toBe(text(rain))
  expect(text(rainSegs(30, 6, 7))).not.toBe(text(rain))
  expect(rainSegs(0, 1, 7)).toEqual([])
})
