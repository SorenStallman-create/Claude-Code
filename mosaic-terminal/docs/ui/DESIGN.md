# mt ui design decisions (v2)

Research takeaways (what we borrowed, not copied):
- Claude Code style: a status glyph that cycles `·✢✳✶✻✽` while work is pending, and a
  "shimmer": a narrow bright band sweeping left to right over otherwise static colored text. Gradient is purple -> violet -> pink.
- btop / bottom / gping: braille (2x4 dots per cell) and half-block (1x2) canvases give 4x / 2x vertical resolution for lines and
  fills; one accent color + dim grid keeps dense screens readable. k9s / lazygit: no boxes around everything, panel titles + a status
  rail do the structuring. Bloomberg: dense, aligned numerics, color only for sign and state. Textual `Sparkline`: eighth-block bars.
- terminaltexteffects "decrypt" (scrambled cipher glyphs) was tried in v1/v2 and dropped: too chaotic. Only Claude Code's own glyphs remain.

Decisions
1. Textual app + Rich `--once` renderer share the same pure builders `b_*(feeds, width, ctx) -> list[Text]`; `render_panel()` is the
   only place data becomes text. Animation never touches it.
2. Calm motion (Soren: only Claude Code's own symbols): the ONLY animated glyphs are the spinner `·✢✳✶✻✽` (there and back) while a panel loads, plus a shimmer sweep (bright band, smooth color interpolation): looping on a loading title, ONE pass when data lands and one at banner start. Scrambled `!@#$%^&*` decode, rain, ornaments, glitch and scramble placeholders were removed. Numbers are never animated. <= 10 fps timer, off for `--no-anim`, `MT_ANIM=0`, NO_COLOR, < 80x24.
3. Layout: no boxes; a title rule per panel (`◆ TITLE ────`), 3-col gutter, negative space between rows, top rail with ET
   clock, market state (from the markets feed, never guessed), feeds ok/err, anim state. Hierarchy: S1 gauge, risk cone, event risk.
4. Chart probability fields (FORECAST + HOME): cone = 46d history + p05..p95 / p10..p90 / p25..p75 fan from `fan` (day 0 = last close),
   median, current price marker, -10% / -20% levels; density = half-block histogram of `density`, ▲ at p05/p25/p50/p75/p95, left tail
   shaded amber (<= -10%) and red (<= -20%) with the probabilities printed; heat strip = share of mass per column; CALIBRATION =
   reliability diagram (`reliability`, percent), PIT histogram (`pit_hist`, uniform line, chi2), rolling coverage vs nominal,
   last 36 outcomes vs p05-p95 (red = outside). Fills are truecolor half-blocks; dots are braille; ASCII canvas under NO_COLOR;
   `MT_BRAILLE=0` forces half-blocks.
5. `shown_policy` is obeyed: show = full strength; dim = dimmed with the stated reason; hide = not drawn, badge `[NO EDGE]`;
   tails=dim labels the cone `[INDICATIVE]`. Direction number is never drawn while policy hides it.
6. ACCURACY tab: `mt verify` rows (PASS/WARN/FAIL), forecast track record (coverage vs nominal, vol skill CI, Brier), forward ledger
   (`mt forecast score`, "need >= 30 matured"), signal scorecard. Tests assert each displayed number equals the JSON.
7. Honesty: every panel footer = source | as-of | age | warnings; stale -> dim + STALE; failed refresh -> error line and last data
   dimmed, never silent. Tag strip text comes only from `mt read`.
8. Feeds: subprocess `python -m mt CMD --json` per panel with timeouts (heavy feeds longer), last-good data kept across failures.
   Failures show the REAL error (exception type + message, first mt stderr line incl. `module ... failed to load`, host/HTTP status) in a
   wrapped red row in the panel, in the top-rail count (`e` opens the list) and in a FEEDS section of `--once`; never a bare `n/a`.

9. v3 tabs and keys: 11 tabs, keys `1 2 3 4 5 6 7 8 9 0 -` = POS HOME MARKETS CHART MACRO FLOWS FORECAST S1 CAL ACCURACY SCREEN; POS is the landing tab.
   POS = `mt pos --json` (positions, S1 exit-line distance as % / $ / bar, drawdown vs QQQ and SPY since entry and trailing 1y); no holdings file -> the
   path + format line, S1 and benchmark drawdowns still shown. CHART = `mt/chartkit.py` (line | area | candle, volume, SMA, crosshair); bars come from an
   in-process feed `chart:SYM:RANGE` (`--demo`: fixtures `chart_QQQ_*.json`, other symbols a seeded synthetic series labelled DEMO). Chart keys: left/right
   crosshair (shift x10, home/end, esc clears), `[` `]` watchlist symbol, `d w m y f` = 1d 5d 1mo 1y 5y, `c` style, `v` volume, `s` SMA, `/` symbol box.
   MARKETS = dense watchlist: heat cells (shade = size of move), 1D/1W/1M/3M/YTD, 52w position bar, sparkline; up/down select, enter opens CHART, `o` sort.
   Chart/markets keys only act on their own tab and never while an input has focus; modals swallow them.
10. Precision: numbers are never cut. Tables use `layout_cols` (drop low-priority columns, then shrink bars) and `row`/`trunc` never slice through a token
   containing a digit (`safe_cut`); long summary lines wrap (`rowf`, `note_lines`). `tests/test_ui.py` renders every tab at 80/100/120/160 and fails on any
   line wider than the terminal or any crop that removed a digit (`ui.CROP_TRACE`).

Links
- Claude Code (spinner/status line): https://docs.anthropic.com/en/docs/claude-code/overview
- btop: https://github.com/aristocratos/btop   bottom: https://github.com/ClementTsang/bottom   gping: https://github.com/orf/gping
- k9s: https://github.com/derailed/k9s   lazygit: https://github.com/jesseduffield/lazygit
- Textual Sparkline: https://textual.textualize.io/widgets/sparkline/   workers: https://textual.textualize.io/guide/workers/
- terminaltexteffects: https://github.com/ChrisBuilds/terminaltexteffects (decrypt: https://chrisbuilds.github.io/terminaltexteffects/effects/decrypt)
