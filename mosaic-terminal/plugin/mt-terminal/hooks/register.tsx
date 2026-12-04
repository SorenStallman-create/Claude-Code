import { atom, read, update } from 'claude-code'
import type { Hook, Register } from 'claude-code'

import type { ForecastSlot, Snapshot } from '../types'
import {
  C,
  MT_MISSING_HINT,
  armsLines,
  bandSegments,
  buildForecast,
  buildSnapshot,
  classifyRunError,
  eventSegs,
  fitSegs,
  forecastLines,
  fmtNum,
  isCommandAbsent,
  lastLine,
  macroSegs,
  parseJson,
  parseSymbols,
  quoteSegs,
  statusText,
  verifyVerdict,
} from './format.js'
import type { Seg } from './format.js'
import { LOOK, unpainted } from './look.js'

type Api = Parameters<Hook<'session.start'>>[0]

const PANE = 'terminal'
const REFRESH_MS = 5 * 60 * 1000
const FORECAST_SYMBOL = 'QQQ'

// Display state only: the last output of read-only `mt` commands. Bump the tag when
// the Snapshot fields change; an older stored value is declined and refetched.
const snapshot = atom({ plugin: 'mt-terminal', key: 'snapshot' } as const, null, {
  shape: 'snapshot-1',
})

type Run = {
  ok: boolean
  code: number
  stdout: string
  stderr: string
  missing: boolean
  timedOut: boolean
}

/** Run `mt <args>` (always read-only; no shell). Never throws. */
async function mt($: Api, args: readonly string[], timeoutMs = 60_000): Promise<Run> {
  try {
    const r = await $.process.run(['mt', ...args], { timeoutMs })
    return { ok: r.exitCode === 0, code: r.exitCode, stdout: r.stdout, stderr: r.stderr, missing: false, timedOut: false }
  } catch (error) {
    const kind = classifyRunError(String(error))

    return { ok: false, code: -1, stdout: '', stderr: String(error), missing: kind === 'missing', timedOut: kind === 'timeout' }
  }
}

async function mtJson($: Api, args: readonly string[], errors: string[], name: string): Promise<{ raw: unknown; missing: boolean }> {
  const run = await mt($, [...args, '--json'])
  if (run.missing) return { raw: null, missing: true }
  const raw = parseJson(run.stdout)
  if (raw === null) {
    errors.push(`${name}: ${run.timedOut ? 'timed out' : lastLine(run.stderr) || `exit ${run.code}`}`)
  }

  return { raw, missing: false }
}

async function fetchForecast($: Api, errors: string[]): Promise<ForecastSlot> {
  const run = await mt($, ['forecast', FORECAST_SYMBOL, '--json'])
  if (run.missing) return { status: 'absent' }
  if (isCommandAbsent(run.stderr, run.code)) return { status: 'absent' }
  const raw = parseJson(run.stdout)
  if (raw === null) {
    const message = run.timedOut ? 'timed out' : lastLine(run.stderr) || `exit ${run.code}`
    errors.push(`forecast: ${message}`)

    return { status: 'error', message }
  }

  return buildForecast(raw, FORECAST_SYMBOL)
}

let isRefreshing = false

async function refresh($: Api): Promise<void> {
  if (isRefreshing) return
  isRefreshing = true
  try {
    const errors: string[] = []
    const [s1, band, watch, macro, cal, arms, forecast] = await Promise.all([
      mtJson($, ['s1'], errors, 's1'),
      mtJson($, ['q', 'SPY', 'QQQ', 'VIX'], errors, 'quotes'),
      mtJson($, ['watch'], errors, 'watch'),
      mtJson($, ['macro'], errors, 'macro'),
      mtJson($, ['cal', '--days', '7'], errors, 'cal'),
      mtJson($, ['arms'], errors, 'arms'),
      fetchForecast($, errors),
    ])
    const mtMissing = s1.missing && band.missing && macro.missing
    const snap = buildSnapshot({
      now: await $.clock.now(),
      mtMissing,
      s1: s1.raw,
      band: band.raw,
      watch: watch.raw,
      macro: macro.raw,
      cal: cal.raw,
      arms: arms.raw,
      forecast: mtMissing ? { status: 'absent' } : forecast,
      errors: mtMissing ? [] : errors,
    })
    await update($, snapshot, () => snap)
    $.ui.status(statusText(snap))
  } catch (error) {
    $.ui.log(`mt-terminal: refresh failed: ${String(error)}`, { to: 'debug' })
  } finally {
    isRefreshing = false
  }
}

