---
description: mt morning view (plugin-free fallback for the mt-terminal /mt pane) - S1 status, quotes, macro, calendar, paper arms (read-only)
allowed-tools: Bash(mt:*)
---

Morning view from the `mt` market terminal (read-only; `pip install -e mosaic-terminal` if `mt` is missing).

!`command -v mt >/dev/null && mt mosaic || echo "mt not found on PATH: pip install -e mosaic-terminal"`

!`command -v mt >/dev/null && mt q SPY QQQ VIX || true`

!`command -v mt >/dev/null && mt cal --days 7 || true`

Summarize this for Soren in a few lines. Quote the as-of date and source of every number, surface any warnings or DATA CHECK WARN/FAIL instead of hiding them, and if S1 shows a state flip or a check due, say it is a ticket for Soren to place by hand. Never place orders. If `mt forecast` exists, run `mt forecast QQQ` and include its range with the track record (n, coverage); if it does not, say the forecast lab is not installed.
