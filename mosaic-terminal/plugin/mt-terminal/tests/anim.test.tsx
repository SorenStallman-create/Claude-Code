import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { passFrames, TITLE } from '../hooks/glyph.js'
import { ARMS, BAND, CAL, FORECAST, MACRO, S1, WATCH } from './fixtures.js'

const BAND_UI = { plugin: 'mt-terminal', component: 'AbovePrompt' } as const
const PANE_UI = {
  plugin: 'mt-terminal',
  component: 'Pane',
  requestId: 'terminal',
  props: { title: 'Terminal', isFocused: false, bodyColumns: 90, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const
const BAND_PROPS = { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 6, bodyColumns: 100, scroll: { offset: 0, bodyRows: 5 }, view: {} } as const
/** A row made only of punctuation glyphs: the old rain and scramble rows. None may be drawn any more. */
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
  const status: string[] = []
  const hooks: { onRun?: (key: string) => Promise<void> } = {}
  on('process.run', async (_, e) => {
    const key = e.argv.slice(1).join(' ')
    await hooks.onRun?.(key)
    const out = OUT[key]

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
  on('ui.status', (_, e) => {
    status.push((e as { text?: string }).text ?? '')

    return { value: undefined }
  })
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  return { clock, status, hooks, panes: () => paneCalls }
}

const typed = (command: string, isColorless = false) => ({
  command,
  args: '',
  origin: { kind: 'composer' } as const,
  presentation: { isFullscreen: false, columns: 100, ...(isColorless ? { isColorless: true as const } : {}) },
})

const header = async (ui: { find: (q: { type: 'Text'; text: RegExp }) => Promise<{ text?: string } | undefined> }) =>
  (await ui.find({ type: 'Text', text: /S1 2026-12-03/ }))?.text ?? ''

const title = async (ui: { find: (q: { type: 'Text'; text: RegExp }) => Promise<{ text?: string } | undefined> }) =>
  (await ui.find({ type: 'Text', text: /MOSAIC TERMINAL/ }))?.text ?? ''

const MARKS = '·✢✳✶✻✽'
const NUMBERS = /672\.16|24\.3% ann|cov90 88%|\+22bp|Employment Situation/

test('the header is a calm MOSAIC TERMINAL from the first draw on; no special-character rows anywhere; the data never moves', async ($, on) => {
  const { clock } = engine(on, true)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt'))
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })
  const numbers = async () => JSON.stringify(await ui.findAll({ type: 'Text', text: NUMBERS }))
  const before = await numbers()
  expect(before.length).toBeGreaterThan(50)

  for (let frame = 0; frame < 40; frame++) {
    expect((await header(ui)).startsWith(TITLE)).toBe(true)
    expect(await ui.find({ type: 'Text', text: RAIN })).toBeUndefined()
    expect(await band.find({ type: 'Text', text: RAIN })).toBeUndefined()
    expect(await numbers()).toBe(before)
    await clock.advance(250)
  }
  expect(await ui.find({ type: 'Text', text: /S1 IN {2}QQQ 672.16 {2}exit -12.0% {2}next 12-31/ })).toBeDefined()
  await ui.unmount()
  await band.unmount()
})

test('when data lands the shimmer makes one pass and then everything is still: no clock work, no redraws', async ($, on) => {
  const { clock, panes } = engine(on, true)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt'))
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  const first = JSON.stringify(await ui.drawn())
  await clock.advance(250 * 3)
  // The sweep moves the colors of titles: the drawing changes while the text and numbers do not.
  expect(JSON.stringify(await ui.drawn())).not.toBe(first)
  await clock.advance(250 * (passFrames(40) + 4))
  const rest = JSON.stringify(await ui.drawn())
  const calls = panes()
  await clock.advance(250 * 80)
  expect(JSON.stringify(await ui.drawn())).toBe(rest)
  expect(panes()).toBe(calls)
  expect((await header(ui)).slice(0, 15)).toBe(TITLE)
  await ui.unmount()
})

test('animation off: no timer, no spinner, no shimmer, nothing moves', { options: { animation: false } }, async ($, on) => {
  const { clock, panes } = engine(on, true)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt'))
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })

  expect((await header(ui)).startsWith(TITLE)).toBe(true)
  expect(await band.find({ type: 'Text', text: RAIN })).toBeUndefined()
  const drawn = JSON.stringify(await ui.drawn())
  await clock.advance(250 * 40)
  expect(JSON.stringify(await ui.drawn())).toBe(drawn)
  expect(panes()).toBe(0)
  await ui.unmount()
  await band.unmount()
})

