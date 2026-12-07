import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { ARMS, BAND, CAL, FORECAST, MACRO, S1, WATCH } from './fixtures.js'
import { READ, SCREEN } from './fixtures/contract.js'
import { REAL_CFTC, REAL_CRYPTO, REAL_FORECAST_V3, REAL_HIST, REAL_INSIDER, REAL_NEWS, REAL_RATES, REAL_SCORE, REAL_SHORT, REAL_TECH, REAL_VERIFY } from './fixtures/real.js'

const BAND_UI = { plugin: 'mt-terminal', component: 'AbovePrompt' } as const
const PANE_UI = {
  plugin: 'mt-terminal',
  component: 'Pane',
  requestId: 'terminal',
  props: { title: 'Terminal', isFocused: false, bodyColumns: 90, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const
const BAND_PROPS = { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 6, bodyColumns: 100, scroll: { offset: 0, bodyRows: 5 }, view: {} } as const

type Out = { exitCode: number; stdout: string; stderr?: string }
type Outputs = Record<string, Out>

const ok = (data: unknown): Out => ({ exitCode: 0, stdout: JSON.stringify(data) })

const ALL: Outputs = {
  's1 --json': ok(S1),
  'q SPY QQQ VIX --json': ok(BAND),
  'watch --json': ok(WATCH),
  'macro --json': ok(MACRO),
  'rates --json': ok(REAL_RATES),
  'cal --days 7 --json': ok(CAL),
  'arms --json': ok(ARMS),
  'forecast QQQ --json': ok(FORECAST),
  'tech QQQ --json': ok(REAL_TECH),
  'read --market --json': ok(READ),
  'cftc --json': ok(REAL_CFTC),
  'short SPY QQQ VIX NVDA --json': ok(REAL_SHORT),
  'insider NVDA --days 180 --json': ok({ ...REAL_INSIDER, warnings: [] }),
  'news QQQ -n 8 --json': ok(REAL_NEWS),
  'crypto BTC ETH --json': ok(REAL_CRYPTO),
  'hist QQQ --range 6mo -n 70 --json': ok(REAL_HIST),
  'forecast score --json': ok(REAL_SCORE),
  'verify --json': { exitCode: 0, stdout: JSON.stringify(REAL_VERIFY) },
  'screen --json': ok(SCREEN),
}

const reply = (out: Out) => ({
  value: { exitCode: out.exitCode, stdout: out.stdout, stderr: out.stderr ?? '', isStdoutTruncated: false, isStderrTruncated: false },
})

/** What the engine answers beneath the mod in every test below. `isShown` is the pane's seat. */
function engine(on: On, options: { status?: Array<string | undefined>; isShown?: boolean } = {}) {
  const clock = mock.clock(on, { now: 1_800_000_000_000 })
  on('command.register', () => ({ value: { command: 'x' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.panes', () => ({ value: [{ id: 'terminal', title: 'Terminal', isShown: options.isShown ?? true, isFocused: true, isPlaced: true }] }))
  on('theme.set', () => ({ value: { isDrawn: false, reason: 'terminal' } }))
  on('ui.log', () => ({ value: undefined }))
  on('ui.status', (_, e) => {
    options.status?.push((e as { text?: string }).text)

    return { value: undefined }
  })
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  return clock
}

function serve(on: On, outputs: Outputs = ALL, ran: string[] = []) {
  on('process.run', (_, e) => {
    const key = e.argv.slice(1).join(' ')
    ran.push(e.argv.join(' '))

    return reply(outputs[key] ?? { exitCode: 2, stdout: '', stderr: `no fixture for ${key}` })
  })
}

const typed = (command: string, args: string, isColorless = false) => ({
  command,
  args,
  origin: { kind: 'composer' } as const,
  presentation: { isFullscreen: false, columns: 100, ...(isColorless ? { isColorless: true as const } : {}) },
})

const OFF = { options: { animation: false } }

test('the /mt command opens the pane; the Now tab holds only the decision data', OFF, async ($, on) => {
  const ran: string[] = []
  serve(on, ALL, ran)
  engine(on)

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const result = await $.command.run(typed('mt', ''))
  expect(result.text).toContain('opened')

  // Every process the mod ran is a read-only `mt` call.
  expect(ran.length).toBeGreaterThan(8)
  for (const argv of ran) expect(argv.startsWith('mt ')).toBe(true)
  for (const argv of ran) expect(/\b(order|trade|buy|sell|place)\b/i.test(argv)).toBe(false)

  for (const surface of ['desktop', 'vscode'] as const) {
    const other = await $.ui.mount({ ...PANE_UI, surface })
    expect(await other.find({ type: 'Text', text: /MOSAIC TERMINAL/ })).toBeDefined()
    await other.unmount()
  }

  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /^MOSAIC TERMINAL {2}S1 2026-12-03/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^RISK-ON │ VOL p42 │ CURVE \+22bp │ S1 IN -12.0%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /\[TESTED\] vol skill \+19% vs naive/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /S1 IN {2}QQQ 672.16 {2}exit -12.0% {2}next 12-31/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /vol 24.3% ann/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /cov90 88%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /2s10s/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Employment Situation/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /S&P 500 E-mini LevFunds p95/ })).toBeDefined()
  // The rest is behind its own tab.
  expect(await ui.find({ type: 'Text', text: /NVDA/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /since 2026-11-02/ })).toBeUndefined()

  await ui.press({ key: 'tab-mkts' })
  expect(await ui.find({ type: 'Text', text: /NVDA .*-0.76%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /trend mixed/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /BTC .*-0.31%/ })).toBeDefined()
  await ui.press({ key: 'tab-s1' })
  expect(await ui.find({ type: 'Text', text: /since 2026-11-02/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /B IN .*-1.75pt/ })).toBeDefined()
  await ui.press({ key: 'tab-flows' })
  expect(await ui.find({ type: 'Text', text: /NVDA {3}33.7%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /0 buys {2}39 sells/ })).toBeDefined()
  await ui.press({ key: 'tab-news' })
  expect(await ui.find({ type: 'Text', text: /247wallst.com/ })).toBeDefined()
  await ui.press({ key: 'tab-cal' })
  expect(await ui.find({ type: 'Text', text: /Productivity and Costs/ })).toBeDefined()
  await ui.press({ key: 'tab-macro' })
  expect(await ui.find({ type: 'Text', text: /10y {2}5.08%/ })).toBeDefined()
  await ui.unmount()

  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })
  expect(await band.find({ type: 'Text', text: /SPY \+0.04% {2}QQQ \+0.89% {2}VIX \+8.61%/ })).toBeDefined()
  expect(await band.find({ type: 'Text', text: /RISK-ON │ VOL p42|RISK-ON \| VOL p42/ })).toBeDefined()
  await band.unmount()
})

test('MT_BIN names the executable (a Windows path with spaces stays one argv element) and mt gets UTF-8 stdio', OFF, async ($, on) => {
  const WIN = 'C:\\Users\\Some One\\mosaic\\.venv\\Scripts\\mt.exe'
  const firsts: string[] = []
  const envs: Array<Record<string, string> | undefined> = []
  on('env.get', (_, e) => ({ value: e.name === 'MT_BIN' ? WIN : undefined }))
  on('process.run', (_, e) => {
    firsts.push(e.argv[0] ?? '')
    envs.push(e.init?.env)
    const key = e.argv.slice(1).join(' ')

    return reply(ALL[key] ?? { exitCode: 2, stdout: '', stderr: `no fixture for ${key}` })
  })
  engine(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt', ''))

  expect(firsts.length).toBeGreaterThan(5)
  for (const first of firsts) expect(first).toBe(WIN)
  for (const env of envs) expect(env?.PYTHONUTF8).toBe('1')
})

test('verify and screen run on request and show their result or the error text', OFF, async ($, on) => {
  const outputs: Outputs = { ...ALL, 'screen --json': { exitCode: 1, stdout: '', stderr: 'mt: error: no universe file' } }
  serve(on, outputs)
  engine(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt', ''))

  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  await ui.press({ key: 'tab-acc' })
  expect(await ui.find({ type: 'Text', text: /verify: not run/ })).toBeDefined()
  await ui.press({ key: 'run-verify' })
  expect(await ui.find({ type: 'Text', text: /10 pass {2}1 warn {2}0 fail/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /WARN QQQ quote vs latest 1-minute bar/ })).toBeDefined()
  await ui.press({ key: 'tab-screen' })
  await ui.press({ key: 'run-screen' })
  expect(await ui.find({ type: 'Text', text: /✖ screen: mt: error: no universe file/ })).toBeDefined()
  await ui.unmount()
})

test('without the forecast lab or mt read the blocks say so, and bad output is a warning', OFF, async ($, on) => {
  on('process.run', (_, e) => {
    const key = e.argv.slice(1).join(' ')
    const absent = (name: string): Out => ({ exitCode: 2, stdout: '', stderr: `mt: error: argument command: invalid choice: '${name}'` })
    const out: Out = key.startsWith('forecast')
      ? absent('forecast')
      : key.startsWith('read')
        ? absent('read')
        : key.startsWith('cal')
          ? { exitCode: 1, stdout: '', stderr: 'mt: error: HTTP 503' }
          : (ALL[key] ?? { exitCode: 2, stdout: '' })

    return reply(out)
  })
  engine(on)

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt', ''))

  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /forecast n\/a \(no mt forecast\)/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /read n\/a \(no mt read\)/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /✖ cal: mt: error: HTTP 503/ })).toBeDefined()
  await ui.unmount()

  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })
  expect(await band.find({ type: 'Text', text: /⚠ 1 warning/ })).toBeDefined()
  await band.unmount()
})

