# mt-terminal

A Claude Code mod that puts the `mt` market terminal in the interface, in blackish dark gray with purple accents (background #131318, accent #8b5cf6).

- Status line: `S1 IN  QQQ 672.16  exit -12.0%  next 12-31`, a warning count and the `mt read` tag strip when it fits; refreshed every 5 minutes.
- Band above the prompt: SPY / QQQ / VIX % change, market state, `STALE` and warning markers.
- `/mt` pane `Terminal`, tabs Now, Mkts, Macro, Flows, Fcst, S1, Cal, News, Screen, Acc (hotkeys 1-9, 0; `r` refreshes); minimal and dense. Visual percentage fields: % change bars, 52-week position, yield curve bars, spreads, S1 exit-line gauge, CFTC percentile gauges, arms bars, and on Fcst a braille probability cone over price history, a return-density strip with tail probabilities, and calibration panels (PIT, coverage vs nominal, reliability, last 36 vs band). Acc holds the verify status, track record and forward score. Each section ends with source, as-of, `STALE` and warnings.
- `/mt-quote`, `/mt-forecast`, `/mt-verify`, `/mt-read [SYM]` (tag strip and graded rows from `mt read`), `/mt-screen [N] [--factors a,b]` (ranked table with the skill tag).
- A terse system-prompt section: command table and accuracy rules.

Options: `animation` (default on), `focus` (default QQQ), `insider` (default NVDA). Motifs from Claude Code's own UI: a `·✢✳✶✻✽` spinner on loading sections and the status line, and a shimmer (a bright band sweeping over the text, smooth truecolor steps): one pass over the header and titles when data arrives, a slow loop on them only while loading. Those are the only moving marks; the header is a calm static `MOSAIC TERMINAL`. It never touches a number, redraws at most four times a second only while something moves, and is off with `animation: false` or on terminals with no color. A forecast block that mt marks `dim` is drawn dimmed and labelled `indicative`; direction with no edge is `[NO EDGE]`.

When an `mt` call fails, the pane and the slash commands show mt's own words: the `mt: error:` line or exception text, and `module 'predict' failed to load: ModuleNotFoundError: No module named 'numpy'` when a module could not be imported (from stderr, also when the call itself succeeded), never a bare `n/a`.

Everything it runs is a read-only `mt ...` call; it stores only the last display values. `mt` must be on PATH (`pip install -e mosaic-terminal`); on Windows or any install where PATH does not find it, set `MT_BIN` to its full path (e.g. `C:\Users\you\mosaic-terminal\.venv\Scripts\mt.exe`). Arguments go as an argv list (no shell, no quoting), and the child runs with `PYTHONUTF8=1`.

```
/plugin install mt-terminal --marketplace SorenStallman-create/Claude-Code
```

Develop: `claude plugin validate .` and `claude plugin test .` in this folder.
