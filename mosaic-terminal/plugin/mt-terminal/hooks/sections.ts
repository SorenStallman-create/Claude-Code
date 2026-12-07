// The pane's tabs as plain data: each tab is a list of sections, each section lines of colored
// segments plus a footer (source, as-of, STALE, warnings). Pure: a snapshot in, lines out.
// Every number is formatted by the functions in format.ts; the text comes from mt's own
// strings. Nothing here is animated.
import type { ArmsView, ForecastSlot, ForecastView, ScreenView, SectionMeta, Slot, Snapshot, VerifyView } from '../types'
import {
  C,
  cellsToSegs,
  coverageColor,
  deltaColor,
  divBarSegs,
  eventSegs,
  exitGaugeCells,
  flowBarSegs,
  fmtBp,
  fmtCompact,
  fmtNum,
  fmtPct,
  fmtPlainPct,
  fmtSigned,
  forecastLines,
  tailSegs,
  fix,
  gaugeSegs,
  gradeBadge,
  isQuoteStale,
  pctSeg,
  quoteSegs,
  rangeBarCells,
  shortSource,
  sortBullets,
  spark,
  zStripSegs,
} from './format.js'
import type { Seg } from './format.js'
import { bar, dimCells, dimSegs } from './bars.js'
import { bandStrip, bandSummary, coneChart, coverageSegs, densityStrip, pitSegs, reliabilityRows } from './charts.js'

export type Line = Seg[]
/** `pending` is true while the section's data is still on its way (the title shows a spinner). */
export type Section = { title: string; lines: Line[]; foot: Line[]; pending: boolean }
export type Ctx = { width: number; nowMs: number; focus: string; isLoading?: boolean }

export const TABS = [
  { id: 'now', label: 'Now', key: '1' },
  { id: 'mkts', label: 'Mkts', key: '2' },
  { id: 'macro', label: 'Macro', key: '3' },
  { id: 'flows', label: 'Flows', key: '4' },
  { id: 'fcst', label: 'Fcst', key: '5' },
  { id: 's1', label: 'S1', key: '6' },
  { id: 'cal', label: 'Cal', key: '7' },
  { id: 'news', label: 'News', key: '8' },
  { id: 'screen', label: 'Screen', key: '9' },
  { id: 'acc', label: 'Acc', key: '0' },
] as const

export type TabId = (typeof TABS)[number]['id']

export const isTab = (id: string): id is TabId => TABS.some(t => t.id === id)

const muted = (text: string): Seg => ({ text, color: C.muted })
const faint = (text: string): Seg => ({ text, color: C.faint })
const gap: Seg = { text: '  ' }
const clamp = (n: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, n))
const errLine = (name: string, message: string): Line => [{ text: `✖ ${name}: ${message}`, color: C.down }]
const none = (text: string): Line => [muted(text)]

// ---------- footers: source, as-of, STALE, warnings ----------
/** `src Yahoo Finance chart API · as of 2026-12-03 · STALE`, then each warning on its own row. */
export function footLines(name: string, meta: SectionMeta | undefined): Line[] {
  if (meta === undefined) return []
  if (meta.error !== '') return []
  const isBare = meta.source === '' && name === 'verify'
  const head: Line = [faint(isBare ? name : `${name} `), ...(isBare ? [] : [faint(meta.source === '' ? 'src n/a' : shortSource(meta.source))])]
  if (meta.asOf !== '') head.push(faint(` · as of ${meta.asOf}`))
  else if (meta.retrieved !== '') head.push(faint(` · got ${meta.retrieved}`))
  if (meta.stale) head.push({ text: '  STALE', color: C.warn, bold: true })
  return [head, ...meta.warnings.map((w): Line => [{ text: `⚠ ${w}`, color: C.warn }])]
}

function section(title: string, lines: Line[], ...foots: Array<[string, SectionMeta | undefined]>): Section {
  return { title, lines, foot: foots.flatMap(([name, meta]) => footLines(name, meta)), pending: false }
}

/** Show mt's error text in place of the values when the command failed. */
function guard(name: string, meta: SectionMeta | undefined, draw: () => Line[]): Line[] {
  if (meta !== undefined && meta.error !== '') return [errLine(name, meta.error)]
  return draw()
}

function slotLines<T>(name: string, meta: SectionMeta | undefined, slot: Slot<T> | ForecastSlot, draw: (v: T) => Line[], absent: string): Line[] {
  if (slot.status === 'error') return [errLine(name, slot.message)]
  if (meta !== undefined && meta.error !== '') return [errLine(name, meta.error)]
  if (slot.status === 'absent') return [none(absent)]
  if (slot.status === 'idle') return [none(`${name}: not run`)]
  return draw(slot.view as T)
}

// ---------- the tag strip ----------
/** `RISK-ON | VOL p42` -> segments `RISK-ON │ VOL p42`: mt's tokens, our separators. */
export function tagStrip(headline: string): Seg[] {
  const tokens = headline.split('|').map(t => t.trim()).filter(t => t !== '')
  const out: Seg[] = []
  tokens.forEach((t, i) => {
    if (i > 0) out.push({ text: ' │ ', color: C.border })
    out.push({ text: t, color: C.text, bold: true })
  })
  return out
}