test('a refresh that fails shows the error text and no old number', OFF, async ($, on) => {
  let isBroken = false
  on('process.run', (_, e) => {
    const key = e.argv.slice(1).join(' ')
    if (isBroken) return reply({ exitCode: 1, stdout: '', stderr: 'mt: error: upstream down' })

    return reply(ALL[key] ?? { exitCode: 2, stdout: '', stderr: `no fixture for ${key}` })
  })
  const clock = engine(on)

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /S1 IN {2}QQQ 672.16/ })).toBeDefined()

  isBroken = true
  await clock.advance(5 * 60 * 1000 + 1)
  expect(await ui.find({ type: 'Text', text: /✖ s1: mt: error: upstream down/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /✖ forecast: mt: error: upstream down/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /672.16/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /24.3% ann/ })).toBeUndefined()
  await ui.unmount()

  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })
  expect(await band.find({ type: 'Text', text: /no quotes/ })).toBeDefined()
  await band.unmount()
})

test('a missing mt shows the install line, never a crash', OFF, async ($, on) => {
  on('process.run', () => {
    throw new Error('spawn mt ENOENT')
  })
  const clock = engine(on)

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt', ''))
  await clock.settle()

  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })
  expect(await band.find({ type: 'Text', text: /pip install -e mosaic-terminal/ })).toBeDefined()
  await band.unmount()

  // The pane carries the install hint and the real reason the process could not start.
  const pane = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  expect(await pane.find({ type: 'Text', text: /pip install -e mosaic-terminal/ })).toBeDefined()
  expect(await pane.find({ type: 'Text', text: /^✖ spawn: \S/ })).toBeDefined()
  await pane.unmount()

  const quote = await $.command.run(typed('mt-quote', 'QQQ'))
  expect(quote.text).toContain('pip install -e mosaic-terminal')
  expect(quote.text).toMatch(/\(.+\)$/)
  expect((await $.command.run(typed('mt-read', ''))).text).toContain('pip install -e mosaic-terminal')
  expect((await $.command.run(typed('mt-screen', ''))).text).toContain('pip install -e mosaic-terminal')
})

