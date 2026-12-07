import { atom, read, update } from 'claude-code'
import type { Hook, Register } from 'claude-code'

import type { Snapshot } from '../types'
import {
  C,
  MT_MISSING_HINT,
  buildExtras,
  buildForecast,
  buildRead,
  buildScreen,
  buildSnapshot,
  classifyRunError,
  fitSegs,
  isCommandAbsent,
  errorText,
  loadFailures,
  parseJson,
  parseScreenArgs,
  parseSymbols,
  sortBullets,
  statusText,
  verifyVerdict,
  withExtras,
  withScreen,
  withVerify,
  bandSegments,
  toSlot,
} from './format.js'
import type { Fetched, Seg } from './format.js'
import { LOOP_SPEED, PASS_SPEED, TITLE, passFrames, ruleSegs, shimmerSegs, spinnerGlyph } from './glyph.js'
import { LOOK, unpainted } from './look.js'
import { TABS, isTab, readPlain, screenPlain, tabSections } from './sections.js'

type Api = Parameters<Hook<'session.start'>>[0]
type RenderE = Parameters<Hook<'ui.render'>>[1]

const PANE = 'terminal'
const REFRESH_MS = 5 * 60 * 1000
const EXTRAS_MS = 15 * 60 * 1000
/** Decoration clock: four ticks a second at most, only while something moves (a spinner, a shimmer). */
const TICK_MS = 250
/** Frames a one-pass shimmer runs after data arrives: enough for the longest title to be crossed. */
const SWEEP_FRAMES = passFrames(40)
const DEFAULT_FOCUS = 'QQQ'
const DEFAULT_INSIDER = 'NVDA'

// Display state only: the last output of read-only `mt` commands. Bump the tag when
// the Snapshot fields change; an older stored value is declined and refetched.
const snapshot = atom({ plugin: 'mt-terminal', key: 'snapshot' } as const, null, {
  shape: 'snapshot-2',
})
const tabAtom = atom({ plugin: 'mt-terminal', key: 'tab' } as const, 'now')
const frameAtom = atom({ plugin: 'mt-terminal', key: 'frame' } as const, 0)
const colorlessAtom = atom({ plugin: 'mt-terminal', key: 'isColorless' } as const, false)
/** Slash commands the engine refused (a user command of the same name), joined by spaces. */
const unavailableAtom = atom({ plugin: 'mt-terminal', key: 'unavailable' } as const, '')
const loadingAtom = atom({ plugin: 'mt-terminal', key: 'isLoading' } as const, false)
/** The frame at which the last data arrived: the one-pass shimmer counts from here. */
const sweepAtom = atom({ plugin: 'mt-terminal', key: 'sweepFrom' } as const, 0)

type Run = {
  ok: boolean
  code: number
  stdout: string
  stderr: string
  missing: boolean
  timedOut: boolean
}

/**
 * The executable to run: env MT_BIN (a full path, spaces fine, e.g. C:\\Users\\me\\mt\\.venv\\Scripts\\mt.exe), else
 * `mt` found on PATH (Windows resolves `mt` to `mt.exe`; a `.cmd` shim needs MT_BIN). Never throws.
 */
async function mtBin($: Api): Promise<string> {
  try {
    const v = (await $.env.get('MT_BIN'))?.trim()

    return v !== undefined && v !== '' ? v : 'mt'
  } catch {
    return 'mt'
  }
}