const GUIDE = [
  'The mt market terminal is loaded (read-only CLI on PATH; add --json for machine output).',
  'Commands: mt q SYMS | chart SYM | tech SYM | fund SYM | macro | rates | cal --days N | news SYM | filings/insider/13f/congress/cftc/short/crypto | s1 [--verify] | arms | mosaic | forecast SYM | verify.',
  'Slash commands: /mt (Terminal pane), /mt-quote SYM, /mt-forecast SYM, /mt-verify.',
  'Accuracy rules: cite the as-of date and source of every number you quote and surface every `warnings` entry and any DATA CHECK WARN/FAIL instead of hiding it; run `mt verify` before relying on numbers in an important answer; a forecast is a range with a track record, not a promise, so state its n and coverage.',
  'Never place orders or automate a broker. An S1 state flip is a ticket for Soren to place by hand; you only report it.',
].join('\n')

/** Render a list of colored segments as nested Text on one truncated row. */
function line($: Api, e: Parameters<Hook<'ui.render'>>[1], segs: readonly Seg[], width: number) {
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

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'mt', description: 'Open the mt Terminal pane (S1, quotes, macro, calendar, arms, forecast)' })
    await $.command.register({ name: 'mt-quote', description: 'Quote one or more symbols with mt: /mt-quote QQQ NVDA' })
    await $.command.register({ name: 'mt-forecast', description: 'Forecast with its track record from mt forecast: /mt-forecast QQQ' })
    await $.command.register({ name: 'mt-verify', description: 'Run mt verify (cross-source accuracy checks) and show pass/fail' })

    try {
      if (unpainted !== undefined) $.ui.toast(unpainted)
      await $.theme.set(LOOK)
    } catch (error) {
      $.ui.log(`mt-terminal: theme not set: ${String(error)}`, { to: 'debug' })
    }

    void refresh($)
    try {
      $.clock.every(REFRESH_MS, () => void refresh($))
    } catch (error) {
      $.ui.log(`mt-terminal: no refresh timer: ${String(error)}`, { to: 'debug' })
    }

    return next(e)
  })

  // ---- slash commands: each answers from the real command's output ----
  on('command.run', { command: 'mt' }, async $ => {
    const opened = await $.ui.open({ id: PANE, title: 'Terminal', focus: true })
    if (opened.isPlaced) {
      // The pane draws what it has at once and redraws when the refresh lands.
      await refresh($)

      return { text: 'Terminal pane opened and refreshed.' }
    }
    const run = await mt($, ['mosaic'])

    return { text: run.missing ? MT_MISSING_HINT : run.stdout.trim() || lastLine(run.stderr) }
  })

  on('command.run', { command: 'mt-quote' }, async ($, e) => {
    const { symbols, rejected } = parseSymbols(e.args)
    if (symbols.length === 0) {
      return { text: `Usage: /mt-quote SYM [SYM ...]${rejected.length > 0 ? `  (not a symbol: ${rejected.join(' ')})` : ''}` }
    }
    const run = await mt($, ['q', ...symbols])
    if (run.missing) return { text: MT_MISSING_HINT }
    const note = rejected.length > 0 ? `\nskipped: ${rejected.join(' ')}` : ''

    return { text: (run.stdout.trim() || lastLine(run.stderr) || `mt q failed (exit ${run.code})`) + note }
  })

  on('command.run', { command: 'mt-forecast' }, async ($, e) => {
    const { symbols } = parseSymbols(e.args, 1)
    const sym = symbols[0] ?? FORECAST_SYMBOL
    const run = await mt($, ['forecast', sym])
    if (run.missing) return { text: MT_MISSING_HINT }
    if (isCommandAbsent(run.stderr, run.code)) return { text: 'forecast lab not installed (this mt has no `forecast` command).' }
    if (!run.ok && run.stdout.trim() === '') return { text: `mt forecast ${sym} failed: ${lastLine(run.stderr) || `exit ${run.code}`}` }

    return { text: run.stdout.trim() }
  })

  on('command.run', { command: 'mt-verify' }, async $ => {
    const run = await mt($, ['verify'], 180_000)
    if (run.missing) return { text: MT_MISSING_HINT }
    const v = verifyVerdict(run.stdout, run.code)
    const head = `mt verify: ${v.verdict}  (${v.pass} pass, ${v.warn} warn, ${v.fail} fail)`

    return { text: `${head}\n${run.stdout.trim() || lastLine(run.stderr)}` }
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

    return (
      <Box backgroundColor={C.surface} paddingX={1}>
        {line($, e, bandSegments(snap, now), e.props.bodyColumns - 2)}
      </Box>
    )
  })

  // ---- the Terminal pane ----
  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const snap: Snapshot | null = await read($, snapshot)
    const now = await $.clock.now()
    const width = Math.max(20, e.props.bodyColumns - 2)
    const row = (segs: readonly Seg[]) => line($, e, segs, width)
    const heading = (label: string) => (
      <Text color={C.bright} bold>
        {label}
      </Text>
    )

    if (snap === null) {
      return (
        <Box flexDirection="column" backgroundColor={C.bg} paddingX={1}>
          <Text color={C.muted}>Loading mt data...</Text>
        </Box>
      )
    }

    return (
      <Box flexDirection="column" backgroundColor={C.bg} paddingX={1}>
        <Box backgroundColor={C.deep} paddingX={1}>
          <Text color="#ffffff" bold wrap="truncate">
            {`MT TERMINAL  S1 as of ${snap.s1?.asOf || 'n/a'}`}
          </Text>
        </Box>
        {snap.mtMissing && <Text color={C.warn}>{MT_MISSING_HINT}</Text>}

        {heading('S1')}
        {row([
          { text: snap.s1?.line ?? 'S1 n/a', color: C.text, bold: true },
          ...(snap.s1?.provisional === true ? [{ text: '  provisional', color: C.muted }] : []),
        ])}
        {snap.s1 !== null && row([{ text: snap.s1.dataCheckMessage, color: snap.s1.dataCheck === 'OK' ? C.muted : C.warn }])}

        {heading('Watchlist')}
        {snap.watch.length === 0 && <Text color={C.muted}>no quotes</Text>}
        {snap.watch.map(q => row(quoteSegs(q)))}

        {heading('Macro')}
        {row(macroSegs(snap.macro))}

        {heading('Next 7 days')}
        {snap.events.length === 0 && <Text color={C.muted}>no events</Text>}
        {snap.events.map(ev => row(eventSegs(ev)))}

        {heading('Paper arms')}
        {armsLines(snap.arms).map(l => row(l))}

        {heading(`Forecast ${FORECAST_SYMBOL}`)}
        {snap.forecast.status === 'absent' && <Text color={C.muted}>forecast lab not installed</Text>}
        {snap.forecast.status === 'error' && <Text color={C.warn}>{`forecast failed: ${snap.forecast.message}`}</Text>}
        {snap.forecast.status === 'ok' && forecastLines(snap.forecast.view, width).map(l => row(l))}

        {snap.warnings.length + snap.errors.length > 0 && heading('Warnings')}
        {[...snap.warnings, ...snap.errors].slice(0, 8).map(w => row([{ text: `⚠ ${w}`, color: C.warn }]))}

        <Box marginTop={1}>
          <Button key="refresh" label="Refresh" onPress={() => refresh($)} />
          <Text color={C.muted}>{`  updated ${Math.max(0, Math.round((now - snap.fetchedAt) / 1000))}s ago  ${fmtNum(snap.warnings.length, 0)} warnings`}</Text>
        </Box>
      </Box>
    )
  })
}