function readLines(snap: Snapshot, max: number): Line[] {
  return slotLines(
    'read',
    snap.meta.read,
    snap.read,
    view => {
      const lines: Line[] = []
      if (view.headline !== '') lines.push(tagStrip(view.headline))
      const rows = sortBullets(view)
      for (const b of rows.slice(0, max)) {
        const badge = gradeBadge(b.grade)
        const isDim = b.grade === 'no-edge' || b.grade === 'unknown'
        const line: Line = [{ text: badge.text, color: badge.color, bold: b.grade === 'tested' }, { text: ' ' }, { text: b.text, color: isDim ? C.faint : C.text }]
        if (b.area !== '') line.push(faint(` ${b.area}`))
        if (b.grade === 'no-edge') line.push(faint('  no demonstrated edge'))
        lines.push(line)
      }
      if (rows.length > max) lines.push([faint(`+${rows.length - max} more  /mt-read`)])
      return lines
    },
    'read n/a (no mt read)',
  )
}

// ---------- S1 ----------
function s1Lines(snap: Snapshot, width: number): Line[] {
  return guard('s1', snap.meta.s1, () => {
    const v = snap.s1
    if (v === null) return [none('s1 n/a')]
    const lines: Line[] = [[{ text: v.line, color: C.text, bold: true }, ...(v.provisional ? [muted('  provisional')] : [])]]
    const cells = exitGaugeCells({ price: v.qqq, exitLine: v.exitLine, reentryLine: v.reentryLine, hi12: v.hi12 }, clamp(width - 4, 12, 56))
    if (cells.length > 0) {
      lines.push(cellsToSegs(cells))
      lines.push([
        { text: 'X ', color: C.down },
        muted(`exit ${fmtNum(v.exitLine)}`),
        { text: '  ● ', color: C.text },
        muted(fmtNum(v.qqq)),
        { text: '  R ', color: C.warn },
        muted(`re-entry ${fmtNum(v.reentryLine)}`),
        { text: '  H ', color: C.bright },
        muted(`12m high ${fmtNum(v.hi12)}`),
      ])
    }
    lines.push([
      muted('to exit '),
      { text: fmtPct(v.dropToExitPct, 2), color: deltaColor(v.dropToExitPct) },
      muted('  to re-entry '),
      { text: fmtPct(v.riseToReentryPct, 2), color: deltaColor(v.riseToReentryPct) },
      muted('  dd '),
      { text: fmtPct(v.ddPct, 2), color: deltaColor(v.ddPct) },
    ])
    if (v.dataCheck !== '' && v.dataCheck !== 'OK') lines.push([{ text: v.dataCheckMessage || `DATA ${v.dataCheck}`, color: C.warn }])
    return lines
  })
}

// ---------- events ----------
function eventLines(snap: Snapshot, onlyImportant: boolean, max: number): Line[] {
  return guard('cal', snap.meta.cal, () => {
    const rows = snap.events.filter(e => !onlyImportant || e.importance === 'high' || e.importance === 'medium').slice(0, max)
    if (rows.length === 0) return [none(onlyImportant ? 'none high/med' : 'no events')]
    return rows.map(eventSegs)
  })
}

// ---------- rates and macro ----------
const spreadBar = (bp: number | null, w: number): Seg[] => divBarSegs(bp, 150, w)

function spreadLines(snap: Snapshot, w: number): Line[] {
  const m = snap.macro
  if (m === null) return [none('macro n/a')]
  return m.spreads.map((s): Line => [
    { text: s.key.padEnd(6), color: C.bright },
    { text: fmtBp(s.bp).padStart(6) },
    { text: ` ${fmtBp(s.chgBp)}`.padEnd(6), color: deltaColor(s.chgBp, 0) },
    gap,
    ...spreadBar(s.bp, w),
    faint(' ±150bp'),
  ])
}

function ratesNow(snap: Snapshot, w: number): Line[] {
  return guard('macro', snap.meta.macro, () => {
    const m = snap.macro
    if (m === null) return [none('macro n/a')]
    const lines: Line[] = [
      [
        muted('10y '),
        { text: m.y10 === null ? '-' : `${fix(m.y10, 2)}%` },
        { text: ` ${fmtBp(m.y10Chg)}`, color: deltaColor(m.y10Chg, 0) },
        ...m.other.filter(o => o.label.startsWith('Fed funds') || o.label.startsWith('HY')).flatMap((o): Seg[] => [
          muted(`   ${o.label.startsWith('HY') ? 'HY OAS' : 'FF'} `),
          { text: `${fmtNum(o.value, 2)}${o.unit}` },
          ...(o.stale ? [{ text: ' STALE', color: C.warn, bold: true }] : []),
        ]),
      ],
      ...spreadLines(snap, w),
    ]
    return lines
  })
}