test('quote, forecast, verify, read and screen commands answer with the real command output', async ($, on) => {
  mock.clock(on, { now: 1_800_000_000_000 })
  const seen: string[] = []
  on('process.run', (_, e) => {
    const key = e.argv.slice(1).join(' ')
    seen.push(key)
    const text: Record<string, string> = {
      'q QQQ NVDA': 'sym  last\nQQQ  672.16\nNVDA 150.57\nSource: Yahoo',
      verify: 'PASS    check a\nWARN    check b\n\n10 pass, 1 warn, 0 fail  (2026-12-04T13:29:19Z)',
    }
    if (key === 'forecast QQQ' || key === 'read --json' || key.startsWith('read ') || key.startsWith('screen')) {
      const name = key.split(' ')[0] ?? ''
      if (key === 'read --market --json') return reply(ok(READ))
      if (key === 'screen --json' || key.startsWith('screen --factors')) return reply(ok(SCREEN))

      return reply({ exitCode: 2, stdout: '', stderr: `mt: error: invalid choice: '${name}'` })
    }
    const out = text[key]

    return reply({ exitCode: out === undefined ? 1 : 0, stdout: out ?? '', stderr: '' })
  })

  const quote = await $.command.run(typed('mt-quote', 'qqq nvda'))
  expect(quote.text).toContain('QQQ  672.16')
  expect((await $.command.run(typed('mt-quote', ''))).text).toContain('Usage')

  const verify = await $.command.run(typed('mt-verify', ''))
  expect(verify.text?.startsWith('mt verify: WARN  (10 pass, 1 warn, 0 fail)')).toBe(true)

  const forecast = await $.command.run(typed('mt-forecast', ''))
  expect(forecast.text).toContain('forecast n/a')
  expect(seen).toContain('forecast QQQ')

  const read = await $.command.run(typed('mt-read', ''))
  expect(read.text).toBe(
    [
      'RISK-ON │ VOL p42 │ CURVE +22bp │ S1 IN -12.0%',
      '[TESTED] vol skill +19% vs naive vol',
      '[TESTED] S1 exit -11.95% s1',
      '[CONTEXT] ctx: 2s10s +22bp rates',
      '[CONTEXT] LevFunds S&P net p95 positioning',
      '[CONTEXT] NFP 12-04 08:30 events',
      '[NO EDGE] P(up) 50.8% vs base 62.2% risk  no demonstrated edge',
      '[UNGRADED] odd grade flow',
      'as of 2026-12-03',
    ].join('\n'),
  )
  expect(seen).toContain('read --market --json')
  // A symbol goes through the symbol check; the command with no read answers that it has none.
  expect((await $.command.run(typed('mt-read', 'qqq'))).text).toContain('read n/a')
  expect(seen).toContain('read QQQ --json')
  expect(seen.some(k => k.includes('--help'))).toBe(false)

  const screen = await $.command.run(typed('mt-screen', '2'))
  expect(screen.text?.split('\n')[0]).toBe('SKILL: NO-EDGE OOS  SURVIVORSHIP-BIASED  n=100  2026-12-03')
  expect(screen.text).toContain('NVDA')
  expect(screen.text).toContain('AAPL')
  expect(screen.text).not.toContain('XYZ')
  expect(screen.text).toContain('+1 more')
  expect((await $.command.run(typed('mt-screen', '5 --factors mom12_1,trend'))).text).toContain('SKILL: NO-EDGE OOS')
  expect(seen).toContain('screen --factors mom12_1,trend --json')
  expect((await $.command.run(typed('mt-screen', '; rm -rf'))).text).toContain('Usage: /mt-screen')
})

