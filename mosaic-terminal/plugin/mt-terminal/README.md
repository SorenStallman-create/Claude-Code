# mt-terminal

A Claude Code mod that puts the `mt` market terminal in the interface, in blackish dark gray with purple accents (background #131318, accent #8b5cf6) and a glyph style (`!@#$%^&*()_+=<>?/\\|{}[]~` in shifting purple, violet and pink).

- Status line: `S1 IN  QQQ 672.16  exit -12.0%  next 12-31`, a warning count and the `mt read` tag strip when it fits; refreshed every 5 minutes.
- Band above the prompt: one row of glyph rain, SPY / QQQ / VIX % change, market state, `STALE` and warning markers.
- `/mt` pane `Terminal`, tabs Now, Mkts, Macro, Flows, Fcst, S1, Cal, News, Screen, Verify (hotkeys 1-9, 0; `r` refreshes). Visual percentage fields: % change bars, 52-week position, yield curve bars, spreads, forecast fan, S1 exit-line gauge, CFTC percentile gauges, arms excess-vs-QQQ bars. Each section ends with source, as-of, `STALE` and warnings.
- `/mt-quote`, `/mt-forecast`, `/mt-verify`, `/mt-read [SYM]` (tag strip and graded rows from `mt read`), `/mt-screen [N] [--factors a,b]` (ranked table with the skill tag).
- A terse system-prompt section: command table and accuracy rules.

Options: `animation` (default on), `focus` (default QQQ), `insider` (default NVDA). Animation is decoration only (title, divider ornaments, band rain) and never touches a number; it is off on terminals with no color.

Everything it runs is a read-only `mt ...` call; it stores only the last display values. `mt` must be on PATH (`pip install -e mosaic-terminal`).

```
/plugin install mt-terminal --marketplace SorenStallman-create/Claude-Code
```

Develop: `claude plugin validate .` and `claude plugin test .` in this folder.
