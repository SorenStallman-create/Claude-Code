# mt-terminal: the mt market terminal inside Claude Code

A Claude Code mod in blackish dark gray (#131318) with purple accents (#8b5cf6). It puts the read-only `mt` CLI in the interface:

| Piece | What it shows |
|---|---|
| Status line | `S1 IN  QQQ 672.16  exit -12.0%  next 12-31`, a warning count and, when it fits, the `mt read` tag strip; refreshed every 5 minutes |
| Band above the prompt | a one-row glyph rain, then SPY / QQQ / VIX % change, market state, `STALE` and warning markers, the tag strip |
| `/mt` pane "Terminal" | minimal, dense, no boxes: a header that decodes glyphs into `MOSAIC TERMINAL` and then shimmers while data loads, plain tabs (hotkeys 1-9, 0), and one ruled section per block. Tabs: **Now** (read strip, S1 exit-line gauge, vol fan + tail probabilities, event risk, rates, positioning extremes), **Mkts**, **Macro**, **Flows**, **Fcst** (forecast, braille **cone** of price history with the widening p05-p95 and p25-p75 bands, median line and current-price marker; **density** strip with p05/p25/p50/p75/p95 ticks and shaded tails past -10% and -20%; **calibration** panels for PIT histogram, rolling 90% and 50% coverage vs nominal, reliability of P(drop>10%), last 36 realized vs band; the **shown** policy), **S1**, **Cal**, **News**, **Screen**, **Acc** (verify status, track record, forward score). `r` refreshes; every section ends with source, as-of, `STALE` and warnings |
| `/mt-quote SYM`, `/mt-forecast SYM`, `/mt-verify` | the real `mt` output; `/mt-verify` leads with PASS / WARN / FAIL |
| `/mt-read [SYM]` | tag strip and graded rows from `mt read`: `[TESTED]` `[CONTEXT]` `[NO EDGE]`; text is mt's, never the plugin's |
| `/mt-screen [N] [--factors a,b]` | ranked table from `mt screen` with its skill tag in the header (`SKILL: NO-EDGE OOS`), score bar and factor z strip per row |
| System prompt section | terse command table and the accuracy rules |

Bars and charts are pure functions of the data: `hooks/bars.ts` (`bar`, `divBar`, `rangeBar`, `fanBar`, `gauge`, `exitGauge`, `spark`, `flowBarSegs`, `zStripSegs`) and `hooks/charts.ts` (`coneChart`, `densityStrip`, `reliabilityRows`, `pitSegs`, `coverageSegs`, `bandStrip`), each tested against real `mt forecast --json` output.

The Claude Code motifs live in `hooks/glyph.ts` and are pure in (text, frame, seed): a spinner `·✢✳✶✻✽` in section titles while their data is on the way and in front of the status line while a refresh runs; a shimmer, a bright band sweeping left to right with smooth truecolor steps, over the title and section titles at open and while loading; the `!@#$%^&*()_+=<>?/\|{}[]~` decode into the title and scrambled special characters as the placeholder before the first data. They draw only titles, ornaments, the band rain and placeholders, never a number, ticker, date or bar. The clock ticks four times a second while the pane is shown and a quarter as often when it is not; with `animation` off or on a surface with no color (`NO_COLOR`, `MT_COLOR=0`) there is no timer, and the same marks are drawn still.

Forecast display follows mt's `shown_policy`: `show` draws the block, `dim` draws it dimmed and labelled `indicative` with mt's reason (today the tail bands, so the cone and density say so), `hide` replaces it with `[HIDDEN]`, and a direction with no demonstrated edge is `[NO EDGE]`, never a probability. Without `shown_policy` the same is derived from mt's `useful` block. `calibration` is null without a cached eval and the panel says so.

Accuracy: every number is formatted by a pure function in `hooks/format.ts` and tested against real `mt ... --json` output saved in `tests/fixtures/real.ts`. A stale value (`stale` flag, quote older than 20 minutes in session, snapshot older than 12 minutes) carries a `STALE` marker; a failed command shows mt's error text in place of its values; every `warnings` entry is shown. `mt read` and `mt screen` are optional: without them the blocks say `n/a`. The forecast tabs and the forward score are tested against real predict-v3 output; `mt read` and `mt screen` against real output too, with the contract fixtures (`tests/fixtures/contract.ts`) kept for the shape.

Options (`/config`, or `pluginConfigs`): `animation` (on by default), `focus` (symbol for forecast, technicals, news; default QQQ), `insider` (symbol for Form 4 flow; default NVDA).

Every process it runs is a read-only `mt ...` call. It stores only display values, no credentials or holdings.

## Install the mod

Requires `mt` on PATH: `cd mosaic-terminal && pip install -e .`

```
/plugin install mt-terminal --marketplace SorenStallman-create/Claude-Code
```

Answer `y` to add the marketplace, then pick a scope. The repository root holds `.claude-plugin/marketplace.json`; the mod is `mosaic-terminal/plugin/mt-terminal/`. The branch with it is `claude/project-thread-fspb99`; to try it before it is merged, run from a checkout of that branch:

```
claude --plugin-dir mosaic-terminal/plugin/mt-terminal
```

Then type `/mt`. Without `mt` installed the band shows a muted line telling you to `pip install -e mosaic-terminal`.

## Without the mod

Plain Claude Code in this repo still works: `.claude/settings.json` runs `mt mosaic` at session start (the morning view is injected as context; it does nothing if `mt` is missing), and `.claude/commands/mtc.md` and `mtc-forecast.md` give `/mtc` and `/mtc-forecast` (named so they never collide with the mod's `/mt` and `/mt-forecast`, which the engine refuses to register over a user command).

## Develop and test

```
claude plugin validate mosaic-terminal/plugin/mt-terminal
claude plugin test mosaic-terminal/plugin/mt-terminal
```

Formatting and parsing live in `hooks/format.ts` as plain functions with tests in `tests/`.

## Colors in the CLI itself

On a TTY, `mt` prints headers and table rules in the purple accent and signed numbers in soft green/red. `NO_COLOR` or `MT_COLOR=0` turns it off; `MT_COLOR=1` forces it on. `--json` and piped output are unchanged.