test('the data refreshes every five minutes and pins the S1 line and the tag strip under the prompt', OFF, async ($, on) => {
  const status: Array<string | undefined> = []
  const clock = engine(on, { status })
  let s1Calls = 0
  let cftcCalls = 0
  on('process.run', (_, e) => {
    const key = e.argv.slice(1).join(' ')
    if (key === 's1 --json') s1Calls += 1
    if (key === 'cftc --json') cftcCalls += 1

    return reply(ALL[key] ?? { exitCode: 2, stdout: '', stderr: `no fixture for ${key}` })
  })

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  expect(s1Calls).toBe(1)
  expect(cftcCalls).toBe(1)
  await clock.advance(5 * 60 * 1000 + 1)
  expect(s1Calls).toBe(2)
  // The slower blocks refresh on their own, longer cycle.
  expect(cftcCalls).toBe(1)
  await clock.advance(15 * 60 * 1000)
  expect(cftcCalls).toBe(2)
  expect(status[status.length - 1]).toBe('S1 IN  QQQ 672.16  exit -12.0%  next 12-31  RISK-ON | VOL p42 | CURVE +22bp | S1 IN -12.0%')
})

test('the Fcst tab draws the cone, density, calibration and policy; the Acc tab the verify, track and forward score', OFF, async ($, on) => {
  serve(on, { ...ALL, 'forecast QQQ --json': ok(REAL_FORECAST_V3) })
  engine(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt', ''))

  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  const check = async (q: { type: 'Text' | 'Button'; text: RegExp }, isPresent = true) => {
    const found = (await ui.find(q)) !== undefined
    if (found !== isPresent) throw new Error(`${isPresent ? 'missing' : 'unexpected'}: ${String(q.text)}`)
  }
  await ui.press({ key: 'tab-fcst' })
  await check({ type: 'Text', text: /^QQQ vol 32.3% ann/ })
  // Direction has no demonstrated edge: no probability is drawn at all.
  await check({ type: 'Text', text: /^P\(up\) \[NO EDGE\]$/ })
  await check({ type: 'Text', text: /50\.8%/ }, false)
  await check({ type: 'Text', text: /history.*p25-p75.*p05-p95.*now.*INDICATIVE/ })
  await check({ type: 'Text', text: /^[▁-█]+$/ })
  await check({ type: 'Text', text: /mean -0.64% {2}p50 \+0.17%/ })
  await check({ type: 'Text', text: /^PIT .*chi2 p <0.001 {2}NOT UNIFORM/ })
  await check({ type: 'Text', text: /30\/36 inside p05-p95 \(83%\)/ })
  await check({ type: 'Text', text: /^vol show {2}tails dim {2}direction hide/ })
  await check({ type: 'Text', text: /⚠ MISCALIBRATED: walk-forward p05-p95 band hit 83%/ })

  await ui.press({ key: 'tab-acc' })
  await check({ type: 'Text', text: /^verify: not run/ })
  await ui.press({ key: 'run-verify' })
  await check({ type: 'Text', text: /^10 pass {2}1 warn {2}0 fail/ })
  await check({ type: 'Text', text: /^QQQ vol-skill \+19% yes {3}direction \[NO EDGE\]/ })
  await check({ type: 'Text', text: /^matured 0\/30/ })
  await check({ type: 'Text', text: /⚠ TOO FEW TO CONCLUDE: 0 matured entries/ })
  await check({ type: 'Button', text: /Verify/ })
  await ui.unmount()
})

test('a slash command the engine refuses is noted in the pane and never aborts the session start', OFF, async ($, on) => {
  serve(on)
  const clock = mock.clock(on, { now: 1_800_000_000_000 })
  const registered: string[] = []
  on('command.register', (_, e) => {
    const name = (e as { name?: string }).name ?? ''
    if (name === 'mt' || name === 'mt-forecast') throw new Error(`$.command.register: "/${name}" refused: it is the user's /${name}`)
    registered.push(name)

    return { value: { command: name } }
  })
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.panes', () => ({ value: [{ id: 'terminal', title: 'Terminal', isShown: true, isFocused: true, isPlaced: true }] }))
  on('theme.set', () => ({ value: { isDrawn: false, reason: 'terminal' } }))
  on('ui.log', () => ({ value: undefined }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await clock.settle()
  // The other four registered, and the data still loads.
  expect(registered).toEqual(['mt-quote', 'mt-verify', 'mt-read', 'mt-screen'])
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /^command \/mt unavailable$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^command \/mt-forecast unavailable$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^command \/mt-quote unavailable$/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /S1 IN {2}QQQ 672.16/ })).toBeDefined()
  await ui.unmount()
  // The commands that did register still answer.
  expect((await $.command.run(typed('mt-quote', ''))).text).toContain('Usage')
})

