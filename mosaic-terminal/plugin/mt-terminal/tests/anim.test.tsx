import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { decode, headerText, TITLE } from '../hooks/glyph.js'
import { ARMS, BAND, CAL, FORECAST, MACRO, S1, WATCH } from './fixtures.js'

const BAND_UI = { plugin: 'mt-terminal', component: 'AbovePrompt' } as const
const PANE_UI = {
  plugin: 'mt-terminal',
  component: 'Pane',
  requestId: 'terminal',
  props: { title: 'Terminal', isFocused: false, bodyColumns: 90, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const
const BAND_PROPS = { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 6, bodyColumns: 100, scroll: { offset: 0, bodyRows: 5 }, view: {} } as const
const RAIN = /^(?=.*[!@#$%^&*()_+=<>?/\\|{}[\]~])[ !@#$%^&*()_+=<>?/\\|{}[\]~]+$/

const ok = (data: unknown) => JSON.stringify(data)
const OUT: Record<string, string> = {
  's1 --json': ok(S1),
  'q SPY QQQ VIX --json': ok(BAND),
  'watch --json': ok(WATCH),
  'macro --json': ok(MACRO),
  'cal --days 7 --json': ok(CAL),
  'arms --json': ok(ARMS),
  'forecast QQQ --json': ok(FORECAST),
}

function engine(on: On, isShown: boolean) {
  const clock = mock.clock(on, { now: 1_800_000_000_000 })
  let paneCalls = 0
  on('process.run', (_, e) => {
    const out = OUT[e.argv.slice(1).join(' ')]

    return { value: { exitCode: out === undefined ? 2 : 0, stdout: out ?? '', stderr: out === undefined ? 'invalid choice' : '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('command.register', () => ({ value: { command: 'x' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.panes', () => {
    paneCalls += 1

    return { value: [{ id: 'terminal', title: 'Terminal', isShown, isFocused: true, isPlaced: true }] }
  })
  on('theme.set', () => ({ value: { isDrawn: false, reason: 'terminal' } }))
  on('ui.log', () => ({ value: undefined }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  return { clock, panes: () => paneCalls }
}

const typed = (command: string, isColorless = false) => ({
  command,
  args: '',
  origin: { kind: 'composer' } as const,
  presentation: { isFullscreen: false, columns: 100, ...(isColorless ? { isColorless: true as const } : {}) },
})

const header = async (ui: { find: (q: { type: 'Text'; text: RegExp }) => Promise<{ text?: string } | undefined> }) =>
  (await ui.find({ type: 'Text', text: /S1 as of 2026-12-03/ }))?.text ?? ''

test('the header decodes in step with the clock, then holds the title; the data never moves', async ($, on) => {
  const { clock } = engine(on, true)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt'))
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })

  const s1 = /S1 IN {2}QQQ 672.16 {2}exit -12.0% {2}next 12-31/
  expect((await header(ui)).startsWith(decode(TITLE, 0, 7))).toBe(true)
  expect((await header(ui)).startsWith(TITLE)).toBe(false)
  expect(await ui.find({ type: 'Text', text: s1 })).toBeDefined()
  const numbers = async () =>
    JSON.stringify(await ui.findAll({ type: 'Text', text: /672\.16|24\.3% ann|cov90 88%|\+22bp|Employment Situation/ }))
  const before = await numbers()
  expect(before.length).toBeGreaterThan(50)

  // Two ticks a second: frame n is decode(TITLE, n).
  for (let frame = 1; frame <= 13; frame++) {
    await clock.advance(500)
    expect((await header(ui)).startsWith(headerText(TITLE, frame, 7))).toBe(true)
    // Numbers, tickers and bars are the same on every frame.
    expect(await numbers()).toBe(before)
  }
  expect((await header(ui)).startsWith(TITLE)).toBe(true)
  await clock.advance(500 * 20)
  expect((await header(ui)).startsWith(TITLE)).toBe(true)
  // The data rows are byte-for-byte what they were before the animation ran.
  expect(await numbers()).toBe(before)
  await ui.unmount()
})

test('the band draws a glyph rain row and it moves; the quote row under it does not', async ($, on) => {
  const { clock } = engine(on, true)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })

  const rain = async () => (await band.find({ type: 'Text', text: RAIN }))?.text
  const first = await rain()
  expect(first).toBeDefined()
  expect(await band.find({ type: 'Text', text: /SPY \+0.04% {2}QQQ \+0.89% {2}VIX \+8.61%/ })).toBeDefined()
  await clock.advance(500)
  const second = await rain()
  expect(second).toBeDefined()
  expect(second).not.toBe(first)
  expect(await band.find({ type: 'Text', text: /SPY \+0.04% {2}QQQ \+0.89% {2}VIX \+8.61%/ })).toBeDefined()
  await band.unmount()
})

test('animation off: no timer, no rain, the plain title, nothing moves', { options: { animation: false } }, async ($, on) => {
  const { clock, panes } = engine(on, true)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt'))
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })

  expect((await header(ui)).startsWith(TITLE)).toBe(true)
  expect(await band.find({ type: 'Text', text: RAIN })).toBeUndefined()
  const drawn = JSON.stringify(await ui.drawn())
  await clock.advance(500 * 40)
  expect(JSON.stringify(await ui.drawn())).toBe(drawn)
  expect(panes()).toBe(0)
  expect(await band.find({ type: 'Text', text: RAIN })).toBeUndefined()
  await ui.unmount()
  await band.unmount()
})

test('a surface with no color draws no animation either', async ($, on) => {
  const { clock, panes } = engine(on, true)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt', true))
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })

  expect((await header(ui)).startsWith(TITLE)).toBe(true)
  expect(await band.find({ type: 'Text', text: RAIN })).toBeUndefined()
  const calls = panes()
  await clock.advance(500 * 40)
  expect(panes()).toBe(calls)
  expect((await header(ui)).startsWith(TITLE)).toBe(true)
  await ui.unmount()
  await band.unmount()
})

test('the clock slows to a quarter while the pane is not shown', async ($, on) => {
  const { clock } = engine(on, false)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  // Eight ticks with the pane hidden are two frames, so the decode has barely begun.
  await clock.advance(500 * 8)
  expect((await header(ui)).startsWith(headerText(TITLE, 2, 7))).toBe(true)
  await ui.unmount()
})