function yieldLines(snap: Snapshot, w: number): Line[] {
  return guard('rates', snap.meta.rates, () => {
    const r = snap.rates
    if (r === null) return [none('rates n/a')]
    const top = Math.max(1, Math.ceil(Math.max(...r.tenors.map(t => t.latest ?? 0))))
    const lines: Line[] = [[faint(`tenor  yield   0..${top}%`.padEnd(w - 34)), faint('1w ±30bp')]]
    for (const t of r.tenors) {
      lines.push([
        { text: t.tenor.padEnd(4), color: C.bright },
        { text: (t.latest === null ? '-' : `${fix(t.latest, 2)}%`).padStart(6) },
        gap,
        { text: bar(t.latest === null ? Number.NaN : t.latest / top, 14), color: C.accent },
        gap,
        ...divBarSegs(t.chg1wBp, 30, 11),
        { text: ` ${fmtBp(t.chg1wBp)}`.padEnd(6), color: deltaColor(t.chg1wBp, 0) },
        muted(` 1m ${fmtBp(t.chg1mBp)}`),
        muted(` 1y ${fmtBp(t.chg1yBp)}`),
      ])
    }
    if (r.shape !== '') lines.push([muted('shape '), { text: r.shape, color: C.accent }, muted('  1y ago '), faint(r.shape1y)])
    return lines
  })
}

function marketLines(snap: Snapshot): Line[] {
  return guard('macro', snap.meta.macro, () => {
    const m = snap.macro
    if (m === null) return [none('macro n/a')]
    const lines: Line[] = []
    for (const k of m.markets) {
      lines.push([
        { text: k.label.slice(0, 9).padEnd(10), color: C.bright },
        { text: fmtNum(k.value, 2).padStart(10) },
        { text: ` ${fmtPct(k.chgPct)}`.padEnd(9), color: deltaColor(k.chgPct) },
        ...divBarSegs(k.chgPct, 5, 11),
        ...(k.stale ? [{ text: ' STALE', color: C.warn, bold: true }] : []),
      ])
    }
    for (const o of m.other) {
      lines.push([
        { text: o.label.slice(0, 16).padEnd(17), color: C.bright },
        { text: `${fmtNum(o.value, 2)}${o.unit}`.padStart(7) },
        { text: ` ${fmtBp(o.chgBp)}`, color: deltaColor(o.chgBp, 0) },
        faint(`  ${o.asOf}`),
        ...(o.stale ? [{ text: ' STALE', color: C.warn, bold: true }] : []),
      ])
    }
    if (m.fearGreed !== null) {
      lines.push([
        { text: `F&G ${m.fearGreed.index}`.padEnd(8), color: C.bright },
        { text: fmtNum(m.fearGreed.value, 0).padStart(3) },
        gap,
        ...gaugeSegs(m.fearGreed.value, 12),
        muted(` ${m.fearGreed.label}`),
      ])
    }
    return lines
  })
}

// ---------- positioning ----------
const isExtreme = (p: number | null): boolean => p !== null && (p >= 90 || p <= 10)

function cftcLines(snap: Snapshot, onlyExtremes: boolean): Line[] {
  return slotLines(
    'cftc',
    snap.meta.cftc,
    snap.extras.cftc,
    view => {
      const lines: Line[] = []
      for (const k of view.contracts) {
        const groups = k.groups.filter(g => !onlyExtremes || isExtreme(g.pctile))
        if (groups.length === 0) continue
        if (!onlyExtremes) lines.push([{ text: k.label, color: C.bright, bold: true }, faint(`  OI ${fmtCompact(k.openInterest)}  ${k.date}`)])
        for (const g of groups) {
          lines.push([
            ...(onlyExtremes ? [{ text: `${k.label.slice(0, 14).padEnd(15)}`, color: C.bright }] : [{ text: '  ' }]),
            muted(g.group.padEnd(9)),
            { text: `p${fix(g.pctile ?? Number.NaN, 0)}`.padEnd(5), color: isExtreme(g.pctile) ? C.hot : C.text },
            ...gaugeSegs(g.pctile, 10),
            { text: ` ${isExtreme(g.pctile) ? '◆' : ' '} `, color: C.hot },
            { text: fmtSigned(g.net, 0).padStart(10) },
            muted(` ${fmtPct(g.netPctOi, 1)} OI`),
            { text: ` ${fmtSigned(g.chg, 0)}`, color: deltaColor(g.chg, 0) },
          ])
        }
      }
      if (lines.length === 0) lines.push(none(onlyExtremes ? 'none at p>=90 / p<=10' : 'no contracts'))
      return lines
    },
    'cftc n/a',
  )
}

function shortLines(snap: Snapshot): Line[] {
  return slotLines(
    'short',
    snap.meta.short,
    snap.extras.short,
    view =>
      view.tickers.map((t): Line => [
        { text: t.ticker.padEnd(6), color: C.bright },
        { text: fmtPlainPct(t.ratioPct, 1).padStart(6) },
        gap,
        ...gaugeSegs(t.ratioPct, 10),
        gap,
        { text: spark(t.history), color: C.accent },
        faint(`  ${fmtCompact(t.shortVolume)}/${fmtCompact(t.totalVolume)}  ${t.date}`),
      ]),
    'short n/a',
  )
}

