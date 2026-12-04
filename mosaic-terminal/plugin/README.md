# mt-terminal: the mt market terminal inside Claude Code

A Claude Code mod in blackish dark gray (#131318) with purple accents (#8b5cf6). It puts the read-only `mt` CLI in the interface:

| Piece | What it shows |
|---|---|
| Status line | `S1 IN  QQQ 672.16  exit -12.0%  next 12-31`, refreshed every 5 minutes |
| Band above the prompt | SPY / QQQ / VIX % change (green up, red down), market state, a warning marker when any `mt` output has warnings or is stale |
| `/mt` pane "Terminal" | S1, watchlist quotes, 10y / 2s10s / VIX, next 7 days of calendar, paper arms A-I, QQQ forecast block (vol, p05..p95 range, P(up), track record, verdict) |
| `/mt-quote SYM`, `/mt-forecast SYM`, `/mt-verify` | the real `mt` output; `/mt-verify` leads with PASS / WARN / FAIL |
| System prompt section | the mt command table and the accuracy rules (cite as-of, surface warnings, never place orders, S1 flips are tickets for Soren) |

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
