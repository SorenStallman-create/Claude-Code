# mt-terminal

A Claude Code mod that puts the `mt` market terminal in the interface, in blackish dark gray with purple accents (background #131318, accent #8b5cf6).

What it adds when loaded:

- Status line: `S1 IN  QQQ 672.16  exit -12.0%  next 12-31`, refreshed every 5 minutes from `mt s1 --json`.
- A band above the prompt: SPY, QQQ and VIX percent change (green up, red down), the market state, and a warning marker when any `mt` output carries warnings or is stale.
- A `Terminal` pane, opened with `/mt`: S1, watchlist quotes, 10y / 2s10s / VIX, the next 7 days of calendar, the paper arms and the QQQ forecast block (volatility, quantile range, P(up), track record, verdict) from `mt forecast QQQ --json`.
- Slash commands `/mt`, `/mt-quote SYM`, `/mt-forecast SYM`, `/mt-verify`.
- A system-prompt section so Claude knows the `mt` commands and the accuracy rules (cite as-of, surface warnings, never place orders).

Everything it runs is a read-only `mt ...` call; it stores only the last display values. `mt` must be on PATH (`pip install -e mosaic-terminal`); without it the band says so in a muted line.

Install:

```
/plugin install mt-terminal --marketplace SorenStallman-create/Claude-Code
```