function insiderLines(snap: Snapshot): Line[] {
  return slotLines(
    'insider',
    snap.meta.insider,
    snap.extras.insider,
    v => {
      const lines: Line[] = [
        [
          { text: v.sym.padEnd(6), color: C.bright },
          muted(`${v.windowDays ?? '-'}d  buy `),
          { text: `$${fmtCompact(v.buyValue)}`, color: C.up },
          muted('  sell '),
          { text: `$${fmtCompact(v.sellValue)}`, color: C.down },
          muted('  net '),
          { text: `${(v.netValue ?? 0) < 0 ? '-' : ''}$${fmtCompact(Math.abs(v.netValue ?? Number.NaN))}`, color: deltaColor(v.netValue, 0) },
        ],
        [
          { text: '      ' },
          ...flowBarSegs(v.buyValue, v.sellValue, 15),
          muted(`  ${v.buyCount ?? '-'} buys  ${v.sellCount ?? '-'} sells  ${v.sell10b51Count ?? '-'} on 10b5-1`),
        ],
      ]
      for (const t of v.latest) {
        lines.push([faint(`${t.filed}  `), { text: t.code === 'S' ? 'S ' : t.code === 'P' ? 'P ' : `${t.code} `, color: t.code === 'P' ? C.up : t.code === 'S' ? C.down : C.muted }, { text: `$${fmtCompact(t.value)} `, color: C.text }, muted(`${t.insider} ${t.role}${t.plan ? ' 10b5-1' : ''}`)])
      }
      return lines
    },
    'insider n/a',
  )
}

// ---------- markets ----------
function quoteLines(snap: Snapshot, width: number): Line[] {
  return guard('watch', snap.meta.watch, () => {
    if (snap.watch.length === 0) return [none('no quotes')]
    const rw = width >= 60 ? clamp(width - 50, 8, 22) : 0
    const lines: Line[] = [[faint('sym      last     chg%  -3%  0  +3%'.padEnd(rw > 0 ? 40 : 0)), ...(rw > 0 ? [faint('52w lo ●── hi  from hi')] : [])]]
    for (const q of snap.watch) {
      lines.push([
        ...quoteSegs(q),
        gap,
        ...divBarSegs(q.chgPct, 3, 11),
        ...(rw > 0 ? [gap, ...cellsToSegs(rangeBarCells(q.price, q.wk52Low, q.wk52High, [], rw)), { text: ` ${fmtPct(q.pctFromHigh, 1)}`, color: deltaColor(q.pctFromHigh, 1) }] : []),
        faint(` ${q.state}`),
        ...(isQuoteStale(q) ? [{ text: ' STALE', color: C.warn, bold: true }] : []),
      ])
    }
    return lines
  })
}

function returnLines(snap: Snapshot): Line[] {
  return guard('watch', snap.meta.watch, () => {
    if (snap.watch.length === 0) return [none('no quotes')]
    const head: Line = [faint('sym        1w     1m     3m    YTD')]
    const cell = (n: number | null): Seg => ({ text: fmtPct(n, 1).padStart(7), color: deltaColor(n, 1) })
    return [head, ...snap.watch.map((q): Line => [{ text: q.sym.padEnd(5), color: C.bright }, cell(q.ret1w), cell(q.ret1m), cell(q.ret3m), cell(q.retYtd)])]
  })
}

function techLines(snap: Snapshot): Line[] {
  return slotLines(
    'tech',
    snap.meta.tech,
    snap.tech,
    t => {
      const pct = (n: number | null): Seg => ({ text: fmtPct(n, 1), color: deltaColor(n, 1) })
      return [
        [{ text: `${t.sym} `, color: C.bright, bold: true }, muted('trend '), { text: t.trend || '-' }, muted('  RSI14 '), { text: fmtNum(t.rsi14, 1) }, gap, ...gaugeSegs(t.rsi14, 10), muted('  RSI2 '), { text: fmtNum(t.rsi2, 1) }],
        [muted('vs50 '), pct(t.vsSma50), gap, ...divBarSegs(t.vsSma50, 10, 11), muted('  vs200 '), pct(t.vsSma200), gap, ...divBarSegs(t.vsSma200, 10, 11)],
        [muted('vol21 '), { text: fmtPlainPct(t.vol21, 1) }, muted('  vol63 '), { text: fmtPlainPct(t.vol63, 1) }, muted('  ATR '), { text: fmtPlainPct(t.atrPct, 2) }, muted('  dd252 '), pct(t.dd252), muted('  maxdd2y '), pct(t.maxDd2y)],
        [muted('ret 1m '), pct(t.ret1m), muted('  3m '), pct(t.ret3m), muted('  6m '), pct(t.ret6m), muted('  12m '), pct(t.ret12m)],
      ]
    },
    'tech n/a',
  )
}

function cryptoLines(snap: Snapshot): Line[] {
  return slotLines(
    'crypto',
    snap.meta.crypto,
    snap.extras.crypto,
    v =>
      v.coins.map((c): Line => [
        { text: c.symbol.padEnd(5), color: C.bright },
        { text: fmtNum(c.price, 2).padStart(10) },
        muted('  24h '),
        { text: fmtPct(c.chg24, 2).padStart(7), color: deltaColor(c.chg24) },
        gap,
        ...divBarSegs(c.chg24, 10, 11),
        muted('  7d '),
        { text: fmtPct(c.chg7d, 1), color: deltaColor(c.chg7d, 1) },
        muted('  ath '),
        { text: fmtPct(c.athChg, 1), color: deltaColor(c.athChg, 1) },
        { text: c.checkOk === true ? '  ✓' : c.checkOk === false ? '  ✗ CHECK' : '', color: c.checkOk === false ? C.warn : C.muted },
      ]),
    'crypto n/a',
  )
}

