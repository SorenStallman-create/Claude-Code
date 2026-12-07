---
description: mt forecast for a symbol with its track record, e.g. /mtc-forecast QQQ (plugin-free fallback for /mt-forecast; read-only)
argument-hint: SYMBOL
allowed-tools: Bash(mt forecast:*)
---

Run `mt forecast $ARGUMENTS` with Bash (use `QQQ` if no symbol was given; only a plain ticker like QQQ, NVDA or BRK.B, nothing else). If `mt` is not found, say `pip install -e mosaic-terminal`. If it says `invalid choice` the forecast lab is not installed: say so and stop.

Otherwise show the volatility, the quantile range (p05 to p95), P(up) and the track record (vol skill, 90% coverage against the 90 target, direction edge, n) with the verdict, and quote its as-of date and any warnings. Treat the forecast as a range with a measured record, not a promise; flag a thin record (small n) or coverage far from 90%. Never place orders.
