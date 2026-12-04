import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { ARMS, BAND, CAL, FORECAST, MACRO, S1, WATCH } from './fixtures.js'

const BAND_UI = { plugin: 'mt-terminal', component: 'AbovePrompt' } as const
const PANE_UI = {
  plugin: 'mt-terminal',
  component: 'Pane',
  requestId: 'terminal',
  props: { title: 'Terminal', isFocused: false, bodyColumns: 90, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const
const BAND_PROPS = { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 6, bodyColumns: 100, scroll: { offset: 0, bodyRows: 5 }, view: {} } as const

type Outputs = Record<string, { exitCode: number; stdout: string; stderr?: string }>

const ok = (data: unknown) => ({ exitCode: 0, stdout: JSON.stringify(data) })

const ALL: Outputs = {
  's1 --json': ok(S1),
  'q SPY QQQ VIX --json': ok(BAND),
  'watch --json': ok(WATCH),
  'macro --json': ok(MACRO),
  'cal --days 7 --json': ok(CAL),
  'arms --json': ok(ARMS),
  'forecast QQQ --json': ok(FORECAST),
}

// What the engine answers beneath the mod in every test below.
function engine(on: On, status?: Array<string | undefined>) {
  const clock = mock.clock(on, { now: 1_800_000_000_000 })
  on('command.register', () => ({ value: { command: 'x' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('theme.set', () => ({ value: { isDrawn: false, reason: 'terminal' } }))
  on('ui.log', () => ({ value: undefined }))
  on('ui.status', (_, e) => {
    status?.push((e as { text?: string }).text)

    return { value: undefined }
  })
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  return clock
}

const typed = (command: string, args: string) => ({
  command,
  args,
  origin: { kind: 'composer' } as const,
  presentation: { isFullscreen: false, columns: 100 },
})

const reply = (out: { exitCode: number; stdout: string; stderr?: string }) => ({
  value: { exitCode: out.exitCode, stdout: out.stdout, stderr: out.stderr ?? '', isStdoutTruncated: false, isStderrTruncated: false },
})

test('the /mt command opens the pane and the pane shows every block', async ($, on) => {
  const ran: string[] = []
  on('process.run', (_, e) => {
    const key = e.argv.slice(1).join(' ')
    ran.push(e.argv.join(' '))
    const out = ALL[key] ?? { exitCode: 2, stdout: '', stderr: `no fixture for ${key}` }

    return { value: { exitCode: out.exitCode, stdout: out.stdout, stderr: out.stderr ?? '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  engine(on)

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const result = await $.command.run(typed('mt', ''))
  expect(result.text).toContain('opened')

  // Every process the mod ran is a read-only `mt` call.
  expect(ran.length).toBeGreaterThan(5)
  for (const argv of ran) expect(argv.startsWith('mt ')).toBe(true)
  for (const argv of ran) expect(/\b(order|trade|buy|sell|place)\b/i.test(argv)).toBe(false)

  for (const surface of ['desktop', 'vscode'] as const) {
    const other = await $.ui.mount({ ...PANE_UI, surface })
    expect(await other.find({ type: 'Text', text: /MT TERMINAL/ })).toBeDefined()
    await other.unmount()
  }

  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /MT TERMINAL/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /S1 IN {2}QQQ 672.16 {2}exit -12.0% {2}next 12-31/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /NVDA/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /2s10s/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Employment Situation/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /since 2026-11-02/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /vol 24.3% ann/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /cov90 88%/ })).toBeDefined()
  await ui.unmount()

  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })
  expect(await band.find({ type: 'Text', text: /SPY \+0.04% {2}QQQ \+0.89% {2}VIX \+8.61%/ })).toBeDefined()
  await band.unmount()
})

test('without the forecast lab the block says so, and bad output is a warning', async ($, on) => {
  on('process.run', (_, e) => {
    const key = e.argv.slice(1).join(' ')
    const out: { exitCode: number; stdout: string; stderr?: string } =
      key.startsWith('forecast')
        ? { exitCode: 2, stdout: '', stderr: "mt: error: argument command: invalid choice: 'forecast'" }
        : key.startsWith('cal')
          ? { exitCode: 1, stdout: '', stderr: 'mt: error: HTTP 503' }
          : (ALL[key] ?? { exitCode: 2, stdout: '' })

    return { value: { exitCode: out.exitCode, stdout: out.stdout, stderr: out.stderr ?? '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  engine(on)

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt', ''))

  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /forecast lab not installed/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /cal: mt: error: HTTP 503/ })).toBeDefined()
  await ui.unmount()

  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })
  expect(await band.find({ type: 'Text', text: /⚠ 1 warning/ })).toBeDefined()
  await band.unmount()
})

test('a missing mt shows the install line, never a crash', async ($, on) => {
  on('process.run', () => {
    throw new Error('spawn mt ENOENT')
  })
  engine(on)

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt', ''))

  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })
  expect(await band.find({ type: 'Text', text: /pip install -e mosaic-terminal/ })).toBeDefined()
  await band.unmount()

  const quote = await $.command.run(typed('mt-quote', 'QQQ'))
  expect(quote.text).toContain('pip install -e mosaic-terminal')
})

test('quote, forecast and verify commands answer with the real command output', async ($, on) => {
  const seen: string[] = []
  on('process.run', (_, e) => {
    const key = e.argv.slice(1).join(' ')
    seen.push(key)
    const text: Record<string, string> = {
      'q QQQ NVDA': 'sym  last\nQQQ  672.16\nNVDA 150.57\nSource: Yahoo',
      'verify': 'PASS    check a\nWARN    check b\n\n10 pass, 1 warn, 0 fail  (2026-12-04T13:29:19Z)',
    }
    const out = text[key]
    if (key === 'forecast QQQ') {
      return { value: { exitCode: 2, stdout: '', stderr: "mt: error: invalid choice: 'forecast'", isStdoutTruncated: false, isStderrTruncated: false } }
    }

    return { value: { exitCode: out === undefined ? 1 : 0, stdout: out ?? '', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })

  const quote = await $.command.run(typed('mt-quote', 'qqq nvda'))
  expect(quote.text).toContain('QQQ  672.16')
  expect((await $.command.run(typed('mt-quote', ''))).text).toContain('Usage')

  const verify = await $.command.run(typed('mt-verify', ''))
  expect(verify.text?.startsWith('mt verify: WARN  (10 pass, 1 warn, 0 fail)')).toBe(true)

  const forecast = await $.command.run(typed('mt-forecast', ''))
  expect(forecast.text).toContain('forecast lab not installed')
  expect(seen).toContain('forecast QQQ')
})

test('the data refreshes every five minutes and pins the S1 line under the prompt', async ($, on) => {
  const status: Array<string | undefined> = []
  const clock = engine(on, status)
  let s1Calls = 0
  on('process.run', (_, e) => {
    const key = e.argv.slice(1).join(' ')
    if (key === 's1 --json') s1Calls += 1

    return reply(ALL[key] ?? { exitCode: 2, stdout: '' })
  })

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  expect(s1Calls).toBe(1)
  await clock.advance(5 * 60 * 1000 + 1)
  expect(s1Calls).toBe(2)
  expect(status[status.length - 1]).toBe('S1 IN  QQQ 672.16  exit -12.0%  next 12-31')
})