// ---------- arms ----------
function armsRows(a: ArmsView, w: number): Line[] {
  const lines: Line[] = [
    [
      muted(`since ${a.start}  QQQ `),
      pctSeg(a.qqqPct, 2),
      { text: `  ledger ${a.status || 'unknown'}  chk ${a.latestCheck}`, color: a.status === 'on schedule' ? C.faint : C.warn },
    ],
    [faint('arm state   since   vs QQQ  (±5pt)')],
  ]
  for (const r of a.rows) {
    lines.push([
      { text: `${r.arm} `, color: C.bright, bold: true },
      { text: r.state.padEnd(5), color: C.muted },
      { text: fmtPct(r.pct, 2).padStart(8), color: deltaColor(r.pct) },
      { text: ` ${fmtSigned(r.excessPt, 2)}pt`.padEnd(10), color: deltaColor(r.excessPt) },
      ...divBarSegs(r.excessPt, 5, clamp(w - 40, 9, 21)),
      ...(r.stale ? [{ text: ' STALE', color: C.warn, bold: true }] : []),
    ])
  }
  return lines
}

// ---------- screen ----------
export const skillHeader = (view: ScreenView): string =>
  `SKILL: ${view.skill.tag.toUpperCase() || 'N/A'} OOS${view.skill.survivorshipBias ? '  SURVIVORSHIP-BIASED' : ''}`

const skillColor = (tag: string): string => (tag === 'tested' ? C.up : tag === 'weak' ? C.warn : C.faint)

/** The ranked table: rank, symbol, score bar, factor z strip, vol, 1m, dd. Dim when mt says no edge. */
export function screenLines(view: ScreenView, width: number, max = 25): Line[] {
  const dim = view.skill.tag === 'no-edge'
  const ink = (c: string): string => (dim ? C.faint : c)
  const sk = view.skill
  const lines: Line[] = [
    [{ text: skillHeader(view), color: skillColor(sk.tag), bold: true }, faint(`  n=${view.universeN ?? '-'}  ${view.asOf}`)],
    [
      faint(`ic ${fmtNum(sk.ic, 3)}  icir ${fmtNum(sk.icir, 2)}  spread ${fmtPct(sk.spreadPctYr, 1)}/yr  p ${fmtNum(sk.p, 3)}  ${sk.nMonths ?? '-'}m`),
    ],
  ]
  const rows = view.rows.slice(0, max)
  const maxScore = Math.max(0.0001, ...rows.map(r => Math.abs(r.score ?? 0)))
  const names = rows[0]?.factors.map(f => f.name) ?? []
  lines.push([faint('#   sym    score'.padEnd(22) + names.map(n => n.slice(0, 2).padEnd(3)).join('') + '  vol' + '     1m' + '     dd')])
  for (const r of rows) {
    lines.push([
      { text: String(r.rank ?? '-').padStart(2).padEnd(4), color: C.faint },
      { text: r.symbol.padEnd(7), color: ink(C.bright) },
      ...divBarSegs(r.score, maxScore, 9),
      gap,
      ...zStripSegs(r.factors.map(f => f.z), 2.5, 2).flatMap((s): Seg[] => [s, { text: ' ' }]),
      { text: ` ${fmtPlainPct(r.volAnn, 0).padStart(4)}`, color: ink(C.text) },
      { text: ` ${fmtPct(r.ret1m, 1).padStart(6)}`, color: dim ? C.faint : deltaColor(r.ret1m, 1) },
      { text: ` ${fmtPct(r.dd, 1).padStart(6)}`, color: dim ? C.faint : deltaColor(r.dd, 1) },
      ...(r.warnings.length > 0 ? [{ text: ' ⚠', color: C.warn }] : []),
    ])
  }
  if (view.rows.length > max) lines.push([faint(`+${view.rows.length - max} more`)])
  return lines
}

function screenBody(snap: Snapshot, width: number): Line[] {
  return slotLines('screen', snap.meta.screen, snap.screen, v => screenLines(v, width), 'screen n/a (no mt screen)')
}

// ---------- verify ----------
export function verifyLines(view: VerifyView): Line[] {
  const total = view.passed + view.warned + view.failed
  const lines: Line[] = [
    [
      { text: `${view.passed} pass`, color: C.up },
      { text: `  ${view.warned} warn`, color: view.warned > 0 ? C.warn : C.muted },
      { text: `  ${view.failed} fail`, color: view.failed > 0 ? C.down : C.muted },
      gap,
      { text: bar(total === 0 ? Number.NaN : view.passed / total, 16), color: view.failed > 0 ? C.down : view.warned > 0 ? C.warn : C.up },
    ],
  ]
  const ordered = [...view.checks].sort((a, b) => (ORDER[a.status] ?? 3) - (ORDER[b.status] ?? 3))
  for (const c of ordered) {
    const color = c.status === 'PASS' ? C.up : c.status === 'WARN' ? C.warn : C.down
    lines.push([{ text: c.status.padEnd(5), color, bold: c.status !== 'PASS' }, { text: c.check, color: C.text }, faint(`  ${c.detail}`)])
  }
  return lines
}