/** Child environment: mt prints UTF-8 whatever the host's code page (Windows consoles default to cp1252). */
const CHILD_ENV = { PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' } as const

/** Run `mt <args>` (always read-only; an argv, no shell, so no shell quoting or redirection). Never throws. */
async function mt($: Api, args: readonly string[], timeoutMs = 60_000): Promise<Run> {
  try {
    const r = await $.process.run([await mtBin($), ...args], { timeoutMs, env: { ...CHILD_ENV } })
    return { ok: r.exitCode === 0, code: r.exitCode, stdout: r.stdout, stderr: r.stderr, missing: false, timedOut: false }
  } catch (error) {
    const kind = classifyRunError(String(error))

    return { ok: false, code: -1, stdout: '', stderr: String(error), missing: kind === 'missing', timedOut: kind === 'timeout' }
  }
}

type Got = Fetched & { missing: boolean; detail: string }

/**
 * `mt <args> --json`, parsed. A failure carries mt's own error text and no values;
 * `optional` commands that this mt does not have come back `absent`, not as errors.
 */
async function got($: Api, args: readonly string[], errors: string[], name: string, optional = false, timeoutMs = 60_000): Promise<Got> {
  const run = await mt($, [...args, '--json'], timeoutMs)
  // A module that failed to import is named on stderr on every call, even one that succeeds.
  const loads = loadFailures(run.stderr)
  for (const l of loads) errors.push(`module: ${l}`)
  if (run.missing) return { raw: null, absent: false, error: '', missing: true, detail: errorText(run.stderr) }
  if (optional && isCommandAbsent(run.stderr, run.code)) {
    // Absent because its module failed to load: say why, in mt's words, instead of "n/a".
    if (loads.length > 0) return { raw: null, absent: false, error: loads.join('; '), missing: false, detail: '' }

    return { raw: null, absent: true, error: '', missing: false, detail: '' }
  }
  const raw = parseJson(run.stdout)
  if (raw === null) {
    const error = run.timedOut ? 'timed out' : errorText(run.stderr) || `exit ${run.code}`
    errors.push(`${name}: ${error}`)

    return { raw: null, absent: false, error, missing: false, detail: '' }
  }
  const message = (raw as { error?: unknown }).error
  if (typeof message === 'string' && message !== '') {
    errors.push(`${name}: ${message}`)

    return { raw, absent: false, error: message, missing: false, detail: '' }
  }

  return { raw, absent: false, error: '', missing: false, detail: '' }
}

/** The install hint with the real reason mt could not start (the exception or stderr text). */
const missingText = (detail: string): string => (detail === '' ? MT_MISSING_HINT : `${MT_MISSING_HINT} (${detail})`)

const symbolOr = (value: unknown, fallback: string): string => {
  const { symbols } = parseSymbols(typeof value === 'string' ? value : '', 1)

  return symbols[0] ?? fallback
}

const GUIDE = [
  'mt: read-only market CLI; add --json for machine output.',
  'q SYMS | tech | fund | macro | rates | cal | news | s1 | arms | forecast SYM | read [SYM] | screen | cftc | short | insider | filings | 13f | verify',
  'Slash: /mt /mt-read /mt-screen /mt-quote /mt-forecast /mt-verify',
  'Rules: cite source and as-of; show warnings and STALE; run verify before key numbers; forecast = range + track record (n, coverage), direction has no demonstrated edge; never place orders; S1 flips are tickets for Soren by hand.',
].join('\n')

/** Render a list of colored segments as nested Text on one truncated row. */
function line($: Api, e: RenderE, segs: readonly Seg[], width: number) {
  const { Text } = $.ui.resolve(e)

  return (
    <Text wrap="truncate">
      {fitSegs(segs, width).map(s => (
        <Text color={s.color ?? C.text} bold={s.bold === true}>
          {s.text}
        </Text>
      ))}
    </Text>
  )
}

// Per-load settings and flags. `register` sets the options; the rest start fresh on a reload.
let isAnimationOn = true
let focus = DEFAULT_FOCUS
let insiderSym = DEFAULT_INSIDER
let isColorless = false
let isRefreshing = false
let ticks = 0
/** The status line's text without the loading spinner. */
let lastStatus = ''

/** True while the Terminal pane is the one shown (decoration runs at full rate only then). */
async function isPaneShown($: Api): Promise<boolean> {
  try {
    return (await $.ui.panes()).some(p => p.id === PANE && p.isShown && p.isPlaced)
  } catch {
    return false
  }
}

/** Set the status line (never animated: the spinner mark in front is the only moving part). */
function setStatus($: Api, text: string): void {
  lastStatus = text
  $.ui.status(text)
}

async function setLoading($: Api, value: boolean): Promise<void> {
  await update($, loadingAtom, () => value)
}

/** Data has arrived: the header and titles shimmer once, counting from the current frame. */
async function markArrival($: Api): Promise<void> {
  const at = await read($, frameAtom)
  await update($, sweepAtom, () => at)
}

/** The shimmer phase of a text `n` characters long: a slow loop while loading, else one pass from `from`, else none. */
function sweepOf(isAnimated: boolean, isLoop: boolean, frame: number, from: number, n: number): { frame: number; speed: number } | undefined {
  if (!isAnimated) return undefined
  if (isLoop) return { frame, speed: LOOP_SPEED }
  const pf = frame - from
  return pf >= 0 && pf < passFrames(n) ? { frame: pf, speed: PASS_SPEED } : undefined
}

async function setColorless($: Api, value: boolean): Promise<void> {
  if (value === isColorless) return
  isColorless = value
  await update($, colorlessAtom, () => value)
}

async function refreshExtras($: Api, symbols: readonly string[]): Promise<void> {
  const errors: string[] = []
  const [cftc, short, insider, news, crypto, hist, score] = await Promise.all([
    got($, ['cftc'], errors, 'cftc', false, 90_000),
    got($, ['short', ...(symbols.length > 0 ? symbols : [focus])], errors, 'short'),
    got($, ['insider', insiderSym, '--days', '180'], errors, 'insider', false, 120_000),
    got($, ['news', focus, '-n', '8'], errors, 'news'),
    got($, ['crypto', 'BTC', 'ETH'], errors, 'crypto'),
    got($, ['hist', focus, '--range', '6mo', '-n', '70'], errors, 'hist', true),
    got($, ['forecast', 'score'], errors, 'score', true),
  ])
  const built = buildExtras({ now: await $.clock.now(), cftc, short, insider, news, crypto, hist, score })
  let merged: Snapshot | null = null
  await update($, snapshot, prev => {
    merged = prev === null ? prev : withExtras(prev, built)

    return merged
  })
  // The status line counts the warnings of the slower blocks too.
  const latest = merged as Snapshot | null
  if (latest !== null) setStatus($, statusText(latest, 100))
}

async function refresh($: Api, isForced = false): Promise<void> {
  if (isRefreshing) return
  isRefreshing = true
  await setLoading($, true)
  try {
    const errors: string[] = []
    const [s1, band, watch, macro, rates, cal, arms, forecast, tech, readOut] = await Promise.all([
      got($, ['s1'], errors, 's1'),
      got($, ['q', 'SPY', 'QQQ', 'VIX'], errors, 'quotes'),
      got($, ['watch'], errors, 'watch'),
      got($, ['macro'], errors, 'macro'),
      got($, ['rates'], errors, 'rates'),
      got($, ['cal', '--days', '7'], errors, 'cal'),
      got($, ['arms'], errors, 'arms'),
      got($, ['forecast', focus], errors, 'forecast', true),
      got($, ['tech', focus], errors, 'tech', true),
      got($, ['read', '--market'], errors, 'read', true),
    ])
    const mtMissing = s1.missing && band.missing && macro.missing
    const now = await $.clock.now()
    const forecastSlot = mtMissing
      ? ({ status: 'absent' } as const)
      : forecast.absent || forecast.missing
        ? ({ status: 'absent' } as const)
        : forecast.error !== ''
          ? ({ status: 'error', message: forecast.error } as const)
          : buildForecast(forecast.raw, focus)
    let isExtrasDue = isForced
    let symbols: string[] = []
    let snap: Snapshot | null = null
    await update($, snapshot, prev => {
      isExtrasDue = isExtrasDue || prev === null || now - prev.extras.fetchedAt > EXTRAS_MS
      snap = buildSnapshot({
        now,
        mtMissing,
        s1: s1.raw,
        band: band.raw,
        watch: watch.raw,
        macro: macro.raw,
        rates: rates.raw,
        cal: cal.raw,
        arms: arms.raw,
        forecast: forecastSlot,
        tech,
        read: readOut,
        focus,
        errors: mtMissing ? [`spawn: ${s1.detail || 'mt could not be started'}`] : [...new Set(errors)],
        ...(prev === null
          ? {}
          : {
              extras: prev.extras,
              extrasMeta: Object.fromEntries(Object.entries(prev.meta).filter(([k]) => ['cftc', 'short', 'insider', 'news', 'crypto', 'hist', 'score'].includes(k))),
              verify: prev.verify,
              verifiedAt: prev.verifiedAt,
              screen: prev.screen,
              screenedAt: prev.screenedAt,
            }),
      })
      // Carry the earlier extras' warnings and errors until they are refetched.
      if (prev !== null) {
        const keep = (l: string) => ['cftc', 'short', 'insider', 'news', 'crypto', 'hist', 'score'].some(n => l.startsWith(`${n}: `))
        snap = { ...snap, warnings: [...snap.warnings, ...prev.warnings.filter(keep)], errors: [...snap.errors, ...prev.errors.filter(keep)] }
      }
      symbols = snap.watch.map(q => q.sym).filter(s => /^[A-Z]{1,5}$/.test(s)).slice(0, 6)

      return snap
    })
    const latest = snap as Snapshot | null
    if (latest !== null) setStatus($, statusText(latest, 100))
    if (isExtrasDue && !mtMissing) await refreshExtras($, symbols)
  } catch (error) {
    $.ui.log(`mt-terminal: refresh failed: ${String(error)}`, { to: 'debug' })
  } finally {
    isRefreshing = false
    try {
      await setLoading($, false)
      await markArrival($)
      if (lastStatus !== '') $.ui.status(lastStatus)
    } catch {
      // The session is ending: nothing to restore.
    }
  }
}

async function runVerify($: Api): Promise<void> {
  const errors: string[] = []
  // mt verify exits 1 on FAIL but still prints the JSON; got() reads the JSON either way.
  const result = await got($, ['verify'], errors, 'verify', false, 180_000)
  const now = await $.clock.now()
  await update($, snapshot, prev => (prev === null ? prev : withVerify(prev, result, now)))
}

async function runScreen($: Api, extra: readonly string[] = []): Promise<Got> {
  const errors: string[] = []
  const result = await got($, ['screen', ...extra], errors, 'screen', true, 180_000)
  const now = await $.clock.now()
  await update($, snapshot, prev => (prev === null ? prev : withScreen(prev, result, now)))

  return result
}


const COMMANDS = [
  { name: 'mt', description: 'Open the Terminal pane (tabs: Now Mkts Macro Flows Fcst S1 Cal News Screen Acc)' },
  { name: 'mt-quote', description: 'Quote symbols with mt: /mt-quote QQQ NVDA' },
  { name: 'mt-forecast', description: 'Forecast with its track record: /mt-forecast QQQ' },
  { name: 'mt-verify', description: 'Run mt verify (cross-source checks), pass/fail' },
  { name: 'mt-read', description: 'Tag strip and graded rows from mt read: /mt-read [SYM]' },
  { name: 'mt-screen', description: 'Ranked screen with skill tag: /mt-screen [N] [--factors a,b]' },
] as const

/** Register each command on its own: one the engine refuses (a user command of that name) is noted, never fatal. */
async function registerCommands($: Api): Promise<void> {
  const refused: string[] = []
  for (const c of COMMANDS) {
    try {
      await $.command.register({ name: c.name, description: c.description })
    } catch (error) {
      refused.push(c.name)
      $.ui.log(`mt-terminal: /${c.name} unavailable: ${String(error)}`, { to: 'debug' })
    }
  }
  await update($, unavailableAtom, () => refused.join(' '))
}

export const register: Register = (on, options) => {
  isAnimationOn = options.animation !== false
  focus = symbolOr(options.focus, DEFAULT_FOCUS)
  insiderSym = symbolOr(options.insider, DEFAULT_INSIDER)

  on('session.start', async ($, e, next) => {
    // A new session starts with nothing in flight.
    isRefreshing = false
    ticks = 0
    lastStatus = ''
    await registerCommands($)

    try {
      if (unpainted !== undefined) $.ui.toast(unpainted)
      await $.theme.set(LOOK)
    } catch (error) {
      $.ui.log(`mt-terminal: theme not set: ${String(error)}`, { to: 'debug' })
    }

    try {
      const noColor = await $.env.get('NO_COLOR')
      const mtColor = await $.env.get('MT_COLOR')
      await setColorless($, (noColor !== undefined && noColor !== '') || mtColor === '0')
    } catch {
      // No env: draw in color.
    }

    void refresh($)
    try {
      $.clock.every(REFRESH_MS, () => void refresh($))
    } catch (error) {
      $.ui.log(`mt-terminal: no refresh timer: ${String(error)}`, { to: 'debug' })
    }

    // Decoration clock: only while animation is on and color can be drawn, and only while
    // something moves: the spinner and a slow shimmer loop while a refresh runs, one shimmer
    // pass when data arrives. Nothing else redraws. The status line gets a spinner mark in
    // front of its text while a refresh runs; its text is never changed by the clock.
    if (isAnimationOn) {
      try {
        $.clock.every(TICK_MS, async () => {
          if (isColorless) return
          ticks += 1
          if (isRefreshing && lastStatus !== '' && ticks % 2 === 0) $.ui.status(`${spinnerGlyph(ticks / 2)} ${lastStatus}`)
          const from = await read($, sweepAtom)
          const at = await read($, frameAtom)
          if (!isRefreshing && at - from >= SWEEP_FRAMES) return
          if (!(await isPaneShown($))) return
          await update($, frameAtom, n => n + 1)
        })
      } catch (error) {
        $.ui.log(`mt-terminal: no animation timer: ${String(error)}`, { to: 'debug' })
      }
    }

    return next(e)
  })

  // ---- slash commands: each answers from the real command's output ----
  on('command.run', { command: 'mt' }, async ($, e) => {
    if (e.presentation.isColorless === true) await setColorless($, true)
    const opened = await $.ui.open({ id: PANE, title: 'Terminal', focus: true })
    if (opened.isPlaced) {
      // The pane draws what it has at once and redraws when the refresh lands.
      await refresh($, true)

      return { text: 'Terminal pane opened and refreshed.' }
    }
    const run = await mt($, ['mosaic'])

    return { text: run.missing ? missingText(errorText(run.stderr)) : run.stdout.trim() || errorText(run.stderr) }
  })

  on('command.run', { command: 'mt-quote' }, async ($, e) => {
    const { symbols, rejected } = parseSymbols(e.args)
    if (symbols.length === 0) {
      return { text: `Usage: /mt-quote SYM [SYM ...]${rejected.length > 0 ? `  (not a symbol: ${rejected.join(' ')})` : ''}` }
    }
    const run = await mt($, ['q', ...symbols])
    if (run.missing) return { text: missingText(errorText(run.stderr)) }
    const note = rejected.length > 0 ? `\nskipped: ${rejected.join(' ')}` : ''

    return { text: (run.stdout.trim() || errorText(run.stderr) || `mt q failed (exit ${run.code})`) + note }
  })

  on('command.run', { command: 'mt-forecast' }, async ($, e) => {
    const { symbols } = parseSymbols(e.args, 1)
    const sym = symbols[0] ?? focus
    const run = await mt($, ['forecast', sym])
    if (run.missing) return { text: missingText(errorText(run.stderr)) }
    const loads = loadFailures(run.stderr)
    if (isCommandAbsent(run.stderr, run.code)) return { text: loads.length > 0 ? `mt forecast ${sym} failed: ${loads.join('; ')}` : 'forecast n/a: this mt has no `forecast` command.' }
    if (!run.ok && run.stdout.trim() === '') return { text: `mt forecast ${sym} failed: ${errorText(run.stderr) || `exit ${run.code}`}` }

    return { text: run.stdout.trim() }
  })

  on('command.run', { command: 'mt-verify' }, async $ => {
    const run = await mt($, ['verify'], 180_000)
    if (run.missing) return { text: missingText(errorText(run.stderr)) }
    const v = verifyVerdict(run.stdout, run.code)
    const head = `mt verify: ${v.verdict}  (${v.pass} pass, ${v.warn} warn, ${v.fail} fail)`

    return { text: `${head}\n${run.stdout.trim() || errorText(run.stderr)}` }
  })

  on('command.run', { command: 'mt-read' }, async ($, e) => {
    const { symbols } = parseSymbols(e.args, 1)
    const errors: string[] = []
    const result = await got($, ['read', ...(symbols[0] === undefined ? ['--market'] : [symbols[0]])], errors, 'read', true)
    if (result.missing) return { text: missingText(result.detail) }
    const slot = toSlot(result, buildRead)
    if (slot.status === 'absent') return { text: 'read n/a: this mt has no `read` command.' }
    if (slot.status === 'error') return { text: `mt read failed: ${slot.message}` }
    if (slot.status !== 'ok') return { text: 'mt read: no output' }
    const warn = ((result.raw as { warnings?: unknown }).warnings as unknown[] | undefined) ?? []
    const warnText = warn.filter((w): w is string => typeof w === 'string').map(w => `\n⚠ ${w}`).join('')

    return { text: readPlain({ headline: slot.view.headline, bullets: sortBullets(slot.view) }, slot.view.asOf) + warnText }
  })

  on('command.run', { command: 'mt-screen' }, async ($, e) => {
    const { n, factors, rejected } = parseScreenArgs(e.args)
    if (rejected.length > 0) return { text: `Usage: /mt-screen [N] [--factors a,b]  (not accepted: ${rejected.join(' ')})` }
    const result = await runScreen($, factors.length > 0 ? ['--factors', factors.join(',')] : [])
    if (result.missing) return { text: missingText(result.detail) }
    const slot = toSlot(result, buildScreen)
    if (slot.status === 'absent') return { text: 'screen n/a: this mt has no `screen` command.' }
    if (slot.status === 'error') return { text: `mt screen failed: ${slot.message}` }
    if (slot.status !== 'ok') return { text: 'mt screen: no output' }
    const warn = ((result.raw as { warnings?: unknown }).warnings as unknown[] | undefined) ?? []
    const warnText = warn.filter((w): w is string => typeof w === 'string').map(w => `\n⚠ ${w}`).join('')

    return { text: screenPlain(slot.view, n ?? 25) + warnText }
  })

  // ---- the system prompt: Claude knows and shows mt while the mod is loaded ----
  on('prompt.compose', async ($, e, next) => {
    const composed = await next(e)

    return { sections: [...composed.sections, { id: 'mt-terminal:guide', text: GUIDE, scope: 'session' as const }] }
  })

  // ---- the band above the prompt ----
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) return next(e)
    const snap = await read($, snapshot)
    const now = await $.clock.now()
    const { Box } = $.ui.resolve(e)
    const width = e.props.bodyColumns - 2

    return (
      <Box flexDirection="column" backgroundColor={C.surface} paddingX={1}>
        {line($, e, bandSegments(snap, now), width)}
      </Box>
    )
  })

  // ---- the Terminal pane ----
  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const snap: Snapshot | null = await read($, snapshot)
    const tabValue = await read($, tabAtom)
    const tab = isTab(tabValue) ? tabValue : 'now'
    const isAnimated = isAnimationOn && !(await read($, colorlessAtom))
    const frame = isAnimated ? await read($, frameAtom) : 0
    const from = await read($, sweepAtom)
    const isLoading = await read($, loadingAtom)
    const unavailable = (await read($, unavailableAtom)).split(' ').filter(n => n !== '')
    const now = await $.clock.now()
    const width = Math.max(20, e.props.bodyColumns - 2)
    const row = (segs: readonly Seg[]) => line($, e, segs, width)
    const sweep = (n: number, isLoop: boolean) => sweepOf(isAnimated, isLoop, frame, from, n)

    // A calm title in purple; a spinner and a slow shimmer loop while loading, one shimmer pass when data lands.
    const ageMs = snap === null ? 0 : now - snap.fetchedAt
    const asOf = snap?.meta.s1?.asOf ?? ''
    const titleSweep = sweep(TITLE.length, isLoading)
    const header = (
      <Text wrap="truncate">
        {isLoading && isAnimated && (
          <Text color={C.orchid} bold>
            {`${spinnerGlyph(frame)} `}
          </Text>
        )}
        {shimmerSegs(TITLE, titleSweep?.frame ?? 0, titleSweep !== undefined, C.bright, '#ffffff', true, titleSweep?.speed).map(s => (
          <Text color={s.color ?? C.bright} bold>
            {s.text}
          </Text>
        ))}
        <Text color={C.faint}>{asOf === '' ? '' : `  S1 ${asOf}`}</Text>
        {ageMs > 12 * 60 * 1000 && (
          <Text color={C.warn} bold>
            {`  STALE ${Math.round(ageMs / 60000)}m`}
          </Text>
        )}
      </Text>
    )

    const tabs = (
      <Box flexWrap="wrap" gap={1}>
        {TABS.map(t => (
          <Button key={`tab-${t.id}`} plain label={t.id === tab ? `${t.label}\u25C2` : t.label} hotkey={t.key} dimColor={t.id !== tab} onPress={() => update($, tabAtom, () => t.id)} />
        ))}
      </Box>
    )
    const notes = unavailable.map(n => (
      <Text color={C.faint}>{`command /${n} unavailable`}</Text>
    ))

    if (snap === null) {
      return (
        <Box flexDirection="column" backgroundColor={C.bg} paddingX={1}>
          {header}
          {tabs}
          {notes}
          {row([{ text: isAnimated ? spinnerGlyph(frame) : '…', color: C.orchid, bold: true }, { text: ' loading', color: C.muted }])}
        </Box>
      )
    }

    const sections = snap.mtMissing ? [] : tabSections(tab, snap, { width, nowMs: now, focus, isLoading })
    // mt's own words for a module that failed to load or an mt that would not start.
    const failures = snap.errors.filter(m => m.startsWith('module: ') || m.startsWith('spawn: '))

    return (
      <Box flexDirection="column" backgroundColor={C.bg} paddingX={1}>
        {header}
        {tabs}
        {snap.mtMissing && <Text color={C.warn}>{MT_MISSING_HINT}</Text>}
        {failures.map(m => row([{ text: `✖ ${m}`, color: C.down }]))}
        {notes}
        {sections.map(s => (
          <Box flexDirection="column">
            {row(ruleSegs(s.title, width, frame, isAnimated, { isPending: s.pending, ...(isLoading && !s.pending ? {} : { sweep: sweep(s.title.length, isLoading) }) }))}
            {s.lines.map(l => row(l))}
            {s.foot.map(l => row(l))}
          </Box>
        ))}
        <Box gap={1}>
          <Button key="refresh" plain label="Refresh" hotkey="r" onPress={() => refresh($, true)} />
          {tab === 'acc' && <Button key="run-verify" plain label="Verify" hotkey="v" onPress={() => runVerify($)} />}
          {tab === 'screen' && <Button key="run-screen" plain label="Screen" hotkey="s" onPress={() => void runScreen($)} />}
          <Text color={C.faint}>{`${Math.max(0, Math.round(ageMs / 1000))}s ago  ${snap.warnings.length + snap.errors.length} warnings`}</Text>
        </Box>
      </Box>
    )
  })
}