const NUMPY = "mt: module 'predict' failed to load: ModuleNotFoundError: No module named 'numpy'"
const NUMPY_STDERR = [
  NUMPY,
  'mt: a module failed to import; install every dependency: pip install -e mosaic-terminal. Run `mt doctor` for details.',
  'usage: mt [-h] command ...',
  "mt: error: argument command: invalid choice: 'forecast' (choose from 'q', 'chart')",
  'mt: that command may belong to a module that failed to load (see above)',
].join('\n')

test('a module that failed to import is shown with its real error, not "n/a"', OFF, async ($, on) => {
  const bad = (key: string): Out => ({ exitCode: 2, stdout: '', stderr: NUMPY_STDERR + `\n(${key})` })
  const outputs: Outputs = { ...ALL, 'forecast QQQ': bad('forecast'), 'forecast QQQ --json': bad('forecast'), 'hist QQQ --range 6mo -n 70 --json': bad('hist'), 'forecast score --json': bad('score') }
  // Another command works but its stderr still names the failed module.
  outputs['macro --json'] = { exitCode: 0, stdout: JSON.stringify(MACRO), stderr: NUMPY + '\n' }
  serve(on, outputs)
  const clock = engine(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const opened = await $.command.run(typed('mt', ''))
  await clock.settle()
  expect(opened.text).toContain('opened')

  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  const missingOf = async (q: RegExp) => {
    const isMissing = (await ui.find({ type: 'Text', text: q })) === undefined
    if (isMissing && !String(q).includes('n\\/a')) throw new Error(`not drawn: ${String(q)}`)
    return isMissing
  }
  expect(await missingOf(/^✖ module: module 'predict' failed to load: ModuleNotFoundError: No module named/)).toBe(false)
  expect(await missingOf(/^✖ forecast: module 'predict' failed to load: ModuleNotFoundError: No module named/)).toBe(false)
  expect(await missingOf(/forecast n\/a/)).toBe(true)
  await ui.press({ key: 'tab-fcst' })
  expect(await missingOf(/^✖ forecast: module 'predict' failed to load: ModuleNotFoundError: No module named/)).toBe(false)
  expect((await ui.findAll({ type: 'Text', text: /^✖ forecast: module 'predict' failed to load/ })).length).toBeGreaterThanOrEqual(2)
  await ui.press({ key: 'tab-acc' })
  expect(await missingOf(/^✖ score: module 'predict' failed to load/)).toBe(false)
  await ui.unmount()

  // The slash command says the same, in mt's words.
  const text = (await $.command.run(typed('mt-forecast', ''))).text ?? ''
  expect(text).toBe("mt forecast QQQ failed: module 'predict' failed to load: ModuleNotFoundError: No module named 'numpy'")
  const band = await $.ui.mount({ ...BAND_UI, surface: 'terminal', props: BAND_PROPS })
  expect(await band.find({ type: 'Text', text: /⚠ \d+ warnings?/ })).toBeDefined()
  await band.unmount()
})

test('a failed command shows the first real stderr line: the exception text, not a generic message', OFF, async ($, on) => {
  const outputs: Outputs = {
    ...ALL,
    'tech QQQ --json': { exitCode: 1, stdout: '', stderr: 'Traceback (most recent call last):\n  File "x.py", line 3\nKeyError: close' },
    'cftc --json': { exitCode: 1, stdout: '', stderr: 'mt: error: CFTC HTTP 503' },
  }
  serve(on, outputs)
  const clock = engine(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run(typed('mt', ''))
  await clock.settle()
  const ui = await $.ui.mount({ ...PANE_UI, surface: 'terminal' })
  await ui.press({ key: 'tab-mkts' })
  // The last line of a traceback is the exception type and message.
  expect(await ui.find({ type: 'Text', text: /^✖ tech: KeyError: close$/ })).toBeDefined()
  await ui.press({ key: 'tab-flows' })
  expect(await ui.find({ type: 'Text', text: /^✖ cftc: mt: error: CFTC HTTP 503$/ })).toBeDefined()
  await ui.unmount()
})