// ---------- forecast charts ----------
const fmtP = (p: number | null): string => (p === null ? '-' : p < 0.001 ? '<0.001' : fmtNum(p, 3))
const isOff = (mode: string | undefined): boolean => mode !== undefined && mode !== 'show'

function coneLines(snap: Snapshot, width: number): Line[] {
  return slotLines(
    'forecast',
    snap.meta.forecast,
    snap.forecast,
    (v: ForecastView) => {
      if (v.policy?.vol.mode === 'hide') return [[muted('cone '), { text: '[HIDDEN]', color: C.faint, bold: true }]]
      if (v.fan === null || v.price === null) return [none('fan n/a (this mt has no fan)')]
      const hist = snap.extras.hist.status === 'ok' ? snap.extras.hist.view.closes.slice(-63) : []
      const isIndicative = isOff(v.policy?.tails.mode) || isOff(v.policy?.vol.mode)
      const rows = 9
      const chart = coneChart({ history: hist, fan: v.fan, price: v.price, cols: clamp(width - 9, 24, 80), rows, isIndicative })
      if (chart === null) return [none('cone n/a')]
      const lines: Line[] = chart.rows.map((row, i): Line => [...cellsToSegs(row), faint(` ${i === 0 ? fmtNum(chart.top, 0) : i === rows - 1 ? fmtNum(chart.bottom, 0) : ''}`)])
      const last = v.fan.days[v.fan.days.length - 1]
      lines.push([
        { text: hist.length > 0 ? '⠒ history' : 'no history', color: hist.length > 0 ? C.bright : C.faint },
        { text: '  ⣿ p25-p75', color: isIndicative ? C.faint : C.accent },
        { text: '  ⠪ p05-p95', color: isIndicative ? '#3a3a50' : C.deep },
        { text: '  ┃ p50  ', color: isIndicative ? C.muted : C.text },
        { text: '◆ now', color: C.warn },
        faint(`  d${v.fan.days[0] ?? 0}..d${last ?? '-'}`),
        ...(isIndicative ? [{ text: '  INDICATIVE', color: C.faint, bold: true }] : []),
      ])
      if (snap.extras.hist.status === 'error') lines.push(errLine('hist', snap.extras.hist.message))
      return lines
    },
    'forecast n/a (no mt forecast)',
  )
}

function densityLines(snap: Snapshot, width: number): Line[] {
  return slotLines(
    'forecast',
    snap.meta.forecast,
    snap.forecast,
    (v: ForecastView) => {
      if (v.policy?.tails.mode === 'hide') return [[muted('tails '), { text: '[HIDDEN]', color: C.faint, bold: true }]]
      if (v.density === null) return [none('density n/a (this mt has no density)')]
      const strip = densityStrip(v.density, v.q, clamp(width - 2, 20, 90))
      if (strip === null) return [none('density n/a')]
      const isDim = isOff(v.policy?.tails.mode)
      const cells = (c: typeof strip.bars) => cellsToSegs(isDim ? dimCells(c) : c)
      const d = v.density
      const lines: Line[] = [
        cells(strip.bars),
        cells(strip.ticks),
        cellsToSegs(strip.axis),
        [muted('mean '), { text: fmtPct(d.mean, 2), color: deltaColor(d.mean, 2) }, muted('  p50 '), { text: fmtPct(d.p50, 2), color: deltaColor(d.p50, 2) }, muted('  skew '), { text: fmtNum(d.skew, 2) }, muted('  mass '), { text: fmtPlainPct(d.massInRange === null ? null : d.massInRange * 100, 1) }, faint('  ▇ <-10%  '), { text: '▇', color: '#dc2626' }, faint(' <-20%')],
        tailSegs(v, 8),
        [muted('P(touch -10%) '), { text: fmtPlainPct(v.pTouch10, 1) }, muted('  P(touch -20%) '), { text: fmtPlainPct(v.pTouch20, 1) }, ...(v.maxDd === null ? [] : [muted('  maxDD p50 '), { text: fmtPct(v.maxDd.p50, 1), color: C.down }, muted(' p95 '), { text: fmtPct(v.maxDd.p95, 1), color: C.down }])],
      ]
      return lines
    },
    'forecast n/a (no mt forecast)',
  )
}