test('a surface with no color draws no animation either', async ($, on) => {
  const { clock, panes } = engine(on, true)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt', true))
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })

  expect((await header(ui)).startsWith(TITLE)).toBe(true)
  const calls = panes()
  const drawn = JSON.stringify(await ui.drawn())
  await clock.advance(250 * 40)
  expect(panes()).toBe(calls)
  expect(JSON.stringify(await ui.drawn())).toBe(drawn)
  await ui.unmount()
})

test('while the pane is hidden nothing is redrawn at all', async ($, on) => {
  const { clock } = engine(on, false)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt'))
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  const drawn = JSON.stringify(await ui.drawn())
  await clock.advance(250 * 40)
  expect(JSON.stringify(await ui.drawn())).toBe(drawn)
  await ui.unmount()
})

test('before the first data lands the pane shows a spinner mark and a muted "loading", no special characters', async ($, on) => {
  engine(on, true)
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /^MOSAIC TERMINAL/ })).toBeDefined()
  const row = (await ui.find({ type: 'Text', text: /loading$/ }))?.text ?? ''
  expect(MARKS).toContain(row.slice(0, 1))
  expect(row.slice(1)).toBe(' loading')
  expect(await ui.find({ type: 'Text', text: RAIN })).toBeUndefined()
  await ui.unmount()
})

test('animation off: the loading placeholder is still text, no spinner glyph moves', { options: { animation: false } }, async ($, on) => {
  engine(on, true)
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /loading$/ }))?.text).toBe('… loading')
  expect(await ui.find({ type: 'Text', text: RAIN })).toBeUndefined()
  await ui.unmount()
})

test('while a refresh runs the status line and the header get a spinner mark in front of the same text', async ($, on) => {
  const { clock, status, hooks } = engine(on, true)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt'))
  await clock.settle()
  await clock.advance(250 * 4)
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  const plain = status[status.length - 1] ?? ''
  expect(plain.slice(0, 30)).toBe('S1 IN  QQQ 672.16  exit -12.0%')
  expect((await title(ui)).slice(0, 15)).toBe(TITLE)

  // The refresh is in flight when s1 is asked for: two seconds of the clock pass before it answers.
  status.length = 0
  let isRun = false
  let mid = ''
  hooks.onRun = async key => {
    if (key !== 's1 --json' || isRun) return
    isRun = true
    for (let k = 0; k < 4 && mid === ''; k++) {
      await clock.advance(250 * 2)
      mid = (await ui.find({ type: 'Text', text: /^[·✢✳✶✻✽] MOSAIC TERMINAL/ }))?.text ?? ''
    }
  }
  await clock.advance(5 * 60 * 1000 + 1)
  await clock.settle()
  await clock.advance(250 * 4)
  expect(isRun).toBe(true)
  const spun = status.filter(s => s !== plain)
  expect(spun.length).toBeGreaterThanOrEqual(1)
  for (const s of spun) {
    expect(MARKS).toContain(s.slice(0, 1))
    expect(s.slice(1, 2)).toBe(' ')
    expect(s.slice(2)).toBe(plain)
  }
  // The header carried the spinner mark while the refresh ran.
  expect(mid.slice(2, 17)).toBe(TITLE)
  expect(MARKS).toContain(mid.slice(0, 1))
  // The refresh landed: plain status line and a plain header again.
  expect(status[status.length - 1]).toBe(plain)
  await clock.settle()
  expect((await title(ui)).slice(0, 15)).toBe(TITLE)
  await ui.unmount()
})
