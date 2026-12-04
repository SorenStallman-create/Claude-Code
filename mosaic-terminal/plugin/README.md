# mt-terminal: the mt market terminal inside Claude Code

A Claude Code mod in blackish dark gray (#131318) with purple accents (#8b5cf6). It puts the read-only `mt` CLI in the interface:

| Piece | What it shows |
|---|---|
| Status line | `S1 IN  QQQ 672.16  exit -12.0%  next 12-31`, a warning count and, when it fits, the `mt read` tag strip; refreshed every 5 minutes |
| Band above the prompt | a one-row glyph rain, then SPY / QQQ / VIX % change, market state, `STALE` and warning markers, the tag strip |
| `/mt` pane "Terminal" | header that decodes glyphs into `MOSAIC TERMINAL`, then tabs (hotkeys 1-9, 0): **Now** (read strip, S1 exit-line gauge, vol fan + tail probabilities, event risk, rates, positioning extremes), **Mkts** (quotes with % change bars and 52-week position, returns, technicals, crypto), **Macro** (yield curve bars, spreads, rates, markets, fear/greed), **Flows** (CFTC percentile gauges, FINRA short ratio, insider net buy/sell), **Fcst** (full forecast with track record), **S1** (exit gauge, target weights, arms A-I excess-vs-QQQ bars), **Cal**, **News**, **Screen**, **Verify**. `r` refreshes; every section ends with source, as-of, `STALE` and warnings |
| `/mt-quote SYM`, `/mt-forecast SYM`, `/mt-verify` | the real `mt` output; `/mt-verify` leads with PASS / WARN / FAIL |
| `/mt-read [SYM]` | tag strip and graded rows from `mt read`: `[TESTED]` `[CONTEXT]` `[NO EDGE]`; text is mt's, never the plugin's |
| `/mt-screen [N] [--factors a,b]` | ranked table from `mt screen` with its skill tag in the header (`SKILL: NO-EDGE OOS`), score bar and factor z strip per row |
| System prompt section | terse command table and the accuracy rules |

Bars are pure functions of the data (`hooks/bars.ts`, re-exported by `hooks/format.ts`): `bar`, `divBar`, `rangeBar`, `fanBar`, `gauge`, `exitGauge`, `spark`, `flowBarSegs`, `zStripSegs`. The glyph style (`!@#$%^&*()_+=<>?/\|{}[]~` in shifting purple, violet and pink) lives in `hooks/glyph.ts`; every function is pure in (text, frame, seed), so `decode(target, frame, seed)` equals the target from its final frame on. It draws only the title, divider ornaments and the band rain, never a number, ticker, date or bar. A clock ticks twice a second (at most four redraws a second with both the pane and the band showing); when the pane is not shown it ticks a quarter as often. Terminals that show no color (`NO_COLOR`, `MT_COLOR=0`) get no animation.

Accuracy: every number is formatted by a pure function in `hooks/format.ts` and tested against real `mt ... --json` output saved in `tests/fixtures/real.ts`. A stale value (`stale` flag, quote older than 20 minutes in session, snapshot older than 12 minutes) carries a `STALE` marker; a failed command shows mt's error text in place of its values; every `warnings` entry is shown. `mt read` and `mt screen` are optional: without them the blocks say `n/a`. Their tests use contract fixtures (`tests/fixtures/contract.ts`), not real runs.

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

Plain Claude Code in this repo still works: `.claude/settings.json` runs `mt mosaic` at session start (the morning view is injected as context; it does nothing if `mt` is missing), and `.claude/commands/mt.md` and `mt-forecast.md` give `/mt` and `/mt-forecast`.

## Develop and test

```
claude plugin validate mosaic-terminal/plugin/mt-terminal
claude plugin test mosaic-terminal/plugin/mt-terminal
```

Formatting and parsing live in `hooks/format.ts` as plain functions with tests in `tests/`.

## Colors in the CLI itself

On a TTY, `mt` prints headers and table rules in the purple accent and signed numbers in soft green/red. `NO_COLOR` or `MT_COLOR=0` turns it off; `MT_COLOR=1` forces it on. `--json` and piped output are unchanged.