function calibrationLines(snap: Snapshot, width: number): Line[] {
  return slotLines(
    'forecast',
    snap.meta.forecast,
    snap.forecast,
    (v: ForecastView) => {
      const c = v.calibration
      if (c === null) return [none('calibration n/a (no cached eval)')]
      const w = clamp(width - 30, 12, 40)
      const lastCov = (key: 'cov90' | 'cov50') => c.coverageRolling.map(r => r[key]).filter((x): x is number => x !== null).slice(-1)[0] ?? null
      const band = bandStrip(c.realizedVsBand, 36)
      const dirOff = v.policy?.direction.mode === 'hide'
      const tailsDim = isOff(v.policy?.tails.mode)
      const lines: Line[] = [
        [muted(`n=${c.n ?? '-'} walk-forward origins`)],
        [muted('PIT       '), ...pitSegs(c.pitCounts, 20), muted(`  chi2 p ${fmtP(c.pitP)}  `), c.pitUniform === false ? { text: 'NOT UNIFORM', color: C.warn, bold: true } : c.pitUniform === true ? { text: 'uniform', color: C.up } : faint('-')],
        [muted('cov90     '), ...coverageSegs(c.coverageRolling, 'cov90', 90, w), { text: ` ${fmtPlainPct(lastCov('cov90'), 0)}`, color: coverageColor(lastCov('cov90')) }, faint(' (90)')],
        [muted('cov50     '), ...coverageSegs(c.coverageRolling, 'cov50', 50, w), { text: ` ${fmtPlainPct(lastCov('cov50'), 0)}`, color: coverageColor(lastCov('cov50'), 50) }, faint(' (50)')],
        [muted('last 36   '), ...band.segs, faint(`  ${bandSummary(band)}`)],
        [muted('rel P(up) '), ...(dirOff ? [{ text: '[NO EDGE]', color: C.faint, bold: true }] : [faint('pred   real  gap')])],
        ...(dirOff ? [] : reliabilityRows(c.reliability.pUp)),
        [muted('rel P(drop>10%) '), faint(tailsDim ? 'pred   real  gap  indicative' : 'pred   real  gap')],
        ...reliabilityRows(c.reliability.pDrop10).map(l => (tailsDim ? dimSegs(l) : l)),
      ]
      return lines
    },
    'forecast n/a (no mt forecast)',
  )
}

const MODE_COLOR: Record<string, string> = { show: C.up, dim: C.warn, hide: C.faint }

function policyLines(snap: Snapshot): Line[] {
  return slotLines(
    'forecast',
    snap.meta.forecast,
    snap.forecast,
    (v: ForecastView) => {
      const p = v.policy
      if (p === null) return [none('no shown_policy from this mt')]
      const lines: Line[] = [[...(['vol', 'tails', 'direction'] as const).flatMap((k): Seg[] => [muted(`${k} `), { text: p[k].mode, color: MODE_COLOR[p[k].mode] ?? C.muted, bold: true }, gap])]]
      for (const k of ['vol', 'tails', 'direction'] as const) if (p[k].reason !== '') lines.push([faint(`${k}: ${p[k].reason}`)])
      return lines
    },
    'forecast n/a',
  )
}

// ---------- accuracy ----------
/** Verify status first (failures, then warnings, then passes), as rows. */
const ORDER: Record<string, number> = { FAIL: 0, WARN: 1, PASS: 2 }

function trackLines(snap: Snapshot): Line[] {
  return slotLines(
    'forecast',
    snap.meta.forecast,
    snap.forecast,
    (v: ForecastView) => [
      [{ text: `${v.sym} `, color: C.bright, bold: true }, muted('vol-skill '), { text: fmtPct(v.volSkill, 0), color: v.hasVolSkill === false ? C.down : deltaColor(v.volSkill, 0) }, { text: v.hasVolSkill === true ? ' yes' : v.hasVolSkill === false ? ' NO' : '', color: v.hasVolSkill === true ? C.up : C.down }, muted('   direction '), v.directionEdge === false ? { text: '[NO EDGE]', color: C.faint, bold: true } : { text: v.directionEdge === true ? 'edge' : '-', color: C.text }],
      [muted('cov90 '), { text: fmtPlainPct(v.coverage90, 0), color: coverageColor(v.coverage90) }, faint(' (90) '), { text: bar(v.coverage90 === null ? Number.NaN : v.coverage90 / 100, 10), color: coverageColor(v.coverage90) }, muted('  cov50 '), { text: fmtPlainPct(v.coverage50, 0), color: coverageColor(v.coverage50, 50) }, faint(' (50) '), { text: bar(v.coverage50 === null ? Number.NaN : v.coverage50 / 100, 10), color: coverageColor(v.coverage50, 50) }],
      [muted('brier '), { text: fmtPct(v.brierSkill, 1), color: deltaColor(v.brierSkill, 1) }, muted('  n='), { text: String(v.n ?? '-'), color: v.n !== null && v.n >= 30 ? C.text : C.warn }, ...(v.n === null || v.n < 30 ? [{ text: '  THIN n<30', color: C.warn }] : [])],
    ],
    'forecast n/a (no mt forecast)',
  )
}

function scoreLines(snap: Snapshot): Line[] {
  return slotLines(
    'score',
    snap.meta.score,
    snap.extras.score,
    v => [[muted('matured '), { text: `${v.nMatured}/30`, color: v.nMatured >= 30 ? C.up : C.warn }, gap, { text: bar(v.nMatured / 30, 14), color: v.nMatured >= 30 ? C.up : C.accent }, muted(`  pending ${v.nPending}`)]],
    'score n/a (no mt forecast score)',
  )
}

// ---------- tabs ----------
/** A section whose slots are still idle while the pane is loading: spinner in the title, no stale "not run". */
function pend(sec: Section, isLoading: boolean | undefined, ...slots: ReadonlyArray<{ status: string }>): Section {
  if (isLoading !== true || !slots.some(s => s.status === 'idle')) return sec
  return { ...sec, pending: true, lines: [[faint('loading')]] }
}

