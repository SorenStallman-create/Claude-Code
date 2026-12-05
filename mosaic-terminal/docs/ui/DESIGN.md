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
4. Forecast cone (FORECAST tab = one panel; HOME shows it compact): braille price history (46 bars) + braille median into the horizon, nice-tick y axis
   (`chartkit.nice_ticks`, one `row_of` formula for labels and data), `today / +5d / +10d / +Nd` x axis, ◆ last close, right-edge labels p95 / p50 / p05 with % vs last,
   dotted -10% / -20% levels only when inside the y range. Bands p05-p95 and p25-p75 are filled at 1/8-cell vertical resolution (lower-eighth glyph, fg + bg from ONE
   purple ramp mixed from the palette bg and accent: `cone_ramp()`; no grey/navy/black cells). Per-day quantiles come from `fan` (day 0 = last close); if only horizon
   quantiles exist the paths are price + (q_h - price) * sqrt(day / h) (`source: sqrt-time`), nothing finer is claimed. Beside it ONE strip: the horizon return density
   (`density`) on the same y scale, same ramp, with P(up) (only when the direction policy shows it), P<=-10% / P<=-20% printed at their price levels (off-scale -> stats line).
   Below: horizon quantile table, VOL + direction tag, TRACK line (n, coverage, vol skill). The old density / calibration / vol-bar panels were removed as redundant (calibration
   numbers live in ACCURACY). Tiers: blocks = half-block lines, ascii = pure ASCII (`.` `:` fills); no color = shade glyphs.
5. `shown_policy` is obeyed: show = full strength; dim = dimmed with the stated reason; hide = not drawn, badge `[NO EDGE]`;
   tails=dim labels the cone `[INDICATIVE]` (the TRACK line carries the numbers; no reason prose). Direction number is never drawn while policy hides it.
6. ACCURACY tab: `mt verify` rows (PASS/WARN/FAIL), forecast track record (coverage vs nominal, vol skill CI, Brier), forward ledger
   (`mt forecast score`, "need >= 30 matured"), signal scorecard. Tests assert each displayed number equals the JSON.
7. Honesty: every panel footer = source | as-of | age | warnings; stale -> dim + STALE; failed refresh -> error line and last data
   dimmed, never silent. Tag strip text comes only from `mt read`.
8. Feeds: subprocess `python -m mt CMD --json` per panel with timeouts (heavy feeds longer), last-good data kept across failures.
   Failures show the REAL error (exception type + message, first mt stderr line incl. `module ... failed to load`, host/HTTP status) in a
   wrapped red row in the panel, in the top-rail count (`e` opens the list) and in a FEEDS section of `--once`; never a bare `n/a`.

9. v3 tabs and keys: 12 tabs, keys `1 2 3 4 5 6 7 8 9 0 - =` = POS HOME MARKETS CHART MACRO FLOWS FORECAST S1 CAL ACCURACY SCREEN RANK; POS is the landing tab. The first 11 keys never move. RANK = `mt rank --json` (feed `rank`, cold: minutes on a cold cache): strip = `UNPROVEN` badge always (a rank order is never shown as predictive) + each score's own rank.py out-of-sample tag + the test line (excess, p, Bonferroni p, IC); table = symbol, score, vol, p05/p50/p95, P(drop10), ES/vol, own vol-skill, coverage, N, tag; `o` cycles calm > qual_risk > composite; rows without a score are not drawn, no prose, one `src | as of` footer. The tab bar falls back to 3-letter labels (`TAB_TINY`) so all 12 keys fit 80 columns.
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

v3.1
- S1 exit distance is shown on two labelled bases everywhere from ONE helper (`mosaic.line_bases`): LIVE (QQQ now) and CLOSE (last bar, "rule: month-end close"); equal prices collapse to one `CLOSE = LIVE` row. `mt pos --json` s1 gains `live` / `close` {price, as_of, above_pct, fall_pct, usd_per_share} (old keys = live basis).
- Flex panels (`Panel(flex=(min, max))`): MARKETS 3M rebased compare chart, MACRO curve shape (now / 1M / 1Y) and key series. They take the rows the tab leaves (`flex_plan`, `Ctx.height`, `mt ui --once --height N`) and are dropped when a terminal is too short.

v3.2 density tiers
- `Ctx.level` (`level_of(height, width)`): 0 roomy (>= 48 rows), 1 snug (36-47, e.g. 120x40), 2 compact (30-35, e.g. 100x30), 3 mini (< 30, e.g. 80x24); a single stacked column (< 120 cols) is one tier denser than its rows say. Everything below keys off it: no per-size branches in builders.
- Tier 2+: banner and rail share one row (`rail_compact`), the tag strip is the headline only (one row; low-priority segments `CURVE`/`VOL`/`EVT` drop whole, `headline_lines`), no blank rows between panels (`Ctx.gap`, CSS grid-gutter), panel warnings are one row with a `(+N)` count. Tier 1 keeps one evidence row under the headline.
- Per-panel rules: `Panel(hide=N)` (not drawn from tier N), `Panel(unspan=N)` (shares a row on a wide terminal from tier N), `by_level(ctx, t0, t1, t2, t3)` row limits inside builders. `tests/test_ui.py` renders every tab at 80x24, 100x30 and 120x40: body fits the rows, no line wider than the terminal, no cut digit, headline and one closing src line present. Scroll checks use the Textual harness (`virtual_size - size` per tab).
- Tabs 11 short labels drop their left padding under 88 cols (they need 75 columns, not 86).