export function tabSections(tab: TabId, snap: Snapshot, ctx: Ctx): Section[] {
  const w = ctx.width
  const m = snap.meta
  const L = ctx.isLoading
  const x = snap.extras
  const fcst = (v: ForecastView): Line[] => forecastLines(v, w)
  switch (tab) {
    case 'now':
      return [
        pend(section('READ', readLines(snap, 5), ['read', m.read]), L, snap.read),
        section('S1', s1Lines(snap, w), ['s1', m.s1]),
        section(`VOL ${ctx.focus}`, slotLines('forecast', m.forecast, snap.forecast, fcst, 'forecast n/a (no mt forecast)'), ['forecast', m.forecast]),
        section('EVENTS 7d', eventLines(snap, true, 5), ['cal', m.cal]),
        section('RATES', ratesNow(snap, clamp(w - 28, 11, 31)), ['macro', m.macro]),
        pend(section('POSITIONING', cftcLines(snap, true), ['cftc', m.cftc]), L, x.cftc),
      ]
    case 'mkts':
      return [
        section('QUOTES', quoteLines(snap, w), ['watch', m.watch]),
        section('RETURNS', returnLines(snap)),
        pend(section('TECH', techLines(snap), ['tech', m.tech]), L, snap.tech),
        pend(section('CRYPTO', cryptoLines(snap), ['crypto', m.crypto]), L, x.crypto),
      ]
    case 'macro':
      return [
        section('YIELDS', yieldLines(snap, w), ['rates', m.rates]),
        section('SPREADS', guard('macro', m.macro, () => spreadLines(snap, 21)), ['macro', m.macro]),
        section('MARKETS', marketLines(snap)),
      ]
    case 'flows':
      return [
        pend(section('CFTC', cftcLines(snap, false), ['cftc', m.cftc]), L, x.cftc),
        pend(section('SHORT VOL', shortLines(snap), ['short', m.short]), L, x.short),
        pend(section('INSIDER', insiderLines(snap), ['insider', m.insider]), L, x.insider),
      ]
    case 'fcst':
      return [
        section(`FORECAST ${ctx.focus}`, slotLines('forecast', m.forecast, snap.forecast, fcst, 'forecast n/a (no mt forecast)'), ['forecast', m.forecast]),
        pend(section('CONE', coneLines(snap, w), ['hist', m.hist]), L, x.hist),
        section('DENSITY', densityLines(snap, w)),
        section('CALIBRATION', calibrationLines(snap, w)),
        section('SHOWN', policyLines(snap)),
      ]
    case 's1':
      return [
        section('S1', s1Lines(snap, w), ['s1', m.s1]),
        section(
          'TARGET',
          guard('s1', m.s1, () =>
            snap.s1 === null || snap.s1.targetWeights.length === 0
              ? [none('n/a')]
              : snap.s1.targetWeights.map((t): Line => [{ text: t.name.padEnd(6), color: C.bright }, { text: fmtPlainPct(t.weight * 100, 0).padStart(5) }, gap, { text: bar(t.weight, 16), color: C.accent }]),
          ),
        ),
        section('ARMS A-I', guard('arms', m.arms, () => (snap.arms === null ? [none('arms ledger n/a')] : armsRows(snap.arms, w))), ['arms', m.arms]),
      ]
    case 'cal':
      return [section('CALENDAR 7d', eventLines(snap, false, 40), ['cal', m.cal])]
    case 'news':
      return [
        pend(
          section(
            'NEWS',
            slotLines('news', m.news, x.news, v => (v.items.length === 0 ? [none('no items')] : v.items.map((it): Line => [faint(`${it.when}  `), muted(`${it.source}  `), { text: it.title }])), 'news n/a'),
            ['news', m.news],
          ),
          L,
          x.news,
        ),
      ]
    case 'screen':
      return [section('SCREEN', screenBody(snap, w), ['screen', m.screen])]
    case 'acc':
      return [
        section('VERIFY', slotLines('verify', m.verify, snap.verify, verifyLines, 'verify n/a'), ['verify', m.verify]),
        section(`TRACK ${ctx.focus}`, trackLines(snap), ['forecast', m.forecast]),
        section('FORWARD SCORE', scoreLines(snap), ['score', m.score]),
      ]
  }
}

const flat = (lines: readonly Line[]): string => lines.map(l => l.map(s => s.text).join('')).join('\n')

/** `/mt-read` text: the tag strip, then every graded row, as mt wrote them. */
export function readPlain(view: { headline: string; bullets: ReturnType<typeof sortBullets> }, asOf = ''): string {
  const lines: Line[] = []
  if (view.headline !== '') lines.push(tagStrip(view.headline))
  for (const b of view.bullets) {
    lines.push([{ text: `${gradeBadge(b.grade).text} ${b.text}${b.area === '' ? '' : ` ${b.area}`}${b.grade === 'no-edge' ? '  no demonstrated edge' : ''}` }])
  }
  if (asOf !== '') lines.push([{ text: `as of ${asOf}` }])
  return flat(lines)
}

/** `/mt-screen` text: the ranked table with the honest skill tag in its header. */
export const screenPlain = (view: ScreenView, max: number): string => flat(screenLines(view, 80, max))
